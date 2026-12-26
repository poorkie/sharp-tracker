"""One-off: how Novig prices 2- and 3-leg QB + receiver parlays this week (public, no keys).
Novig's assumed link = parlay price / (single prices multiplied), singles = order-book midpoints."""
import json, statistics as st, time, requests
from datetime import datetime, timezone
from sharp import sgp
H = "https://api.novig.com"
logs = json.load(open("state/ev_logs.json"))
team, rank = sgp._team_index(logs)
nfl = logs["nfl"]
evs, mkts = sgp.novig_props(datetime.now(timezone.utc))
idx = sgp.novig_index(evs, mkts)
mid_cache = {}
by_out = {o["outcomeId"]: m["marketId"] for m in mkts for o in m.get("outcomes") or [] if o.get("side") == "OVER"}


def mid(market_id, over_id):
    if market_id in mid_cache:
        return mid_cache[market_id]
    m = None
    try:
        b = requests.get(f"{H}/v3/public/catalog/markets/{market_id}/book", params={"depth": 1}, timeout=20).json()
        o = b.get("orders") or {}
        over = o.get(over_id) or []
        under = [x for k, v in o.items() if k != over_id for x in v]
        if over and under:
            bid, ask = float(over[0]["price"]), 1 - float(under[0]["price"])
            if 0 < ask - bid <= 0.08:
                m = (bid + ask) / 2
    except Exception:
        pass
    mid_cache[market_id] = m
    time.sleep(0.15)
    return m


def leg(e, p, mk):
    opts = e["legs"].get((p, mk)) or []
    rows = nfl.get(p) or []
    if not opts or len(rows) < 3:
        return None
    med = st.median(r[mk] for r in rows)
    s, oid = min(opts, key=lambda x: abs(x[0] - med))
    m = mid(by_out[oid], oid)
    return (oid, m, s) if m else None


out, t0 = [], time.time()
for eid, e in idx.items():
    if " @ " not in e["desc"] or not e["legs"] or time.time() - t0 > 900:
        continue
    teams = {}
    for (p, mk) in e["legs"]:
        if team.get(p):
            teams.setdefault(team[p], set()).add(p)
    for t, ps in teams.items():
        qbs = [p for p in ps if (p, "player_pass_yds") in e["legs"] and nfl.get(p)
               and st.median(r["player_pass_yds"] for r in nfl[p]) > 120]
        if not qbs:
            continue
        qb = max(qbs, key=lambda p: st.median(r["player_pass_yds"] for r in nfl[p]))
        own = sorted((rank[(t, p)], p) for p in ps if (t, p) in rank)
        opp = sorted((rank[(t2, p)], p) for t2, ps2 in teams.items() if t2 != t for p in ps2 if (t2, p) in rank)
        Q = leg(e, qb, "player_pass_yds")
        if not Q:
            continue
        R = {f"own{k}": leg(e, p, "player_reception_yds") for k, p in own[:3]}
        if opp:
            R["opp1"] = leg(e, opp[0][1], "player_reception_yds")
        for n, ks in (("2", ["own1"]), ("2", ["own2"]), ("2", ["own3"]), ("2", ["opp1"]),
                      ("3", ["own1", "own2"]), ("3", ["own1", "own3"]), ("3", ["own2", "own3"]), ("3", ["own1", "opp1"])):
            if not all(R.get(k) for k in ks):
                continue
            price = sgp.quote([Q[0]] + [R[k][0] for k in ks])
            time.sleep(1.05)
            if not price:
                continue
            prod = Q[1]
            for k in ks:
                prod *= R[k][1]
            out.append({"game": e["desc"], "qb": qb, "cat": f"{n}: QB + " + " + ".join(ks), "price": price,
                        "singles": [round(Q[1], 3)] + [round(R[k][1], 3) for k in ks], "novig_ratio": round(price / prod, 3)})
open("NOVIG_PROBE.json", "w").write(json.dumps(out, indent=1))
