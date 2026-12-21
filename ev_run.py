"""+EV props scan. Run by .github/workflows/ev.yml.

  python ev_run.py            fetch props, find +EV picks, grade, update site
  python ev_run.py --grade    grade finished picks + update form logs only (no odds credits)
"""
from __future__ import annotations

import argparse
import json
import logging
import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from pathlib import Path

import yaml

from sharp import espn, ev, firstbasket, ladder, notify, parlay, scorers, sgp

ROOT = Path(__file__).parent
log = logging.getLogger("ev")


def load(name, default):
    p = ROOT / "state" / name
    return json.loads(p.read_text()) if p.exists() else default


def save(name, data):
    (ROOT / "state" / name).write_text(json.dumps(data, indent=1, sort_keys=True))


# Central-time windows; each runs once per day (the main scan calls us every ~10 min)
SLOTS = [("grade", 4, 0, 9, 59), ("soccer", 5, 30, 9, 59), ("morning", 10, 30, 12, 59), ("pretip", 16, 10, 17, 59), ("closing", 18, 25, 19, 59)]


def due_slot(now: datetime, cfg: dict, meta: dict) -> str | None:
    ct = now.astimezone(ZoneInfo("America/Chicago"))
    mins = ct.hour * 60 + ct.minute
    done = meta.get("slots_done", {})
    for name, h1, m1, h2, m2 in cfg.get("slots") and [tuple(x) for x in cfg["slots"]] or SLOTS:
        if name == "closing" and not cfg.get("closing", True):
            continue                            # closing-line check paused (config ev.closing)
        if h1 * 60 + m1 <= mins <= h2 * 60 + m2 and done.get(name) != ct.date().isoformat():
            return name
    return None


def alert(new: list[dict], cfg: dict) -> None:
    """Phone alert (ntfy) for each new Grade A pick."""
    if not os.environ.get("NTFY_TOPIC") or not cfg.get("alerts", True):
        return
    for e in new:
        if e.get("grade") != "A":
            continue
        if e["kind"] == "dfs":
            px = f"{e['app_name']} standard pick"
        else:
            dec = 1 + (e["price"] / 100 if e["price"] > 0 else 100 / -e["price"])
            px = f"{e['app_name']} {e['price']:+d} ({dec:.2f}x)"
        title = f"A pick: {e['player']} {e['side']} {e['line']:g} {e['stat']}"
        start = datetime.fromisoformat(e["start"].replace("Z", "+00:00"))
        body = f"{px} | fair {e['fair_p']:.0%} | {e['game']}, {start.strftime('%H:%M')} UTC\n\n{ev.write_up(e)}"
        notify.send(["ntfy"], title, body, "https://sharpersharp.com/#ev")
        e["alerted"] = True


def parlay_alert(new: list[dict], state: dict, cfg: dict) -> None:
    """One phone alert per new parlay ticket worth 10%+ expected return."""
    if not os.environ.get("NTFY_TOPIC") or not cfg.get("alerts", True):
        return
    by_id = {l["id"]: l for l in state.get("legs", [])}
    for t in new:
        if t["ev"] < 0.10:
            continue
        legs = [by_id[i] for i in t["legs"] if i in by_id]
        lines = [f"{l['player']} {l['side']} {l['line']:g} {l['stat']} ({l['fair_p']:.0%}; {l['ctx_line']})" for l in legs]
        kind = "Power" if t["kind"] == "power" else "Flex"
        title = f"{t['app_name']} parlay: {t['n']}-pick {kind} (+{t['ev']:.0%} exp.)"
        body = f"Cashes ~{t['cash_p']:.0%} of the time\n\n" + "\n".join(lines)
        notify.send(["ntfy"], title, body, "https://sharpersharp.com/#" + ("parlay" if t["app"] == "prizepicks" else "udparlay"))
        t["alerted"] = True


def first_basket_model(state: dict, now: datetime):
    """Update the season's game openings from ESPN and fit the first basket model."""
    games = load("fb_games.json", {})
    added = firstbasket.collect(games, now, days=4 if games else None)
    (ROOT / "state" / "fb_games.json").write_text(json.dumps(games, separators=(",", ":"), sort_keys=True))
    if len(games) < 60:
        log.info("first basket model: only %d games, not used yet", len(games))
        return None
    bt = load("fb_backtest.json", {}) or {}
    m = firstbasket.Model(list(games.values()), bt.get("k_shrink", 10))
    state["fb_model"] = {"games": len(games), "added": added, "q": round(m.q, 4), "bench": round(m.bench, 4),
                         "fit_at": now.isoformat()}
    log.info("first basket model: %d games (+%d), tip-winner scores first %.1f%%", len(games), added, 100 * m.q)
    return lambda ev_, players: firstbasket.for_event(m, ev_.get("home_team", ""), ev_.get("away_team", ""), players)


def run_sgp(events: list, logs: dict, now: datetime) -> None:
    """Novig same-game parlay checker (NFL QB + receiver). Website only, never bets."""
    book = load("sgp.json", [])
    picks, board, corr = sgp.scan(events, logs, now)
    new = sgp.record(book, picks, now)
    log.info("sgp: %d new picks", len(new))
    save("sgp.json", book)
    save("sgp_meta.json", {"scanned_at": now.isoformat(), "board": board, "correlations": corr})
    (ROOT / "docs" / "sgp.json").write_text(json.dumps(sgp.site_data(book, board, corr, now, now.isoformat()), indent=1))


def grade_sgp(now: datetime) -> None:
    try:
        book = load("sgp.json", [])
        if not book:
            return
        n = sgp.grade(book, espn.actual, now)
        meta = load("sgp_meta.json", {})
        if n:
            save("sgp.json", book)
            log.info("sgp: graded %d", n)
        (ROOT / "docs" / "sgp.json").write_text(json.dumps(sgp.site_data(
            book, meta.get("board") or [], meta.get("correlations") or {}, now, meta.get("scanned_at")), indent=1))
    except Exception:
        log.exception("sgp grading failed")


def run_scorers(cfg: dict, now: datetime, key: str | None, scan: bool, only: list | None = None) -> None:
    """First TD / anytime TD / first basket: grade, scan (if due), write docs/scorers.json.
    Website only; never alerts, never bets. A failure here never stops the props scan."""
    sc = cfg.get("scorers") or {}
    if sc.get("enabled") is False:
        return
    if "my_books" in sc:
        scorers.MY_BOOKS = set(sc["my_books"] or [])
    try:
        book = load("scorers.json", [])
        state = load("scorers_meta.json", {})
        log.info("scorers: graded %d", scorers.grade(book, now))
        boards = state.setdefault("boards", {})
        state["fb_backtest"] = load("fb_backtest.json", None)
        sports = [sp for sp in (sc.get("sports") or list(scorers.SPORTS)) if not only or sp in only]
        for sport in sports if scan else []:
            try:
                events, info = scorers.fetch(sport, key, now, sc.get("hours_ahead", cfg.get("hours_ahead", 14)),
                                             cfg.get("reserve_credits", 300), cfg.get("max_events", 20))
            except ev.Budget as e:
                log.error("odds api refused (scorers): %s", e)
                break
            model_fn = first_basket_model(state, now) if sport == "nba" and sc.get("first_basket_model", True) else None
            w = sc.get("model_weight", scorers.MODEL_WEIGHT)
            imp = (state.get("fb_backtest") or {}).get("improvement")
            if sport == "nba" and (imp is None or imp < 0.01):
                w = 0.0          # model hasn't shown it predicts better than an even split: show it, don't use it
            state["fb_weight"] = w if sport == "nba" else state.get("fb_weight")
            picks, board = scorers.analyze(events, model_fn, w)
            new = scorers.record(book, picks, board, now)
            # A later scan after kickoff finds nothing and used to wipe the morning board
            # (soccer tab went blank by noon). Keep today's earlier games the new scan didn't return.
            seen = {g.get("event_id") for g in board}
            cutoff = (now - timedelta(hours=4)).isoformat()
            board = board + [g for g in boards.get(sport) or []
                             if g.get("event_id") not in seen and (g.get("start") or "").replace("Z", "+00:00") >= cutoff]
            boards[sport] = board
            state.setdefault("scanned_at", {})[sport] = now.isoformat()
            state["credits_remaining"] = info["remaining"]
            log.info("scorers %s: %d games, %d value bets, %d new; %s credits left",
                     sport, info["events"], len(picks), len(new), info["remaining"])
        save("scorers.json", book)
        save("scorers_meta.json", state)
        meta = {k: v for k, v in state.items() if k != "boards"}
        (ROOT / "docs" / "scorers.json").write_text(json.dumps(scorers.site_data(book, boards, now, meta), indent=1))
    except Exception:
        log.exception("scorers failed")


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--grade", action="store_true")
    ap.add_argument("--auto", action="store_true",
                    help="called every 10 min by the main scan: run whichever daily slot is due, once")
    ap.add_argument("--closing", action="store_true",
                    help="near tip-off: re-check only games with open picks (line movement), no alt lines")
    ap.add_argument("--scorers", action="store_true", help="scorer tabs only (anytime TD / goal, first TD / basket)")
    args = ap.parse_args()
    cfg = (yaml.safe_load((ROOT / "config.yaml").read_text()) or {}).get("ev", {})
    now = datetime.now(timezone.utc)
    if args.scorers:
        run_scorers(cfg, now, os.environ.get("ODDS_API_KEY"), scan=True)
        return
    if args.auto:
        slot = due_slot(now, cfg, load("ev_meta.json", {}))
        if not slot:
            log.info("no props slot due")
            return
        log.info("props slot due: %s", slot)
        # Claim the slot before doing anything, so a run that gets cut off can't be repeated
        # every 10 minutes (Dec 10: the pre-tip slot ran ~5 times, ~2,000 credits).
        meta = load("ev_meta.json", {})
        today = now.astimezone(ZoneInfo("America/Chicago")).date().isoformat()
        meta.setdefault("slots_done", {})[slot] = today
        cd = meta.get("credit_day") or {}
        if cd.get("date") != today:
            cd = meta["credit_day"] = {"date": today, "start": meta.get("credits_remaining")}
        save("ev_meta.json", meta)
        used = (cd.get("start") or 0) - (meta.get("credits_remaining") or 0)
        if slot != "grade" and cd.get("start") and used >= cfg.get("daily_credit_cap", 1000):
            log.warning("daily credit cap reached (%d used today): skipping the %s slot", used, slot)
            return
        if slot == "soccer":            # early kickoffs (Europe): soccer scorers only, before the morning props slot
            run_scorers(cfg, now, os.environ.get("ODDS_API_KEY"), scan=True, only=sorted(scorers.SOCCER))
            meta = load("ev_meta.json", {})
            meta.setdefault("slots_done", {})[slot] = now.astimezone(ZoneInfo("America/Chicago")).date().isoformat()
            save("ev_meta.json", meta)
            return
        args.grade = slot == "grade"
        args.closing = slot == "closing"
    book = load("ev.json", [])
    logs = load("ev_logs.json", {})
    meta = load("ev_meta.json", {})

    # players' recent form from ESPN box scores (first run backfills)
    if logs.get("_v") != espn.LOGS_VERSION:          # rows need team/opp/home: rebuild the season
        logs = {"_v": espn.LOGS_VERSION}
    for sport in cfg.get("sports", ["nba", "nfl"]):
        days = 2 if logs.get(sport) else cfg.get("backfill_days", {}).get(sport, 21)
        log.info("%s: %d new games in form logs", sport, espn.update_logs(logs, sport, days, now))

    n = ev.grade(book, espn.actual)
    log.info("graded %d picks", n)
    grade_sgp(now)
    pstate = load("parlays.json", {})
    log.info("parlays: graded %d legs/tickets", parlay.grade(pstate, espn.actual, now))
    plegs = []

    key = os.environ.get("ODDS_API_KEY")
    novig = ev.novig_book() if not args.grade and key else {}
    kalshi = ev.kalshi_book() if not args.grade and key else {}
    pmus = ev.pmus_book(cfg.get("sports", ["nba", "nfl"]), now) if not args.grade and key else {}
    log.info("order books: novig %d props, kalshi %d props", len(novig), len(kalshi))
    ratios = ladder.dispersion(logs)
    meta["dispersion"] = ratios
    ladders_all = []
    if not args.grade and key:
        for sport in cfg.get("sports", ["nba", "nfl"]):
            try:
                only = {e["event_id"] for e in book if e["result"] is None and e["sport"] == sport} if args.closing else None
                if only is not None and not only:
                    continue
                events, info = ev.fetch(sport, key, now, cfg.get("hours_ahead", 14),
                                        cfg.get("reserve_credits", 300), cfg.get("max_events", 20),
                                        only=only, alt=not args.closing and cfg.get("ladders", True))
            except ev.Budget as e:
                log.error("odds api refused: %s", e)
                break
            meta["credits_remaining"] = info["remaining"]
            meta.setdefault("scans", []).append({"at": now.isoformat(), "sport": sport, **info})
            meta["scans"] = meta["scans"][-200:]
            found = ev.find(events, now, novig, kalshi, pmus)
            if sport == "nfl" and not args.closing and (cfg.get("sgp") or {}).get("enabled", True):
                try:
                    run_sgp(events, logs, now)
                except Exception:
                    log.exception("same-game parlay checker failed (props scan unaffected)")
            if not args.closing and cfg.get("parlays", True):
                try:
                    plegs += parlay.candidates(events, novig)
                except Exception as ex:
                    log.warning("parlay candidates: %s", ex)
            lads, rung_picks = ladder.build(events, kalshi, novig, ratios, pmus) if cfg.get("ladders", True) else ([], [])
            ladders_all.extend(lads)
            found += rung_picks
            have = {e["id"] for e in book}
            found = ev.pmus_verify([f for f in found if f["id"] not in have])
            ok = {f["id"] for f in found} | have
            for l in lads:                       # thin Polymarket US rungs: not a buy
                for r in l["rungs"]:
                    q = r.get("pmus")
                    if q and q.get("buy") and f"{l['game']}" and not any(
                            i.endswith(f"-{l['market']}-{r['line']}-Over-pmus-rung") and l["player"] in i for i in ok):
                        q["buy"], q["thin"] = False, True
            lads[:] = [l for l in lads if any((r.get(a) or {}).get("buy") for r in l["rungs"]
                                               for a in ("kalshi", "novig", "pmus"))]
            new = ev.record(book, found, events, now, stats_fn=lambda pk: espn.form(logs, pk), novig=novig)
            alert(new, cfg)
            log.info("%s: %d games, %d +EV legs, %d new; %s credits left",
                     sport, info["events"], len(found), len(new), info["remaining"])

    try:
        if plegs:
            parlay.add_context(plegs, logs)
            tickets = parlay.build(plegs)
            new_t = parlay.record(pstate, plegs, tickets, now)
            log.info("parlays: %d candidate legs (%d strong), %d tickets, %d new",
                     len(plegs), sum(l["strong"] for l in plegs), len(tickets), len(new_t))
            parlay_alert(new_t, pstate, cfg)
        if cfg.get("parlays", True):
            near = parlay.near_miss(plegs) if plegs else []
            save("parlays.json", pstate)
            (ROOT / "docs" / "parlay.json").write_text(json.dumps(parlay.site_all(pstate, now, near), indent=1))
    except Exception:
        log.exception("parlay builder failed (props scan unaffected)")

    run_scorers(cfg, now, key, scan=not args.grade and not args.closing and bool(key))

    if args.auto:
        meta.setdefault("slots_done", {})[slot] = now.astimezone(ZoneInfo("America/Chicago")).date().isoformat()
    for e in book:
        e["why"] = ev.write_up(e)
    save("ev.json", book)
    save("ev_logs.json", logs)
    save("ev_meta.json", meta)
    if ladders_all or not cfg.get("ladders", True):
        meta["ladders"] = sorted(ladders_all, key=lambda l: -l["best_ev"])[:40]
        save("ev_meta.json", meta)
    (ROOT / "docs" / "ev.json").write_text(json.dumps(ev.site_data(book, now, meta, meta.get("ladders")), indent=1))


if __name__ == "__main__":
    main()
