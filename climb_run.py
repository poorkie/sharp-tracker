"""Ladder Challenge practice run: every scan, does only what's due (see sharp/climb.py)."""
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import yaml

from datetime import timedelta
from zoneinfo import ZoneInfo

from sharp import climb, notify, xev

ROOT = Path(__file__).parent
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def main():
    cfg = (yaml.safe_load((ROOT / "config.yaml").read_text()) or {}).get("climb", {})
    if not cfg.get("enabled", True):
        return
    now = datetime.now(timezone.utc)
    meta = json.loads((ROOT / "state" / "ev_meta.json").read_text()) if (ROOT / "state" / "ev_meta.json").exists() else {}
    key = os.environ.get("ODDS_API_KEY")
    # Low credits stop the price LOOKS only. Grading (2 credits per sport) always runs, so
    # riding tickets still settle (Dec 29: Sunday's tickets sat ungraded for two days).
    low = bool(key) and (meta.get("credits_remaining") or 99999) < cfg.get("min_credits", 2000)
    if low:
        logging.warning("climb: credits low, grading only (no new looks)")
    hours = [tuple(x) for x in cfg["look_hours_et"]] if cfg.get("look_hours_et") else None
    memo = {}

    def looker(n):                          # one price look shared by the ladders and the +EV watcher
        if "r" not in memo:
            memo["r"] = ([], meta.get("credits_remaining")) if low else climb.look(key, n, bands=climb.WIDE_BAND)
            if memo["r"][1]:                # keep the stored credit count fresh for every floor
                meta["credits_remaining"] = memo["r"][1]
                (ROOT / "state" / "ev_meta.json").write_text(json.dumps(meta, indent=1))
        return memo["r"]

    run_xev(cfg.get("xev") or {}, now, key, meta, looker)

    modes = ([("single", "climb", "climb")] if cfg.get("single", True) else []) + \
        ([("parlay", "climb_parlay", "climbparlay")] if cfg.get("parlay", True) else [])
    # 3-6 leg parlay ladders (Dec 21): no phone alerts (too many), same shared price look
    modes += [(m, f"climb_{m}", "climbparlay") for m in cfg.get("parlay_ladders") or []]
    for mode, fname, tab in modes:
        p = ROOT / "state" / f"{fname}.json"
        state = json.loads(p.read_text()) if p.exists() else {}
        send = ((lambda t, b, tab=tab: notify.send(["ntfy"], t, b, f"https://sharpersharp.com/#{tab}"))
                if os.environ.get("NTFY_TOPIC") and cfg.get("alerts", True) and mode == "single" else None)
        try:
            flat = cfg.get("flat_stake") if mode != "single" else None
            changed = climb.run(state, now, key, send, hours, mode=mode, looker=looker, flat=flat)
        except Exception:
            logging.exception("climb %s failed", mode)
            continue
        if changed or not (ROOT / "docs" / f"{fname}.json").exists() or \
                (flat and not (json.loads((ROOT / "docs" / f"{fname}.json").read_text()) or {}).get("flat")):
            p.write_text(json.dumps(state, indent=1))
            (ROOT / "docs" / f"{fname}.json").write_text(json.dumps(climb.site_data(state, now, mode, flat), indent=1))


def run_xev(xc: dict, now, key, meta, looker):
    """+EV on my exchanges (practice): look every xev.look_minutes, log $100 flat bets, grade, alert."""
    if not xc.get("enabled"):
        return
    p = ROOT / "state" / "xev.json"
    st = json.loads(p.read_text()) if p.exists() else {"book": []}
    book, changed = st["book"], False
    try:
        last = st.get("last_grade")
        if key and (not last or now - climb._ts(last) >= timedelta(minutes=30)):
            st["last_grade"] = now.isoformat()
            xev.grade(book, key, now)
            changed = True
    except Exception:
        logging.exception("xev grading failed")
    h = now.astimezone(ZoneInfo("America/New_York")).hour
    in_hours = any(a <= h < b for a, b in xc.get("hours_et") or [[8, 24], [0, 1]])
    due = not st.get("last_look") or now - climb._ts(st["last_look"]) >= timedelta(minutes=xc.get("look_minutes", 30))
    enough = (meta.get("credits_remaining") or 99999) >= xc.get("reserve_credits", 10000)
    if key and in_hours and due and enough:
        try:
            found, _ = looker(now)
            st["last_look"] = now.isoformat()
            picks = xev.pick(found, now, xc.get("min_ev", xev.MIN_EV))
            st["now"] = picks[:40]
            new = xev.record(book, picks, now, xc.get("stake", xev.STAKE))
            changed = True
            logging.info("xev: %d edges at +%.0f%%+, %d new practice bets", len(picks), 100 * xc.get("min_ev", xev.MIN_EV), len(new))
            day = now.astimezone(ZoneInfo("America/Chicago")).date().isoformat()
            sent = st.setdefault("alerts", {}).get(day, 0)
            if os.environ.get("NTFY_TOPIC") and xc.get("alerts", True):
                for e in sorted(new, key=lambda e: -e["ev"]):
                    if e["ev"] < xc.get("alert_ev", xev.ALERT_EV) or sent >= xc.get("max_alerts", xev.MAX_ALERTS_PER_DAY):
                        continue
                    t, b = xev.alert_text(e)
                    try:
                        notify.send(["ntfy"], t, b, "https://sharpersharp.com/#xev")
                        sent += 1
                    except Exception:
                        logging.exception("xev alert failed")
                st["alerts"] = {day: sent}
        except Exception:
            logging.exception("xev look failed")
    if changed or not (ROOT / "docs" / "xev.json").exists():
        p.write_text(json.dumps(st, indent=1))
        (ROOT / "docs" / "xev.json").write_text(json.dumps(xev.site_data(book, st, now), indent=1))


if __name__ == "__main__":
    main()
