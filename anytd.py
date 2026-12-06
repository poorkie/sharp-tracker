"""Anytime-TD backtest on Kalshi, Week 1 to now. Writes ANYTD.md.

For every settled "Player: 1+ touchdowns" market (KXNFLTD, and the
"protected" KXNFLTDPROT version that voids if the player sits):
  - price about 1 hour before kickoff (kickoff = occurrence time - 3h on
    Kalshi's NFL markets), from Kalshi's hourly price history:
      Yes costs the ask, No costs 1 - the bid. Kalshi's fee is added.
  - did he score?
Then: how did betting Yes (or No) on every player do, by price range?
"""
from __future__ import annotations

import json
import math
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import requests

ROOT = Path(__file__).parent
K = "https://api.elections.kalshi.com/trade-api/v2"
SINCE = datetime(2026, 9, 3).timestamp()          # Week 1 kickoff
FEE = 0.07
s = requests.Session()


def get(path, params, tries=5):
    for i in range(tries):
        r = s.get(K + path, params=params, timeout=40)
        if r.status_code == 429:
            time.sleep(1.5 * (i + 1))
            continue
        r.raise_for_status()
        return r.json()
    r.raise_for_status()


def ts(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def settled(series):
    out, cursor = [], None
    for _ in range(80):
        params = {"series_ticker": series, "status": "settled", "limit": 1000}
        if cursor:
            params["cursor"] = cursor
        b = get("/markets", params)
        ms = b.get("markets") or []
        out += ms
        cursor = b.get("cursor")
        if not cursor or not ms:
            break
    return [m for m in out if m.get("floor_strike") == 0.5 and m.get("result") in ("yes", "no")
            and m.get("occurrence_datetime") and ts(m["occurrence_datetime"]) >= SINCE]


def prices(markets):
    """Pre-game Yes ask / Yes bid for each market (one batched call per game)."""
    by_ev = defaultdict(list)
    for m in markets:
        by_ev[m["event_ticker"]].append(m)
    out = {}
    for ev, ms in by_ev.items():
        t = int(ts(ms[0]["occurrence_datetime"]) - 4 * 3600)       # ~1h before kickoff
        for i in range(0, len(ms), 50):
            chunk = ms[i:i + 50]
            try:
                b = get("/markets/candlesticks", {"market_tickers": ",".join(m["ticker"] for m in chunk),
                                                  "start_ts": t - 6 * 3600, "end_ts": t, "period_interval": 60})
            except Exception as e:
                print("candles", ev, e)
                continue
            for row in b.get("markets") or []:
                cs = [c for c in row.get("candlesticks") or [] if c.get("end_period_ts", 0) <= t + 60]
                if not cs:
                    continue
                c = cs[-1]
                ask = float((c.get("yes_ask") or {}).get("close_dollars") or 0)
                bid = float((c.get("yes_bid") or {}).get("close_dollars") or 0)
                out[row.get("market_ticker") or row.get("ticker")] = (ask, bid, float(c.get("open_interest_fp") or 0))
            time.sleep(0.15)
    return out


def summarize(rows, side):
    """rows: dicts with cost (incl. fee) and win (bool) for this side."""
    if not rows:
        return None
    n = len(rows)
    w = sum(r["win"] for r in rows)
    pnl = sum((1 - r["cost"]) if r["win"] else -r["cost"] for r in rows)      # $1 contracts
    staked = sum(r["cost"] for r in rows)
    ex = sum(r["p"] for r in rows)
    var = sum(r["p"] * (1 - r["p"]) for r in rows)
    return {"n": n, "w": w, "hit": w / n, "exp": ex / n, "roi": pnl / staked, "z": (w - ex) / math.sqrt(var) if var else 0}


def line(name, st):
    if not st:
        return f"| {name} | 0 | | | | | |"
    return (f"| {name} | {st['n']} | {st['w']} | {st['hit']:.1%} | {st['exp']:.1%} | {st['roi']:+.1%} | {st['z']:+.2f} |")


def main():
    L = ["# Anytime TD backtest on Kalshi (Week 1 to now)", "",
         "Price = about 1 hour before kickoff from Kalshi's price history. Yes = buy at the ask, No = buy at "
         "1 - bid, Kalshi's fee included. 'Needed' = the hit rate the price implies (break-even). "
         "ROI per dollar risked. z: how far the hit rate is from break-even (|z| < 2 is within luck).", ""]
    for series in ("KXNFLTD", "KXNFLTDPROT"):
        ms = settled(series)
        px = prices(ms)
        rows = []
        for m in ms:
            q = px.get(m["ticker"])
            if not q:
                continue
            ask, bid, oi = q
            if not (0.02 <= ask <= 0.98) or not (0.01 <= bid <= 0.97) or ask - bid > 0.10:
                continue
            yes = m["result"] == "yes"
            ycost = ask + FEE * ask * (1 - ask)
            n_ask = 1 - bid
            ncost = n_ask + FEE * n_ask * (1 - n_ask)
            rows.append({"week_ts": ts(m["occurrence_datetime"]), "name": m.get("title", ""), "yes": yes,
                         "ask": ask, "bid": bid, "mid": (ask + bid) / 2, "ycost": ycost, "ncost": ncost})
        L += [f"## {series} ({'protected: refunded if the player sits' if series.endswith('PROT') else 'standard'})", "",
              f"{len(ms)} settled 1+ TD markets since Week 1; {len(rows)} with a usable pre-game price.", ""]
        if not rows:
            continue
        mid_ex = sum(r["mid"] for r in rows) / len(rows)
        hit = sum(r["yes"] for r in rows) / len(rows)
        L += [f"Overall: players scored {hit:.1%} of the time; the pre-game mid price averaged {mid_ex:.1%}.", "",
              "| Bet | Bets | Wins | Hit rate | Needed | ROI | z |", "|---|---|---|---|---|---|---|"]
        buckets = [("Long shots (Yes under 20c)", 0, 0.20), ("20-35c", 0.20, 0.35), ("35-50c", 0.35, 0.50),
                   ("50-65c", 0.50, 0.65), ("Favorites (65c+)", 0.65, 1.0)]
        L.append(line("**Yes on everyone**", summarize([{"cost": r["ycost"], "p": r["ycost"], "win": r["yes"]} for r in rows], "yes")))
        for name, lo, hi in buckets:
            sel = [r for r in rows if lo <= r["ask"] < hi]
            L.append(line(f"Yes · {name}", summarize([{"cost": r["ycost"], "p": r["ycost"], "win": r["yes"]} for r in sel], "yes")))
        L.append(line("**No on everyone**", summarize([{"cost": r["ncost"], "p": r["ncost"], "win": not r["yes"]} for r in rows], "no")))
        for name, lo, hi in buckets:
            sel = [r for r in rows if lo <= r["ask"] < hi]
            L.append(line(f"No · {name}", summarize([{"cost": r["ncost"], "p": r["ncost"], "win": not r["yes"]} for r in sel], "no")))
        # calibration: mid price vs actual
        L += ["", "Calibration (mid price vs how often players actually scored):", "",
              "| Mid price | Players | Scored | Price said |", "|---|---|---|---|"]
        for lo in [0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7]:
            sel = [r for r in rows if lo <= r["mid"] < lo + 0.1]
            if sel:
                L.append(f"| {int(lo * 100)}-{int(lo * 100) + 10}c | {len(sel)} | {sum(r['yes'] for r in sel) / len(sel):.1%} | "
                         f"{sum(r['mid'] for r in sel) / len(sel):.1%} |")
        # by week
        L += ["", "By week (Yes on everyone vs No on everyone, ROI):", "", "| Week of | Players | Scored | Yes ROI | No ROI |", "|---|---|---|---|---|"]
        wk = defaultdict(list)
        for r in rows:
            wk[datetime.utcfromtimestamp(r["week_ts"] - 2 * 86400).strftime("%m-%d")].append(r)
        for k in sorted(wk):
            v = wk[k]
            y = summarize([{"cost": r["ycost"], "p": r["ycost"], "win": r["yes"]} for r in v], "yes")
            n_ = summarize([{"cost": r["ncost"], "p": r["ncost"], "win": not r["yes"]} for r in v], "no")
            L.append(f"| {k} | {len(v)} | {sum(r['yes'] for r in v)} | {y['roi']:+.1%} | {n_['roi']:+.1%} |")
        L.append("")
    (ROOT / "ANYTD.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
