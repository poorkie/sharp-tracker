"""+EV on my exchanges (Dec 29): Novig, Polymarket US and Kalshi main lines that beat
Pinnacle's no-vig price. PRACTICE: every edge of MIN_EV or more is logged as a $100 flat
bet (one per game + market + side) and graded from the Odds API scores feed.

Detection uses the shared main-line look (climb.look): moneylines, spreads and totals for
every sport with games in the next 14 hours, ~6 credits per sport per look. It looks every
LOOK_EVERY minutes (config xev.look_minutes) and stops when credits drop below the reserve.
Prices are the odds feed's, so they can be a few minutes old: check the app before betting.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from . import climb

log = logging.getLogger(__name__)

MIN_EV = 0.02                    # +2% vs Pinnacle's no-vig price, after the app's fee
ALERT_EV = 0.03                  # phone alert at +3% or more
BAND = (-300, 300)               # skip huge favourites and long shots (thin, noisy prices)
STAKE = 100.0
MAX_ALERTS_PER_DAY = 8


def _ts(iso: str) -> datetime:
    return climb._ts(iso)


def side_key(c: dict) -> tuple:
    """One bet per game + market + side: Celtics -3.5 and Celtics -4.5 are the same bet."""
    return (c["event_id"], c["market"], c["name"])


def pick(found: list[dict], now: datetime, min_ev: float = MIN_EV) -> list[dict]:
    """Best-priced edge per game + market + side, best edge first."""
    best: dict = {}
    for c in found:
        if c["ev"] < min_ev or not BAND[0] <= c["price"] <= BAND[1]:
            continue
        if _ts(c["start"]) < now + climb.MIN_LEAD:
            continue
        k = side_key(c)
        if k not in best or c["ev"] > best[k]["ev"]:
            best[k] = c
    return sorted(best.values(), key=lambda c: -c["ev"])


def record(book: list, picks: list[dict], now: datetime, stake: float = STAKE) -> list[dict]:
    have = {tuple(e["side"]) for e in book}
    new = []
    for c in picks:
        k = side_key(c)
        if k in have:
            continue
        e = {**c, "side": list(k), "stake": stake, "found_at": now.isoformat(), "result": None, "pnl": None,
             "id": f"{c['event_id']}|{c['market']}|{c['name']}|{c.get('point')}|{c['book']}"}
        book.append(e)
        have.add(k)
        new.append(e)
    return new


def grade(book: list, api_key: str | None, now: datetime) -> int:
    """Settle finished bets with the scores feed (2 credits per sport, max once per 30 min)."""
    if not api_key:
        return 0
    due = [e for e in book if e["result"] is None and now >= _ts(e["start"]) + climb.GRADE_AFTER]
    cache: dict = {}
    n = 0
    for e in due:
        sk = e["sport_key"]
        if sk not in cache:
            try:
                cache[sk] = climb.scores(api_key, sk)
            except Exception as ex:
                log.warning("xev scores %s: %s", sk, ex)
                cache[sk] = []
        row = next((s for s in cache[sk] if s["id"] == e["event_id"]), None)
        res = climb.settle(e, row)
        if res is None:
            if now > _ts(e["start"]) + timedelta(days=3):
                e["result"], e["pnl"] = "VOID", 0.0        # fell out of the scores window
                n += 1
            continue
        e["result"] = res
        e["pnl"] = round(e["stake"] * (e["dec"] - 1), 2) if res == "WIN" else (0.0 if res == "PUSH" else -e["stake"])
        e["graded_at"] = now.isoformat()
        n += 1
    return n


def summary(rows: list[dict]) -> dict:
    done = [e for e in rows if e.get("result") in ("WIN", "LOSS", "PUSH")]
    staked = sum(e["stake"] for e in done if e["result"] != "PUSH")
    pnl = sum(e["pnl"] for e in done)
    return {"n": len(done), "w": sum(e["result"] == "WIN" for e in done), "l": sum(e["result"] == "LOSS" for e in done),
            "push": sum(e["result"] == "PUSH" for e in done), "profit": round(pnl, 2),
            "roi": round(pnl / staked, 4) if staked else 0.0, "expected_w": round(sum(e["fair"] for e in done), 1),
            "avg_ev": round(sum(e["ev"] for e in done) / len(done), 4) if done else 0.0,
            "pending": sum(1 for e in rows if e.get("result") is None)}


def site_data(book: list, state: dict, now: datetime) -> dict:
    group = lambda key: {k: summary([e for e in book if key(e) == k]) for k in sorted({key(e) for e in book})}
    band = lambda e: "+2-3%" if e["ev"] < 0.03 else "+3-5%" if e["ev"] < 0.05 else "+5% or more"
    pband = lambda e: ("1 Favorite (-101 or shorter)" if e["price"] < 0 else "2 +100 to +149" if e["price"] < 150
                       else "3 +150 to +249" if e["price"] < 250 else "4 +250 or longer")
    return {"updated": now.isoformat(), "last_look": state.get("last_look"), "min_ev": MIN_EV, "stake": STAKE,
            "record": summary(book), "by_book": group(lambda e: e["book_name"]),
            "by_sport": group(lambda e: e["sport_key"]), "by_market": group(lambda e: e["market"]),
            "by_edge": group(band), "by_price": group(pband),
            "open": sorted([e for e in book if e["result"] is None and e["start"] > now.isoformat()], key=lambda e: -e["ev"]),
            "now": state.get("now") or [],
            "recent": sorted([e for e in book if e.get("result")], key=lambda e: e["start"], reverse=True)[:80]}


def alert_text(e: dict) -> tuple[str, str]:
    am = f"{e['price']:+d}"
    return (f"+EV {e['ev']:+.1%}: {e['label']} on {e['book_name']} {am}",
            f"{e['game']} · starts {_ts(e['start']).astimezone(timezone(timedelta(hours=-6))).strftime('%a %-I:%M %p')} CT. "
            f"Pinnacle fair {e['fair']:.1%}. Check the app's price first.")
