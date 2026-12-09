"""Backtest: parlaying every anytime scorer priced 35%+ / 40%+ (Kalshi, this season).

Legs: every settled Kalshi anytime-scorer market (NFL anytime TD, NHL goal,
soccer goal: EPL, UCL, La Liga, Bundesliga, Serie A, Ligue 1) whose price ~1-1.5h
before the game was 35%+ (or 40%+). Result straight from Kalshi (yes/no).

Parlays, per sport and all mixed:
  - every 2-leg and 3-leg combo of that day's legs, one leg per game
    (= betting $1 on every possible parlay)
  - "top picks": one 2-leg / 3-leg parlay a day of the day's most likely legs
Two prices:
  - Kalshi price: each leg at its Kalshi ask + fee, parlay pays the product
  - Sportsbook estimate: each leg's fair price with an 8% cut, the usual
    cost of a Yes-only scorer price at a US book (rough, not exact)
Writes SCORER_PARLAY_BT.md.
"""
from __future__ import annotations

import itertools
import math
import random
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).parent
K = "https://api.elections.kalshi.com/trade-api/v2"
FEE = 0.07
BOOK_CUT = 0.08
SPORTS = {"NFL TD": ["KXNFLTD"], "NHL goal": ["KXNHLGOAL", "KXNHLANYGOAL"],
          "Soccer goal": ["KXEPLANYGOAL", "KXEPLGOAL", "KXUCLGOAL", "KXLALIGAGOAL", "KXBUNDESLIGAGOAL",
                          "KXSERIEAGOAL", "KXLIGUE1GOAL"]}
SINCE = datetime(2026, 8, 1, tzinfo=timezone.utc).timestamp()
PRE = 4 * 3600          # occurrence time is about the expected end; 4h earlier = ~1h before start
s = requests.Session()


def get(path, params, tries=6):
    for i in range(tries):
        try:
            r = s.get(K + path, params=params, timeout=40)
        except requests.RequestException:
            time.sleep(2 * (i + 1))
            continue
        if r.status_code == 429:
            time.sleep(1.5 * (i + 1))
            continue
        if r.status_code >= 400:
            return None
        time.sleep(0.1)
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
        b = get("/markets", p) or {}
        ms = b.get("markets") or []
        out += ms
        cursor = b.get("cursor")
        if not cursor or not ms:
            break
    keep = []
    for m in out:
        if m.get("result") not in ("yes", "no") or not m.get("occurrence_datetime"):
            continue
        if m.get("floor_strike") not in (None, 0.5):          # 1+ only, not 2+ / 3+
            continue
        if ts(m["occurrence_datetime"]) < SINCE:
            continue
        keep.append(m)
    return keep


def prices(markets):
    """ticker -> (bid, ask) ~1h before the game."""
    by_ev = defaultdict(list)
    for m in markets:
        by_ev[m["event_ticker"]].append(m)
    out = {}
    for ev, ms in by_ev.items():
        t = ts(ms[0]["occurrence_datetime"]) - PRE
        tickers = [m["ticker"] for m in ms]
        for i in range(0, len(tickers), 50):
            b = get("/markets/candlesticks", {"market_tickers": ",".join(tickers[i:i + 50]),
                                              "start_ts": int(t - 6 * 3600), "end_ts": int(t), "period_interval": 60}) or {}
            for row in b.get("markets") or []:
                cs = [c for c in row.get("candlesticks") or [] if c.get("end_period_ts", 0) <= t + 60]
                for c in reversed(cs):
                    bid = float((c.get("yes_bid") or {}).get("close_dollars") or 0)
                    ask = float((c.get("yes_ask") or {}).get("close_dollars") or 0)
                    if 0 < bid < ask < 1 and ask - bid <= 0.08:
                        out[row.get("market_ticker") or row.get("ticker")] = (bid, ask)
                        break
    return out


def legs_for(sport):
    ms = []
    for series in SPORTS[sport]:
        got = settled(series)
        print(sport, series, len(got))
        ms += got
    px = prices(ms)
    legs = []
    for m in ms:
        q = px.get(m["ticker"])
        if not q:
            continue
        bid, ask = q
        mid = (bid + ask) / 2
        cost = ask + FEE * ask * (1 - ask)
        book = mid * (1 + BOOK_CUT)           # sportsbook: fair chance padded by the cut
        legs.append({"sport": sport, "game": m["event_ticker"], "day": m["occurrence_datetime"][:10],
                     "player": (m.get("title") or "").split(":")[0], "mid": mid, "cost": cost,
                     "book": min(book, 0.97), "win": m["result"] == "yes"})
    print(sport, len(legs), "priced legs")
    return legs


def combos(day_legs, n, cap=4000):
    """All n-leg combos with one leg per game (sampled if huge)."""
    allc = [c for c in itertools.combinations(day_legs, n) if len({l["game"] for l in c}) == n]
    if len(allc) > cap:
        random.seed(7)
        allc = random.sample(allc, cap)
    return allc


def evaluate(legs, minp):
    pool = [l for l in legs if l["mid"] >= minp]
    by_day = defaultdict(list)
    for l in pool:
        by_day[l["day"]].append(l)
    res = {"legs": len(pool), "leg_hit": sum(l["win"] for l in pool) / len(pool) if pool else None,
           "leg_mid": sum(l["mid"] for l in pool) / len(pool) if pool else None}
    if pool:
        res["leg_roi_k"] = sum((1 / l["cost"] if l["win"] else 0) - 1 for l in pool) / len(pool)
    for n in (2, 3):
        allc, top = [], []
        for day, dl in by_day.items():
            allc += combos(dl, n)
            best = sorted(dl, key=lambda l: -l["mid"])
            pick, seen = [], set()
            for l in best:
                if l["game"] not in seen:
                    pick.append(l)
                    seen.add(l["game"])
                if len(pick) == n:
                    break
            if len(pick) == n:
                top.append(tuple(pick))
        for label, cs in (("all", allc), ("top", top)):
            if not cs:
                res[f"{label}{n}"] = None
                continue
            won = [c for c in cs if all(l["win"] for l in c)]
            k_ret = sum(math.prod(1 / l["cost"] for l in c) for c in won)
            b_ret = sum(math.prod(1 / l["book"] for l in c) for c in won)
            exp = sum(math.prod(l["mid"] for l in c) for c in cs)
            res[f"{label}{n}"] = {"n": len(cs), "won": len(won), "expected": exp,
                                  "roi_k": k_ret / len(cs) - 1, "roi_b": b_ret / len(cs) - 1,
                                  "avg_pay_k": (sum(math.prod(1 / l["cost"] for l in c) for c in cs) / len(cs))}
    return res


def fmt(r):
    if not r:
        return "| – | | | | |"
    return (f"| {r['won']:,} of {r['n']:,} ({r['won'] / r['n']:.0%}) | {r['expected'] / r['n']:.0%} | "
            f"{r['avg_pay_k']:.1f}x | {r['roi_k']:+.1%} | {r['roi_b']:+.1%} |")


def main():
    all_legs = []
    per = {}
    for sport in SPORTS:
        lg = legs_for(sport)
        per[sport] = lg
        all_legs += lg
    per["All mixed"] = all_legs
    L = ["# Parlaying every 35%+ / 40%+ anytime scorer (Kalshi, this season)", "",
         f"Run {datetime.now(timezone.utc):%b %d, %Y}. Prices ~1 hour before the game; results from Kalshi. "
         "**All parlays** = $1 on every possible parlay of that day's qualifying legs (one leg per game). "
         "**Top picks** = one parlay a day of the day's most likely legs. "
         "**Kalshi price** = each leg at its Kalshi ask + fee. **Sportsbook est.** = each leg's fair chance with an 8% cut, "
         "roughly what US books charge on Yes-only scorer bets (an estimate). Chance = what the prices said it should hit.", ""]
    for minp in (0.40, 0.35):
        L += [f"## Legs priced {minp:.0%} or better", ""]
        for sport, lg in per.items():
            r = evaluate(lg, minp)
            if not r["legs"]:
                L += [f"### {sport}: no legs", ""]
                continue
            L += [f"### {sport}", "",
                  f"Single legs: {r['legs']:,}, hit {r['leg_hit']:.1%} (prices said {r['leg_mid']:.1%}); "
                  f"betting every one alone at Kalshi: {r['leg_roi_k']:+.1%}.", "",
                  "| Parlay | Won | Chance | Avg payout | Kalshi price | Sportsbook est. |", "|---|---|---|---|---|---|"]
            for key, name in (("all2", "2-leg, all"), ("top2", "2-leg, top picks"), ("all3", "3-leg, all"), ("top3", "3-leg, top picks")):
                L.append(f"| {name} " + fmt(r.get(key)))
            L.append("")
    (ROOT / "SCORER_PARLAY_BT.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
