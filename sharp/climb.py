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
import math
from datetime import datetime, timedelta, timezone

from .ev import ODDS, Budget, _get
from .odds import american_to_prob

log = logging.getLogger(__name__)

START = 10.0
GOALS = (100.0, 1000.0, 10000.0)
LO, HI = -115, 115                      # price band (American), after fees
SINGLE_BANDS = ((LO, -100), (100, HI))
FAV_BANDS = ((-2500, -120),)            # parlay ladder legs: any favourite (Dec 21 rule, see make_ticket)
PARLAY_DEC = (1.85, 2.35)               # the 2-leg ticket pays about 2x
PARLAY_MIN_EV = -0.03                   # legs may be a little worse than Pinnacle fair, not more
ALL_BANDS = SINGLE_BANDS + FAV_BANDS
WIDE_BAND = ((-2500, 300),)             # the shared look (Dec 29): ladders and the +EV watcher each filter it
ROLL_GAP = timedelta(hours=3)           # leg 2 starts 3h+ after leg 1 (shown on the ticket)
MIN_EV = 0.01                           # at least +1% vs Pinnacle's no-vig price
LOOK_EVERY = timedelta(minutes=60)
LOCK_BEFORE = timedelta(minutes=30)     # Dec 30: a parlay ticket can be swapped for a stronger one until
SWAP_MIN_GAIN = 0.005                   # 30 min before its first game, if the chance all win rises 0.5+ pts
# When to look for the next bet (Eastern time, [start, end) hours): morning for European soccer,
# then 2pm on, when the night slate is posted and Pinnacle's lines have settled.
LOOK_HOURS_ET = ((8, 10), (14, 20))
WINDOW = timedelta(hours=14)            # bets starting within the next 14 hours
MIN_LEAD = timedelta(minutes=20)        # and at least 20 minutes from now
SPORTS = {"nba": "basketball_nba", "ncaab": "basketball_ncaab", "nfl": "americanfootball_nfl",
          "ncaaf": "americanfootball_ncaaf", "nhl": "icehockey_nhl", "epl": "soccer_epl",
          "ucl": "soccer_uefa_champs_league", "laliga": "soccer_spain_la_liga",
          "bundesliga": "soccer_germany_bundesliga", "seriea": "soccer_italy_serie_a"}
BOOKS = {"novig": "Novig", "polymarket_us": "Polymarket US", "kalshi": "Kalshi"}
LADDER_BOOKS = {"novig", "polymarket_us"}  # parlay ladders build tickets on these (Kalshi added Dec 29 for +EV only)
FEE = {"polymarket_us": 0.095, "kalshi": 0.07}   # taker fee coefficient x p(1-p); Novig has none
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


def in_band(am: int, bands) -> bool:
    return any(lo <= am <= hi for lo, hi in bands)


def candidates(games: list[dict], now: datetime, bands=SINGLE_BANDS, min_ev: float | None = None) -> list[dict]:
    min_ev = MIN_EV if min_ev is None else min_ev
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
                    if not in_band(am, bands):
                        continue
                    ev = fp * dec - 1
                    if ev < min_ev:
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


def look(api_key: str, now: datetime, sports: list[str] | None = None, bands=ALL_BANDS) -> tuple[list[dict], int | None]:
    """Every +EV main-line bet in the bands across sports. Skips sports with no games soon (event list is free)."""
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
        found += candidates(games or [], now, bands, min(MIN_EV, PARLAY_MIN_EV))
    return sorted(found, key=lambda c: (-c["fair"], -c["ev"])), left


def _best_combo(favs: list[dict], n: int, lo: float, hi: float) -> list[dict] | None:
    """The n legs (different games, one app) with the highest chance that all win, whose
    payout multiplied lands in [lo, hi]. Beam search: per leg count, keep the strongest
    partial ticket in each 1% payout bucket."""
    best = None
    for book in sorted({c["book"] for c in favs}):
        cs = [c for c in favs if c["book"] == book][:80]
        beam = [(0.0, 0.0, (), frozenset())]
        for _ in range(n):
            nxt = {}
            for lf, ld, idx, evs in beam:
                for j in range(idx[-1] + 1 if idx else 0, len(cs)):
                    c = cs[j]
                    if c["event_id"] in evs:
                        continue
                    nld = ld + math.log(c["dec"])
                    if nld > math.log(hi) + 1e-9:
                        continue
                    cand = (lf + math.log(c["fair"]), nld, idx + (j,), evs | {c["event_id"]})
                    key = round(nld / 0.01)
                    if key not in nxt or cand[0] > nxt[key][0]:
                        nxt[key] = cand
            beam = list(nxt.values())
        for lf, ld, idx, _ in beam:
            if len(idx) == n and math.log(lo) - 1e-9 <= ld and (best is None or lf > best[0]):
                best = (lf, [cs[j] for j in idx])
    return best[1] if best else None


def make_ticket(found: list[dict], legs: int = 2, target: tuple = None) -> dict | None:
    """Parlay ladders (Dec 21 rule): the strongest `legs` favourites from different games on one
    app whose parlay payout lands in `target` (default about 2x). "Strongest" = highest chance all
    win by Pinnacle's no-vig price. At a fixed payout that is also the best value, so no edge is
    required, but legs more than 3% worse than Pinnacle are skipped."""
    lo, hi = target or PARLAY_DEC
    favs = [c for c in found if in_band(c["price"], FAV_BANDS) and c["ev"] >= PARLAY_MIN_EV and c["book"] in LADDER_BOOKS]
    favs = sorted(favs, key=lambda c: -c["fair"])[:200]
    pick = _best_combo(favs, legs, lo, hi)
    if not pick:
        return None
    pick = sorted(pick, key=lambda c: c["start"])
    dec = round(math.prod(l["dec"] for l in pick), 4)
    fair = round(math.prod(l["fair"] for l in pick), 4)
    books = {l["book_name"] for l in pick}
    return {"legs": [dict(l, result=None) for l in pick], "label": " + ".join(l["label"] for l in pick),
            "game": " / ".join(l["game"] for l in pick), "start": pick[-1]["start"], "first_start": pick[0]["start"],
            "dec": dec, "price": to_american(dec), "fair": fair, "ev": round(fair * dec - 1, 4),
            "book_name": books.pop() if len(books) == 1 else " / ".join(sorted(books)),
            "rollable": _ts(pick[-1]["start"]) >= _ts(pick[0]["start"]) + ROLL_GAP}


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
    body, _ = _get(f"{ODDS}/sports/{sport_key}/scores", {"apiKey": api_key, "daysFrom": 3})   # the API's max
    return body or []


# ---------------- the climb ----------------

MODES = {"single": {"name": "Ladder", "bet": "near-even bet"},
         "parlay": {"name": "Parlay ladder", "bet": "2 strongest favourites, ~2x", "legs": 2, "target": PARLAY_DEC}}
# More parlay ladders (Dec 21): 3-6 legs, each either paying about 2x (heavier favourites) or
# "growing" like n legs of about -200 each (1.5x per leg, so 3.4x / 5.1x / 7.6x / 11.4x).
for _n in (3, 4, 5, 6):
    MODES[f"p{_n}_2x"] = {"name": f"{_n}-leg ladder (2x)", "bet": f"{_n} strongest favourites, ~2x",
                          "legs": _n, "target": PARLAY_DEC}
    _t = 1.5 ** _n
    MODES[f"p{_n}_grow"] = {"name": f"{_n}-leg ladder ({_t:.1f}x)", "bet": f"{_n} strongest favourites, ~{_t:.1f}x",
                            "legs": _n, "target": (round(0.88 * _t, 2), round(1.18 * _t, 2))}
GRADE_AFTER = timedelta(hours=2, minutes=15)


def current(state: dict) -> dict:
    att = state.setdefault("attempts", [])
    if not att or att[-1]["status"] != "climbing":
        att.append({"n": len(att) + 1, "started": None, "steps": [], "status": "climbing", "bank": START,
                    "peak": START, "goals": []})
    return att[-1]


def _grade(step: dict, api_key: str, now: datetime) -> tuple[str | None, float]:
    """(result, payout multiple) for a single bet or a 2-leg ticket; None while undecided."""
    legs = step.get("legs") or [step]
    cache: dict = {}
    for leg in legs:
        if leg.get("result") or now < _ts(leg["start"]) + GRADE_AFTER:
            continue
        if leg["sport_key"] not in cache:
            cache[leg["sport_key"]] = scores(api_key, leg["sport_key"])
        row = next((s for s in cache[leg["sport_key"]] if s["id"] == leg["event_id"]), None)
        leg["result"] = settle(leg, row)
    if "legs" not in step:
        r = step.get("result")
        step["result"] = None                       # set by the caller
        return r, (step["dec"] if r == "WIN" else 1.0 if r == "PUSH" else 0.0)
    rs = [l.get("result") for l in legs]
    if "LOSS" in rs:
        return "LOSS", 0.0
    if None in rs:
        return None, 0.0
    mult = 1.0
    for l in legs:
        if l["result"] == "WIN":
            mult *= l["dec"]
    return ("PUSH" if mult == 1.0 else "WIN"), round(mult, 4)


def lock_time(t: dict) -> datetime:
    """When a parlay ticket becomes final: 30 minutes before its first game."""
    first = min(_ts(l["start"]) for l in (t.get("legs") or [t]))
    return first - LOCK_BEFORE


def _maybe_swap(state: dict, step: dict, now: datetime, api_key, look_hours, mode, looker) -> bool:
    """Before a ticket locks, re-check hourly (in the look windows) and swap it for a stronger
    ticket at the same payout if the chance that all legs win is 0.5+ points higher."""
    from zoneinfo import ZoneInfo
    hour = now.astimezone(ZoneInfo("America/New_York")).hour
    if not any(h1 <= hour < h2 for h1, h2 in (look_hours or LOOK_HOURS_ET)):
        return False
    last = state.get("last_look")
    if last and now - _ts(last) < LOOK_EVERY:
        return False
    state["last_look"] = now.isoformat()
    found, left = (looker or (lambda n: look(api_key, n)))(now)
    state["credits_left"] = left
    favs = [c for c in found if in_band(c["price"], FAV_BANDS) and c["ev"] >= PARLAY_MIN_EV and c["book"] in LADDER_BOOKS]
    state["last_found"] = sorted(favs, key=lambda c: -c["fair"])[:15]
    c = make_ticket(found, MODES[mode]["legs"], MODES[mode]["target"])
    same = c and sorted(l["label"] + l["game"] for l in c["legs"]) == sorted(l["label"] + l["game"] for l in step["legs"])
    if c and not same and c["fair"] >= step["fair"] + SWAP_MIN_GAIN and lock_time(c) > now:
        old = {k: step[k] for k in ("label", "price", "fair")}
        keep = {k: step[k] for k in ("stake", "placed_at") if k in step}
        n = step.get("swaps", 0) + 1
        step.clear()
        step.update({**c, **keep, "to_win": round(keep["stake"] * c["dec"], 2), "result": None,
                     "lock_at": lock_time(c).isoformat(), "swaps": n, "swapped_at": now.isoformat(), "replaced": old})
        log.info("climb %s: swapped ticket (%.1f%% -> %.1f%%)", mode, old["fair"] * 100, c["fair"] * 100)
    return True


def run(state: dict, now: datetime, api_key: str | None, notify=None, look_hours=None,
        mode: str = "single", looker=None, flat: float | None = None) -> bool:
    """Grade the riding step if decided; otherwise place the next step. Returns True if changed.
    flat (Dec 29): a fixed stake per ticket instead of rolling the bank; nothing ever busts."""
    a = current(state)
    nm = MODES[mode]["name"]
    step = a["steps"][-1] if a["steps"] and a["steps"][-1]["result"] is None else None
    if step and mode != "single" and api_key and now < lock_time(step):
        return _maybe_swap(state, step, now, api_key, look_hours, mode, looker)
    if step:
        legs = step.get("legs") or [step]
        if not api_key or not any(now >= _ts(l["start"]) + GRADE_AFTER for l in legs if not l.get("result")):
            return False
        last = state.get("last_grade_try")
        if last and now - _ts(last) < timedelta(minutes=30):
            return False
        state["last_grade_try"] = now.isoformat()
        res, mult = _grade(step, api_key, now)
        if not res:
            return True
        step["result"], step["graded_at"] = res, now.isoformat()
        step["mult"] = mult
        if flat:
            step["pnl"] = round(step["stake"] * (mult - 1), 2) if res != "LOSS" else -step["stake"]
            if notify:
                notify(f"{nm} {res}", f"{step['label']}: {step['pnl']:+,.2f}")
            return True
        if res == "LOSS":
            a["bank"], a["status"], a["ended"] = 0.0, "busted", now.isoformat()
        else:
            a["bank"] = round(step["stake"] * mult, 2)
        a["peak"] = max(a["peak"], a["bank"])
        for g in GOALS:
            if a["bank"] >= g and g not in a["goals"]:
                a["goals"].append(g)
        if a["bank"] >= GOALS[-1]:
            a["status"], a["ended"] = "done", now.isoformat()
        if notify:
            notify(f"{nm} {res}: step {len(a['steps'])}", f"{step['label']} ({step['game']}). "
                   + (f"Climb #{a['n']} now at ${a['bank']:,.2f}." if a["status"] == "climbing"
                      else f"Climb #{a['n']} ended at step {len(a['steps'])}; peak ${a['peak']:,.2f}. New climb starts at $10."
                      if a["status"] == "busted" else f"Climb #{a['n']} hit ${a['bank']:,.0f}!"))
        return True
    # nothing riding: look for the next step
    if not api_key:
        return False
    from zoneinfo import ZoneInfo
    hour = now.astimezone(ZoneInfo("America/New_York")).hour
    if not any(h1 <= hour < h2 for h1, h2 in (look_hours or LOOK_HOURS_ET)):
        return False                            # outside the look windows (Eastern time)
    last = state.get("last_look")
    if last and now - _ts(last) < LOOK_EVERY:
        return False
    state["last_look"] = now.isoformat()
    found, left = (looker or (lambda n: look(api_key, n)))(now)
    state["credits_left"] = left
    if mode != "single":
        favs = [c for c in found if in_band(c["price"], FAV_BANDS) and c["ev"] >= PARLAY_MIN_EV and c["book"] in LADDER_BOOKS]
        state["last_found"] = sorted(favs, key=lambda c: -c["fair"])[:15]
        c = make_ticket(found, MODES[mode]["legs"], MODES[mode]["target"])
    else:
        single = [c for c in found if in_band(c["price"], SINGLE_BANDS) and c["ev"] >= MIN_EV]
        state["last_found"] = single[:15]
        c = single[0] if single else None
    if not c:
        log.info("climb (%s): nothing qualified right now", mode)
        return True
    stake = float(flat) if flat else a["bank"]
    a["started"] = a["started"] or now.isoformat()
    a["steps"].append({**c, "stake": stake, "to_win": round(stake * c["dec"], 2), "placed_at": now.isoformat(),
                       "result": None, "lock_at": lock_time(c).isoformat(), "swaps": 0})
    log.info("climb %s #%d step %d: $%.2f on %s (%+d, fair %.1f%%)", mode, a["n"], len(a["steps"]), stake,
             c["label"], c["price"], c["fair"] * 100)
    if notify:
        roll = ""
        if mode != "single":
            roll = (f" Parlay all legs on {c['book_name']}; its parlay price may differ a little from the "
                    f"two prices multiplied, so check it pays about {c['dec']:.2f}x.")
        notify(f"{nm} step {len(a['steps'])}: ${stake:,.2f}",
               f"{c['label']} ({c['game']}) on {c['book_name']} at {c['price']:+d}. "
               f"Pinnacle fair {c['fair']:.1%} ({c['ev']:+.1%}). Pays ${stake * c['dec']:,.2f}.{roll}")
    return True


def flat_record(state: dict, stake: float) -> dict:
    """Every ticket ever placed, scored at a flat stake (also the old rolling-climb tickets)."""
    tk = [s for a in state.get("attempts", []) for s in a["steps"]]
    done = [s for s in tk if s.get("result") in ("WIN", "LOSS", "PUSH")]
    def pnl(s):
        if s["result"] == "LOSS":
            return -stake
        m = s.get("mult") or (s["dec"] if s["result"] == "WIN" else 1.0)
        return round(stake * (m - 1), 2)
    profit = sum(pnl(s) for s in done)
    rows = [dict(s, flat_pnl=pnl(s)) for s in done]
    return {"stake": stake, "tickets": len(done), "w": sum(s["result"] == "WIN" for s in done),
            "l": sum(s["result"] == "LOSS" for s in done), "push": sum(s["result"] == "PUSH" for s in done),
            "profit": round(profit, 2), "roi": round(profit / (stake * len(done)), 4) if done else 0.0,
            "expected_w": round(sum(s["fair"] for s in done), 1),
            "riding": next((s for s in reversed(tk) if s.get("result") is None), None),
            "recent": list(reversed(rows))[:60]}


def site_data(state: dict, now: datetime, mode: str = "single", flat: float | None = None) -> dict:
    att = state.get("attempts", [])
    done = [a for a in att if a["status"] != "climbing"]
    steps = [s for a in att for s in a["steps"] if s["result"] in ("WIN", "LOSS")]
    return {"updated": now.isoformat(), "mode": mode, "start": START, "goals": GOALS, "min_ev": MIN_EV,
            "band": SINGLE_BANDS if mode == "single" else FAV_BANDS, "name": MODES[mode]["name"],
            "legs": MODES[mode].get("legs", 1), "target": MODES[mode].get("target"),
            "current": att[-1] if att and att[-1]["status"] == "climbing" else None,
            "history": list(reversed(done))[:50],
            "stats": {"climbs": len(done), "steps_graded": len(steps),
                      "step_wins": sum(s["result"] == "WIN" for s in steps),
                      "expected_wins": round(sum(s["fair"] for s in steps), 1),
                      "spent": START * sum(bool(a["steps"]) for a in att),
                      "reached": {f"${int(g):,}": sum(g in a["goals"] for a in att) for g in GOALS},
                      "best_peak": max([a["peak"] for a in att] or [START]),
                      "longest": max([sum(s["result"] == "WIN" for s in a["steps"]) for a in att] or [0])},
            "next_look": state.get("last_found", [])[:10],
            "flat": flat_record(state, flat) if flat else None}
