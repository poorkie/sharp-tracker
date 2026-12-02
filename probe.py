"""One-off #2: PM US NBA game events + props."""
import json, requests
out = []; p = out.append
G = "https://gateway.polymarket.us"
tries = [{"seriesId": 4}, {"series_id": 4}, {"series": 4}, {"tagId": 5}, {"tag_id": 5}, {"tags": 5},
         {"sport": "nba"}, {"league": "nba"}, {"category": "sports", "query": "Suns"}, {"query": "Suns"}, {"search": "Suns"},
         {"slug": "nba-sac-phx-2026-12-02"}, {"eventType": "game"}, {"type": "game"}]
for t in tries:
    try:
        r = requests.get(f"{G}/v1/events", params={**t, "active": "true", "closed": "false", "limit": 20}, timeout=20)
        evs = r.json().get("events") or []
        p(f"{t} -> {r.status_code} {[(e.get('slug'), len(e.get('markets') or [])) for e in evs[:6]]}")
    except Exception as ex:
        p(f"{t} -> {ex}")
for path in ("/v1/sports/nba/events", "/v1/series/4/events", "/v1/events/sport/nba", "/v1/games", "/v1/sports/nba/games"):
    r = requests.get(G + path, params={"limit": 5}, timeout=20)
    p(f"GET {path} -> {r.status_code} {r.text[:300]}")
games = []
for t in tries:
    try:
        r = requests.get(f"{G}/v1/events", params={**t, "active": "true", "closed": "false", "limit": 100}, timeout=20)
        for e in r.json().get("events") or []:
            if " vs" in (e.get("title") or "") or "@" in (e.get("title") or ""):
                games.append(e)
    except Exception:
        pass
p(f"\ngame-like events: {len(games)}")
for e in games[:3]:
    r = requests.get(f"{G}/v1/events/slug/{e['slug']}", timeout=20)
    ev = r.json().get("event") or r.json()
    mk = ev.get("markets") or []
    p(f"\n{e['slug']} | {ev.get('title')} | {len(mk)} markets")
    kinds = {}
    for m in mk:
        kinds.setdefault(str(m.get("marketType") or m.get("sportsMarketType")), []).append(m)
    for k, v in kinds.items():
        p(f"  {k}: {len(v)}  e.g. {v[0].get('slug')} | {v[0].get('question')} | {v[0].get('outcomes')}")
open("PROBE.md", "w").write("\n".join(out))
