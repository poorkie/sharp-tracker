import json, requests, time
out = []
K = "https://api.elections.kalshi.com/trade-api/v2"
for ev in ("KXNFLTOTAL-26DEC07DALSEA", "KXNFLTOTAL-26DEC06HOUPIT", "KXNCAAFTOTAL-26DEC05UNTUTSA"):
    r = requests.get(f"{K}/markets", params={"event_ticker": ev, "limit": 200}, timeout=30).json().get("markets", [])
    r.sort(key=lambda m: m["open_time"])
    out.append(f"## {ev}: {len(r)} strikes; open times: " + json.dumps([(m["floor_strike"], m["open_time"][:16], m.get("result")) for m in r][:40]))
# the earliest-opened strike's daily price path
r = requests.get(f"{K}/markets", params={"event_ticker": "KXNFLTOTAL-26DEC07DALSEA", "limit": 200}, timeout=30).json()["markets"]
r.sort(key=lambda m: m["open_time"])
m0 = r[0]
st = int(time.mktime(time.strptime(m0["open_time"][:19], "%Y-%m-%dT%H:%M:%S")))
c = requests.get(f"{K}/markets/candlesticks", params={"market_tickers": m0["ticker"], "start_ts": st, "end_ts": st + 14 * 86400, "period_interval": 1440}, timeout=30)
out.append(f"candles {m0['ticker']} {c.status_code}: " + json.dumps([(x.get('end_period_ts'), (x.get('yes_bid') or {}).get('close_dollars'), (x.get('yes_ask') or {}).get('close_dollars'), x.get('volume')) for x in (c.json().get('markets') or [{}])[0].get('candlesticks', [])])[:1500])
# events listing for upcoming NFL week: when are next week's totals open?
r = requests.get(f"{K}/events", params={"series_ticker": "KXNFLTOTAL", "status": "open", "limit": 50}, timeout=30).json()
out.append("open NFL total events now: " + json.dumps([e["event_ticker"] for e in r.get("events", [])]))
r = requests.get(f"{K}/events", params={"series_ticker": "KXNFLGAME", "status": "open", "limit": 50}, timeout=30).json()
out.append("open NFL game events now: " + json.dumps([e["event_ticker"] for e in r.get("events", [])]))
# Polymarket US NFL totals?
g = requests.get("https://gateway.polymarket.us/v1/events", params={"limit": 100, "active": "true"}, timeout=30)
evs = g.json().get("events", []) if g.ok else []
nfl = [e for e in evs if "nfl" in (e.get("slug") or "")]
out.append(f"PM US events sample nfl: {len(nfl)} " + json.dumps([(e.get('slug'), [m.get('marketType') for m in e.get('markets', [])][:8]) for e in nfl[:5]])[:1500])
open("PROBE.md", "w").write("\n\n".join(out))
