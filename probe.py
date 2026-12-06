"""One-off: Odds API player_anytime_td shape + Kalshi/PMUS TD markets for an upcoming game."""
import json, os, requests
K = os.environ["ODDS_API_KEY"]; O = "https://api.the-odds-api.com/v4"
out = []; p = out.append
evs = requests.get(f"{O}/sports/americanfootball_nfl/events", params={"apiKey": K}, timeout=30).json()
from datetime import datetime, timezone
now = datetime.now(timezone.utc)
up = [e for e in evs if datetime.fromisoformat(e["commence_time"].replace("Z", "+00:00")) > now]
e = up[0]
r = requests.get(f"{O}/sports/americanfootball_nfl/events/{e['id']}/odds", params={"apiKey": K, "regions": "us,us_dfs,us_ex,eu", "markets": "player_anytime_td", "oddsFormat": "american"}, timeout=30)
p(f"{e['away_team']} @ {e['home_team']} {e['commence_time']} cost {r.headers.get('x-requests-last')} left {r.headers.get('x-requests-remaining')}")
for bk in r.json().get("bookmakers", []):
    oc = bk["markets"][0]["outcomes"] if bk.get("markets") else []
    names = sorted({o["name"] for o in oc})
    p(f"  {bk['key']:14s} {len(oc):3d} outcomes, names {names}, sample {json.dumps(oc[:3])[:300]}")
open("PROBE.md", "w").write("\n".join(out))
