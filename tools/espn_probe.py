"""Print the shape of ESPN NBA play-by-play for one recent game (debug aid)."""
import json, sys
from datetime import datetime, timedelta, timezone
import requests
B = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
s = requests.Session(); s.headers["User-Agent"] = "Mozilla/5.0 sharp-tracker"
d = datetime.now(timezone.utc) - timedelta(days=1)
sb = s.get(f"{B}/scoreboard", params={"dates": d.strftime("%Y%m%d")}, timeout=30).json()
ev = sb["events"][0]
print("EVENT", ev["id"], ev["name"])
body = s.get(f"{B}/summary", params={"event": ev["id"]}, timeout=30).json()
print("KEYS", list(body))
print("COMPETITORS", json.dumps([{k: c.get(k) for k in ("id", "homeAway")} | {"team": {k: c["team"].get(k) for k in ("id", "abbreviation", "displayName")}}
                                 for c in body["header"]["competitions"][0]["competitors"]]))
for p in body.get("plays", [])[:14]:
    print("PLAY", json.dumps({k: p.get(k) for k in ("type", "text", "team", "participants", "shootingPlay", "scoringPlay", "scoreValue", "period", "clock")})[:600])
for t in body["boxscore"]["players"][:1]:
    a = t["statistics"][0]["athletes"][:6]
    print("BOX", t["team"].get("abbreviation"), json.dumps([{k: x.get(k) for k in ("starter", "didNotPlay")} | {"id": x["athlete"]["id"], "name": x["athlete"]["displayName"], "pos": (x["athlete"].get("position") or {}).get("abbreviation")} for x in a]))
