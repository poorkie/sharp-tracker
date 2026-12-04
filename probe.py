"""One-off: why does 0x9e44...1608 grade as NFL Elite?"""
import json, requests
from sharp import api
W = "0x9e44cd59b3ef04e8754483584d7677a894411608"
out = []; p = out.append
rows = api.positions(W, "CLOSED", 400) + api.positions(W, "REDEEMABLE", 200)
p(f"{len(rows)} closed/redeemable positions")
nfl = [r for r in rows if "nfl" in (r.get("event_slug") or r.get("slug") or r.get("eventSlug") or "").lower()]
p(f"NFL-looking: {len(nfl)}")
p("keys: " + str(sorted(rows[0].keys())) if rows else "none")
for r in nfl[:12]:
    p(json.dumps({k: r.get(k) for k in ("title", "outcome", "avg_price", "avgPrice", "size", "amount", "initial_value", "initialValue", "total_bought", "totalBought", "realized_pnl", "realizedPnl", "cur_price", "curPrice", "timestamp", "end_date")})[:500])
tr = list(api._paged("/trades", {"user": W, "filter_type": "CASH", "filter_amount": 0}, 300))
p(f"\n{len(tr)} recent trades; sides: " + str({s: sum(1 for t in tr if t.get('side') == s) for s in ('BUY', 'SELL')}))
for t in tr[:25]:
    p(json.dumps({k: t.get(k) for k in ("timestamp", "side", "price", "size", "title", "outcome", "slug", "event_slug")})[:300])
act = list(api._paged("/activity", {"user": W}, 200)) if hasattr(api, "_paged") else []
types = {}
for a in act:
    types[a.get("type")] = types.get(a.get("type"), 0) + 1
p("\nactivity types: " + str(types))
for a in [a for a in act if a.get("type") not in ("TRADE",)][:10]:
    p(json.dumps({k: a.get(k) for k in ("timestamp", "type", "usdcSize", "usdc_size", "size", "price", "title", "outcome")})[:300])
lb = requests.get("https://data-api.polymarket.com/v2/leaderboard", params={"user": W}, timeout=20)
p("\nleaderboard: " + lb.text[:400])
open("PROBE.md", "w").write("\n".join(out))
