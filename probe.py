import json, os, requests
out = []
for lg in ("uefa.champions", "eng.1"):
    B = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{lg}"
    for d in ("20261208", "20261206"):
        sb = requests.get(f"{B}/scoreboard", params={"dates": d}, timeout=30).json()
        evs = [e for e in sb.get("events", []) if e["status"]["type"].get("completed")]
        if evs:
            break
    out.append(f"## {lg} {d}: {len(evs)} finished")
    if not evs:
        continue
    ev = evs[0]
    comp = ev["competitions"][0]
    out.append("competitors: " + json.dumps([(c["team"]["displayName"], c["homeAway"], c.get("score")) for c in comp["competitors"]]))
    out.append("scoreboard details: " + json.dumps(comp.get("details", [])[:3])[:2500])
    sm = requests.get(f"{B}/summary", params={"event": ev["id"]}, timeout=30).json()
    out.append("summary keys: " + str(list(sm.keys())))
    ke = sm.get("keyEvents") or []
    out.append("keyEvents goals: " + json.dumps([k for k in ke if k.get("scoringPlay")][:2])[:2500])
    ro = sm.get("rosters") or []
    if ro:
        r0 = ro[0]
        out.append("roster keys: " + str(list(r0.keys())) + " team " + r0.get("team", {}).get("displayName", ""))
        pl = r0.get("roster") or []
        out.append("roster player sample: " + json.dumps(pl[:2])[:2500])
key = os.environ["ODDS_API_KEY"]
for sk in ("soccer_epl", "soccer_uefa_champs_league"):
    O = f"https://api.the-odds-api.com/v4/sports/{sk}"
    evs = requests.get(f"{O}/events", params={"apiKey": key}, timeout=30).json()
    out.append(f"## odds {sk}: {len(evs)} events; next {[ (e['home_team'], e['commence_time']) for e in evs[:3]]}")
    if not evs:
        continue
    e = evs[0]
    r = requests.get(f"{O}/events/{e['id']}/odds", params={"apiKey": key, "regions": "us,us_ex,eu",
                     "markets": "player_goal_scorer_anytime,totals", "oddsFormat": "american"}, timeout=30)
    d = r.json()
    out.append(f"status {r.status_code} credits left {r.headers.get('x-requests-remaining')} {str(d)[:200] if r.status_code != 200 else ''}")
    for bk in d.get("bookmakers", []):
        for m in bk["markets"]:
            o = m["outcomes"]
            out.append(f"{bk['key']} {m['key']}: {len(o)} outcomes, names {sorted({x['name'] for x in o})[:4]}, sample {o[:2]}")
open("PROBE.md", "w").write("\n\n".join(out))
