"""One-off: find NBA games + player props on Polymarket US."""
import json, requests
out = []; p = out.append
G = "https://gateway.polymarket.us"
seen = 0
found = []
offset = 0
for page in range(15):
    r = requests.get(f"{G}/v1/events", params={"active": "true", "closed": "false", "limit": 100, "offset": offset}, timeout=30)
    evs = r.json().get("events") or []
    if not evs: break
    for e in evs:
        t = (e.get("title") or "") + " " + (e.get("slug") or "")
        if any(k in t.lower() for k in ("kings", "suns", "sac", "nba", "knicks", "bucks")):
            found.append(e)
    offset += 100
p(f"pages scanned, {len(found)} candidate events")
for e in found[:25]:
    mk = e.get("markets") or []
    p(f"- {e.get('slug')} | {e.get('title')} | {e.get('startTime') or e.get('startDate')} | {len(mk)} mk | types {sorted({str(m.get('marketType') or m.get('sportsMarketType')) for m in mk})[:12]}")
for e in found:
    if "suns" in (e.get("title") or "").lower() or "sac" in (e.get("slug") or ""):
        p("\nFULL EVENT: " + e.get("slug"))
        r = requests.get(f"{G}/v1/events/slug/{e['slug']}", timeout=20)
        ev = r.json().get("event") or r.json()
        for m in (ev.get("markets") or [])[:400]:
            q = m.get("question") or ""
            if "raynaud" in q.lower() or "point" in q.lower() or m.get("marketType") not in ("moneyline", "spreads", "totals"):
                p(f"   {m.get('slug')} | {q[:90]} | {m.get('marketType')} | {m.get('outcomes')}")
        break
# also try sports endpoint for series/events listing
r = requests.get(f"{G}/v1/sports", timeout=20)
nba = [s for s in r.json().get("sports", []) if s.get("sport") == "nba"]
p("\nnba sport entry: " + json.dumps(nba)[:500])
open("PROBE.md", "w").write("\n".join(out))
