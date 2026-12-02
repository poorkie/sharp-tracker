import json, requests
out = []; p = out.append
G = "https://gateway.polymarket.us"
ev = requests.get(f"{G}/v1/events/slug/nba-mem-det-2026-12-02", timeout=20).json()
ev = ev.get("event") or ev
p("event keys: " + str(sorted(ev.keys())))
props = [m for m in ev.get("markets", []) if m.get("marketType") == "props"]
for m in props[:4] + [x for x in props if "-pts-" in x["slug"]][:3]:
    p(json.dumps({k: m.get(k) for k in ("slug", "bestAskQuote", "bestBidQuote", "feeCoefficient", "line", "marketSides", "metadata", "outcomePrices", "outcomes", "sportsMarketTypeV2", "minimumTradeQty", "orderPriceMinTickSize", "gameStartTime", "status")})[:1200])
open("PROBE.md", "w").write("\n".join(out))
