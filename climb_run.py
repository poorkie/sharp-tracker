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
    p = ROOT / "state" / "climb.json"
    state = json.loads(p.read_text()) if p.exists() else {}
    now = datetime.now(timezone.utc)
    meta = json.loads((ROOT / "state" / "ev_meta.json").read_text()) if (ROOT / "state" / "ev_meta.json").exists() else {}
    key = os.environ.get("ODDS_API_KEY")
    if key and (meta.get("credits_remaining") or 99999) < cfg.get("min_credits", 2000):
        logging.warning("climb: credits low, not looking")
        key = None
    send = (lambda t, b: notify.send(["ntfy"], t, b, "https://sharpersharp.com/#climb")) if os.environ.get("NTFY_TOPIC") and cfg.get("alerts", True) else None
    if climb.run(state, now, key, send, [tuple(x) for x in cfg['look_hours_et']] if cfg.get('look_hours_et') else None) or not (ROOT / "docs" / "climb.json").exists():
        p.write_text(json.dumps(state, indent=1))
        (ROOT / "docs" / "climb.json").write_text(json.dumps(climb.site_data(state, now), indent=1))


if __name__ == "__main__":
    main()
