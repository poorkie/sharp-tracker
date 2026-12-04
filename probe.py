"""One-off: 0x9e44...1608 strategy stats."""
import json, collections, requests
from sharp import api
W = "0x9e44cd59b3ef04e8754483584d7677a894411608"
out = []; p = out.append
rows = api.positions(W, "CLOSED", 2000) + api.positions(W, "REDEEMABLE", 1000) + api.positions(W, "OPEN", 500)
p(f"{len(rows)} positions")
def kind(r):
    t = (r.get("title") or "")
    if "Any Other Score" in t: return "any-other-score " + r.get("outcome", "")
    if "Exact Score" in t: return "exact-score " + r.get("outcome", "")
    if "2H Spread" in t: return "2H spread (airdrop-like)"
    return "other: " + t[:40]
g = collections.defaultdict(list)
for r in rows: g[kind(r)].append(r)
for k, v in sorted(g.items(), key=lambda kv: -len(kv[1])):
    closed = [r for r in v if (r.get("status") or "").upper() in ("CLOSED", "REDEEMABLE")]
    wins = [r for r in closed if float(r.get("realized_pnl") or r.get("total_pnl") or 0) > 0]
    cost = sum(float(r.get("entry_cost_usdc") or 0) for r in closed)
    pnl = sum(float(r.get("realized_pnl") or 0) if (r.get("status") or "").upper() == "CLOSED" else float(r.get("total_pnl") or 0) for r in closed)
    avg = sum(float(r.get("avg_price") or 0) for r in v) / len(v)
    p(f"{k}: {len(v)} positions ({len(v)-len(closed)} open), settled {len(closed)}: {len(wins)}W {len(closed)-len(wins)}L, staked ${cost:,.0f}, pnl ${pnl:,.0f}, avg price {avg:.3f}")
    losers = [r for r in closed if r not in wins]
    for r in losers[:8]:
        p(f"   LOSS {r.get('event_title') or r.get('title')} | {r.get('outcome')} @ {r.get('avg_price')} cost ${float(r.get('entry_cost_usdc') or 0):,.0f} pnl {r.get('realized_pnl') or r.get('total_pnl')}")
first = min((r.get("first_entry_at") or "9") for r in rows); p("first entry: " + str(first))
# what scores does an exact-score event list?
ev = requests.get("https://gamma-api.polymarket.com/events", params={"slug": "epl-tot-ful-2026-12-03-exact-score"}, timeout=20).json()
if ev:
    qs = [m.get("groupItemTitle") or m.get("question") for m in ev[0].get("markets", [])]
    p(f"\nexact-score markets listed ({len(qs)}): {qs}")
open("PROBE.md", "w").write("\n".join(out))
