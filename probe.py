"""One-off #3: PM US prop market fields + price endpoints."""
import json, requests, time
out = []; p = out.append
G = "https://gateway.polymarket.us"
ev = requests.get(f"{G}/v1/events/slug/nba-mem-det-2026-12-02", timeout=20).json()
ev = ev.get("event") or ev
props = [m for m in ev.get("markets", []) if m.get("marketType") == "props"]
p("prop market keys: " + str(sorted(props[0].keys())))
p(json.dumps(props[0])[:1500])
qs = sorted({ " ".join(m["question"].split(" record at least ")[1].split(" in ")[0].split()[1:]) for m in props if " record at least " in m.get("question","")})
p("stat phrases: " + str(qs))
slug = props[0]["slug"]
for path in (f"/v1/markets/{slug}/bbo", f"/v1/markets/{slug}/book", f"/v1/markets/bbo?slugs={slug},{props[1]['slug']}",
             f"/v1/bbo?slugs={slug}", f"/v1/markets/{slug}"):
    r = requests.get(G + path, timeout=20)
    p(f"GET {path[:90]} -> {r.status_code} {r.text[:600]}")
t = time.time(); n = 0
for m in props[:40]:
    r = requests.get(f"{G}/v1/markets/{m['slug']}/bbo", timeout=20); n += r.ok
p(f"40 bbo calls: {n} ok in {time.time()-t:.1f}s")
open("PROBE.md", "w").write("\n".join(out))
