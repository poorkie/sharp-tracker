"""Soccer helpers for the anytime goal scorer tab (Premier League, Champions League).

Fair price: no book posts Yes and No for soccer scorers, so each book's Yes prices
are de-vigged over its whole board (power method, long shots padded more) so the
board adds up to the expected number of different scorers in THIS match. That
comes from the match goal total (Pinnacle's if posted, else the books' median):
expected goals x 0.97 (own goals don't count) x 0.90 (some players score twice).

Grading (ESPN): goals in 90 minutes + stoppage time. Own goals, extra time and
shootouts don't count. A player who never got on the pitch is a void.
"""
from __future__ import annotations

import math
import re
import statistics
import unicodedata
from datetime import datetime, timedelta

from . import espn
from .odds import american_to_prob

LEAGUES = {"epl": "soccer/eng.1", "ucl": "soccer/uefa.champions"}
ODDS_KEYS = {"epl": "soccer_epl", "ucl": "soccer_uefa_champs_league"}
NON_OWN = 0.97          # share of goals that aren't own goals
DISTINCT = 0.90         # different scorers per goal
DEFAULT_GOALS = 2.7
TEAM_STOP = {"fc", "cf", "afc", "sc", "sk", "fk", "ss", "cd", "rc", "club", "de", "the", "and", "cp", "bc"}
TEAM_ALIAS = {"inter milan": "internazionale", "inter": "internazionale", "sporting lisbon": "sporting",
              "sporting cp": "sporting", "psv eindhoven": "psv", "bayern munchen": "bayern munich",
              "paris saint germain": "paris saint germain", "psg": "paris saint germain",
              "wolves": "wolverhampton wanderers", "man city": "manchester city", "man utd": "manchester united",
              "man united": "manchester united", "spurs": "tottenham hotspur", "nottm forest": "nottingham forest",
              "nott m forest": "nottingham forest", "brighton and hove albion": "brighton", "brighton hove albion": "brighton"}
FOLD = str.maketrans({"ø": "o", "Ø": "o", "æ": "ae", "Æ": "ae", "ß": "ss", "ł": "l", "Ł": "l", "đ": "d", "Đ": "d",
                      "ð": "d", "þ": "th", "œ": "oe", "ı": "i", "&": " and "})


def anorm(name: str) -> str:
    n = unicodedata.normalize("NFKD", (name or "").translate(FOLD)).encode("ascii", "ignore").decode().lower()
    n = re.sub(r"[^a-z ]", " ", n.replace("-", " "))
    return " ".join(n.split())


def _team_words(name: str) -> set:
    n = anorm(name)
    n = TEAM_ALIAS.get(n, n)
    return {w for w in n.split() if w not in TEAM_STOP}


def same_team(a: str, b: str) -> bool:
    """'Feyenoord' == 'Feyenoord Rotterdam'; 'Manchester City' != 'Manchester United'."""
    ta, tb = _team_words(a), _team_words(b)
    return bool(ta and tb) and (ta <= tb or tb <= ta)


def same_player(a: str, b: str) -> bool:
    """'Igor Thiago Nascimento Rodrigues' == 'Igor Thiago'; 'Antony Matheus dos Santos' == 'Antony'."""
    ta, tb = anorm(a).split(), anorm(b).split()
    if not ta or not tb:
        return False
    if ta == tb:
        return True
    short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    if all(w in long_ for w in short) and (len(short) >= 2 or short[0] == long_[0]):
        return True
    # same surname and first initial (e.g. 'G. Read' style or middle names dropped)
    return ta[-1] == tb[-1] and ta[0][0] == tb[0][0] and len(ta[-1]) >= 4


# ---------------- expected goals from the totals line ----------------

def _pois_cdf(k: int, lam: float) -> float:
    return sum(math.exp(-lam) * lam ** i / math.factorial(i) for i in range(k + 1))


def _over_win(lam: float, line: float) -> float:
    """Chance the Over wins, pushes removed; quarter lines split in two."""
    frac = round(line % 1, 2)
    if frac in (0.25, 0.75):
        return (_over_win(lam, line - 0.25) + _over_win(lam, line + 0.25)) / 2
    if frac == 0.5:
        return 1 - _pois_cdf(math.floor(line), lam)
    n = int(round(line))
    p_eq = math.exp(-lam) * lam ** n / math.factorial(n)
    p_over = 1 - _pois_cdf(n, lam)
    return p_over / (1 - p_eq) if p_eq < 1 else 0.5


def lam_from_total(line: float, p_over: float) -> float:
    lo, hi = 0.2, 8.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if _over_win(mid, line) < p_over:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def expected_goals(event: dict) -> tuple[float, str]:
    """(expected goals, source) from the event's 'totals' market."""
    lams = {}
    for bk in event.get("bookmakers", []):
        for m in bk.get("markets", []):
            if m.get("key") != "totals":
                continue
            o = {x["name"]: x for x in m.get("outcomes", [])}
            if "Over" not in o or "Under" not in o or o["Over"].get("point") is None:
                continue
            a, u = american_to_prob(o["Over"]["price"]), american_to_prob(o["Under"]["price"])
            if not 1.0 <= a + u <= 1.15:
                continue
            lams[bk["key"]] = lam_from_total(float(o["Over"]["point"]), a / (a + u))
    if "pinnacle" in lams:
        return lams["pinnacle"], "Pinnacle total"
    if lams:
        return statistics.median(lams.values()), f"{len(lams)} books' totals"
    return DEFAULT_GOALS, "league average"


def target_scorers(event: dict) -> tuple[float, float, str]:
    lam, src = expected_goals(event)
    return lam * NON_OWN * DISTINCT, lam, src


# ---------------- grading (ESPN) ----------------

def find_match(sport: str, game: str, start_iso: str) -> dict | None:
    away, home = [x.strip() for x in game.split(" @ ")]
    start = datetime.fromisoformat(start_iso.replace("Z", "+00:00"))
    for d in (start, start - timedelta(hours=8), start + timedelta(hours=8)):
        for g in espn.scoreboard(sport, d):
            if len(g["teams"]) == 2 and any(same_team(away, t) for t in g["teams"]) \
                    and any(same_team(home, t) for t in g["teams"]):
                return g
    return None


def match_facts(sport: str, game_id: str) -> tuple[list[str], list[str]] | None:
    """(scorers in 90 min + stoppage, excluding own goals; players who got on the pitch)."""
    body = espn._get(f"{espn.BASE}/{espn.PATH[sport]}/summary", {"event": game_id})
    rosters = body.get("rosters") or []
    if not rosters:
        return None
    played = [(p.get("athlete") or {}).get("displayName", "") for r in rosters for p in r.get("roster") or []
              if p.get("starter") or p.get("subbedIn")]
    scorers = []
    for k in body.get("keyEvents") or []:
        if not k.get("scoringPlay") or k.get("shootout"):
            continue
        kind = ((k.get("type") or {}).get("text") or "") + " " + (k.get("text") or "")
        if "own goal" in kind.lower():
            continue
        if ((k.get("period") or {}).get("number") or 1) > 2:      # extra time
            continue
        parts = k.get("participants") or []
        if parts:
            scorers.append((parts[0].get("athlete") or {}).get("displayName", ""))
    return scorers, played


def result_for(pick: dict) -> str | None:
    g = find_match(pick["sport"], pick["game"], pick["start"])
    if not g or not g["final"]:
        return None
    facts = match_facts(pick["sport"], g["id"])
    if facts is None:
        return None
    scorers, played = facts
    if any(same_player(pick["player"], s) for s in scorers):
        return "WIN"
    if not any(same_player(pick["player"], p) for p in played):
        return "VOID"
    return "LOSS"
