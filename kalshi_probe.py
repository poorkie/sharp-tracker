"""One-off: Kalshi NBA first-basket markets (public data only)."""
import json, requests
K = "https://api.elections.kalshi.com/trade-api/v2"
t = "KXNBAFIRSTBASKET"
out = {}
r = requests.get(f"{K}/events", params={"series_ticker": t, "status": "open", "with_nested_markets": "true", "limit": 20}, timeout=20).json()
out["open"] = [{"title": e.get("title"), "sub": e.get("sub_title"), "n": len(e.get("markets") or []),
                "m": [{k: m.get(k) for k in ("ticker", "title", "yes_sub_title", "yes_ask_dollars", "yes_bid_dollars",
                                             "yes_ask_size_fp", "volume_fp", "occurrence_datetime")}
                      for m in (e.get("markets") or [])[:12]]} for e in r.get("events") or []]
st, cur = [], None
for _ in range(10):
    p = {"series_ticker": t, "status": "settled", "limit": 1000}
    if cur: p["cursor"] = cur
    j = requests.get(f"{K}/markets", params=p, timeout=30).json()
    st += j.get("markets") or []
    cur = j.get("cursor")
    if not cur: break
out["settled"] = {"n": len(st), "events": len({m["event_ticker"] for m in st}),
                  "vol": sum(float(m.get("volume_fp") or 0) for m in st),
                  "first": min((m.get("close_time") or "" for m in st), default=None),
                  "sample": [{k: m.get(k) for k in ("ticker", "title", "result", "volume_fp", "close_time")} for m in st[:5]]}
open("KALSHI_PROBE.json", "w").write(json.dumps(out, indent=1))
