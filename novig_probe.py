"""One-off: does Novig list first-basket / first-TD markets at all? (public, no keys)"""
import json, requests
from collections import Counter
H = "https://api.novig.com"
out = {}
for mt in ("FIRST_BASKET", "FIRST_TOUCHDOWN_SCORER", "FIRST_GOAL_SCORER"):
    ms = requests.get(f"{H}/v3/public/catalog/markets", params={"marketType": mt, "limit": 2000}, timeout=30).json().get("items") or []
    out[mt] = {"n": len(ms), "status": dict(Counter(m.get("status") for m in ms)), "sample": [m.get("description") for m in ms[:5]]}
ms = requests.get(f"{H}/v3/public/catalog/markets", params={"league": "NBA", "limit": 5000}, timeout=30).json().get("items") or []
out["nba_types"] = dict(Counter(m.get("type") for m in ms))
open("NOVIG_PROBE.json", "w").write(json.dumps(out, indent=1))
