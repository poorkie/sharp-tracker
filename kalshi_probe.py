"""One-off: does Kalshi run NBA first-basket markets? (public data only)"""
import json, requests
K = "https://api.elections.kalshi.com/trade-api/v2"
out = {}
s = requests.get(f"{K}/series", params={"category": "Sports"}, timeout=30).json().get("series") or []
out["nba_series"] = [{k: x.get(k) for k in ("ticker", "title")} for x in s
                     if any(w in (x.get("title", "") + " " + x.get("ticker", "")).lower() for w in ("first", "basket", "nba"))]
for t in [x["ticker"] for x in out["nba_series"] if any(w in (x["title"] + x["ticker"]).lower() for w in ("first", "basket"))][:6]:
    r = requests.get(f"{K}/events", params={"series_ticker": t, "status": "open", "with_nested_markets": "true", "limit": 5}, timeout=20).json()
    out[t] = [{"title": e.get("title"), "n": len(e.get("markets") or []),
               "m": [{k: m.get(k) for k in ("ticker", "title", "yes_sub_title", "yes_ask_dollars", "yes_bid_dollars", "volume_fp")}
                     for m in (e.get("markets") or [])[:5]]} for e in r.get("events") or []]
    st = requests.get(f"{K}/markets", params={"series_ticker": t, "status": "settled", "limit": 200}, timeout=20).json().get("markets") or []
    out[t + "_settled"] = {"n": len(st), "vol": sum(float(m.get("volume_fp") or 0) for m in st)}
open("KALSHI_PROBE.json", "w").write(json.dumps(out, indent=1))
