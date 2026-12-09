"""Weather unders practice tracker: runs with every scan, works only when due (no API credits)."""
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from sharp import weather

ROOT = Path(__file__).parent
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def main():
    p = ROOT / "state" / "weather.json"
    state = json.loads(p.read_text()) if p.exists() else {}
    now = datetime.now(timezone.utc)
    if weather.run(state, now) or not (ROOT / "docs" / "weather.json").exists():
        p.write_text(json.dumps(state, indent=1))
        (ROOT / "docs" / "weather.json").write_text(json.dumps(weather.site_data(state, now), indent=1))


if __name__ == "__main__":
    main()
