import json, os, requests
from datetime import datetime, timezone
out = []
B = "https://site.api.espn.com/apis/site/v2/sports/hockey/nhl"
sb = requests.get(f"{B}/scoreboard", params={"dates": "20261207"}, timeout=30).json()
ev = sb["events"][0]
out.append("## scoreboard event keys: " + str(list(ev.keys())))
out.append("competitors: " + json.dumps([(c["team"]["displayName"], c["homeAway"]) for c in ev["competitions"][0]["competitors"]]))
out.append("status: " + json.dumps(ev["status"]["type"]))
sm = requests.get(f"{B}/summary", params={"event": ev["id"]}, timeout=30).json()
out.append("## summary keys: " + str(list(sm.keys())))
sp = sm.get("scoringPlays")
out.append("scoringPlays: " + json.dumps(sp[:2] if sp else sp)[:3000])
pl = sm.get("plays")
out.append("plays n: " + str(len(pl) if pl else pl))
if pl:
    g = [p for p in pl if p.get("scoringPlay")]
    out.append("scoring plays from plays: " + json.dumps(g[:2])[:3000])
bx = (sm.get("boxscore") or {}).get("players") or []
if bx:
    t = bx[0]
    out.append("box team: " + json.dumps(t.get("team", {}))[:300])
    for st in t.get("statistics", []):
        out.append("box stat group: " + json.dumps({k: st.get(k) for k in ("name", "labels", "keys")}) + " first: " + json.dumps((st.get("athletes") or [{}])[0])[:600])
key = os.environ["ODDS_API_KEY"]
O = "https://api.the-odds-api.com/v4/sports/icehockey_nhl"
evs = requests.get(f"{O}/events", params={"apiKey": key}, timeout=30).json()
e = evs[0]
r = requests.get(f"{O}/events/{e['id']}/odds", params={"apiKey": key, "regions": "us,us_ex,eu",
                 "markets": "player_goal_scorer_anytime", "oddsFormat": "american"}, timeout=30)
d = r.json()
out.append("## odds " + e["home_team"] + " credits left " + str(r.headers.get("x-requests-remaining")))
for bk in d.get("bookmakers", []):
    for m in bk["markets"]:
        o = m["outcomes"]
        names = {x["name"] for x in o}
        out.append(f"{bk['key']}: {len(o)} outcomes, names {sorted(names)[:4]}, sample {o[:2]}")
open("PROBE.md", "w").write("\n\n".join(out))
