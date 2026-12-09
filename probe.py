import json, requests
out = []
K = "https://api.elections.kalshi.com/trade-api/v2"
ss = []
cursor = None
for _ in range(20):
    p = {"limit": 1000}
    if cursor: p["cursor"] = cursor
    b = requests.get(f"{K}/series", params=p, timeout=60).json()
    ss += b.get("series", [])
    cursor = b.get("cursor")
    if not cursor: break
out.append(f"{len(ss)} series")
hits = [(s["ticker"], s.get("title")) for s in ss if any(w in (s.get("title") or "").lower() for w in ("goal", "scorer", "touchdown", " td"))]
out.append(json.dumps(hits)[:4000])
for st in [t for t, _ in hits][:40]:
    r = requests.get(f"{K}/markets", params={"series_ticker": st, "status": "settled", "limit": 3}, timeout=30).json().get("markets", [])
    if r:
        m = r[0]
        out.append(f"{st}: " + json.dumps({k: m.get(k) for k in ("ticker", "title", "yes_sub_title", "floor_strike", "occurrence_datetime", "result")})[:300])
open("PROBE.md", "w").write("\n\n".join(out))
