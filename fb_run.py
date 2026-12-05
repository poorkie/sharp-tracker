"""First basket model: build the season's openings from ESPN and test the model.

  python fb_run.py --backfill   collect every finished game this season (state/fb_games.json), then backtest
  python fb_run.py --backtest   backtest only (state/fb_backtest.json)
"""
from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from sharp import firstbasket

ROOT = Path(__file__).parent
log = logging.getLogger("fb")


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--backfill", action="store_true")
    ap.add_argument("--backtest", action="store_true")
    args = ap.parse_args()
    gp = ROOT / "state" / "fb_games.json"
    games = json.loads(gp.read_text()) if gp.exists() else {}
    now = datetime.now(timezone.utc)
    if args.backfill:
        n = firstbasket.collect(games, now)
        gp.write_text(json.dumps(games, separators=(",", ":"), sort_keys=True))
        log.info("collected %d new games (%d total)", n, len(games))
    if args.backfill and games and all(p.get("fga") is None for g in list(games.values())[:20] for p in g["players"].values()):
        log.info("old game records without shot volume: reloading the season")
        games = {}
        firstbasket.collect(games, now)
        gp.write_text(json.dumps(games, separators=(",", ":"), sort_keys=True))
    runs = {k: firstbasket.backtest(games, k_shrink=k) for k in (4, 10, 25, 1000)}
    for k, r in runs.items():
        log.info("shrink %s: %s", k, json.dumps({x: y for x, y in r.items() if x != "calibration"}))
    best = max(runs, key=lambda k: runs[k]["improvement"] or -1)
    bt = {**runs[best], "k_shrink": best, "variants": {str(k): r["improvement"] for k, r in runs.items()}}
    bt["at"] = now.isoformat()
    (ROOT / "state" / "fb_backtest.json").write_text(json.dumps(bt, indent=1))
    log.info("backtest: %s", json.dumps({k: v for k, v in bt.items() if k != "calibration"}))
    for c in bt["calibration"]:
        log.info("  %s predicted %.3f actual %.3f (n=%d)", c["bucket"], c["predicted"], c["actual"], c["n"])


if __name__ == "__main__":
    main()
