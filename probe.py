"""One-off: price a PrizePicks 6-pick slip against sportsbook alt lines. Writes PROBE.md."""
import json, os, requests
K = os.environ["ODDS_API_KEY"]; O = "https://api.the-odds-api.com/v4"
out = []
def p(*a): out.append(" ".join(str(x) for x in a))
legs = [("LeBron James", "player_points", 19.5, ("Philadelphia", "Memphis")),
        ("Yaxel Lendeborg", "player_rebounds", 7.5, ("Golden State", "Utah")),
        ("Kelly Oubre Jr.", "player_points", 12.5, ("Indiana", "Cleveland")),
        ("VJ Edgecombe", "player_assists", 4.5, ("Philadelphia", "Memphis")),
        ("Donovan Mitchell", "player_points", 27.5, ("Indiana", "Cleveland")),
        ("Ivica Zubac", "player_rebounds_assists", 14.5, ("Indiana", "Cleveland"))]
r = requests.get(f"{O}/sports/basketball_nba/events", params={"apiKey": K}, timeout=30)
evs = r.json()
need = {}
for name, mk, line, teams in legs:
    ev = next((e for e in evs if all(any(t in x for x in (e["home_team"], e["away_team"])) for t in teams)), None)
    p(name, "->", ev and (ev["away_team"], ev["home_team"], ev["commence_time"]))
    if ev:
        need.setdefault(ev["id"], set()).update({mk, mk + "_alternate"})
data = {}
for eid, mks in need.items():
    r = requests.get(f"{O}/sports/basketball_nba/events/{eid}/odds", params={"apiKey": K, "regions": "us,us_dfs", "markets": ",".join(sorted(mks)), "oddsFormat": "american"}, timeout=30)
    p("cost", r.headers.get("x-requests-last"), "remaining", r.headers.get("x-requests-remaining"))
    data[eid] = r.json()
json.dump(data, open("probe_slip.json", "w"))
for name, mk, line, teams in legs:
    p(f"\n## {name} {mk} {line}")
    for eid, b in data.items():
        for bk in b.get("bookmakers", []):
            for m in bk.get("markets", []):
                if not m["key"].startswith(mk) or (m["key"] != mk and m["key"] != mk + "_alternate"):
                    continue
                oc = [o for o in m["outcomes"] if o.get("description") == name and abs(o.get("point", 0) - line) <= 2.01]
                if oc:
                    p(f"  {bk['key']:12s} {m['key']:32s}", [(o["name"], o["point"], o["price"]) for o in sorted(oc, key=lambda o: (o['point'], o['name']))])
open("PROBE.md", "w").write("\n".join(out))
