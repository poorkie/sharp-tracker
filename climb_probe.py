"""One-off: how many parlay-ladder favourites exist under looser rules (one look)."""
import json, os
from datetime import datetime, timezone
from sharp import climb
now = datetime.now(timezone.utc)
climb.MIN_EV = -0.03
found, left = climb.look(os.environ["ODDS_API_KEY"], now, bands=((-400, -125),))
out = {"left": left, "n": len(found), "rows": [{k: c[k] for k in ("game", "label", "book", "price", "fair", "ev", "start")} for c in found]}
open("CLIMB_PROBE.json", "w").write(json.dumps(out, indent=1))
# run
