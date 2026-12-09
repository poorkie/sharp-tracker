"""Backtest: First TD scorer Grade A picks, singles and parlays, Kalshi only (this NFL season).

Fair first-TD chance from Kalshi's own anytime-TD prices (~1h before kickoff):
  each player's TD rate  l_i = -ln(1 - P(anytime TD))
  game's TD rate         L = sum of l_i
  P(player scores first) = l_i / L * (1 - e^-L)      (e^-L = no offensive TD)
Grade like the First TD tab: value = fair / Kalshi first-TD cost (ask + fee) - 1;
A = +20% or more, B = +10% to +20% (fair 2%+, price +3000 or shorter, value under +100%).
Parlays: Grade A picks from different games on the same day; every 2- and 3-leg
combo, and "top" = the day's best-value picks. Paid at Kalshi prices (product).
Writes FIRSTTD_BT.md.
"""
from __future__ import annotations

import itertools
import math
import re
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).parent
K = "https://api.elections.kalshi.com/trade-api/v2"
FEE = 0.07
SINCE = datetime(2026, 8, 20, tzinfo=timezone.utc).timestamp()
PRE = 4 * 3600
A, B, MAX_EV, MIN_FAIR, MAX_COST_ODDS = 0.20, 0.10, 1.0, 0.02, 3000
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


def norm(n):
    return " ".join(re.sub(r"[^a-z ]", " ", (n or "").lower().replace(".", "")).split())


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
    return [m for m in out if m.get("result") in ("yes", "no") and m.get("occurrence_datetime")
            and ts(m["occurrence_datetime"]) >= SINCE]


def game_key(event_ticker):
    return event_ticker.split("-", 1)[1] if "-" in event_ticker else event_ticker      # e.g. 26DEC07DALSEA


def player(m):
    t = m.get("yes_sub_title") or m.get("title") or ""
    return norm(re.split(r":|\(", t)[0])


def prices(markets):
    by_ev = defaultdict(list)
    for m in markets:
        by_ev[m["event_ticker"]].append(m)
    out = {}
    for ev, ms in by_ev.items():
        t = ts(ms[0]["occurrence_datetime"]) - PRE
        tick = [m["ticker"] for m in ms]
        for i in range(0, len(tick), 50):
            b = get("/markets/candlesticks", {"market_tickers": ",".join(tick[i:i + 50]), "start_ts": int(t - 8 * 3600),
                                              "end_ts": int(t), "period_interval": 60}) or {}
            for row in b.get("markets") or []:
                cs = [c for c in row.get("candlesticks") or [] if c.get("end_period_ts", 0) <= t + 60]
                for c in reversed(cs):
                    bid = float((c.get("yes_bid") or {}).get("close_dollars") or 0)
                    ask = float((c.get("yes_ask") or {}).get("close_dollars") or 0)
                    if 0 <= bid < ask < 1:
                        out[row.get("market_ticker") or row.get("ticker")] = (bid, ask)
                        break
    return out


def main():
    anyt = [m for m in settled("KXNFLTD") if m.get("floor_strike") in (None, 0.5)]
    first = settled("KXNFLFIRSTTD")
    print("anytime", len(anyt), "first", len(first))
    pa, pf = prices(anyt), prices(first)
    any_by_game = defaultdict(dict)
    for m in anyt:
        q = pa.get(m["ticker"])
        if q and q[0] > 0:
            any_by_game[game_key(m["event_ticker"])][player(m)] = (q[0] + q[1]) / 2
    legs = []
    model_rows = []
    for m in first:
        g = game_key(m["event_ticker"])
        book = any_by_game.get(g)
        nm = player(m)
        if not book or len(book) < 15 or nm in ("no touchdown", "no td", "none", "no goal"):
            continue
        lam = {p: -math.log(1 - min(v, 0.95)) for p, v in book.items()}
        L = sum(lam.values())
        if nm not in lam:
            continue
        fair = lam[nm] / L * (1 - math.exp(-L))
        q = pf.get(m["ticker"])
        win = m["result"] == "yes"
        model_rows.append((fair, win, q))
        if not q:
            continue
        ask = q[1]
        cost = ask + FEE * ask * (1 - ask)
        value = fair / cost - 1
        odds = (1 / cost - 1) * 100
        grade = None
        if fair >= MIN_FAIR and odds <= MAX_COST_ODDS and value <= MAX_EV:
            grade = "A" if value >= A else "B" if value >= B else None
        legs.append({"game": g, "day": m["occurrence_datetime"][:10], "player": nm, "fair": fair, "cost": cost,
                     "value": value, "grade": grade, "win": win, "odds": odds})

    def single(rows):
        if not rows:
            return "| 0 | | | | |"
        w = sum(r["win"] for r in rows)
        ret = sum(1 / r["cost"] for r in rows if r["win"])
        return (f"| {len(rows)} | {w} | {sum(r['fair'] for r in rows):.1f} | {sum(r['odds'] for r in rows) / len(rows):+.0f} | "
                f"{ret / len(rows) - 1:+.1%} |")

    L_ = ["# First TD: Grade A singles and parlays (Kalshi only, this NFL season)", "",
          f"Run {datetime.now(timezone.utc):%b %d, %Y}. Fair chance from Kalshi's anytime-TD prices ~1h before kickoff "
          "(each player's share of the game's expected TDs, times the chance of any offensive TD). Bets at Kalshi's "
          "first-TD ask + fee. Grade A = +20% value or more, B = +10-20%. Expected wins = what the fair chances added up to.", ""]
    fw = sum(f for f, w, _ in model_rows)
    L_ += [f"**Model check:** {len(model_rows)} player-games; the model expected {fw:.0f} first-TD scorers, "
           f"actual {sum(w for _, w, _ in model_rows)} (the rest of games: defensive/special-teams TDs or no TD).", "",
           "## Singles", "", "| Picks | Bets | Won | Expected wins | Avg odds | Return |", "|---|---|---|---|---|---|",
           "| Grade A " + single([l for l in legs if l["grade"] == "A"]),
           "| Grade B " + single([l for l in legs if l["grade"] == "B"]),
           "| Every first-TD bet (no filter) " + single(legs), ""]
    A_by_day = defaultdict(list)
    for l in legs:
        if l["grade"] == "A":
            A_by_day[l["day"]].append(l)
    L_ += ["## Parlays of Grade A picks (different games, same day)", "",
           "| Parlay | Parlays | Won | Expected wins | Avg payout | Return |", "|---|---|---|---|---|---|"]
    for n in (2, 3):
        allc, top = [], []
        for day, dl in A_by_day.items():
            allc += [c for c in itertools.combinations(dl, n) if len({l["game"] for l in c}) == n]
            pick, seen = [], set()
            for l in sorted(dl, key=lambda l: -l["value"]):
                if l["game"] not in seen:
                    pick.append(l)
                    seen.add(l["game"])
            if len(pick) >= n:
                top.append(tuple(pick[:n]))
        for name, cs in (("every combo", allc), ("top picks (1 a day)", top)):
            if not cs:
                L_.append(f"| {n}-leg, {name} | 0 | | | | |")
                continue
            won = [c for c in cs if all(l["win"] for l in c)]
            pay = [math.prod(1 / l["cost"] for l in c) for c in cs]
            ret = sum(math.prod(1 / l["cost"] for l in c) for c in won)
            exp = sum(math.prod(l["fair"] for l in c) for c in cs)
            L_.append(f"| {n}-leg, {name} | {len(cs):,} | {len(won)} | {exp:.1f} | {sum(pay) / len(pay):,.0f}x | {ret / len(cs) - 1:+.1%} |")
    L_.append("")
    # ---- lotto: how often do First TD parlays hit? ----
    by_day_game = defaultdict(lambda: defaultdict(list))
    for l in legs:
        by_day_game[l["day"]][l["game"]].append(l)
    L_ += ["## Lotto: how often First TD parlays hit (different games, same day)", "",
           "**Favourite** = each game's most likely first-TD scorer (by the fair chance). Paid at Kalshi prices.", "",
           "| Parlay | Tickets | Hit | Hit rate | 1 in | Avg payout | Return | Biggest hit |", "|---|---|---|---|---|---|---|---|"]

    def lotto(name, tickets):
        if not tickets:
            L_.append(f"| {name} | 0 | | | | | | |")
            return
        won = [c for c in tickets if all(l["win"] for l in c)]
        pays = [math.prod(1 / l["cost"] for l in c) for c in tickets]
        wpays = [math.prod(1 / l["cost"] for l in c) for c in won]
        ret = sum(wpays) / len(tickets) - 1
        best = max(won, key=lambda c: math.prod(1 / l["cost"] for l in c)) if won else None
        bt = (" + ".join(f"{l['player'].title()}" for l in best) + f" ({max(wpays):,.0f}x)") if best else "–"
        L_.append(f"| {name} | {len(tickets):,} | {len(won)} | {len(won) / len(tickets):.2%} | "
                  f"{len(tickets) / len(won):,.0f} | {sum(pays) / len(pays):,.0f}x | {ret:+.0%} | {bt} |" if won else
                  f"| {name} | {len(tickets):,} | 0 | 0% | – | {sum(pays) / len(pays):,.0f}x | -100% | – |")

    for n in (2, 3):
        fav_all, any_all = [], []
        for day, games in by_day_game.items():
            favs = [max(ls, key=lambda l: l["fair"]) for ls in games.values() if ls]
            fav_all += list(itertools.combinations(favs, n))
            if n == 2:
                pool = [l for ls in games.values() for l in ls if l["fair"] >= 0.08]
                any_all += [c for c in itertools.combinations(pool, 2) if c[0]["game"] != c[1]["game"]]
        lotto(f"{n}-leg, game favourites (every pairing)", fav_all)
        if n == 2:
            lotto("2-leg, any players priced 8%+ (every pairing)", any_all)
    favs1 = [max(ls, key=lambda l: l["fair"]) for games in by_day_game.values() for ls in games.values() if ls]
    L_ += ["", f"Single game favourites: {sum(l['win'] for l in favs1)} of {len(favs1)} scored first "
           f"({sum(l['win'] for l in favs1) / len(favs1):.0%}), avg price {sum(l['odds'] for l in favs1) / len(favs1):+.0f}.", ""]
    L_ += ["## Grade A winners", ""] + [f"- {l['day']} {l['player'].title()} at {l['odds']:+.0f} (value {l['value']:+.0%})"
                                         for l in legs if l["grade"] == "A" and l["win"]] + [""]
    (ROOT / "FIRSTTD_BT.md").write_text("\n".join(L_) + "\n")
    print("\n".join(L_))


if __name__ == "__main__":
    main()
