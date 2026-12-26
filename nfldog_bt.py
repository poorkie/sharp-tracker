"""Backtest: NFL underdog ideas with ESPN's historical moneylines (free, no odds credits).

1. Underdogs after 2/3/4/5+ straight losses (flat 1 unit), and the doubling plan
   (after 3 straight losses bet the team's next underdog game: 1u, then 2u, 4u... until it wins).
2. Home underdogs (all, by price), division home dogs, and "history" home dogs: the home team
   won 4+ of the last 5 meetings with this opponent.
3. How often every favourite won on an NFL Sunday.
Writes NFLDOG_BT.md.
"""
from __future__ import annotations

import json
import math
import time
from collections import defaultdict
from pathlib import Path

import requests

ROOT = Path(__file__).parent
SB = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
SUM = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/summary"
SEASONS = range(2015, 2027)
s = requests.Session()
DIV = {"AFC East": "BUF MIA NE NYJ", "AFC North": "BAL CIN CLE PIT", "AFC South": "HOU IND JAX TEN",
       "AFC West": "DEN KC LV LAC", "NFC East": "DAL NYG PHI WSH", "NFC North": "CHI DET GB MIN",
       "NFC South": "ATL CAR NO TB", "NFC West": "ARI LAR SF SEA"}
ALIAS = {"OAK": "LV", "SD": "LAC", "STL": "LAR", "LA": "LAR", "WAS": "WSH", "JAC": "JAX"}
DIV_OF = {t: d for d, ts in DIV.items() for t in ts.split()}


def get(url, params):
    for i in range(5):
        try:
            r = s.get(url, params=params, timeout=30)
            if r.status_code == 200:
                return r.json()
        except requests.RequestException:
            pass
        time.sleep(1 + i)
    return {}


def ml_from(o: dict) -> tuple:
    """(home ML, away ML) from an ESPN odds block, any of its shapes."""
    h = (o.get("homeTeamOdds") or {}).get("moneyLine")
    a = (o.get("awayTeamOdds") or {}).get("moneyLine")
    if h is None and o.get("moneyline"):
        m = o["moneyline"]
        def pick(side):
            x = m.get(side) or {}
            v = (x.get("close") or x.get("open") or {}).get("odds")
            try:
                return float(str(v).replace("+", "")) if v not in (None, "", "EVEN") else (100.0 if v == "EVEN" else None)
            except ValueError:
                return None
        h, a = pick("home"), pick("away")
    return h, a


def fetch():
    games = []
    for yr in SEASONS:
        for wk in range(1, 19):
            sb = get(SB, {"dates": yr, "seasontype": 2, "week": wk})
            for e in sb.get("events") or []:
                c = (e.get("competitions") or [{}])[0]
                if not (c.get("status") or {}).get("type", {}).get("completed"):
                    continue
                t = {x["homeAway"]: x for x in c.get("competitors") or []}
                if len(t) < 2:
                    continue
                h, a = ml_from((c.get("odds") or [{}])[0] if c.get("odds") else {})
                if h is None or a is None:
                    summ = get(SUM, {"event": e["id"]})
                    for o in summ.get("pickcenter") or []:
                        h, a = ml_from(o)
                        if h is not None and a is not None:
                            break
                ab = lambda x: ALIAS.get(x["team"]["abbreviation"], x["team"]["abbreviation"])
                games.append({"season": yr, "week": wk, "date": e["date"], "home": ab(t["home"]), "away": ab(t["away"]),
                              "hs": int(t["home"].get("score") or 0), "as": int(t["away"].get("score") or 0),
                              "hml": h, "aml": a})
        print(yr, sum(1 for g in games if g["season"] == yr), "games,",
              sum(1 for g in games if g["season"] == yr and g["hml"] is not None), "with moneylines", flush=True)
    return games


def dec(ml):
    return 1 + (ml / 100 if ml > 0 else 100 / -ml)


def stat(rows):
    """rows: (stake, dec, won, fair_p)."""
    if not rows:
        return "| 0 | | | | |"
    n = len(rows); st = sum(r[0] for r in rows)
    pnl = sum(r[0] * (r[1] - 1) if r[2] else -r[0] for r in rows)
    w = sum(r[2] for r in rows)
    be = [1 / r[1] for r in rows]
    z = (w - sum(be)) / math.sqrt(sum(p * (1 - p) for p in be)) if n else 0
    return f"| {n} | {w}-{n - w} | {pnl:+.1f}u | {pnl / st:+.1%} | {z:+.2f} |"


def main():
    G = fetch()
    G = [g for g in G if g["hml"] is not None and g["aml"] is not None and g["hs"] != g["as"]
         and abs(g["hml"]) >= 100 and abs(g["aml"]) >= 100]
    G.sort(key=lambda g: g["date"])
    rows = defaultdict(list)
    streak = defaultdict(int)          # (season, team) -> straight losses before this game
    mart = {}                          # (season, team) -> next stake in the doubling plan, once active
    mart_rows, mart_bank, mart_low, mart_max = [], 0.0, 0.0, 0
    h2h = defaultdict(list)            # frozenset(teams) -> winners, oldest first
    for g in G:
        hd, ad = dec(g["hml"]), dec(g["aml"])
        ph, pa = 1 / hd, 1 / ad
        fair_h = ph / (ph + pa)
        home_won = g["hs"] > g["as"]
        dog = "home" if fair_h < 0.5 else "away"
        dteam = g[dog]; ddec = hd if dog == "home" else ad; dwon = home_won if dog == "home" else not home_won
        dfair = fair_h if dog == "home" else 1 - fair_h
        r1 = (1.0, ddec, dwon, dfair)
        rows["All underdogs"].append(r1)
        k = streak[(g["season"], dteam)]
        for n in (2, 3, 4, 5):
            if k >= n:
                rows[f"Underdog after {n}+ straight losses"].append(r1)
        # doubling plan
        key = (g["season"], dteam)
        if k >= 3 and key not in mart:
            mart[key] = 1.0
        if key in mart:
            stake = mart[key]
            mart_rows.append((stake, ddec, dwon, dfair))
            mart_bank += stake * (ddec - 1) if dwon else -stake
            mart_low = min(mart_low, mart_bank); mart_max = max(mart_max, stake)
            if dwon:
                del mart[key]
            else:
                mart[key] = stake * 2
        if dog == "home":
            rows["Home underdogs (all)"].append(r1)
            band = "+100 to +149" if ddec < 2.5 else "+150 to +249" if ddec < 3.5 else "+250 or longer"
            rows[f"Home underdogs {band}"].append(r1)
            if DIV_OF.get(g["home"]) and DIV_OF.get(g["home"]) == DIV_OF.get(g["away"]):
                rows["Division home underdogs"].append(r1)
            past = h2h[frozenset((g["home"], g["away"]))][-5:]
            if len(past) == 5 and sum(w == g["home"] for w in past) >= 4:
                rows["History home dogs (won 4+ of last 5 meetings)"].append(r1)
        else:
            rows["Road underdogs"].append(r1)
        # update after the game
        for side, won in (("home", home_won), ("away", not home_won)):
            kk = (g["season"], g[side])
            streak[kk] = 0 if won else streak[kk] + 1
        h2h[frozenset((g["home"], g["away"]))].append(g["home"] if home_won else g["away"])
    # Sundays: did every favourite win?
    days = defaultdict(list)
    for g in G:
        days[g["date"][:10]].append(g)
    sund = {d: gs for d, gs in days.items() if len(gs) >= 8}
    sweeps = [d for d, gs in sund.items() if all((g["hs"] > g["as"]) == (dec(g["hml"]) < dec(g["aml"])) for g in gs)]
    most = sorted(((sum((g["hs"] > g["as"]) == (dec(g["hml"]) < dec(g["aml"])) for g in gs), len(gs), d) for d, gs in sund.items()), reverse=True)[:5]
    seasons = sorted({g["season"] for g in G})
    out = ["# NFL underdog backtest (ESPN moneylines)", "",
           f"{len(G)} regular-season games with moneylines, seasons {seasons[0]}-{seasons[-1]}. Prices are ESPN's listed "
           "moneylines (usually the closing line from one sportsbook, with its cut). 1 unit flat unless noted.", "",
           "| Bet | Bets | Record | Profit | ROI | z |", "|---|---|---|---|---|---|"]
    for name in ["All underdogs", "Home underdogs (all)", "Road underdogs", "Home underdogs +100 to +149",
                 "Home underdogs +150 to +249", "Home underdogs +250 or longer", "Division home underdogs",
                 "History home dogs (won 4+ of last 5 meetings)", "Underdog after 2+ straight losses",
                 "Underdog after 3+ straight losses", "Underdog after 4+ straight losses", "Underdog after 5+ straight losses"]:
        out.append(f"| {name} " + stat(rows[name]))
    out.append("| Doubling plan (after 3 losses: 1u, 2u, 4u... until a win) " + stat(mart_rows))
    out += ["", f"Doubling plan: lowest point {mart_low:+.1f}u, biggest single bet {mart_max:.0f}u, final {mart_bank:+.1f}u.", "",
            "z = how far the win count was from what the prices needed to break even (beyond about ±2 is unlikely to be luck).", "",
            f"## Every favourite winning on a big NFL day", "",
            f"{len(sund)} days with 8+ games. All favourites won on {len(sweeps)}: {', '.join(sweeps) or 'never'}.",
            "Closest days (favourites right / games): " + ", ".join(f"{a}/{b} on {d}" for a, b, d in most)]
    (ROOT / "NFLDOG_BT.md").write_text("\n".join(out) + "\n")
    print("\n".join(out))


if __name__ == "__main__":
    main()
