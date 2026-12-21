"""One-off: Novig public NFL prop markets + a parlay quote (no keys)."""
import json, requests
H = "https://api.novig.com"
out = {}
ev = requests.get(f"{H}/v3/public/catalog/events", params={"league": "NFL", "limit": 100}, timeout=30).json()
evs = ev.get("items") or []
out["events"] = [(e["eventId"], e["description"], e["status"], e["startsTs"]) for e in evs]
kc = next((e for e in evs if "Kansas City" in e["description"] and "New England" in e["description"]), None)
if kc:
    ms = requests.get(f"{H}/v3/public/catalog/markets", params={"event": kc["eventId"], "marketType": "PASSING_YARDS,RECEIVING_YARDS",
                                                                 "limit": 2000}, timeout=30).json().get("items") or []
    out["n_markets"] = len(ms)
    out["sample"] = ms[:3]
    pick = {}
    for m in ms:
        d = m.get("description", "")
        if ("Mahomes" in d and m.get("strike") == "229.5") or ("Hollins" in d and m.get("strike") == "27.5"):
            pick[d] = m
    out["picked"] = pick
    legs = [next(o["outcomeId"] for o in m["outcomes"] if o.get("side") == "OVER") for m in pick.values()]
    if len(legs) == 2:
        r = requests.post(f"{H}/rfq/v2/quote/unauthenticated", json={"outcomeIds": legs}, timeout=30)
        out["quote"] = {"status": r.status_code, "body": r.text[:500]}
        for m in pick.values():
            b = requests.get(f"{H}/v3/public/catalog/markets/{m['marketId']}/book", params={"depth": 3}, timeout=30)
            out.setdefault("books", {})[m["description"]] = b.json() if b.ok else b.text[:300]
open("NOVIG_PROBE.json", "w").write(json.dumps(out, indent=1))
