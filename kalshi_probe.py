"""One-off: find Kalshi soccer goal-scorer series (public data only)."""
import json, requests
K = "https://api.elections.kalshi.com/trade-api/v2"
out = {}
s = requests.get(f"{K}/series", params={"category": "Sports"}, timeout=30).json().get("series") or []
out["soccer_series"] = [{k: x.get(k) for k in ("ticker", "title")} for x in s
                        if any(w in (x.get("title", "") + x.get("ticker", "")).lower() for w in ("goal", "scor", "epl", "premier", "soccer", "nhl"))]
for t in [x["ticker"] for x in out["soccer_series"] if "goal" in (x["title"] + x["ticker"]).lower()][:8]:
    r = requests.get(f"{K}/markets", params={"series_ticker": t, "status": "open", "limit": 5}, timeout=20).json()
    out[t] = [{k: m.get(k) for k in ("ticker", "title", "yes_sub_title", "yes_ask_dollars", "occurrence_datetime")} for m in r.get("markets") or []]
open("KALSHI_PROBE.json", "w").write(json.dumps(out, indent=1))
