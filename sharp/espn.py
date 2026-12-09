"""ESPN box scores (free, public): grade props and keep players' recent form.

state/ev_logs.json keeps every player's line from each finished game we've
seen, so a pick's write-up can say "averaging 26 over his last 5, over 24.5
in 7 of 10" without any paid stats feed.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone

import requests

log = logging.getLogger(__name__)
BASE = "https://site.api.espn.com/apis/site/v2/sports"
PATH = {"nba": "basketball/nba", "nfl": "football/nfl", "nhl": "hockey/nhl",
        "epl": "soccer/eng.1", "ucl": "soccer/uefa.champions"}
_s = requests.Session()
_s.headers["User-Agent"] = "Mozilla/5.0 sharp-tracker"
_cache: dict = {}
KEEP = 90            # games kept per player (a full season)
LOGS_VERSION = 2     # v2 rows carry team / opp / home


def norm(name: str) -> str:
    n = re.sub(r"[^a-z ]", "", (name or "").lower().replace("-", " "))
    return " ".join(w for w in n.split() if w not in ("jr", "sr", "ii", "iii", "iv", "v"))


def _get(url: str, params: dict | None = None) -> dict:
    key = (url, tuple(sorted((params or {}).items())))
    if key not in _cache:
        r = _s.get(url, params=params, timeout=30)
        r.raise_for_status()
        _cache[key] = r.json()
    return _cache[key]


def scoreboard(sport: str, day: datetime) -> list[dict]:
    body = _get(f"{BASE}/{PATH[sport]}/scoreboard", {"dates": day.strftime("%Y%m%d")})
    out = []
    for ev in body.get("events", []):
        comp = (ev.get("competitions") or [{}])[0]
        teams = [c.get("team", {}).get("displayName", "") for c in comp.get("competitors", [])]
        out.append({"id": ev["id"], "date": ev.get("date"), "teams": teams,
                    "final": (ev.get("status", {}).get("type", {}).get("completed") is True)})
    return out


def _num(v: str) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def box(sport: str, game_id: str) -> dict[str, dict]:
    """{normalized player name: {market: value}} for a finished game."""
    body = _get(f"{BASE}/{PATH[sport]}/summary", {"event": game_id})
    players: dict[str, dict] = {}
    side = {}                                   # team id -> (name, "home"/"away")
    for c in (((body.get("header") or {}).get("competitions") or [{}])[0]).get("competitors", []):
        t = c.get("team") or {}
        side[str(t.get("id"))] = (t.get("displayName", ""), c.get("homeAway"))
    for team in (body.get("boxscore") or {}).get("players", []):
        tinfo = team.get("team") or {}
        tid = str(tinfo.get("id"))
        where = {"team": tinfo.get("displayName") or side.get(tid, ("", None))[0],
                 "opp": next((n for k, (n, _) in side.items() if k != tid), ""),
                 "home": side.get(tid, ("", None))[1] == "home"}
        for cat in team.get("statistics", []):
            labels = [str(x).upper() for x in (cat.get("labels") or cat.get("names") or [])]
            cname = (cat.get("name") or "").lower()
            for a in cat.get("athletes", []):
                nm = norm((a.get("athlete") or {}).get("displayName", ""))
                if not nm or a.get("didNotPlay") or not a.get("stats"):
                    continue
                st = dict(zip(labels, a["stats"]))
                p = players.setdefault(nm, {})
                if sport == "nhl":
                    if cname not in ("forwards", "defenses", "skaters"):
                        continue                 # goalies: not goal-scorer bets
                    kv = dict(zip(cat.get("keys") or [], a["stats"]))   # labels are ambiguous (SOG = shootout goals)
                    g, ast = _num(kv.get("goals")), _num(kv.get("assists"))
                    if g is None:
                        continue
                    p.update({"player_goals": g, "player_goal_scorer_anytime": g, "player_assists": ast,
                              "player_points": g + (ast or 0), "player_shots_on_goal": _num(kv.get("shotsTotal"))})
                    p.update(where)
                elif sport == "nba":
                    if st.get("MIN") in (None, "0", "--", ""):
                        continue
                    pts, reb, ast = _num(st.get("PTS")), _num(st.get("REB")), _num(st.get("AST"))
                    three = _num(str(st.get("3PT", "")).split("-")[0])
                    p.update({"player_points": pts, "player_rebounds": reb, "player_assists": ast,
                              "player_threes": three, "minutes": _num(st.get("MIN"))})
                    p.update(where)
                    if None not in (pts, reb, ast):
                        p["player_points_rebounds_assists"] = pts + reb + ast
                else:
                    if cname in ("passing", "rushing", "receiving"):
                        p.update(where)
                    if cname == "passing":
                        p["player_pass_yds"] = _num(st.get("YDS"))
                    elif cname == "rushing":
                        p["player_rush_yds"] = _num(st.get("YDS"))
                        p["_rush_td"] = _num(st.get("TD")) or 0.0
                    elif cname == "receiving":
                        p["player_reception_yds"] = _num(st.get("YDS"))
                        p["player_receptions"] = _num(st.get("REC"))
                        p["_rec_td"] = _num(st.get("TD")) or 0.0
    if sport == "nfl":       # appeared in the box: missing categories are zero
        for p in players.values():
            # anytime TD = rushing + receiving TDs (passing TDs don't count)
            if "team" not in p:              # defense/kicking only: not a prop player
                p.clear()
                continue
            p["player_anytime_td"] = p.pop("_rush_td", 0.0) + p.pop("_rec_td", 0.0)
            for k in ("player_pass_yds", "player_rush_yds", "player_reception_yds", "player_receptions"):
                p.setdefault(k, 0.0)
    return {k: v for k, v in players.items() if v}


def _same_team(a: str, b: str) -> bool:
    a, b = norm(a), norm(b)
    return a == b or a.split()[-1] == b.split()[-1]


def find_game(sport: str, game: str, start_iso: str) -> dict | None:
    away, home = [x.strip() for x in game.split(" @ ")]
    start = datetime.fromisoformat(start_iso.replace("Z", "+00:00"))
    for d in (start - timedelta(hours=6), start, start + timedelta(hours=6)):
        for g in scoreboard(sport, d):
            if len(g["teams"]) == 2 and any(_same_team(away, t) for t in g["teams"]) \
                    and any(_same_team(home, t) for t in g["teams"]):
                return g
    return None


def actual(pick: dict):
    """Stat value, None (not final yet / game not found), or 'DNP'."""
    g = find_game(pick["sport"], pick["game"], pick["start"])
    if not g or not g["final"]:
        return None
    b = box(pick["sport"], g["id"])
    p = b.get(norm(pick["player"]))
    if not p:
        return "DNP"
    v = p.get(pick["market"])
    return "DNP" if v is None else v


def update_logs(logs: dict, sport: str, days: int, now: datetime) -> int:
    """Add finished games from the last `days` days to the players' logs."""
    seen = set(logs.setdefault("_games", []))
    players = logs.setdefault(sport, {})
    n = 0
    for i in range(days, -1, -1):
        day = now - timedelta(days=i)
        try:
            games = scoreboard(sport, day)
        except Exception as e:
            log.warning("scoreboard %s %s: %s", sport, day.date(), e)
            continue
        for g in games:
            if not g["final"] or g["id"] in seen:
                continue
            try:
                b = box(sport, g["id"])
            except Exception as e:
                log.warning("box %s: %s", g["id"], e)
                continue
            for nm, st in b.items():
                players.setdefault(nm, []).append({"date": g["date"], "game": g["id"], **st})
                players[nm] = sorted(players[nm], key=lambda r: r["date"])[-KEEP:]
            seen.add(g["id"])
            n += 1
    logs["_games"] = sorted(seen)[-6000:]
    return n


def form(logs: dict, pick: dict, last: int = 10) -> dict:
    rows = [r for r in (logs.get(pick["sport"], {}).get(norm(pick["player"])) or [])
            if r.get(pick["market"]) is not None and r["date"] < pick["start"]][-last:]
    if not rows:
        return {"n": 0}
    vals = [r[pick["market"]] for r in rows]
    hits = sum((v > pick["line"]) if pick["side"] == "Over" else (v < pick["line"]) for v in vals)
    return {"n": len(vals), "avg": round(sum(vals) / len(vals), 1),
            "avg5": round(sum(vals[-5:]) / len(vals[-5:]), 1), "hits": hits, "last": vals[-5:]}
