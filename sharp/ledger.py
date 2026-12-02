"""Every alert gets logged, then graded after the game.

Two scores per alert:
  * Result: flat $100 bet at the price when the alert fired.
  * CLV (closing line value): price at game start minus price at
    alert. Positive CLV over a big sample is the best evidence an
    alert source has real edge, much faster than waiting on W-L.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, timedelta

from . import api
from .markets import parse_time

log = logging.getLogger(__name__)


def find(ledger: list, sig: dict) -> dict | None:
    return next((e for e in ledger if e["condition_id"] == sig["condition_id"]
                 and e["outcome_index"] == sig["outcome_index"]), None)


def has_other_side(ledger: list, sig: dict) -> bool:
    """True if we already logged a pick on a different side of this market."""
    return any(e["condition_id"] == sig["condition_id"]
               and e["outcome_index"] != sig["outcome_index"] for e in ledger)


def has_same_game_line(ledger: list, sig: dict) -> bool:
    """True if we already picked a different line (e.g. +6.5 vs +7.5) of the
    same bet type on the same game. One pick per game per bet type."""
    m = sig["market"]
    mt = m.get("market_type", "moneyline")
    return any(e["url"] == m["url"] and e.get("market_type", "moneyline") == mt
               and e["condition_id"] != sig["condition_id"] for e in ledger)


def record_alert(ledger: list, sig: dict, fair: float | None, now: datetime) -> dict:
    """One graded bet per market side. A re-alert (more sharp money came in)
    updates the existing pick; the entry price stays at the FIRST alert."""
    e = find(ledger, sig)
    if e is None:
        return add_alert(ledger, sig, fair, now)
    e["sharp_usd"] = max(e["sharp_usd"], sig["sharp_usd"])
    e["n_wallets"] = max(e["n_wallets"], len(sig["wallets"]))
    e["updates"] = e.get("updates", 0) + 1
    if e.get("book_fair") is None:
        e["book_fair"] = fair
    return e


def dedupe(ledger: list) -> list:
    """Repair older ledgers: merge repeat alerts on the same side (keep the
    first one's price) and drop picks on the opposite side of a market that
    was already picked."""
    out: list = []
    for e in sorted(ledger, key=lambda x: x["alerted_at"]):
        same = next((x for x in out if x["condition_id"] == e["condition_id"]
                     and x["outcome_index"] == e["outcome_index"]), None)
        if same:
            same["sharp_usd"] = max(same["sharp_usd"], e["sharp_usd"])
            same["n_wallets"] = max(same["n_wallets"], e["n_wallets"])
            same["updates"] = same.get("updates", 0) + 1
            continue
        if any(x["condition_id"] == e["condition_id"] for x in out):
            continue
        out.append(e)
    return out


def add_alert(ledger: list, sig: dict, fair: float | None, now: datetime) -> dict:
    m = sig["market"]
    entry = {
        "id": f"{sig['condition_id'][:10]}-{sig['outcome_index']}-{int(now.timestamp())}",
        "alerted_at": now.isoformat(),
        "kind": sig["kind"],
        "sport": m["sport"],
        "event_title": m["event_title"],
        "question": m["question"],
        "url": m["url"],
        "condition_id": sig["condition_id"],
        "outcome_index": sig["outcome_index"],
        "outcome": sig["outcome"],
        "market_type": m.get("market_type", "moneyline"),
        "entry_price": sig["price"],
        "book_fair": fair,
        "sharp_usd": sig["sharp_usd"],
        "n_wallets": len(sig["wallets"]),
        "n_people": sig.get("people", len(sig["wallets"])),
        "game_start": m["game_start"],
        "close_price": sig["price"],
        "result": None,
        "pnl_100": None,
        "clv": None,
    }
    ledger.append(entry)
    return entry


def apply_grade(entry: dict) -> None:
    """Grade A/B once, at the first alert (see sharp/grades.py)."""
    if entry.get("grade"):
        return
    from .grades import pregame
    entry["grade"], entry["grade_why"] = pregame(entry)


def update_closing_prices(ledger: list, markets: dict, now: datetime) -> None:
    """While a game hasn't started, keep refreshing its last price."""
    for e in ledger:
        if e["result"] is not None:
            continue
        start = parse_time(e["game_start"])
        m = markets.get(e["condition_id"])
        if m and start and now < start and e["outcome_index"] < len(m["prices"]):
            e["close_price"] = m["prices"][e["outcome_index"]]


def lock_picks(ledger: list, markets: dict, still_in: set, now: datetime,
               minutes: int = 15, fair_margin: float = 0.02) -> list[dict]:
    """Final call shortly before the game. Each open pick gets a locked price
    and a verdict:
      PLAY  - Elite money is still in, and Polymarket isn't priced above the
              sportsbooks' fair price
      PASS  - the Elite money left, or Polymarket is pricier than the books'
              no-vig fair price by more than fair_margin
    A price that moved toward the Elite side is NOT a reason to pass: in the
    first week those "ran" picks went 7-2 with +4.3c CLV. The market moving
    their way is confirmation, not a warning.
    The locked record (PLAY picks at the lock price) is the honest number a
    follower could actually have gotten."""
    newly = []
    for e in ledger:
        if e["result"] is not None or e.get("lock"):
            continue
        start = parse_time(e["game_start"])
        if not start or now < start - timedelta(minutes=minutes):
            continue
        m = markets.get(e["condition_id"])
        live = m is not None and now < start and e["outcome_index"] < len(m["prices"])
        price = m["prices"][e["outcome_index"]] if live else e["close_price"]
        key = f"{e['condition_id']}:{e['outcome_index']}"
        fair = e.get("book_fair")
        if key not in still_in:
            verdict, reason = "PASS", "Elite money left"
        elif fair and price > fair + fair_margin:
            verdict, reason = "PASS", f"Polymarket {round((price - fair) * 100)}¢ above books' fair price"
        else:
            moved = price - e["entry_price"]
            verdict = "PLAY"
            reason = ("Elite still in; market moved their way" if moved > 0.005
                      else "Elite still in")
        e["lock"] = {"at": now.isoformat(), "price": price, "verdict": verdict,
                     "reason": reason, "late": not live, "rule": 2}
        newly.append(e)
    return newly


def grade_results(ledger: list, now: datetime) -> int:
    pending = [e for e in ledger if e["result"] is None
               and (parse_time(e["game_start"]) or now) < now - timedelta(hours=3)]
    if not pending:
        return 0
    try:
        closed = api.markets_by_condition(list({e["condition_id"] for e in pending}), closed=True)
    except Exception as ex:
        log.error("result lookup failed: %s", ex)
        return 0
    by_cid = {m.get("conditionId"): m for m in closed}
    graded = 0
    for e in pending:
        m = by_cid.get(e["condition_id"])
        if not m:
            continue
        prices = [float(p) for p in api.parse_json_list(m.get("outcomePrices"))]
        if e["outcome_index"] >= len(prices):
            continue
        p = prices[e["outcome_index"]]
        if p >= 0.99:
            e["result"], e["pnl_100"] = "WIN", round(100 * (1 - e["entry_price"]) / e["entry_price"], 2)
        elif p <= 0.01:
            e["result"], e["pnl_100"] = "LOSS", -100.0
        else:
            e["result"], e["pnl_100"] = "VOID", 0.0
        e["clv"] = round(e["close_price"] - e["entry_price"], 4)
        lk = e.get("lock")
        if lk and lk["verdict"] == "PLAY" and e["result"] in ("WIN", "LOSS"):
            lp = lk["price"]
            lk["pnl_100"] = round(100 * (1 - lp) / lp, 2) if e["result"] == "WIN" else -100.0
        graded += 1
    return graded


def summary(rows: list) -> dict:
    done = [r for r in rows if r["result"] in ("WIN", "LOSS")]
    n = len(done)
    w = sum(r["result"] == "WIN" for r in done)
    pnl = sum(r["pnl_100"] for r in done)
    clvs = [r["clv"] for r in rows if r["clv"] is not None]
    return {
        "n": n, "w": w, "l": n - w,
        "units": round(pnl / 100, 2),
        "roi": round(pnl / (100 * n), 4) if n else 0.0,
        "avg_clv": round(sum(clvs) / len(clvs), 4) if clvs else 0.0,
        "beat_close": round(sum(c > 0 for c in clvs) / len(clvs), 3) if clvs else 0.0,
        "pending": sum(r["result"] is None for r in rows),
    }


def summary_locked(rows: list) -> dict:
    """Record of PLAY verdicts at the lock price, plus how the passes did."""
    played = [r for r in rows if (r.get("lock") or {}).get("verdict") == "PLAY"
              and r["result"] in ("WIN", "LOSS")]
    passed = [r for r in rows if (r.get("lock") or {}).get("verdict") == "PASS"
              and r["result"] in ("WIN", "LOSS")]
    n = len(played)
    w = sum(r["result"] == "WIN" for r in played)
    pnl = sum(r["lock"].get("pnl_100", 0) for r in played)
    return {"n": n, "w": w, "l": n - w, "units": round(pnl / 100, 2),
            "roi": round(pnl / (100 * n), 4) if n else 0.0,
            "pending": sum(1 for r in rows if (r.get("lock") or {}).get("verdict") == "PLAY"
                           and r["result"] is None),
            "passed": len(passed), "passed_w": sum(r["result"] == "WIN" for r in passed)}


def render_record(ledger: list, now: datetime) -> str:
    def row(label, s):
        return (f"| {label} | {s['w']}-{s['l']} | {s['units']:+.2f}u | {s['roi']:+.1%} "
                f"| {s['avg_clv'] * 100:+.1f}¢ | {s['beat_close']:.0%} | {s['pending']} |")

    head = ("| | Record | Units ($100 = 1u) | ROI | Avg CLV | Beat close | Pending |\n"
            "|---|---|---|---|---|---|---|")
    lines = ["# Sharp Tracker: graded record", "",
             f"Updated {now.strftime('%Y-%m-%d %H:%M UTC')}. Every alert is logged at the price when "
             "it fired and graded automatically, losses included. CLV = price at game start minus "
             "alert price; consistently positive CLV is the strongest sign of real edge.", "",
             "## Overall", head, row("All alerts", summary(ledger))]
    for title, keyf in (("By signal", "kind"), ("By sport", "sport")):
        groups = defaultdict(list)
        for e in ledger:
            groups[e[keyf]].append(e)
        lines += ["", f"## {title}", head]
        lines += [row(k.upper(), summary(v)) for k, v in sorted(groups.items())]
    lines += ["", "## Last 50 alerts",
              "| Alerted (UTC) | Sport | Pick | Entry | Close | Books fair | Sharps | Result |",
              "|---|---|---|---|---|---|---|---|"]
    for e in sorted(ledger, key=lambda x: x["alerted_at"], reverse=True)[:50]:
        fair = f"{e['book_fair']:.0%}" if e.get("book_fair") else "–"
        res = e["result"] or "pending"
        if e["pnl_100"] is not None:
            res += f" ({e['pnl_100']:+.0f})"
        lines.append(f"| {e['alerted_at'][:16].replace('T', ' ')} | {e['sport'].upper()} | "
                     f"[{e['outcome']}: {e['event_title']}]({e['url']}) | {e['entry_price']:.2f} | "
                     f"{e['close_price']:.2f} | {fair} | {e['n_wallets']} / ${e['sharp_usd']:,.0f} | {res} |")
    return "\n".join(lines) + "\n"
