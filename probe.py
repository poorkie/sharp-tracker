"""One-off: what prop data can we reach for free? Writes PROBE.md."""
import json, os, requests
out = []
def p(*a): out.append(" ".join(str(x) for x in a))
H = {"User-Agent": "Mozilla/5.0"}
K = os.environ.get("ODDS_API_KEY", "")
O = "https://api.the-odds-api.com/v4"
try:
    r = requests.get(f"{O}/sports/basketball_nba/events", params={"apiKey": K}, timeout=30)
    ev = r.json(); p("odds api remaining", r.headers.get("x-requests-remaining"), "used", r.headers.get("x-requests-used"))
    e = ev[0]
    r = requests.get(f"{O}/sports/basketball_nba/events/{e['id']}/odds", params={"apiKey": K, "regions": "us,us_dfs,us_ex,eu", "markets": "player_points", "oddsFormat": "american"}, timeout=30)
    b = r.json(); p("props call cost", r.headers.get("x-requests-last"), "remaining", r.headers.get("x-requests-remaining"))
    for bk in b.get("bookmakers", []):
        oc = bk["markets"][0]["outcomes"] if bk.get("markets") else []
        p(" ", bk["key"], len(oc), json.dumps(oc[:2]))
except Exception as ex:
    p("odds api error", repr(ex)[:300])
for name, url in [("underdog", "https://api.underdogfantasy.com/beta/v5/over_under_lines"),
                  ("prizepicks", "https://api.prizepicks.com/projections?league_id=7&per_page=10&single_stat=true"),
                  ("novig_nba", "https://api.novig.com/v1/markets?limit=5")]:
    try:
        r = requests.get(url, headers=H, timeout=30)
        p(name, r.status_code, len(r.text), r.text[:600].replace("\n", " "))
        if name == "underdog" and r.ok:
            j = r.json(); p("  underdog keys", list(j)[:10], "lines", len(j.get("over_under_lines", [])))
            p("  sample", json.dumps(j["over_under_lines"][0])[:900])
    except Exception as ex:
        p(name, "error", repr(ex)[:200])
open("PROBE.md", "w").write("\n".join(out))
