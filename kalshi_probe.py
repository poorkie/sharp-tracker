import json, requests
K = "https://api.elections.kalshi.com/trade-api/v2"
r = requests.get(f"{K}/events", params={"series_ticker": "KXEPLGOAL", "limit": 5, "with_nested_markets": "true"}, timeout=20).json()
out = [{"t": e.get("event_ticker"), "title": e.get("title"), "sub": e.get("sub_title"), "n": len(e.get("markets") or []),
        "m0": {k: (e.get("markets") or [{}])[0].get(k) for k in ("title", "yes_ask_dollars", "yes_ask_size_fp", "status")}} for e in r.get("events") or []]
open("KALSHI_PROBE.json", "w").write(json.dumps(out, indent=1))
