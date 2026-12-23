"""One-off: Novig NBA first-basket markets + order books (public, no keys)."""
import json, requests
H = "https://api.novig.com"
out = {}
ms = requests.get(f"{H}/v3/public/catalog/markets", params={"league": "NBA", "marketType": "FIRST_BASKET", "limit": 2000}, timeout=30).json().get("items") or []
out["n"] = len(ms)
out["by_status"] = {}
for m in ms: out["by_status"][m.get("status")] = out["by_status"].get(m.get("status"), 0) + 1
op = [m for m in ms if m.get("status") == "OPEN"]
out["events"] = len({m["eventId"] for m in op})
out["sample"] = op[:2]
books = []
for m in op[:25]:
    b = requests.get(f"{H}/v3/public/catalog/markets/{m['marketId']}/book", params={"depth": 2}, timeout=20)
    books.append({"desc": m.get("description"), "book": b.json() if b.ok else b.text[:200]})
out["books"] = books
open("NOVIG_PROBE.json", "w").write(json.dumps(out, indent=1))
