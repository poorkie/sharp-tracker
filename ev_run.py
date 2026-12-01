"""+EV props scan. Run by .github/workflows/ev.yml.

  python ev_run.py            fetch props, find +EV picks, grade, update site
  python ev_run.py --grade    grade finished picks + update form logs only (no odds credits)
"""
from __future__ import annotations

import argparse
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import yaml

from sharp import espn, ev, notify

ROOT = Path(__file__).parent
log = logging.getLogger("ev")


def load(name, default):
    p = ROOT / "state" / name
    return json.loads(p.read_text()) if p.exists() else default


def save(name, data):
    (ROOT / "state" / name).write_text(json.dumps(data, indent=1, sort_keys=True))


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


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--grade", action="store_true")
    args = ap.parse_args()
    cfg = (yaml.safe_load((ROOT / "config.yaml").read_text()) or {}).get("ev", {})
    now = datetime.now(timezone.utc)
    book = load("ev.json", [])
    logs = load("ev_logs.json", {})
    meta = load("ev_meta.json", {})

    # players' recent form from ESPN box scores (first run backfills)
    for sport in cfg.get("sports", ["nba", "nfl"]):
        days = 2 if logs.get(sport) else cfg.get("backfill_days", {}).get(sport, 21)
        log.info("%s: %d new games in form logs", sport, espn.update_logs(logs, sport, days, now))

    n = ev.grade(book, espn.actual)
    log.info("graded %d picks", n)

    key = os.environ.get("ODDS_API_KEY")
    novig = ev.novig_book() if not args.grade and key else {}
    kalshi = ev.kalshi_book() if not args.grade and key else {}
    log.info("order books: novig %d props, kalshi %d props", len(novig), len(kalshi))
    if not args.grade and key:
        for sport in cfg.get("sports", ["nba", "nfl"]):
            try:
                events, info = ev.fetch(sport, key, now, cfg.get("hours_ahead", 14),
                                        cfg.get("reserve_credits", 300), cfg.get("max_events", 20))
            except ev.Budget as e:
                log.error("odds api refused: %s", e)
                break
            meta["credits_remaining"] = info["remaining"]
            meta.setdefault("scans", []).append({"at": now.isoformat(), "sport": sport, **info})
            meta["scans"] = meta["scans"][-200:]
            found = ev.find(events, now, novig, kalshi)
            new = ev.record(book, found, events, now, stats_fn=lambda pk: espn.form(logs, pk))
            alert(new, cfg)
            log.info("%s: %d games, %d +EV legs, %d new; %s credits left",
                     sport, info["events"], len(found), len(new), info["remaining"])

    for e in book:
        e["why"] = ev.write_up(e)
    save("ev.json", book)
    save("ev_logs.json", logs)
    save("ev_meta.json", meta)
    (ROOT / "docs" / "ev.json").write_text(json.dumps(ev.site_data(book, now, meta), indent=1))


if __name__ == "__main__":
    main()
