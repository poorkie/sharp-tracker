"""One-off live test of the SGP checker on the next NFL game (no picks saved)."""
import json, logging, os
from datetime import datetime, timezone
from sharp import ev, sgp
logging.basicConfig(level=logging.INFO)
now = datetime.now(timezone.utc)
events, info = ev.fetch("nfl", os.environ["ODDS_API_KEY"], now, 30, 300, 1, alt=False)
logs = json.load(open("state/ev_logs.json"))
picks, board, corr = sgp.scan(events, logs, now)
open("SGP_TEST.json", "w").write(json.dumps({"credits": info, "games": [f"{e['away_team']} @ {e['home_team']}" for e in events],
                                             "n_board": len(board), "board": sorted(board, key=lambda b: -b["ev"]),
                                             "corr": corr}, indent=1))
