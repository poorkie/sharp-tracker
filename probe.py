import json, requests, collections
out = []
N = "https://api.novig.com/v3/public/catalog/markets"
items, cur = [], None
for _ in range(15):
    p = {"limit": 2000}
    if cur: p["cursor"] = cur
    b = requests.get(N, params=p, timeout=60).json()
    items += b.get("items", []); cur = b.get("next")
    if not cur: break
out.append(f"{len(items)} items; statuses {collections.Counter(i.get('status') for i in items)}")
out.append("market types: " + json.dumps(collections.Counter(i.get("marketType") for i in items).most_common(80)))
ft = [i for i in items if "TOUCHDOWN" in (i.get("marketType") or "") or "FIRST" in (i.get("marketType") or "")]
out.append("first/td sample: " + json.dumps(ft[:2])[:2500])
out.append("item keys: " + str(sorted(items[0].keys())) if items else "")
for st in ("SETTLED", "CLOSED", "RESOLVED", "ALL"):
    r = requests.get(N, params={"limit": 50, "status": st}, timeout=60)
    js = r.json() if r.ok else {}
    out.append(f"status={st}: {r.status_code} n={len(js.get('items', []))} statuses {collections.Counter(i.get('status') for i in js.get('items', []))}")
for path in ("/v3/public/catalog/events", "/v3/public/catalog/markets/history", "/v3/public/trades", "/v3/public/catalog/leagues"):
    r = requests.get("https://api.novig.com" + path, params={"limit": 5}, timeout=30)
    out.append(f"{path}: {r.status_code} {r.text[:300]}")
open("PROBE.md", "w").write("\n\n".join(out))
