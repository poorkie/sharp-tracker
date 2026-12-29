"""Ladder Challenge practice run: every scan, does only what's due (see sharp/climb.py)."""
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import yaml

from sharp import climb, notify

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

    def looker(n):                          # one price look shared by both ladders
        if "r" not in memo:
            memo["r"] = ([], meta.get("credits_remaining")) if low else climb.look(key, n)
        return memo["r"]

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


if __name__ == "__main__":
    main()
