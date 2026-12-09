import json, requests
out = []
K = "https://api.elections.kalshi.com/trade-api/v2"
for st in ("KXNFLTOTAL", "KXNFLGAME", "KXNCAAFTOTAL", "KXNFLSPREAD"):
    r = requests.get(f"{K}/markets", params={"series_ticker": st, "status": "settled", "limit": 5}, timeout=30)
    ms = r.json().get("markets", []) if r.ok else []
    out.append(f"## {st}: status {r.status_code}, {len(ms)} settled sample")
    for m in ms[:3]:
        out.append(json.dumps({k: m.get(k) for k in ("ticker", "event_ticker", "title", "subtitle", "yes_sub_title", "floor_strike", "strike_type",
                                                    "open_time", "close_time", "occurrence_datetime", "result", "volume", "rules_primary")})[:700])
# find series list for football totals
r = requests.get(f"{K}/series", params={"category": "Sports"}, timeout=30)
if r.ok:
    ss = r.json().get("series", [])
    out.append("football-ish series: " + json.dumps([(s["ticker"], s.get("title")) for s in ss if any(w in (s.get("title") or "").lower() for w in ("football", "nfl", "ncaaf", "college"))][:60]))
om = requests.get("https://historical-forecast-api.open-meteo.com/v1/forecast", params={
    "latitude": 42.77, "longitude": -78.79, "start_date": "2025-12-14", "end_date": "2025-12-14",
    "hourly": "wind_speed_10m,wind_gusts_10m,precipitation,snowfall,temperature_2m", "wind_speed_unit": "mph"}, timeout=30)
out.append("open-meteo historical forecast: " + str(om.status_code) + " " + om.text[:400])
pv = requests.get("https://previous-runs-api.open-meteo.com/v1/forecast", params={
    "latitude": 42.77, "longitude": -78.79, "start_date": "2025-12-14", "end_date": "2025-12-14",
    "hourly": "wind_speed_10m_previous_day5,wind_speed_10m_previous_day3,wind_speed_10m_previous_day1,wind_speed_10m", "wind_speed_unit": "mph"}, timeout=30)
out.append("open-meteo previous runs: " + str(pv.status_code) + " " + pv.text[:600])
open("PROBE.md", "w").write("\n\n".join(out))
