"""Automatic betting on Kalshi for the strictest in-game picks.

Only picks that pass ALL of these are bet:
  - sport: Dota 2, LoL, ATP, WTA or EPL (config autobet.sports; a sport can
    override any rule under autobet.sport_rules, e.g. EPL needs only 2 Elites)
  - 3+ Elite wallets on the same side (autobet.min_elites)
  - price between 35c and 65c, a near coin flip (autobet.price_band)
  - Kalshi's current price no more than 3c above the polymarket.com price the
    pick was logged at (autobet.max_over_ref)

Safety:
  - mode "practice" (default) never sends an order: it logs what it would
    have bought at Kalshi's real price right then.
  - mode "live" sends a limit order that fills immediately or cancels
    (never left resting), for about autobet.stake_usd.
  - stops for the day at autobet.daily_loss_limit or autobet.max_bets_per_day
    (Central-time day), one bet per pick, enabled: false turns it all off.

Kalshi keys (Railway variables only, never in the repo or chat):
  KALSHI_KEY_ID        the API key ID
  KALSHI_PRIVATE_KEY   the private key file's contents (PEM)
"""
from __future__ import annotations

import base64
import hashlib
import logging
import math
import os
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import requests

from . import venues

log = logging.getLogger(__name__)
BASE = "https://api.elections.kalshi.com"
BASE_V2 = "https://external-api.kalshi.com"     # V2 docs' production host (fallback)
PREFIX = "/trade-api/v2"
CT = ZoneInfo("America/Chicago")


# ---------------- Kalshi client ----------------

def clean_pem(pem: str) -> str:
    """Rebuild a PEM key that lost its line breaks (pasted into a one-line box),
    has literal \\n, quotes or stray spaces."""
    import re
    pem = pem.strip().strip('"').strip("'").replace("\\n", "\n")
    m = re.search(r"-----BEGIN ([A-Z ]+)-----(.*?)-----END \1-----", pem, re.S)
    if not m:
        return pem
    kind, body = m.group(1), re.sub(r"\s+", "", m.group(2))
    lines = [body[i:i + 64] for i in range(0, len(body), 64)]
    return f"-----BEGIN {kind}-----\n" + "\n".join(lines) + f"\n-----END {kind}-----\n"


class Kalshi:
    def __init__(self, key_id: str, pem: str):
        from cryptography.hazmat.primitives import serialization
        self.key_id = key_id
        self.key = serialization.load_pem_private_key(clean_pem(pem).encode(), password=None)
        self.s = requests.Session()

    @classmethod
    def from_env(cls) -> "Kalshi | None":
        kid, pem = os.environ.get("KALSHI_KEY_ID"), os.environ.get("KALSHI_PRIVATE_KEY")
        return cls(kid, pem) if kid and pem else None

    def _headers(self, method: str, path: str) -> dict:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ed25519, padding
        ts = str(int(time.time() * 1000))
        msg = f"{ts}{method}{path.split('?')[0]}".encode()
        if isinstance(self.key, ed25519.Ed25519PrivateKey):
            sig = self.key.sign(msg)
        else:
            sig = self.key.sign(msg, padding.PSS(mgf=padding.MGF1(hashes.SHA256()),
                                                 salt_length=padding.PSS.DIGEST_LENGTH), hashes.SHA256())
        return {"KALSHI-ACCESS-KEY": self.key_id, "KALSHI-ACCESS-TIMESTAMP": ts,
                "KALSHI-ACCESS-SIGNATURE": base64.b64encode(sig).decode(), "Content-Type": "application/json"}

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        full = PREFIX + path
        last = None
        for base in (BASE, BASE_V2):
            r = self.s.request(method, base + full, headers=self._headers(method, full), json=body, timeout=20)
            if r.status_code == 404 and base != BASE_V2:
                last = r
                continue
            if r.status_code >= 400:
                raise RuntimeError(f"kalshi {method} {path}: {r.status_code} {r.text[:300]}")
            return r.json()
        raise RuntimeError(f"kalshi {method} {path}: 404 {last.text[:200] if last is not None else ''}")

    def balance(self) -> float:
        b = self.call("GET", "/portfolio/balance")
        return float(b.get("balance_dollars") or (b.get("balance") or 0) / 100)

    def buy_no_ioc(self, ticker: str, count: int, limit: float, client_id: str) -> dict:
        """Buy NO = sell YES at (1 - NO limit) on the V2 endpoint (it quotes YES only).
        Returns the same shape as buy_yes_ioc with prices on the NO side."""
        body = {"ticker": ticker, "side": "ask", "count": f"{count:.2f}", "price": f"{1 - limit:.4f}",
                "time_in_force": "immediate_or_cancel", "self_trade_prevention_type": "taker_at_cross",
                "client_order_id": client_id}
        o = self.call("POST", "/portfolio/events/orders", body)
        filled = float(o.get("fill_count") or 0)
        yes_avg = float(o.get("average_fill_price") or 0)
        avg = 1 - yes_avg if filled else 0.0
        fee = float(o.get("average_fee_paid") or 0)
        return {"order_id": o.get("order_id"), "filled": filled, "avg_price": round(avg, 4) if filled else None,
                "cost": round(filled * avg, 2), "fees": round(filled * fee, 2),
                "remaining": float(o.get("remaining_count") or 0), "raw_yes_avg": yes_avg}

    def buy_yes_ioc(self, ticker: str, count: int, limit: float, client_id: str) -> dict:
        """V2 order: side 'bid' = buy YES; fills now or cancels (never rests).
        Returns {order_id, filled, cost, fees, avg_price}."""
        body = {"ticker": ticker, "side": "bid", "count": f"{count:.2f}", "price": f"{limit:.4f}",
                "time_in_force": "immediate_or_cancel", "self_trade_prevention_type": "taker_at_cross",
                "client_order_id": client_id}
        o = self.call("POST", "/portfolio/events/orders", body)
        filled = float(o.get("fill_count") or 0)
        avg = float(o.get("average_fill_price") or 0)
        fee = float(o.get("average_fee_paid") or 0)
        return {"order_id": o.get("order_id"), "filled": filled, "avg_price": round(avg, 4) if filled else None,
                "cost": round(filled * avg, 2), "fees": round(filled * fee, 2),
                "remaining": float(o.get("remaining_count") or 0)}


# ---------------- rules ----------------

def ref_price(pick: dict) -> float:
    """polymarket.com price the pick counts at (upgrade price for Grade A upgrades)."""
    return float(pick.get("a_price") or pick.get("fill_price") or pick["elite_price"])


def rules_for(a: dict, sport: str) -> dict:
    """Global autobet rules with any per-sport overrides (autobet.sport_rules)."""
    return {**a, **((a.get("sport_rules") or {}).get(sport) or {})}


def eligible(pick: dict, cfg: dict) -> str | None:
    """None if the pick passes the strict filter, else the reason it doesn't."""
    a = cfg["autobet"]
    if pick["sport"] not in a["sports"]:
        return "sport"
    a = rules_for(a, pick["sport"])
    if a.get("enabled") is False:
        return "sport"
    if len(pick.get("elite_wallets") or []) < a["min_elites"]:
        return f"{len(pick.get('elite_wallets') or [])} Elites (needs {a['min_elites']}+)"
    lo, hi = a["price_band"]
    if not lo <= ref_price(pick) <= hi:
        return f"price {ref_price(pick):.2f} outside {lo:.2f}-{hi:.2f}"
    return None


def today_ct(now: datetime) -> str:
    return now.astimezone(CT).date().isoformat()


def day_stats(log_: list, now: datetime) -> tuple[int, float]:
    """Bets placed today (CT) and today's realized loss in dollars (positive = loss)."""
    d = today_ct(now)
    rows = [b for b in log_ if b.get("day") == d and b.get("filled", 0) > 0]
    loss = -sum(b.get("pnl") or 0 for b in rows if b.get("pnl") is not None)
    open_risk = sum(b.get("cost", 0) for b in rows if b.get("pnl") is None)
    return len(rows), max(0.0, loss) + open_risk


def side_key(pick_id: str) -> str:
    """Pick ids are "<cid[:10]>-<idx>-<time>". The scan and the watcher can log
    the same market side under two ids (merge_live swaps one for the other), so
    match bets on the market side, not the full id."""
    parts = str(pick_id).split("-")
    return "-".join(parts[:2]) if len(parts) == 3 else str(pick_id)


def same_side(a_id: str, a_pick, b_id: str, b_pick) -> bool:
    """Same market side. cid[:10] is shared by every market of one soccer game
    (home / draw / away), so with idx alone "Liverpool to win" and "Draw" look
    the same: also require the same pick text when both have it."""
    if a_id == b_id:
        return True
    return side_key(a_id) == side_key(b_id) and (not a_pick or not b_pick or a_pick == b_pick)


def maybe_bet(pick: dict, market: dict | None, cfg: dict, log_: list, client: "Kalshi | None",
              now: datetime | None = None, quote_fn=None) -> dict | None:
    """Bet (or practice-bet) one pick. Returns the log entry, or None if skipped silently."""
    a = cfg.get("autobet") or {}
    if not a.get("enabled") or not market:
        return None
    if any(b["pick_id"] == pick["id"] or side_key(b["pick_id"]) == side_key(pick["id"]) for b in log_):
        return None
    why = eligible(pick, cfg)
    if why:
        return None
    a = rules_for(a, pick["sport"])
    now = now or datetime.now(timezone.utc)
    mode = os.environ.get("AUTOBET_MODE") or a.get("mode", "practice")
    if mode == "live" and client is None:
        mode = "practice"              # live is on but no Kalshi key yet: keep practicing
    entry = {"pick_id": pick["id"], "at": now.isoformat(), "day": today_ct(now), "mode": mode,
             "sport": pick["sport"], "pick": pick["pick"], "event": pick.get("event_title"),
             "ref_price": ref_price(pick), "elites": len(pick["elite_wallets"]), "filled": 0,
             "cost": 0.0, "fees": 0.0, "result": None, "pnl": None}
    n_today, risk_today = day_stats(log_, now)
    if n_today >= a["max_bets_per_day"]:
        entry["skipped"] = f"daily bet limit ({a['max_bets_per_day']}) reached"
    elif risk_today + a["stake_usd"] > a["daily_loss_limit"]:
        entry["skipped"] = f"daily loss limit (${a['daily_loss_limit']}) would be exceeded"
    if entry.get("skipped"):
        log_.append(entry)
        return entry
    q = (quote_fn or venues.kalshi_quote)(market, pick["idx"])
    entry["kalshi"] = {k: q.get(k) for k in ("status", "ticker", "side", "ask", "ask_size", "fee", "reason")}
    if q.get("status") != "ok":
        entry["skipped"] = f"Kalshi: {q.get('status')} {q.get('reason') or ''}".strip()
        log_.append(entry)
        return entry
    limit = round(min(a["price_band"][1], entry["ref_price"] + a["max_over_ref"]), 2)
    ask = float(q["ask"])
    entry["limit"] = limit
    if ask > limit:
        entry["skipped"] = f"Kalshi price {ask:.2f} above limit {limit:.2f}"
        log_.append(entry)
        return entry
    if ask < entry["ref_price"] - a.get("max_under_ref", 0.10):
        # a much cheaper Kalshi price usually means a mismatch or a stale
        # quote mid-game, not a gift: don't bet it
        entry["skipped"] = (f"Kalshi {ask:.2f} is {100 * (entry['ref_price'] - ask):.0f}c below the logged price "
                            f"{entry['ref_price']:.2f}: possible mismatch")
        log_.append(entry)
        return entry
    count = max(1, math.floor(a["stake_usd"] / limit))
    if mode != "live":
        avail = int(q.get("ask_size") or 0)
        filled = min(count, avail) if avail else count
        entry.update({"filled": filled, "avg_price": ask, "cost": round(filled * ask, 2),
                      "fees": round(filled * 0.07 * ask * (1 - ask), 2), "practice": True})
        log.info("PRACTICE bet %s: %d @ %.2f (limit %.2f)", pick["pick"], filled, ask, limit)
        log_.append(entry)
        return entry
    cid = hashlib.sha1(pick["id"].encode()).hexdigest()[:24]
    try:
        buy = client.buy_no_ioc if q.get("side") == "no" else client.buy_yes_ioc
        o = buy(q["ticker"], count, limit, cid)
    except Exception as e:
        entry["skipped"] = f"order error: {str(e)[:200]}"
        log_.append(entry)
        return entry
    filled = int(round(o["filled"]))
    entry.update({"order_id": o.get("order_id"), "filled": filled, "cost": o["cost"], "fees": o["fees"],
                  "avg_price": o["avg_price"], "status": "filled" if filled else "not filled (no offers at limit)"})
    log.info("LIVE bet %s: %d/%d filled @ %s (limit %.2f)", pick["pick"], filled, count, entry["avg_price"], limit)
    log_.append(entry)
    return entry


def shadow_bet(pick: dict, market: dict | None, cfg: dict, log_: list, now: datetime | None = None,
               quote_fn=None) -> dict | None:
    """Practice-only test of "bet every in-game pick" (Dec 20, one week). Never sends an order.
    Same buying rule as the real bettor (Kalshi's ask, at most 3c above the logged price, not
    10c+ below it, only what's for sale) but no Elite, price-band, sport or daily limits."""
    sh = cfg.get("shadow") or {}
    if not sh.get("enabled") or not market:
        return None
    if any(b["pick_id"] == pick["id"] or side_key(b["pick_id"]) == side_key(pick["id"]) for b in log_):
        return None
    now = now or datetime.now(timezone.utc)
    a = cfg.get("autobet") or {}
    stake = sh.get("stake_usd", 10)
    entry = {"pick_id": pick["id"], "at": now.isoformat(), "day": today_ct(now), "mode": "shadow",
             "sport": pick["sport"], "pick": pick["pick"], "event": pick.get("event_title"), "grade": pick.get("grade"),
             "ref_price": ref_price(pick), "elites": len(pick.get("elite_wallets") or []), "filled": 0,
             "cost": 0.0, "fees": 0.0, "result": None, "pnl": None}
    try:
        q = (quote_fn or venues.kalshi_quote)(market, pick["idx"])
    except Exception as e:
        q = {"status": "error", "reason": str(e)[:120]}
    entry["kalshi"] = {k: q.get(k) for k in ("status", "ticker", "side", "ask", "ask_size", "fee", "reason")}
    if q.get("status") != "ok":
        entry["skipped"] = f"Kalshi: {q.get('status')} {q.get('reason') or ''}".strip()
    else:
        ask = float(q["ask"])
        limit = round(min(0.99, entry["ref_price"] + a.get("max_over_ref", 0.03)), 2)
        entry["limit"] = limit
        if ask > limit:
            entry["skipped"] = f"Kalshi price {ask:.2f} above limit {limit:.2f}"
        elif ask < entry["ref_price"] - a.get("max_under_ref", 0.10):
            entry["skipped"] = f"Kalshi {ask:.2f} far below logged {entry['ref_price']:.2f}: possible mismatch"
        else:
            count = max(1, math.floor(stake / ask))
            avail = int(q.get("ask_size") or 0)
            filled = min(count, avail) if avail else count
            entry.update({"filled": filled, "wanted": count, "avg_price": ask, "cost": round(filled * ask, 2),
                          "fees": round(filled * 0.07 * ask * (1 - ask), 2), "practice": True})
    log_.append(entry)
    return entry


def shadow_summary(log_: list) -> dict:
    """Record of the bet-everything test, overall and by sport."""
    def one(rows):
        done = [b for b in rows if b.get("pnl") is not None]
        staked = sum(b["cost"] + b["fees"] for b in done)
        pnl = sum(b["pnl"] for b in done)
        return {"picks": len(rows), "bets": sum(1 for b in rows if b.get("filled")),
                "w": sum(b["result"] == "WIN" for b in done), "l": sum(b["result"] == "LOSS" for b in done),
                "staked": round(staked, 2), "pnl": round(pnl, 2), "roi": round(pnl / staked, 4) if staked else 0.0,
                "pending": sum(1 for b in rows if b.get("filled") and b.get("pnl") is None),
                "full_fills": sum(1 for b in rows if b.get("filled") and b["filled"] >= b.get("wanted", b["filled"])),
                "skipped": sum(1 for b in rows if not b.get("filled"))}
    rows = [b for b in log_ if b.get("mode") == "shadow"]
    return {"all": one(rows), "by_sport": {sp: one([b for b in rows if b["sport"] == sp])
                                           for sp in sorted({b["sport"] for b in rows})},
            "since": min((b["at"] for b in rows), default=None)}


def grade(log_: list, book: list) -> int:
    """Settle bets from the in-game pick results."""
    res = {e["id"]: e.get("result") for e in book}
    n = 0
    for b in log_:
        if b.get("result") is not None or not b.get("filled"):
            continue
        if b["pick_id"] in res:
            r = res[b["pick_id"]]
        else:
            r = next((e.get("result") for e in reversed(book)
                      if same_side(e["id"], e.get("pick"), b["pick_id"], b.get("pick"))), None)
        if r not in ("WIN", "LOSS", "VOID"):
            continue
        b["result"] = r
        if r == "WIN":
            b["pnl"] = round(b["filled"] * 1.0 - b["cost"] - b["fees"], 2)
        elif r == "LOSS":
            b["pnl"] = round(-b["cost"] - b["fees"], 2)
        else:
            b["pnl"] = round(-b["fees"], 2)
        n += 1
    return n


def summary(log_: list) -> dict:
    out = {}
    for mode in ("practice", "live"):
        rows = [b for b in log_ if b.get("mode") == mode and b.get("filled")]
        done = [b for b in rows if b.get("pnl") is not None]
        staked = sum(b["cost"] + b["fees"] for b in done)
        pnl = sum(b["pnl"] for b in done)
        out[mode] = {"bets": len(rows), "w": sum(b["result"] == "WIN" for b in done),
                     "l": sum(b["result"] == "LOSS" for b in done), "staked": round(staked, 2),
                     "pnl": round(pnl, 2), "roi": round(pnl / staked, 4) if staked else 0.0,
                     "pending": sum(b.get("pnl") is None for b in rows),
                     "skipped": sum(1 for b in log_ if b.get("mode") == mode and b.get("skipped"))}
    return out
