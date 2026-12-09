"""Parlay builder for pick'em apps (PrizePicks, Underdog).

A leg qualifies on price; matchup context is shown with it (see below).
Originally a leg needed two things to agree:
  1. Price: the sharp books' no-vig chance for that side, at that app's exact
     line, is at least 55% (the pick'em break-even is 54.2% for a 5-6 pick
     flex and 57.7% for a 2-pick power play).
  2. Context (sharp/matchup.py): at least 2 of 4 signals point the same way
     (last-10 hit rate, season hit rate, projection vs line, opponent
     defense) and nothing strongly against (cold streak, tough defense,
     minutes falling).
Tickets use one leg per game (legs from the same game move together, which
the payout doesn't account for) and one app per ticket, since lines differ by
app. Each ticket shows its chance to cash and expected return per $1 at the
app's standard payouts.

Every candidate leg is also logged with its signal score, so the record can
answer the real question: do legs with matchup/hit-rate support win more
often than the sharp price alone says?
"""
from __future__ import annotations

import itertools
import logging
from datetime import datetime

from . import ev, matchup

log = logging.getLogger(__name__)

APPS = {"prizepicks": "PrizePicks", "underdog": "Underdog"}     # one site tab each
MIN_FAIR = 0.535         # leg's sharp no-vig chance (tickets still need positive expected return)
LOG_FAIR = 0.53          # log legs from here for the record (even if not used)
MIN_SCORE = 2
# Standard payouts (multiplier of the entry) by number of legs, then by legs hit.
# Verify in your app: promos and some lines pay differently.
PAYOUTS = {   # from each app's help pages (PrizePicks updated Sept 18 2026; Underdog "Winnings and payouts")
    "prizepicks": {"power": {2: 3, 3: 6, 4: 10, 5: 20, 6: 37.5},
                   "flex": {3: {3: 3, 2: 1}, 4: {4: 6, 3: 1.5}, 5: {5: 10, 4: 2, 3: 0.4}, 6: {6: 25, 5: 2, 4: 0.4}}},
    "underdog": {"power": {2: 3.5, 3: 6.5, 4: 10, 5: 20, 6: 35},
                 "flex": {3: {3: 3.25, 2: 1.09}, 4: {4: 6, 3: 1.5}, 5: {5: 10, 4: 2.5}, 6: {6: 25, 5: 2.6, 4: 0.25}}},
}


def candidates(events: list[dict], novig: dict | None = None) -> list[dict]:
    """Every standard pick'em line with a sharp fair price of LOG_FAIR+ on one side."""
    out = []
    for e in events:
        start, game = e.get("commence_time"), f"{e.get('away_team')} @ {e.get('home_team')}"
        for (player, mk, line), books in ev.offers(e).items():
            apps = [a for a in APPS if (books.get(a) or {}).get("Over") is not None
                    and abs(books[a]["Over"] + 137) <= 3]
            if not apps:
                continue
            fo = ev.fair_over(books, ev.novig_fair(novig, player, mk, line, start), yes_no=mk in ev.YES_NO)
            if not fo:
                continue
            p_over, used = fo
            for side, p in (("Over", p_over), ("Under", 1 - p_over)):
                if p < LOG_FAIR:
                    continue
                for a in apps:
                    if side not in books[a]:
                        continue
                    out.append({"id": f"{e['id'][:10]}-{player}-{mk}-{line}-{side}-{a}",
                                "sport": e["sport"], "event_id": e["id"], "game": game, "start": start,
                                "player": player, "market": mk, "stat": ev.STAT_NAME[mk], "line": line,
                                "side": side, "app": a, "app_name": APPS[a], "fair_p": round(p, 4),
                                "books": [b for b, *_ in used]})
    return out


def add_context(legs: list[dict], logs: dict) -> None:
    dfn = {}
    for lg in legs:
        if lg["sport"] not in dfn:
            dfn[lg["sport"]] = matchup.defense(logs, lg["sport"])
        c = matchup.context(logs, lg, dfn[lg["sport"]])
        lg["ctx"] = c
        lg["score"] = c.get("score", 0)
        lg["against"] = c.get("against", [])
        lg["ctx_line"] = matchup.summary_line(c, lg)
        # Price decides. The season backtest (PARLAY_BT.md, 16,732 Kalshi props) found matchup and
        # hit-rate signals add nothing beyond the market price, so they're shown, not required.
        lg["strong"] = lg["fair_p"] >= MIN_FAIR


def _dist(ps: list[float]) -> list[float]:
    """P(exactly k legs hit), legs independent."""
    d = [1.0]
    for p in ps:
        n = [0.0] * (len(d) + 1)
        for k, q in enumerate(d):
            n[k] += q * (1 - p)
            n[k + 1] += q * p
        d = n
    return d


def ticket_ev(app: str, kind: str, ps: list[float]) -> tuple[float, float]:
    """(chance of any payout, expected return per $1 staked, minus the $1)."""
    n = len(ps)
    d = _dist(ps)
    if kind == "power":
        mult = PAYOUTS[app]["power"].get(n)
        return (d[n], d[n] * mult - 1) if mult else (0.0, -1.0)
    table = PAYOUTS[app]["flex"].get(n) or {}
    return (sum(d[k] for k, m in table.items() if m > 0), sum(d[k] * m for k, m in table.items()) - 1)


def build(legs: list[dict], max_pool: int = 12, min_ev: float = 0.0, all_legs: bool = False) -> list[dict]:
    """Best ticket per app and size: 2- and 3-pick power, 5- and 6-pick flex."""
    tickets = []
    for app in APPS:
        pool = sorted([l for l in legs if l["app"] == app and (l["strong"] or all_legs)],
                      key=lambda l: -(l["fair_p"] + 0.005 * l["score"]))
        # one leg per player/stat, best line first
        seen, uniq = set(), []
        for l in pool:
            if (l["player"], l["market"]) not in seen:
                seen.add((l["player"], l["market"]))
                uniq.append(l)
        uniq = uniq[:max_pool]
        for kind, n in (("power", 2), ("power", 3), ("flex", 5), ("flex", 6)):
            best = None
            for combo in itertools.combinations(uniq, n):
                if len({l["event_id"] for l in combo}) < n:      # one leg per game
                    continue
                hit, evv = ticket_ev(app, kind, [l["fair_p"] for l in combo])
                if best is None or evv > best[1]:
                    best = (combo, evv, hit)
            if best and best[1] > min_ev:
                combo, evv, hit = best
                tickets.append({"app": app, "app_name": APPS[app], "kind": kind, "n": n,
                                "legs": [l["id"] for l in combo], "ev": round(evv, 4), "cash_p": round(hit, 4),
                                "start": min(l["start"] for l in combo)})
    return sorted(tickets, key=lambda t: -t["ev"])


def _slim(l: dict) -> dict:
    c = l.get("ctx") or {}
    return {k: l[k] for k in ("id", "sport", "event_id", "game", "start", "player", "market", "stat", "line",
                              "side", "app", "app_name", "fair_p", "score", "against", "ctx_line", "strong")} | {
        "l10": c.get("l10"), "season": c.get("season"), "vs_opp": c.get("vs_opp"), "split": c.get("split"),
        "home": c.get("home"), "opp": c.get("opp"), "defense": c.get("defense"), "proj": c.get("proj"),
        "last": c.get("last"), "avg": c.get("avg"), "avg10": c.get("avg10"), "signals": c.get("signals")}


def record(state: dict, legs: list[dict], tickets: list[dict], now: datetime) -> list[dict]:
    """Log legs (first sighting) and tickets (one per app/kind/day). Returns new tickets."""
    have = {l["id"] for l in state.setdefault("legs", [])}
    for l in legs:
        if l["id"] not in have:
            state["legs"].append({**_slim(l), "found_at": now.isoformat(), "result": None, "actual": None})
            have.add(l["id"])
    by_id = {l["id"]: l for l in state["legs"]}
    day = now.date().isoformat()
    tk = state.setdefault("tickets", [])
    taken = {(t["app"], t["kind"], t["n"], t["day"]) for t in tk}
    new = []
    for t in tickets:
        if (t["app"], t["kind"], t["n"], day) in taken or not all(i in by_id for i in t["legs"]):
            continue
        t = {**t, "id": f"{day}-{t['app']}-{t['kind']}{t['n']}", "day": day, "made_at": now.isoformat(),
             "result": None, "payout": None}
        tk.append(t)
        new.append(t)
    return new


def grade(state: dict, box_fn, now: datetime) -> int:
    n = ev.grade(state.get("legs", []), box_fn, now)
    by_id = {l["id"]: l for l in state.get("legs", [])}
    for t in state.get("tickets", []):
        if t["result"] is not None:
            continue
        legs = [by_id.get(i) for i in t["legs"]]
        if any(l is None or l["result"] is None for l in legs):
            continue
        live = [l for l in legs if l["result"] in ("WIN", "LOSS")]   # void/push legs drop off
        k = sum(l["result"] == "WIN" for l in live)
        if t["kind"] == "power":
            mult = PAYOUTS[t["app"]]["power"].get(len(live))
            pay = (mult if k == len(live) else 0) if mult else 1.0
        else:
            table = PAYOUTS[t["app"]]["flex"].get(len(live))
            pay = table.get(k, 0) if table else 1.0
        t["payout"] = pay
        t["result"] = "WIN" if pay > 1 else ("PUSH" if pay == 1 else "LOSS")
        n += 1
    return n


def _rec(rows):
    done = [r for r in rows if r["result"] in ("WIN", "LOSS")]
    w = sum(r["result"] == "WIN" for r in done)
    return {"n": len(done), "w": w, "hit": round(w / len(done), 3) if done else None,
            "expected": round(sum(r["fair_p"] for r in done) / len(done), 3) if done else None,
            "pending": sum(r["result"] is None for r in rows)}


def near_miss(legs: list[dict]) -> list[dict]:
    """Best ticket per app even if it isn't +EV, for display only (never recorded or alerted)."""
    out = []
    for t in build(legs, min_ev=-1.0, all_legs=True):
        if not any(x["app"] == t["app"] for x in out):
            by_id = {l["id"]: l for l in legs}
            out.append(t | {"legs_full": [_slim(by_id[i]) for i in t["legs"]]})
    return out


def site_all(state: dict, now: datetime, near: list[dict] | None = None) -> dict:
    """{"prizepicks": {...}, "underdog": {...}}: one block per app tab."""
    return {"updated": now.isoformat(), **{a: site_data(state, now, near, app=a) for a in APPS}}


def site_data(state: dict, now: datetime, near: list[dict] | None = None, app: str | None = None) -> dict:
    if app:
        state = {"legs": [l for l in state.get("legs", []) if l["app"] == app],
                 "tickets": [t for t in state.get("tickets", []) if t["app"] == app]}
        near = [t for t in near or [] if t["app"] == app]
    legs = state.get("legs", [])
    by_id = {l["id"]: l for l in legs}
    future = lambda iso: datetime.fromisoformat(iso.replace("Z", "+00:00")) > now
    open_t = [t | {"legs_full": [by_id[i] for i in t["legs"] if i in by_id]}
              for t in state.get("tickets", []) if t["result"] is None and future(t["start"])]
    done_t = sorted([t | {"legs_full": [by_id[i] for i in t["legs"] if i in by_id]}
                     for t in state.get("tickets", []) if t["result"] is not None],
                    key=lambda t: t["start"], reverse=True)[:60]
    graded = [t for t in state.get("tickets", []) if t["result"] in ("WIN", "LOSS", "PUSH")]
    staked = len(graded)
    returned = sum(t["payout"] or 0 for t in graded)
    by_score = {}
    for s in range(5):
        by_score[str(s)] = _rec([l for l in legs if l.get("score") == s])
    pool = sorted([l for l in legs if l["result"] is None and future(l["start"]) and l["strong"]],
                  key=lambda l: (-l["fair_p"], -l["score"]))[:60]
    return {"updated": now.isoformat(), "open": open_t, "near": [] if open_t else (near or []), "recent": done_t, "pool": pool,
            "tickets": {"n": staked, "w": sum(t["result"] == "WIN" for t in graded),
                        "units": round(returned - staked, 2), "roi": round((returned - staked) / staked, 3) if staked else None},
            "legs_by_score": by_score,
            "legs_strong": _rec([l for l in legs if l["strong"]]),
            "legs_weak": _rec([l for l in legs if not l["strong"] and l["fair_p"] >= MIN_FAIR]),
            "rules": {"min_fair": MIN_FAIR, "min_score": MIN_SCORE, "payouts": PAYOUTS}}
