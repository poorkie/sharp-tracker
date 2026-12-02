"""One-off: is the Odds API 'polymarket' prop on Polymarket US or polymarket.com?"""
import json, requests
out = []
p = out.append
G = "https://gateway.polymarket.us"
for slug in ("nba-sac-phx-2026-12-02", "nba-sac-phx-2026-12-03"):
    r = requests.get(f"{G}/v1/events/slug/{slug}", timeout=20)
    p(f"PM US {slug}: {r.status_code}")
    if r.ok:
        ev = r.json().get("event") or r.json()
        mk = ev.get("markets") or []
        p(f"  {len(mk)} markets; types: {sorted({m.get('marketType') or m.get('sportsMarketType') for m in mk}, key=str)}")
        for m in mk:
            q = (m.get("question") or "") + " " + (m.get("slug") or "")
            if "raynaud" in q.lower() or "point" in q.lower():
                p("   " + q[:150])
r = requests.get("https://gamma-api.polymarket.com/events", params={"slug": "nba-sac-phx-2026-12-02"}, timeout=20)
evs = r.json()
p(f"polymarket.com events: {len(evs)}")
for e in evs:
    mk = e.get("markets") or []
    p(f"  {e.get('title')} {len(mk)} markets; types {sorted({m.get('sportsMarketType') for m in mk}, key=str)}")
    for m in mk:
        if "raynaud" in (m.get("question") or "").lower():
            p("   " + m["question"] + " prices " + str(m.get("outcomePrices")) + " " + str(m.get("bestAsk")))
# PM US search for player props anywhere
r = requests.get(f"{G}/v1/markets", params={"active": "true", "closed": "false", "limit": 200, "query": "points"}, timeout=20)
p(f"PM US markets query: {r.status_code} {r.text[:300]}")
open("PROBE.md", "w").write("\n".join(out))
