"""Ladder Challenge (practice, no money): $10 -> $1K -> $10K on near-even bets.

Each step bets the whole climb on the best near-even-money main line
(moneyline, spread or total, priced -115 to +115) on an app you have
(Novig, Polymarket US), judged against Pinnacle's no-vig price. A win rolls
everything into the next step; a loss ends the attempt and a new one starts
at $10. Pushes return the stake and the climb continues.

Credits: main lines cost a flat (3 markets x 2 regions) per sport for every
game, and the event list is free, so a look costs ~6 credits per sport with
games soon. It only looks when there's no bet riding, at most once an hour.
Grading uses the Odds API scores endpoint (2 credits) for the step's sport.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from .ev import ODDS, Budget, _get
from .odds import american_to_prob

log = logging.getLogger(__name__)

START = 10.0
GOALS = (100.0, 1000.0, 10000.0)
LO, HI = -115, 115                      # price band (American), after fees
MIN_EV = 0.01                           # at least +1% vs Pinnacle's no-vig price
LOOK_EVERY = timedelta(minutes=60)
# When to look for the next bet (Eastern time, [start, end) hours): morning for European soccer,
# then 2pm on, when the night slate is posted and Pinnacle's lines have settled.
LOOK_HOURS_ET = ((8, 10), (14, 20))
WINDOW = timedelta(hours=14)            # bets starting within the next 14 hours
MIN_LEAD = timedelta(minutes=20)        # and at least 20 minutes from now
SPORTS = {"nba": "basketball_nba", "ncaab": "basketball_ncaab", "nfl": "americanfootball_nfl",
          "ncaaf": "americanfootball_ncaaf", "nhl": "icehockey_nhl", "epl": "soccer_epl",
          "ucl": "soccer_uefa_champs_league", "laliga": "soccer_spain_la_liga",
          "bundesliga": "soccer_germany_bundesliga", "seriea": "soccer_italy_serie_a"}
BOOKS = {"novig": "Novig", "polymarket_us": "Polymarket US"}
FEE = {"polymarket_us": 0.095}          # taker fee coefficient x p(1-p); Novig has none
MARKETS = "h2h,spreads,totals"
REGIONS = "eu,us_ex"


def _ts(iso: str) -> datetime:
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def to_american(dec: float) -> int:
    return round((dec - 1) * 100) if dec >= 2 else round(-100 / (dec - 1))


def cost_dec(book: str, american: float) -> float:
    """Decimal payout after the app's fee (fee raises the price you pay per $1 of payout)."""
    p = american_to_prob(american)
    p += FEE.get(book, 0) * p * (1 - p)
    return 1 / p


def _key(mk: str, o: dict) -> tuple:
    return (mk, o["name"], o.get("point"))


def pinnacle_fair(game: dict) -> dict:
    """{(market, name, point): fair chance} from Pinnacle, no-vig (2- or 3-way)."""
    pin = next((b for b in game.get("bookmakers", []) if b["key"] == "pinnacle"), None)
    out = {}
    if not pin:
        return out
    for m in pin.get("markets", []):
        outs = m.get("outcomes") or []
        if m["key"] == "h2h":
            groups = [outs]
        else:                                   # spreads/totals: pair the two sides of each line
            by_line: dict = {}
            for o in outs:
                pt = abs(o.get("point") or 0) if m["key"] == "spreads" else o.get("point")
                by_line.setdefault(pt, []).append(o)
            groups = [g for g in by_line.values() if len(g) == 2]
        for g in groups:
            probs = [american_to_prob(o["price"]) for o in g]
            tot = sum(probs)
            if not 1.0 <= tot <= 1.12:
                continue
            for o, p in zip(g, probs):
                out[_key(m["key"], o)] = p / tot
    return out


def candidates(games: list[dict], now: datetime) -> list[dict]:
    out = []
    for g in games:
        st = _ts(g["commence_time"])
        if not now + MIN_LEAD <= st <= now + WINDOW:
            continue
        fair = pinnacle_fair(g)
        if not fair:
            continue
        for b in g.get("bookmakers", []):
            if b["key"] not in BOOKS:
                continue
            for m in b.get("markets", []):
                for o in m.get("outcomes") or []:
                    fp = fair.get(_key(m["key"], o))
                    if fp is None or o.get("price") is None:
                        continue
                    dec = cost_dec(b["key"], o["price"])
                    am = to_american(dec)
                    if not (LO <= am <= -100 or 100 <= am <= HI):
                        continue
                    ev = fp * dec - 1
                    if ev < MIN_EV:
                        continue
                    if m["key"] == "h2h":
                        label = "Draw" if o["name"] == "Draw" else o["name"] + " to win"
                    elif m["key"] == "spreads":
                        label = f"{o['name']} {o['point']:+g}"
                    else:
                        label = f"{o['name']} {o['point']:g}"
                    out.append({"event_id": g["id"], "sport_key": g["sport_key"], "game": f"{g['away_team']} @ {g['home_team']}",
                                "home": g["home_team"], "away": g["away_team"], "start": g["commence_time"],
                                "market": m["key"], "name": o["name"], "point": o.get("point"), "label": label,
                                "book": b["key"], "book_name": BOOKS[b["key"]], "price": am, "dec": round(dec, 4),
                                "fair": round(fp, 4), "ev": round(ev, 4)})
    return sorted(out, key=lambda c: (-c["fair"], -c["ev"]))


def look(api_key: str, now: datetime, sports: list[str] | None = None) -> tuple[list[dict], int | None]:
    """Best near-even bets across sports. Skips sports with no games soon (the event list is free)."""
    found, left = [], None
    for name in sports or list(SPORTS):
        key = SPORTS[name]
        try:
            evs, _ = _get(f"{ODDS}/sports/{key}/events", {"apiKey": api_key})
        except Budget:
            raise
        except Exception as e:
            log.info("climb: %s events: %s", name, e)
            continue
        if not any(now + MIN_LEAD <= _ts(e["commence_time"]) <= now + WINDOW for e in evs or []):
            continue
        try:
            games, hdr = _get(f"{ODDS}/sports/{key}/odds", {"apiKey": api_key, "regions": REGIONS,
                                                            "markets": MARKETS, "oddsFormat": "american"})
        except Budget:
            raise
        except Exception as e:
            log.info("climb: %s odds: %s", name, e)
            continue
        left = int(hdr.get("x-requests-remaining", 0) or 0) or left
        found += candidates(games or [], now)
    return sorted(found, key=lambda c: (-c["fair"], -c["ev"])), left


def settle(step: dict, score: dict) -> str | None:
    """WIN / LOSS / PUSH from an Odds API scores row."""
    if not score or not score.get("completed"):
        return None
    pts = {s["name"]: float(s["score"]) for s in score.get("scores") or []}
    if len(pts) < 2:
        return None
    home, away = pts.get(step["home"]), pts.get(step["away"])
    if home is None or away is None:
        return None
    if step["market"] == "h2h":
        if step["name"] == "Draw":
            return "WIN" if home == away else "LOSS"
        mine, theirs = (home, away) if step["name"] == step["home"] else (away, home)
        return "WIN" if mine > theirs else "LOSS"
    if step["market"] == "spreads":
        mine, theirs = (home, away) if step["name"] == step["home"] else (away, home)
        d = mine + step["point"] - theirs
    else:
        d = (home + away - step["point"]) * (1 if step["name"] == "Over" else -1)
    return "WIN" if d > 0 else "LOSS" if d < 0 else "PUSH"


def scores(api_key: str, sport_key: str) -> list[dict]:
    body, _ = _get(f"{ODDS}/sports/{sport_key}/scores", {"apiKey": api_key, "daysFrom": 2})
    return body or []


# ---------------- the climb ----------------

def current(state: dict) -> dict:
    att = state.setdefault("attempts", [])
    if not att or att[-1]["status"] != "climbing":
        att.append({"n": len(att) + 1, "started": None, "steps": [], "status": "climbing", "bank": START,
                    "peak": START, "goals": []})
    return att[-1]


def run(state: dict, now: datetime, api_key: str | None, notify=None, look_hours=None) -> bool:
    """Grade the riding step if its game is over; otherwise place the next step. Returns True if changed."""
    a = current(state)
    changed = False
    step = a["steps"][-1] if a["steps"] and a["steps"][-1]["result"] is None else None
    if step:
        if not api_key or now < _ts(step["start"]) + timedelta(hours=2, minutes=15):
            return False
        last = state.get("last_grade_try")
        if last and now - _ts(last) < timedelta(minutes=30):
            return False
        state["last_grade_try"] = now.isoformat()
        row = next((s for s in scores(api_key, step["sport_key"]) if s["id"] == step["event_id"]), None)
        res = settle(step, row)
        if not res:
            return True
        step["result"], step["graded_at"] = res, now.isoformat()
        if res == "WIN":
            a["bank"] = round(step["stake"] * step["dec"], 2)
        elif res == "PUSH":
            a["bank"] = step["stake"]
        else:
            a["bank"] = 0.0
            a["status"] = "busted"
            a["ended"] = now.isoformat()
        a["peak"] = max(a["peak"], a["bank"])
        for g in GOALS:
            if a["bank"] >= g and g not in a["goals"]:
                a["goals"].append(g)
        if a["bank"] >= GOALS[-1]:
            a["status"], a["ended"] = "done", now.isoformat()
        if notify:
            notify(f"Ladder {res}: step {len(a['steps'])}", f"{step['label']} ({step['game']}). "
                   + (f"Climb #{a['n']} now at ${a['bank']:,.2f}." if a["status"] == "climbing"
                      else f"Climb #{a['n']} ended at step {len(a['steps'])}; peak ${a['peak']:,.2f}. New climb starts at $10."
                      if a["status"] == "busted" else f"Climb #{a['n']} hit ${a['bank']:,.0f}!"))
        return True
    # nothing riding: look for the next step
    if not api_key:
        return changed
    from zoneinfo import ZoneInfo
    hour = now.astimezone(ZoneInfo("America/New_York")).hour
    if not any(h1 <= hour < h2 for h1, h2 in (look_hours or LOOK_HOURS_ET)):
        return changed                          # outside the look windows (Eastern time)
    last = state.get("last_look")
    if last and now - _ts(last) < LOOK_EVERY:
        return changed
    state["last_look"] = now.isoformat()
    found, left = look(api_key, now)
    state["credits_left"] = left
    state["last_found"] = found[:15]
    if not found:
        log.info("climb: no near-even bet with an edge right now")
        return True
    c = found[0]
    stake = a["bank"]
    a["started"] = a["started"] or now.isoformat()
    a["steps"].append({**c, "stake": stake, "to_win": round(stake * c["dec"], 2), "placed_at": now.isoformat(),
                       "result": None})
    log.info("climb #%d step %d: $%.2f on %s (%s %+d, fair %.1f%%)", a["n"], len(a["steps"]), stake, c["label"],
             c["book_name"], c["price"], c["fair"] * 100)
    if notify:
        notify(f"Ladder step {len(a['steps'])}: ${stake:,.2f}",
               f"{c['label']} ({c['game']}) on {c['book_name']} at {c['price']:+d}. "
               f"Pinnacle fair {c['fair']:.1%} (+{c['ev']:.1%}). Pays ${stake * c['dec']:,.2f}.")
    return True


def site_data(state: dict, now: datetime) -> dict:
    att = state.get("attempts", [])
    done = [a for a in att if a["status"] != "climbing"]
    steps = [s for a in att for s in a["steps"] if s["result"] in ("WIN", "LOSS")]
    return {"updated": now.isoformat(), "start": START, "goals": GOALS, "band": [LO, HI], "min_ev": MIN_EV,
            "current": att[-1] if att and att[-1]["status"] == "climbing" else None,
            "history": list(reversed(done))[:50],
            "stats": {"climbs": len(done), "steps_graded": len(steps),
                      "step_wins": sum(s["result"] == "WIN" for s in steps),
                      "expected_wins": round(sum(s["fair"] for s in steps), 1),
                      "spent": START * sum(bool(a["steps"]) for a in att),
                      "reached": {f"${int(g):,}": sum(g in a["goals"] for a in att) for g in GOALS},
                      "best_peak": max([a["peak"] for a in att] or [START]),
                      "longest": max([sum(s["result"] == "WIN" for s in a["steps"]) for a in att] or [0])},
            "next_look": state.get("last_found", [])[:10]}
