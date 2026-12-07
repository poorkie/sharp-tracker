"""Matchup and hit-rate context for a prop leg, from the ESPN season logs.

For a leg (player, stat, line, Over/Under, game) it works out:
  - hit rates at this exact line: last 5, last 10, whole season, at home /
    on the road, and in past games against this opponent
  - opponent factor: how much players produce against this team compared
    with their own season average (1.08 = 8% more than usual), shrunk
    toward 1.0 when the team has played few games, plus its rank
  - minutes trend (NBA): last 5 games vs season
  - a projection: recent/season average blended, times the opponent factor
Then counts the signals that point the same way as the leg (score 0-4):
  1. last-10 hit rate >= 60%
  2. season hit rate >= 55%
  3. projection beyond the line by 5%+ (or 0.25+ for small counts)
  4. opponent factor favours the side (>= +3% for an Over, <= -3% for an Under)
and flags anything strongly against (e.g. hit 3 of 10, or a tough defense).
"""
from __future__ import annotations

from collections import defaultdict

from .espn import _same_team, norm

SHRINK_GAMES = 8         # opponent factor: weight of the "average defense" prior, in games
MIN_SEASON = 5           # player games needed for his season average to count


def _rows(logs: dict, sport: str, player: str, mk: str, before: str | None = None) -> list[dict]:
    rows = (logs.get(sport) or {}).get(norm(player)) or []
    return [r for r in rows if r.get(mk) is not None and (before is None or r["date"] < before)]


def defense(logs: dict, sport: str, before: str | None = None) -> dict:
    """{market: {team: {"f": factor, "rank": 1 = toughest, "n": games}}}"""
    players = logs.get(sport) or {}
    act = defaultdict(float)
    exp = defaultdict(float)
    games = defaultdict(set)
    markets = set()
    for rows in players.values():
        rows = [r for r in rows if before is None or r["date"] < before]
        if len(rows) < MIN_SEASON:
            continue
        for mk in {k for r in rows for k in r if k.startswith("player_")}:
            vals = [r[mk] for r in rows if r.get(mk) is not None]
            if len(vals) < MIN_SEASON:
                continue
            mean = sum(vals) / len(vals)
            if mean <= 0:
                continue
            markets.add(mk)
            for r in rows:
                if r.get(mk) is None or not r.get("opp"):
                    continue
                act[(mk, r["opp"])] += r[mk]
                exp[(mk, r["opp"])] += mean
                games[(mk, r["opp"])].add(r["game"])
    out = {}
    for mk in markets:
        teams = {}
        for (m, team), e in exp.items():
            if m != mk or e <= 0:
                continue
            n = len(games[(m, team)])
            raw = act[(m, team)] / e
            teams[team] = {"f": round(1 + (raw - 1) * n / (n + SHRINK_GAMES), 3), "n": n}
        for i, (team, d) in enumerate(sorted(teams.items(), key=lambda kv: kv[1]["f"])):
            d["rank"] = i + 1                   # 1 = allows the least vs usual
            d["of"] = len(teams)
        out[mk] = teams
    return out


def _hit(v: float, line: float, side: str) -> bool:
    return v > line if side == "Over" else v < line


def _rate(vals, line, side):
    if not vals:
        return None
    h = sum(_hit(v, line, side) for v in vals)
    return {"hits": h, "n": len(vals), "pct": round(h / len(vals), 3)}


def context(logs: dict, leg: dict, dfn: dict | None = None) -> dict:
    """Hit rates, matchup and a 0-4 signal score for one leg."""
    sport, mk, line, side = leg["sport"], leg["market"], float(leg["line"]), leg["side"]
    rows = _rows(logs, sport, leg["player"], mk, before=leg.get("start"))
    if len(rows) < 3:
        return {"n": len(rows), "score": 0, "against": [], "notes": ["not enough games logged"]}
    vals = [r[mk] for r in rows]
    away_t, home_t = [x.strip() for x in leg["game"].split(" @ ")]
    team = next((r.get("team") for r in reversed(rows) if r.get("team")), "")
    is_home = bool(team) and _same_team(team, home_t)
    opp = (away_t if is_home else home_t) if team else ""
    out = {"n": len(vals), "team": team, "opp": opp, "home": is_home,
           "l5": _rate(vals[-5:], line, side), "l10": _rate(vals[-10:], line, side),
           "season": _rate(vals, line, side), "last": vals[-5:],
           "avg": round(sum(vals) / len(vals), 1), "avg10": round(sum(vals[-10:]) / len(vals[-10:]), 1)}
    split = [r[mk] for r in rows if r.get("home") is is_home and "home" in r]
    out["split"] = _rate(split, line, side) if len(split) >= 3 else None
    vs = [r[mk] for r in rows if opp and r.get("opp") and _same_team(r["opp"], opp)]
    out["vs_opp"] = {**_rate(vs, line, side), "vals": vs[-4:]} if vs else None
    if sport == "nba":
        mins = [r["minutes"] for r in rows if r.get("minutes")]
        if len(mins) >= 5:
            out["min5"], out["min_avg"] = round(sum(mins[-5:]) / 5, 1), round(sum(mins) / len(mins), 1)
    d = None
    if dfn and opp:
        d = next((v | {"team": t} for t, v in (dfn.get(mk) or {}).items() if _same_team(t, opp)), None)
    out["defense"] = d
    f = d["f"] if d else 1.0
    proj = (0.6 * out["avg10"] + 0.4 * out["avg"]) * f
    out["proj"] = round(proj, 1)

    # signals
    want = 1 if side == "Over" else -1
    gap = (proj - line) * want
    need = max(0.25, 0.05 * line)
    sig = {
        "l10": out["l10"]["n"] >= 5 and out["l10"]["pct"] >= 0.60,
        "season": out["season"]["n"] >= 8 and out["season"]["pct"] >= 0.55,
        "proj": gap >= need,
        "matchup": bool(d) and (f - 1) * want >= 0.03,
    }
    against = []
    if out["l10"]["n"] >= 5 and out["l10"]["pct"] <= 0.35:
        against.append(f"hit only {out['l10']['hits']} of {out['l10']['n']} lately")
    if d and (f - 1) * want <= -0.06:
        against.append(f"tough matchup ({'allows' if f < 1 else 'gives up'} {abs(f - 1):.0%} "
                       f"{'less' if f < 1 else 'more'} than usual)")
    if gap <= -need:
        against.append(f"projection {proj:.1f} is on the wrong side of {line:g}")
    if "min5" in out and out["min_avg"] and out["min5"] < 0.85 * out["min_avg"] and side == "Over":
        against.append(f"minutes down ({out['min5']:g} last 5 vs {out['min_avg']:g})")
    out["signals"], out["score"], out["against"] = sig, sum(sig.values()), against
    return out


def _ord(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def summary_line(c: dict, leg: dict) -> str:
    """One readable line: 'L10 7/10 · season 14/22 · vs DAL 2/2 · DAL 27th vs points (+9%)'."""
    if not c.get("l10"):
        return "not enough games logged"
    yn = leg["market"] == "player_anytime_td"
    parts = [f"L10 {c['l10']['hits']}/{c['l10']['n']}", f"season {c['season']['hits']}/{c['season']['n']}"]
    if c.get("split"):
        parts.append(f"{'home' if c['home'] else 'road'} {c['split']['hits']}/{c['split']['n']}")
    if c.get("vs_opp"):
        parts.append(f"vs opp {c['vs_opp']['hits']}/{c['vs_opp']['n']}")
    d = c.get("defense")
    if d:
        parts.append(f"opp D {d['f'] - 1:+.0%} vs usual ({_ord(d['rank'])} toughest)" if d["f"] < 1 else
                     f"opp D {d['f'] - 1:+.0%} vs usual ({_ord(d['of'] - d['rank'] + 1)} softest)")
    if not yn:
        parts.append(f"proj {c['proj']:g}")
    return " · ".join(parts)
