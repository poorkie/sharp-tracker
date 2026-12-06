"""One-off: Kalshi anytime-TD series, settled market fields, candlesticks."""
import json, requests, re
K = "https://api.elections.kalshi.com/trade-api/v2"
out = []; p = out.append
ser = requests.get(f"{K}/series", params={"category": "Sports"}, timeout=30).json().get("series") or []
td = [x for x in ser if re.search(r"touchdown|TD", x.get("title", "") + x["ticker"], re.I) and "NFL" in (x.get("title", "") + x["ticker"]).upper()]
for x in td: p(f"- {x['ticker']} | {x['title']}")
for x in [y for y in td if y["ticker"] in ("KXNFLANYTD", "KXNFLTD", "KXNFLTDPROT")]:
    r = requests.get(f"{K}/markets", params={"series_ticker": x["ticker"], "status": "settled", "limit": 3}, timeout=30).json()
    ms = r.get("markets") or []
    p(f"\n{x['ticker']}: settled sample {len(ms)}, cursor {bool(r.get('cursor'))}")
    if ms:
        p(json.dumps(ms[0])[:2500])
        t = ms[0]["ticker"]
        ev = requests.get(f"{K}/events/{ms[0]['event_ticker']}", timeout=30).json()
        p("EVENT: " + json.dumps(ev.get("event") or ev)[:800])
        from datetime import datetime
        close = int(datetime.fromisoformat(ms[0]["close_time"].replace("Z", "+00:00")).timestamp())
        for path, params in ((f"/series/{x['ticker']}/markets/{t}/candlesticks", {"start_ts": close - 3 * 86400, "end_ts": close, "period_interval": 60}),
                             ("/markets/candlesticks", {"market_tickers": t, "start_ts": close - 3 * 86400, "end_ts": close, "period_interval": 60})):
            c = requests.get(K + path, params=params, timeout=30)
            p(f"GET {path} -> {c.status_code} {c.text[:900]}")
open("PROBE.md", "w").write("\n".join(out))
