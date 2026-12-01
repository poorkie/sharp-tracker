"""One-off: does Kalshi list NBA/NFL player props? Writes PROBE.md."""
import json, re, requests
K = "https://api.elections.kalshi.com/trade-api/v2"
out = []
ser = requests.get(f"{K}/series", params={"category": "Sports"}, timeout=30).json().get("series") or []
hits = [x for x in ser if re.search(r"point|rebound|assist|three|3-point|yards|reception|player|pts|reb|ast", (x.get("title", "") + " " + x["ticker"]).lower())
        and re.search(r"NBA|NFL|PRO BASKETBALL|PRO FOOTBALL", (x.get("title", "") + " " + x["ticker"]).upper())]
out.append(f"{len(ser)} sports series, {len(hits)} look like NBA/NFL player props")
for x in hits[:60]:
    m = requests.get(f"{K}/markets", params={"series_ticker": x["ticker"], "status": "open", "limit": 1000}, timeout=30).json().get("markets") or []
    out.append(f"- {x['ticker']} | {x['title']} | open {len(m)}")
    for mk in m[:2]:
        out.append("    " + json.dumps({k: mk.get(k) for k in ("ticker", "event_ticker", "title", "yes_sub_title", "subtitle", "yes_ask_dollars", "no_ask_dollars", "yes_bid_dollars", "yes_ask_size_fp", "floor_strike", "cap_strike", "strike_type", "occurrence_datetime", "rules_primary")})[:700])
open("PROBE.md", "w").write("\n".join(out))
