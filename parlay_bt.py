"""Do hit rates and matchups beat the market? Season backtest on Kalshi props.

For every settled Kalshi player prop this season (NBA points / rebounds /
assists / threes / PRA, NFL yards / receptions):
  - one market per player-game-stat: the rung priced closest to 50/50
    about 1 hour before tip/kickoff (Kalshi price history)
  - what the parlay builder's context checks (sharp/matchup.py) said at the
    time, using only games played BEFORE that day: last-10 and season hit
    rate at that line, projection, opponent defense factor, signal score
  - did it hit?
Then: when the checks point one way, does betting that side beat the price?
Writes PARLAY_BT.md.
"""
from __future__ import annotations

import json
import math
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from sharp import espn, matchup
from sharp.ev import KALSHI_SERIES

ROOT = Path(__file__).parent
K = "https://api.elections.kalshi.com/trade-api/v2"
FEE = 0.07
SEASON = {"nba": datetime(2026, 10, 20, tzinfo=timezone.utc), "nfl": datetime(2026, 9, 3, tzinfo=timezone.utc)}
SPORT_OF = {mk: ("nba" if s[0].startswith("KXNBA") else "nfl") for mk, s in KALSHI_SERIES.items()}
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
        r.raise_for_status()
        return r.json()
    raise RuntimeError(f"kalshi {path} failed")


def ts(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def settled(series, since):
    out, cursor = [], None
    for _ in range(200):
        params = {"series_ticker": series, "status": "settled", "limit": 1000}
        if cursor:
            params["cursor"] = cursor
        b = get("/markets", params)
        ms = b.get("markets") or []
        out += ms
        cursor = b.get("cursor")
        if not cursor or not ms:
            break
    return [m for m in out if m.get("strike_type") == "greater" and m.get("floor_strike") is not None
            and m.get("result") in ("yes", "no") and m.get("occurrence_datetime")
            and ts(m["occurrence_datetime"]) >= since.timestamp()]


def candles(tickers, t):
    out = {}
    for i in range(0, len(tickers), 50):
        chunk = tickers[i:i + 50]
        try:
            b = get("/markets/candlesticks", {"market_tickers": ",".join(chunk), "start_ts": int(t - 6 * 3600),
                                              "end_ts": int(t), "period_interval": 60})
        except Exception as e:
            print("candles", e)
            continue
        for row in b.get("markets") or []:
            cs = [c for c in row.get("candlesticks") or [] if c.get("end_period_ts", 0) <= t + 60]
            if not cs:
                continue
            c = cs[-1]
            ask = float((c.get("yes_ask") or {}).get("close_dollars") or 0)
            bid = float((c.get("yes_bid") or {}).get("close_dollars") or 0)
            out[row.get("market_ticker") or row.get("ticker")] = (ask, bid)
        time.sleep(0.12)
    return out


def season_logs(now):
    logs = {"_v": espn.LOGS_VERSION}
    for sport, start in SEASON.items():
        days = (now - start).days + 1
        n = espn.update_logs(logs, sport, days, now)
        print(sport, "games logged", n)
    return logs


def match_row(logs, sport, player, occ_ts):
    rows = (logs.get(sport) or {}).get(espn.norm(player)) or []
    best = None
    for r in rows:
        dt = occ_ts - ts(r["date"])
        if -2 * 3600 <= dt <= 12 * 3600 and (best is None or dt < best[0]):
            best = (dt, r)
    return best[1] if best else None


def stats(rows):
    """rows: {cost, win}. ROI per $ risked, hit vs break-even, z."""
    if not rows:
        return None
    n = len(rows)
    w = sum(r["win"] for r in rows)
    pnl = sum((1 - r["cost"]) if r["win"] else -r["cost"] for r in rows)
    st = sum(r["cost"] for r in rows)
    ex = sum(r["cost"] for r in rows)
    var = sum(r["cost"] * (1 - r["cost"]) for r in rows)
    return {"n": n, "w": w, "hit": w / n, "need": ex / n, "roi": pnl / st, "z": (w - ex) / math.sqrt(var) if var else 0.0}


def row_md(name, st):
    if not st:
        return f"| {name} | 0 | | | | |"
    return f"| {name} | {st['n']} | {st['hit']:.1%} | {st['need']:.1%} | {st['roi']:+.1%} | {st['z']:+.2f} |"


def main():
    now = datetime.now(timezone.utc)
    logs = season_logs(now)
    dfn_cache = {}
    sample = []                      # one market per player-game-stat
    for mk, series_list in KALSHI_SERIES.items():
        if mk == "player_anytime_td":
            continue
        sport = SPORT_OF[mk]
        ms = []
        for series in series_list:
            got = settled(series, SEASON[sport])
            print(series, len(got), "settled")
            ms += [m | {"_prot": series.endswith("PROT")} for m in got]
        # attach the ESPN game, group rungs by player-game
        groups = defaultdict(list)
        for m in ms:
            player = (m.get("title") or "").split(":")[0].strip()
            r = match_row(logs, sport, player, ts(m["occurrence_datetime"]))
            if not r or r.get(mk) is None or not r.get("opp"):
                continue
            groups[(espn.norm(player), r["game"])].append((m, r, player))
        # price every rung ~1h before the game (one batch per game)
        by_game = defaultdict(list)
        for key, lst in groups.items():
            by_game[key[1]].extend(lst)
        px = {}
        for game, lst in by_game.items():
            tip = ts(lst[0][1]["date"])
            px.update(candles(sorted({m["ticker"] for m, _, _ in lst}), tip - 3600))
        for key, lst in groups.items():
            best = None
            for m, r, player in lst:
                q = px.get(m["ticker"])
                if not q:
                    continue
                ask, bid = q
                if not (0.05 <= bid < ask <= 0.95) or ask - bid > 0.06:
                    continue
                mid = (ask + bid) / 2
                if best is None or abs(mid - 0.5) < abs(best[1] - 0.5):
                    best = (m, mid, ask, bid, r, player)
            if not best or not 0.30 <= best[1] <= 0.70:
                continue
            m, mid, ask, bid, r, player = best
            line = float(m["floor_strike"])
            game = f"{r['opp']} @ {r['team']}" if r.get("home") else f"{r['team']} @ {r['opp']}"
            day = r["date"]
            if (sport, day) not in dfn_cache:       # only games finished before this tip (started 4h+ earlier)
                cut = (datetime.fromisoformat(day.replace("Z", "+00:00")) - timedelta(hours=4)).strftime("%Y-%m-%dT%H:%MZ")
                dfn_cache[(sport, day)] = matchup.defense(logs, sport, before=cut)
            leg = {"sport": sport, "market": mk, "line": line, "player": player, "game": game, "start": r["date"]}
            ctx = {side: matchup.context(logs, {**leg, "side": side}, dfn_cache[(sport, day)]) for side in ("Over", "Under")}
            if ctx["Over"].get("n", 0) < 5:
                continue
            yes = m["result"] == "yes"
            ycost = ask + FEE * ask * (1 - ask)
            na = 1 - bid
            ncost = na + FEE * na * (1 - na)
            d = ctx["Over"].get("defense") or {}
            sample.append({"sport": sport, "mk": mk, "mid": mid, "yes": yes, "ycost": ycost, "ncost": ncost,
                           "l10": ctx["Over"]["l10"]["pct"], "season": ctx["Over"]["season"]["pct"],
                           "proj_gap": (ctx["Over"]["proj"] - line) / max(1.0, line), "f": d.get("f", 1.0),
                           "s_over": ctx["Over"]["score"], "s_under": ctx["Under"]["score"],
                           "ok_over": not ctx["Over"]["against"], "ok_under": not ctx["Under"]["against"],
                           "actual": r[mk], "line": line})
        print(mk, "sample so far", len(sample))
    (ROOT / "state" / "parlay_bt_sample.json").write_text(json.dumps(sample))
    report(sample, now)


def bet(rows, side):
    return [{"cost": r["ycost"] if side == "Over" else r["ncost"], "win": r["yes"] if side == "Over" else not r["yes"]}
            for r in rows]


def report(sample, now):
    L = ["# Do hit rates and matchups beat the market? (Kalshi props, this season)", "",
         f"Run {now:%b %d, %Y}. One market per player-game-stat: the Kalshi rung priced closest to 50/50 "
         "about 1 hour before the game (mid between 30% and 70%, spread 6c or less). Context uses only games "
         "played before that day. Over = buy Yes at the ask, Under = buy No at 1 - bid, Kalshi fee included. "
         "**Needed** = break-even hit rate at those prices. |z| under 2 is within normal luck.", ""]
    for label, rows in (("All", sample), ("NBA", [r for r in sample if r["sport"] == "nba"]),
                        ("NFL", [r for r in sample if r["sport"] == "nfl"])):
        if not rows:
            continue
        over_hit = sum(r["yes"] for r in rows) / len(rows)
        L += [f"## {label}: {len(rows)} player-games", "",
              f"Overs hit {over_hit:.1%}; the market's average mid was {sum(r['mid'] for r in rows) / len(rows):.1%}.", "",
              "| Strategy | Bets | Hit | Needed | ROI | z |", "|---|---|---|---|---|---|",
              row_md("Over on everything", stats(bet(rows, "Over"))),
              row_md("Under on everything", stats(bet(rows, "Under")))]
        for k in (2, 3, 4):
            L.append(row_md(f"Over when {k}+ of 4 signals agree, nothing against",
                            stats(bet([r for r in rows if r["s_over"] >= k and r["ok_over"]], "Over"))))
            L.append(row_md(f"Under when {k}+ of 4 signals agree, nothing against",
                            stats(bet([r for r in rows if r["s_under"] >= k and r["ok_under"]], "Under"))))
        L += [row_md("Over: hit rate L10 beats price by 20+ pts", stats(bet([r for r in rows if r["l10"] - r["mid"] >= 0.20], "Over"))),
              row_md("Under: hit rate L10 below price by 20+ pts", stats(bet([r for r in rows if r["mid"] - r["l10"] >= 0.20], "Under"))),
              row_md("Over: season hit rate beats price by 15+ pts", stats(bet([r for r in rows if r["season"] - r["mid"] >= 0.15], "Over"))),
              row_md("Under: season hit rate below price by 15+ pts", stats(bet([r for r in rows if r["mid"] - r["season"] >= 0.15], "Under"))),
              row_md("Over vs soft defense (gives up 6%+ more)", stats(bet([r for r in rows if r["f"] >= 1.06], "Over"))),
              row_md("Under vs tough defense (allows 6%+ less)", stats(bet([r for r in rows if r["f"] <= 0.94], "Under"))),
              row_md("Over: projection 10%+ above line", stats(bet([r for r in rows if r["proj_gap"] >= 0.10], "Over"))),
              row_md("Under: projection 10%+ below line", stats(bet([r for r in rows if r["proj_gap"] <= -0.10], "Under"))),
              ""]
    by_mk = defaultdict(list)
    for r in sample:
        by_mk[r["mk"]].append(r)
    L += ["## By stat: Over/Under when 3+ signals agree", "", "| Stat | Side | Bets | Hit | Needed | ROI | z |",
          "|---|---|---|---|---|---|---|"]
    for mk, rows in sorted(by_mk.items()):
        for side, key, ok in (("Over", "s_over", "ok_over"), ("Under", "s_under", "ok_under")):
            st = stats(bet([r for r in rows if r[key] >= 3 and r[ok]], side))
            L.append(row_md(f"{mk.replace('player_', '')} | {side}", st).replace("| ", "| ", 1))
    (ROOT / "PARLAY_BT.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
