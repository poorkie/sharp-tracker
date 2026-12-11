"""Injury-bump ladders backtest (Kalshi, this season).

When a team's top option is out (NFL: most receptions per game; NBA: most points
per game), do teammates' Kalshi Over ladders (all teammates, only the next man up, or only
the teammate whose numbers jumped most in past games without the star) (6+, 7+, 8+ ...) hit more often than
their prices said? Prices ~30 min before kickoff/tip, when inactives are known.

  - bump game: the top option (3+ games played, in most of the team's games) is not
    in the box score. "Fresh" = he played in one of the team's previous 2 games
    (news the market may still be digesting); long absences are already priced in.
  - control: the same teammate's most recent earlier game WITH the top option.
  - bets: every Over rung on Kalshi priced 5c-85c (spread 6c or less), fee included.
  - sizing: flat ($1 each rung), scaled by price (stake = price: big on low rungs,
    small on high rungs), equal to-win (each rung sized to win $1).
Writes INJURY_BT.md.
"""
from __future__ import annotations

import math
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from sharp import espn

ROOT = Path(__file__).parent
K = "https://api.elections.kalshi.com/trade-api/v2"
FEE = 0.07
SEASON = {"nba": datetime(2026, 10, 20, tzinfo=timezone.utc), "nfl": datetime(2026, 9, 3, tzinfo=timezone.utc)}
STAR_STAT = {"nba": "player_points", "nfl": "player_receptions"}
SERIES = {"nba": {"player_points": ["KXNBAPTS"], "player_points_rebounds_assists": ["KXNBAPRA"]},
          "nfl": {"player_receptions": ["KXNFLREC"], "player_reception_yds": ["KXNFLRECYDS"]}}
PRE = 30 * 60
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
        time.sleep(0.08)
        return r.json()
    return None


def ts(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def season_logs(now):
    logs = {"_v": espn.LOGS_VERSION}
    for sport, start in SEASON.items():
        n = espn.update_logs(logs, sport, (now - start).days + 1, now)
        print(sport, "games logged", n)
    return logs


def team_games(logs, sport):
    """{(team, game): {"date", "players": {name: row}}} from player logs."""
    tg = {}
    for name, rows in (logs.get(sport) or {}).items():
        for r in rows:
            if not r.get("team"):
                continue
            g = tg.setdefault((r["team"], r["game"]), {"date": r["date"], "players": {}})
            g["players"][name] = r
    return tg


def bumps(logs, sport):
    """Bump games and paired controls: [(kind, team, game, date, star, teammates present)]."""
    stat = STAR_STAT[sport]
    tg = team_games(logs, sport)
    by_team = defaultdict(list)
    for (team, game), g in tg.items():
        by_team[team].append((g["date"], game, g["players"]))
    out = []
    for team, games in by_team.items():
        games.sort()
        for i, (date, game, present) in enumerate(games):
            before = games[:i]
            if len(before) < 3:
                continue
            tot, n = defaultdict(float), defaultdict(int)
            for _, _, pl in before:
                for nm, r in pl.items():
                    if r.get(stat) is not None:
                        tot[nm] += r[stat]
                        n[nm] += 1
            cands = [(tot[nm] / n[nm], nm) for nm in n if n[nm] >= 3 and n[nm] >= 0.6 * len(before)]
            if not cands:
                continue
            avg, star = max(cands)
            if star in present:
                continue
            fresh = any(star in pl for _, _, pl in before[-2:])
            mates = [nm for nm in present if nm != star]
            # next man up: the best remaining option by season numbers
            ranked = sorted(((a, nm) for a, nm in cands if nm != star and nm in present), reverse=True)
            next_up = ranked[0][1] if ranked else None
            # biggest past jump without the star (2+ earlier games without him)
            jumps = []
            for nm in mates:
                w = [pl[nm][stat] for _, _, pl in before if nm in pl and star not in pl and pl[nm].get(stat) is not None]
                wi = [pl[nm][stat] for _, _, pl in before if nm in pl and star in pl and pl[nm].get(stat) is not None]
                if len(w) >= 2 and len(wi) >= 3:
                    jumps.append((sum(w) / len(w) - sum(wi) / len(wi), nm))
            best_jump = max(jumps)[1] if jumps and max(jumps)[0] > 0 else None
            out.append({"team": team, "game": game, "date": date, "star": star, "star_avg": round(avg, 1),
                        "fresh": fresh, "mates": mates, "next_up": next_up, "best_jump": best_jump})
    return out


def settled(series, since):
    out, cursor = [], None
    for _ in range(400):
        p = {"series_ticker": series, "status": "settled", "limit": 1000}
        if cursor:
            p["cursor"] = cursor
        b = get("/markets", p) or {}
        ms = b.get("markets") or []
        out += ms
        cursor = b.get("cursor")
        if not cursor or not ms:
            break
    return [m for m in out if m.get("result") in ("yes", "no") and m.get("floor_strike") is not None
            and m.get("strike_type") == "greater" and m.get("occurrence_datetime")
            and ts(m["occurrence_datetime"]) >= since.timestamp()]


def candles(tickers, t):
    out = {}
    for i in range(0, len(tickers), 50):
        b = get("/markets/candlesticks", {"market_tickers": ",".join(tickers[i:i + 50]),
                                          "start_ts": int(t - 6 * 3600), "end_ts": int(t), "period_interval": 60}) or {}
        for row in b.get("markets") or []:
            for c in reversed([c for c in row.get("candlesticks") or [] if c.get("end_period_ts", 0) <= t + 60]):
                bid = float((c.get("yes_bid") or {}).get("close_dollars") or 0)
                ask = float((c.get("yes_ask") or {}).get("close_dollars") or 0)
                if 0 < bid < ask < 1:
                    out[row.get("market_ticker") or row.get("ticker")] = (bid, ask)
                    break
    return out


def main():
    now = datetime.now(timezone.utc)
    logs = season_logs(now)
    rows = []                                # one per (rung bet)
    summary = {}
    for sport in ("nfl", "nba"):
        bl = bumps(logs, sport)
        summary[sport] = (len(bl), sum(b["fresh"] for b in bl))
        print(sport, len(bl), "bump team-games,", summary[sport][1], "fresh")
        players = logs.get(sport) or {}
        # which (player, date) we need prices for: bump games + each mate's latest earlier game with the star
        want = {}                            # (player, game) -> (kind, bump info, tip date)
        for b in bl:
            for mate in b["mates"]:
                want[(mate, b["game"])] = ("bump", b, b["date"])
                prior = [r for r in players.get(mate, []) if r["date"] < b["date"] and r.get("team") == b["team"]]
                star_games = {r["game"] for r in players.get(b["star"], [])}
                prior = [r for r in prior if r["game"] in star_games]
                if prior:
                    pr = prior[-1]
                    want.setdefault((mate, pr["game"]), ("control", b, pr["date"]))
        for mk, series_list in SERIES[sport].items():
            ms = []
            for se in series_list:
                got = settled(se, SEASON[sport])
                print(sport, se, len(got), "settled rungs")
                ms += got
            # attach to (player, game) via the player's log row nearest the market's time
            by_pg = defaultdict(list)
            for m in ms:
                nm = espn.norm((m.get("title") or "").split(":")[0])
                occ = ts(m["occurrence_datetime"])
                best = None
                for r in players.get(nm, []):
                    dt = occ - ts(r["date"])
                    if -2 * 3600 <= dt <= 12 * 3600 and (best is None or dt < best[0]):
                        best = (dt, r)
                if best and (nm, best[1]["game"]) in want:
                    by_pg[(nm, best[1]["game"])].append((m, best[1]))
            by_tip = defaultdict(list)
            for key, lst in by_pg.items():
                by_tip[lst[0][1]["date"]].extend(lst)
            px = {}
            for tip, lst in by_tip.items():
                px.update(candles(sorted({m["ticker"] for m, _ in lst}), ts(tip) - PRE))
            for key, lst in by_pg.items():
                kind, b, _ = want[key]
                for m, r in lst:
                    q = px.get(m["ticker"])
                    if not q:
                        continue
                    bid, ask = q
                    if not (0.05 <= ask <= 0.85) or ask - bid > 0.06:
                        continue
                    cost = ask + FEE * ask * (1 - ask)
                    rows.append({"sport": sport, "market": mk, "kind": kind, "fresh": b["fresh"], "player": key[0],
                                 "next_up": key[0] == b.get("next_up"), "best_jump": key[0] == b.get("best_jump"),
                                 "game": key[1], "star": b["star"], "line": float(m["floor_strike"]), "cost": cost,
                                 "win": m["result"] == "yes", "actual": r.get(mk)})
        print(sport, "rung bets so far", len(rows))
    report(rows, summary, now)


def sized(rows, scheme):
    """(staked, profit, count) for a sizing scheme."""
    st = pr = 0.0
    for r in rows:
        c = r["cost"]
        stake = 1.0 if scheme == "flat" else c if scheme == "price" else c / (1 - c)
        st += stake
        pr += stake * ((1 / c - 1) if r["win"] else -1)
    return st, pr


def line(name, rows):
    if not rows:
        return f"| {name} | 0 | | | | | | |"
    n = len(rows)
    w = sum(r["win"] for r in rows)
    exp = sum(r["cost"] for r in rows)
    var = sum(r["cost"] * (1 - r["cost"]) for r in rows)
    z = (w - exp) / math.sqrt(var) if var else 0
    cells = []
    for sch in ("flat", "price", "towin"):
        st, pr = sized(rows, sch)
        cells.append(f"{pr / st:+.1%}")
    return f"| {name} | {n} | {w / n:.1%} | {exp / n:.1%} | " + " | ".join(cells) + f" | {z:+.2f} |"


def report(rows, summary, now):
    L = ["# Injury-bump ladders (Kalshi, this season)", "",
         f"Run {now:%b %d, %Y}. Bump game = the team's top option (NFL: most catches per game; NBA: most points per game) "
         "is not in the box score. **Fresh** = he played one of the team's previous 2 games. **Control** = the same teammate's "
         "latest earlier game with the top option playing. Bets: every Kalshi Over rung priced 5-85c about 30 min before "
         "the game, fee included. **Hit** vs **needed** (break-even at those prices). Returns for three sizings: "
         "**flat** $1 a rung; **by price** (stake = price, so smaller on high rungs); **equal to-win** (each rung sized to "
         "win $1, smallest on high rungs). |z| under 2 = within normal luck.", ""]
    for sp, (n, f) in summary.items():
        L.append(f"- {sp.upper()}: {n} bump team-games ({f} fresh).")
    L.append("")
    for sp in ("nfl", "nba"):
        for mk in SERIES[sp]:
            rr = [r for r in rows if r["sport"] == sp and r["market"] == mk]
            if not rr:
                continue
            L += [f"## {sp.upper()} {mk.replace('player_', '').replace('_', ' ')}", "",
                  "| Group | Rung bets | Hit | Needed | Flat | By price | Equal to-win | z |", "|---|---|---|---|---|---|---|---|"]
            for name, sel in (("Teammates, star out (all)", lambda r: r["kind"] == "bump"),
                              ("Teammates, star out (fresh news)", lambda r: r["kind"] == "bump" and r["fresh"]),
                              ("**Next man up only**, star out", lambda r: r["kind"] == "bump" and r["next_up"]),
                              ("**Next man up only**, fresh news", lambda r: r["kind"] == "bump" and r["next_up"] and r["fresh"]),
                              ("**Biggest past jump only**, star out", lambda r: r["kind"] == "bump" and r["best_jump"]),
                              ("**Biggest past jump only**, fresh news", lambda r: r["kind"] == "bump" and r["best_jump"] and r["fresh"]),
                              ("Next man up, star playing (control)", lambda r: r["kind"] == "control" and r["next_up"]),
                              ("Same teammates, star playing (control)", lambda r: r["kind"] == "control")):
                L.append(line(name, [r for r in rr if sel(r)]))
            fresh = [r for r in rr if r["kind"] == "bump" and r["fresh"]]
            for lab, lo, hi in (("  fresh, low rungs (50-85c)", 0.5, 0.86), ("  fresh, middle rungs (20-50c)", 0.2, 0.5),
                                ("  fresh, high rungs (5-20c)", 0.0, 0.2)):
                L.append(line(lab, [r for r in fresh if lo <= r["cost"] < hi]))
            L.append("")
    allb = [r for r in rows if r["kind"] == "bump" and r["fresh"]]
    L += ["## All fresh star-out ladders together", "", "| Group | Rung bets | Hit | Needed | Flat | By price | Equal to-win | z |",
          "|---|---|---|---|---|---|---|---|", line("All sports, fresh", allb),
          line("All sports, next man up (star out)", [r for r in rows if r["kind"] == "bump" and r["next_up"]]),
          line("All sports, biggest past jump (star out)", [r for r in rows if r["kind"] == "bump" and r["best_jump"]]),
          line("All sports, control", [r for r in rows if r["kind"] == "control"]), ""]
    # whole ladders that hit top to bottom
    lad = defaultdict(list)
    for r in allb:
        lad[(r["player"], r["game"], r["market"])].append(r)
    full = [(k, v) for k, v in lad.items() if len(v) >= 4 and all(x["win"] for x in v)]
    L += [f"Ladders with 4+ rungs where every rung hit (fresh star-out): {len(full)} of "
          f"{sum(1 for v in lad.values() if len(v) >= 4)}.", ""]
    for (pl, g, mk), v in sorted(full, key=lambda kv: -len(kv[1]))[:12]:
        L.append(f"- {pl.title()} {mk.replace('player_', '').replace('_', ' ')}: {len(v)} rungs up to "
                 f"{max(x['line'] for x in v) + 0.5:g}+ (actual {v[0]['actual']}), star out: {v[0]['star'].title()}")
    (ROOT / "INJURY_BT.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
