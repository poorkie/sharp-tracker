"""One-off: Kalshi EPL/UCL goal-scorer markets (public data only)."""
import json, requests
K = "https://api.elections.kalshi.com/trade-api/v2"
out = {}
for t in ("KXEPLGOAL", "KXEPLANYGOAL", "KXUCLGOAL"):
    r = requests.get(f"{K}/markets", params={"series_ticker": t, "status": "open", "limit": 200}, timeout=20).json()
    ms = r.get("markets") or []
    out[t] = {"n": len(ms), "events": sorted({m["event_ticker"] for m in ms}),
              "sample": [{k: m.get(k) for k in ("ticker", "event_ticker", "title", "yes_sub_title", "rules_primary", "yes_ask_dollars",
                          "yes_bid_dollars", "no_ask_dollars", "yes_ask_size_fp", "volume_fp", "occurrence_datetime")} for m in ms[:6]]}
    st = requests.get(f"{K}/markets", params={"series_ticker": t, "status": "settled", "limit": 5}, timeout=20).json()
    out[t]["settled_sample"] = [{k: m.get(k) for k in ("ticker", "title", "result", "volume_fp", "close_time")} for m in st.get("markets") or []]
open("KALSHI_PROBE.json", "w").write(json.dumps(out, indent=1))
