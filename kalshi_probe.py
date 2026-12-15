"""One-off: what Kalshi's EPL / UCL match markets look like (public data only)."""
import json, requests
K = "https://api.elections.kalshi.com/trade-api/v2"
out = {}
for s in ("KXEPLGAME", "KXUCLGAME", "KXEPLTOTAL"):
    try:
        r = requests.get(f"{K}/markets", params={"series_ticker": s, "status": "open", "limit": 40}, timeout=20).json()
        out[s] = [{k: m.get(k) for k in ("event_ticker", "ticker", "title", "yes_sub_title", "no_sub_title", "rules_primary",
                   "yes_ask_dollars", "no_ask_dollars", "yes_bid_dollars", "yes_ask_size_fp", "occurrence_datetime",
                   "expected_expiration_time")} for m in (r.get("markets") or [])[:12]]
    except Exception as e:
        out[s] = str(e)
open("KALSHI_PROBE.json", "w").write(json.dumps(out, indent=1))
