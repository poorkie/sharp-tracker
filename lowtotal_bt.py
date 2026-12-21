"""Backtest: are anytime TD prices worse value on teams Vegas expects to score little?

Kalshi anytime TD (KXNFLTD) markets settled this season, priced ~1h before kickoff (ESPN kickoff time)
(candlestick close). Each player's team from the market ticker; each team's Vegas implied
points from ESPN's game line (total/2 -/+ spread/2). For each implied-points bucket:
  - hit rate vs the price's implied chance (mid), with a z-score
  - ROI buying Yes at the ask (+ Kalshi fee), all players and long shots (+200 or longer)
  - ROI buying No at the No ask (1 - Yes bid, + fee)
Writes LOWTOTAL_BT.md.
"""
from __future__ import annotations

import math
import re
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).parent
K = "https://api.elections.kalshi.com/trade-api/v2"
ESPN = "https://site.api.espn.com/apis/site/v2/sports/football/nfl"
FEE = 0.07
SINCE = datetime(2026, 8, 20, tzinfo=timezone.utc).timestamp()
PRE = 1 * 3600
s = requests.Session()
ALIAS = {"WSH": ["WAS", "WSH"], "JAX": ["JAC", "JAX"], "LAR": ["LA", "LAR"], "LV": ["LV", "LVR"], "KC": ["KC"]}


def get(url, params, tries=6):
    for i in range(tries):
        try:
            r = s.get(url, params=params, timeout=40)
        except requests.RequestException:
            time.sleep(2 * (i + 1)); continue
        if r.status_code == 429:
            time.sleep(1.5 * (i + 1)); continue
        if r.status_code >= 400:
            return None
        time.sleep(0.08)
        return r.json()
    return None


def ts(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def settled(series):
    out, cursor = [], None
    for _ in range(300):
        p = {"series_ticker": series, "status": "settled", "limit": 1000}
        if cursor:
            p["cursor"] = cursor
        b = get(K + "/markets", p) or {}
        ms = b.get("markets") or []
        out += ms
        cursor = b.get("cursor")
        if not cursor or not ms:
            break
    return [m for m in out if m.get("result") in ("yes", "no") and m.get("occurrence_datetime")
            and ts(m["occurrence_datetime"]) >= SINCE and m.get("floor_strike") in (None, 0.5, 1)]


def prices(markets, kick):
    """Quote at kickoff - PRE. kick: {event_ticker: kickoff ts from ESPN} (Kalshi's
    occurrence time is near the END of the game, so it can't be used)."""
    by_ev = defaultdict(list)
    for m in markets:
        by_ev[m["event_ticker"]].append(m)
    out = {}
    for ev, ms in by_ev.items():
        if ev not in kick:
            continue
        t = kick[ev] - PRE
        tick = [m["ticker"] for m in ms]
        for i in range(0, len(tick), 50):
            b = get(K + "/markets/candlesticks", {"market_tickers": ",".join(tick[i:i + 50]), "start_ts": int(t - 8 * 3600),
                                                  "end_ts": int(t), "period_interval": 60}) or {}
            for row in b.get("markets") or []:
                cs = [c for c in row.get("candlesticks") or [] if c.get("end_period_ts", 0) <= t + 60]
                for c in reversed(cs[-3:]):        # a quote from the last ~3 hours only
                    bid = float((c.get("yes_bid") or {}).get("close_dollars") or 0)
                    ask = float((c.get("yes_ask") or {}).get("close_dollars") or 0)
                    if 0 < bid < ask < 1:
                        out[row.get("market_ticker") or row.get("ticker")] = (bid, ask)
                        break
    return out


def codes(abbr):
    return ALIAS.get(abbr, [abbr])


def espn_lines(days):
    """{(date, awaycode, homecode): {code: implied points}} for each game day."""
    out = {}
    for d in sorted(days):
        sb = get(ESPN + "/scoreboard", {"dates": d.strftime("%Y%m%d")}) or {}
        for e in sb.get("events") or []:
            comp = (e.get("competitions") or [{}])[0]
            teams = {c["homeAway"]: c["team"]["abbreviation"] for c in comp.get("competitors") or []}
            if len(teams) < 2:
                continue
            summ = get(ESPN + "/summary", {"event": e["id"]}) or {}
            pc = (summ.get("pickcenter") or [{}])
            pc = pc[0] if pc else {}
            total, spread = pc.get("overUnder"), pc.get("spread")
            if total is None or spread is None:
                continue
            # pickcenter spread is from the home team's side (negative = home favored)
            home = total / 2 - spread / 2
            away = total - home
            out[e["id"]] = {"day": e.get("date", "")[:10], "kick": ts(e["date"]), "home": teams["home"], "away": teams["away"],
                            "pts": {teams["home"]: home, teams["away"]: away}, "total": total}
    return out


def match_game(code, games):
    """Kalshi game code (e.g. DALSEA) -> ESPN game (away+home codes concatenated)."""
    for g in games:
        for a in codes(g["away"]):
            for h in codes(g["home"]):
                if code in (a + h, h + a):
                    return g
    return None


def team_of(seg, g):
    best = None
    for t in (g["away"], g["home"]):
        for c in codes(t):
            if seg.startswith(c) and (best is None or len(c) > best[1]):
                best = (t, len(c))
    return best[0] if best else None


def roi(rows, side):
    st = pnl = 0.0
    for r in rows:
        if side == "yes":
            c = r["ask"] + FEE * r["ask"] * (1 - r["ask"]); win = r["win"]
        else:
            na = 1 - r["bid"]; c = na + FEE * na * (1 - na); win = not r["win"]
        st += c; pnl += (1.0 if win else 0.0) - c
    return (pnl / st) if st else 0.0


def line(name, rows):
    if not rows:
        return f"| {name} | 0 | | | | | | |"
    n = len(rows); w = sum(r["win"] for r in rows)
    exp = sum(r["mid"] for r in rows); var = sum(r["mid"] * (1 - r["mid"]) for r in rows)
    z = (w - exp) / math.sqrt(var) if var else 0
    ls = [r for r in rows if r["ask"] <= 1 / 3]
    return (f"| {name} | {n} | {w / n:.1%} | {exp / n:.1%} | {z:+.2f} | {roi(rows, 'yes'):+.1%} | "
            f"{roi(ls, 'yes'):+.1%} ({len(ls)}) | {roi(rows, 'no'):+.1%} |")


def main():
    ms = settled("KXNFLTD")
    print("settled anytime TD markets", len(ms))
    days = {datetime.fromisoformat(m["occurrence_datetime"].replace("Z", "+00:00")).date() for m in ms}
    days |= {d - timedelta(days=1) for d in days}           # late games are the next UTC day
    games = list(espn_lines(days).values())
    print("games with lines", len(games))
    kick = {}
    for ev in {m["event_ticker"] for m in ms}:
        parts = ev.split("-")
        g = match_game(re.sub(r"^\d{2}[A-Z]{3}\d{2}", "", parts[1]), games) if len(parts) > 1 else None
        occ = next(ts(m["occurrence_datetime"]) for m in ms if m["event_ticker"] == ev)
        cands = [x for x in games if g and x["away"] == g["away"] and x["home"] == g["home"] and abs(x["kick"] - occ) < 12 * 3600]
        if cands:
            kick[ev] = cands[0]["kick"]
    pr = prices(ms, kick)
    rows, miss = [], 0
    for m in ms:
        q = pr.get(m["ticker"])
        parts = m["ticker"].split("-")
        if not q or len(parts) < 3:
            continue
        gcode = re.sub(r"^\d{2}[A-Z]{3}\d{2}", "", parts[1])
        occ = ts(m["occurrence_datetime"])
        g = next((x for x in games if x is match_game(gcode, [x]) and abs(x["kick"] - occ) < 12 * 3600), None)
        team = team_of(parts[2], g) if g else None
        if not team:
            miss += 1; continue
        bid, ask = q
        rows.append({"pts": g["pts"][team], "total": g["total"], "bid": bid, "ask": ask, "mid": (bid + ask) / 2,
                     "win": m["result"] == "yes"})
    print("rows", len(rows), "unmatched", miss)
    buckets = [("under 18.5", 0, 18.5), ("18.5-21.4", 18.5, 21.5), ("21.5-24.4", 21.5, 24.5), ("24.5-27.4", 24.5, 27.5),
               ("27.5+", 27.5, 99)]
    hdr = ("| Team's Vegas projected points | Players | Scored | Price said | z | ROI buying Yes | "
           "Yes on +200 or longer (n) | ROI buying No |\n|---|---|---|---|---|---|---|---|")
    out = ["# Anytime TD by team projected points (Kalshi, this season)", "",
           f"{len(rows)} settled Kalshi anytime TD markets, priced ~1h before kickoff (ESPN kickoff time); team points from ESPN's line. "
           f"Unmatched to a team: {miss}.", "", hdr]
    out += [line(nm, [r for r in rows if lo <= r["pts"] < hi]) for nm, lo, hi in buckets]
    out += [line("**All**", rows), "", "## By price (Kalshi ask)", "", hdr.replace("Team's Vegas projected points", "Kalshi price")]
    pb = [("favorites (-100 or shorter)", 0.5, 1), ("+100 to +149", 0.40, 0.5), ("+150 to +199", 1/3, 0.40),
          ("+200 to +299", 0.25, 1/3), ("+300 to +449", 0.182, 0.25), ("+450 to +699", 0.125, 0.182), ("+700+", 0, 0.125)]
    out += [line(nm, [r for r in rows if lo <= r["ask"] < hi]) for nm, lo, hi in pb]
    out += ["",
            "z = how far actual scorers were from what prices implied (beyond ±2 is unlikely to be luck). "
            "ROIs include Kalshi's fee. The price's implied chance is the bid/ask midpoint."]
    (ROOT / "LOWTOTAL_BT.md").write_text("\n".join(out) + "\n")
    print("\n".join(out))


if __name__ == "__main__":
    main()
