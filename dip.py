"""Buy-the-dip test for in-game Elite picks. Writes DIP.md.

For every graded in-game pick: after the pick was logged, did the price of
that side later fall D cents or more below the price we logged it at? If we
had bought then (at the dip price + 1c, since history is trade prices, not
the ask), would it have made money?

Compared against the original pick at the logged price, and against "luck"
(the dip price as the chance of winning).
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from sharp import api

ROOT = Path(__file__).parent
DIPS = [0.10, 0.15, 0.20, 0.30]
SLIP = 0.01
MIN_PRICE = 0.05          # don't count "dips" to near-dead prices below 5c


def stats(rows, key):
    if not rows:
        return None
    w = sum(r["win"] for r in rows)
    ex = sum(r[key] for r in rows)
    var = sum(r[key] * (1 - r[key]) for r in rows)
    pnl = sum((1 / r[key] - 1) if r["win"] else -1 for r in rows)
    return {"n": len(rows), "w": w, "roi": pnl / len(rows), "z": (w - ex) / math.sqrt(var) if var else 0,
            "avg_price": ex / len(rows)}


def fmt(s):
    if not s:
        return "| – | – | – | – | – |"
    return f"| {s['n']} | {s['w']}-{s['n'] - s['w']} | {s['avg_price']:.2f} | {s['roi']:+.1%} | {s['z']:+.2f} |"


def main():
    picks = [e for e in json.loads((ROOT / "state/ingame.json").read_text()) if e.get("result") in ("WIN", "LOSS")]
    cids = sorted({e["cid"] for e in picks})
    tokens = {}
    for m in api.markets_by_condition(cids, closed=True) + api.markets_by_condition(cids, closed=False):
        cid = m.get("conditionId") or m.get("condition_id")
        tok = api.parse_json_list(m.get("clobTokenIds"))
        if cid and tok:
            tokens[cid] = tok
    rows = []
    for e in picks:
        tok = (tokens.get(e["cid"]) or [None] * 9)[e["idx"]]
        if not tok:
            continue
        t0 = int(datetime.fromisoformat(e["alerted_at"]).timestamp())
        try:
            hist = api.price_history(tok, t0, t0 + 6 * 3600, fidelity_min=1)
        except Exception:
            continue
        hist = [h for h in hist if int(h["t"]) >= t0]
        if not hist:
            continue
        ref = float(e.get("a_price") or e["fill_price"])
        r = {"sport": e["sport"], "type": e["market_type"], "elites": len(e["elite_wallets"]),
             "win": e["result"] == "WIN", "ref": ref, "strict": e["sport"] in ("dota2", "lol", "atp", "wta")
             and len(e["elite_wallets"]) >= 3 and 0.35 <= ref <= 0.65}
        for d in DIPS:
            hit = next((float(h["p"]) for h in hist if float(h["p"]) <= ref - d and float(h["p"]) >= MIN_PRICE), None)
            r[f"dip{int(d * 100)}"] = round(hit + SLIP, 4) if hit is not None else None
        rows.append(r)

    L = ["# Buy-the-dip test (in-game Elite picks)", "",
         f"{len(rows)} graded picks with price history. A 'dip' = the side's price later fell D cents or more "
         f"below the logged price (but stayed >= {int(MIN_PRICE * 100)}c); we buy at the dip + {int(SLIP * 100)}c. "
         "z compares wins with the price paid (0 = no edge).", "",
         "| Group | Bets | Record | Avg price | ROI | z |", "|---|---|---|---|---|---|"]
    for name, sel in (("All picks", lambda r: True), ("Dota 2 / LoL / tennis", lambda r: r["sport"] in ("dota2", "lol", "atp", "wta")),
                      ("Strict auto-bet filter", lambda r: r["strict"])):
        base = [r for r in rows if sel(r)]
        L.append(f"| **{name}: original pick** " + fmt(stats([dict(r, p=r['ref']) for r in base], "p")))
        for d in DIPS:
            k = f"dip{int(d * 100)}"
            dd = [dict(r, p=r[k]) for r in base if r[k] is not None]
            L.append(f"| {name}: buy after a {int(d * 100)}c+ dip ({len(dd)} of {len(base)} dipped) " + fmt(stats(dd, "p")))
        L.append("|  |  |  |  |  |  |")
    by = defaultdict(list)
    for r in rows:
        if r["dip15"] is not None:
            by[r["sport"]].append(dict(r, p=r["dip15"]))
    L += ["", "## 15c+ dip, by sport", "| Sport | Bets | Record | Avg price | ROI | z |", "|---|---|---|---|---|---|"]
    for sp, v in sorted(by.items(), key=lambda kv: -len(kv[1])):
        L.append(f"| {sp} " + fmt(stats(v, "p")))
    (ROOT / "DIP.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
