"""Weather unders backtest: NFL + college football totals on Kalshi.

For every settled Kalshi game total (KXNFLTOTAL, KXNCAAFTOTAL):
  - the game from ESPN: kickoff, venue (indoor or not, city/state), final score
  - the weather forecast for kickoff hour + 3h at the stadium as it stood 1, 3 and
    5 days before (Open-Meteo "previous runs" archive) and what actually happened
  - Kalshi prices every hour for the last 7 days: the market's implied total
    (where the over/under ladder crosses 50%) and the rung nearest 50/50
Strategies: buy the Under (No on the rung nearest 50/50) N days out when the
forecast says bad weather, then
  hold   = keep to the final score
  sell   = sell it all ~30 min before kickoff (profit from the line moving)
  half   = sell half before kickoff, hold half
Controls: same entry on every outdoor game, and on calm-weather games.
Writes WEATHER_BT.md.
"""
from __future__ import annotations

import json
import math
import re
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).parent
K = "https://api.elections.kalshi.com/trade-api/v2"
ESPN = "https://site.api.espn.com/apis/site/v2/sports/football"
FEE = 0.07
SERIES = {"nfl": "KXNFLTOTAL", "cfb": "KXNCAAFTOTAL"}
DAYS = (5, 3, 1)
s = requests.Session()
s.headers["User-Agent"] = "Mozilla/5.0 sharp-tracker"
STATES = {"AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
          "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia",
          "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
          "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts",
          "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana",
          "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico",
          "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
          "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
          "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
          "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming"}


def get(url, params=None, tries=6, sleep=0.0):
    for i in range(tries):
        try:
            r = s.get(url, params=params, timeout=40)
        except requests.RequestException:
            time.sleep(2 * (i + 1))
            continue
        if r.status_code == 429:
            time.sleep(2 * (i + 1))
            continue
        if r.status_code >= 400:
            return None
        if sleep:
            time.sleep(sleep)
        return r.json()
    return None


def ts(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def words(name):
    return [w for w in re.sub(r"[^a-z ]", " ", (name or "").lower().replace("&", " ")).split() if w not in ("the", "of")]


def team_match(kname, comp):
    """Kalshi's 'Dallas' / 'North Texas' vs an ESPN competitor."""
    t = comp.get("team") or {}
    k = words(kname)
    for field in ("location", "shortDisplayName", "displayName", "name", "abbreviation"):
        if words(t.get(field)) == k:
            return True
    disp = words(t.get("displayName"))
    return bool(k) and disp[:len(k)] == k


# ---------------- Kalshi ----------------

def settled_events(series, since):
    out, cursor = [], None
    for _ in range(100):
        p = {"series_ticker": series, "status": "settled", "limit": 200, "with_nested_markets": "true"}
        if cursor:
            p["cursor"] = cursor
        b = get(f"{K}/events", p, sleep=0.15) or {}
        evs = b.get("events") or []
        out += evs
        cursor = b.get("cursor")
        if not cursor or not evs:
            break
    keep = []
    for e in out:
        ms = [m for m in e.get("markets") or [] if m.get("strike_type") == "greater" and m.get("result") in ("yes", "no")]
        if not ms:
            continue
        rule = ms[0].get("rules_primary") or ""
        m = re.search(r"in the (.+?) vs (.+?) (?:Pro Football|college football|College Football|football) game originally scheduled for (\w+ \d+, \d{4})", rule)
        if not m:
            continue
        day = datetime.strptime(m.group(3), "%b %d, %Y").replace(tzinfo=timezone.utc)
        if day < since:
            continue
        keep.append({"event": e["event_ticker"], "a": m.group(1), "b": m.group(2), "day": day, "markets": ms})
    return keep


def candles(tickers, t0, t1):
    out = defaultdict(list)
    for i in range(0, len(tickers), 25):
        b = get(f"{K}/markets/candlesticks", {"market_tickers": ",".join(tickers[i:i + 25]), "start_ts": int(t0),
                                              "end_ts": int(t1), "period_interval": 60}, sleep=0.15) or {}
        for row in b.get("markets") or []:
            tk = row.get("market_ticker") or row.get("ticker")
            for c in row.get("candlesticks") or []:
                bid = float((c.get("yes_bid") or {}).get("close_dollars") or 0)
                ask = float((c.get("yes_ask") or {}).get("close_dollars") or 0)
                if 0 < bid < ask < 1:
                    out[tk].append((c["end_period_ts"], bid, ask))
    for v in out.values():
        v.sort()
    return out


def quote_at(series, t):
    q = None
    for row in series:
        if row[0] <= t:
            q = row
        else:
            break
    return q if q and t - q[0] <= 12 * 3600 else None


def snapshot(markets, cs, t):
    """Market at time t: implied total + the rung nearest 50/50."""
    rows = []
    for m in markets:
        q = quote_at(cs.get(m["ticker"], []), t)
        if q and q[2] - q[1] <= 0.10:
            rows.append((float(m["floor_strike"]), (q[1] + q[2]) / 2, q[1], q[2], m))
    if len(rows) < 2:
        return None
    rows.sort()
    near = min(rows, key=lambda r: abs(r[1] - 0.5))
    total = None
    for (s1, p1, *_), (s2, p2, *_) in zip(rows, rows[1:]):
        if p1 >= 0.5 >= p2 and p1 != p2:
            total = s1 + (p1 - 0.5) / (p1 - p2) * (s2 - s1)
            break
    return {"total": total, "strike": near[0], "mid": near[1], "bid": near[2], "ask": near[3], "ticker": near[4]["ticker"],
            "result": near[4]["result"]}


# ---------------- ESPN ----------------

def espn_game(sport, a, b, day):
    path = "nfl" if sport == "nfl" else "college-football"
    for d in (day, day + timedelta(days=1), day - timedelta(days=1)):
        p = {"dates": d.strftime("%Y%m%d")}
        if sport == "cfb":
            p.update({"groups": "80", "limit": "400"})
        body = get(f"{ESPN}/{path}/scoreboard", p) or {}
        for ev in body.get("events", []):
            comp = (ev.get("competitions") or [{}])[0]
            cs = comp.get("competitors") or []
            if len(cs) != 2:
                continue
            if (team_match(a, cs[0]) and team_match(b, cs[1])) or (team_match(a, cs[1]) and team_match(b, cs[0])):
                if not ((ev.get("status") or {}).get("type") or {}).get("completed"):
                    return None
                v = comp.get("venue") or {}
                addr = v.get("address") or {}
                return {"id": ev["id"], "kickoff": ev["date"], "indoor": bool(v.get("indoor")),
                        "venue": v.get("fullName"), "city": addr.get("city"), "state": addr.get("state"),
                        "points": sum(float(c.get("score") or 0) for c in cs), "name": ev.get("shortName")}
    return None


_geo = {}


def geocode(city, state):
    key = (city, state)
    if key in _geo:
        return _geo[key]
    res = None
    b = get("https://geocoding-api.open-meteo.com/v1/search", {"name": city, "count": 10, "countryCode": "US"}) or {}
    full = STATES.get(state or "", state)
    for r in b.get("results") or []:
        if not full or r.get("admin1") == full:
            res = (r["latitude"], r["longitude"])
            break
    _geo[key] = res
    return res


def weather(lat, lon, kickoff_iso):
    k = datetime.fromisoformat(kickoff_iso.replace("Z", "+00:00"))
    hours = [(k + timedelta(hours=h)).strftime("%Y-%m-%dT%H:00") for h in range(0, 4)]
    vars_ = []
    for base in ("wind_speed_10m", "precipitation", "snowfall"):
        vars_.append(base)
        vars_ += [f"{base}_previous_day{n}" for n in DAYS]
    b = get("https://previous-runs-api.open-meteo.com/v1/forecast", {
        "latitude": lat, "longitude": lon, "start_date": k.date().isoformat(),
        "end_date": (k + timedelta(hours=4)).date().isoformat(), "hourly": ",".join(vars_),
        "wind_speed_unit": "mph", "precipitation_unit": "inch", "timezone": "GMT"})
    if not b:
        return None
    hr = b.get("hourly") or {}
    idx = [i for i, t in enumerate(hr.get("time") or []) if t in hours]
    if not idx:
        return None

    def avg(var):
        vals = [hr.get(var, [None] * 999)[i] for i in idx]
        vals = [v for v in vals if v is not None]
        return sum(vals) / len(vals) if vals else None
    out = {"actual": {"wind": avg("wind_speed_10m"), "rain": avg("precipitation"), "snow": avg("snowfall")}}
    for n in DAYS:
        out[n] = {"wind": avg(f"wind_speed_10m_previous_day{n}"), "rain": avg(f"precipitation_previous_day{n}"),
                  "snow": avg(f"snowfall_previous_day{n}")}
    return out


# ---------------- run ----------------

def collect():
    rows = []
    since = datetime(2024, 8, 1, tzinfo=timezone.utc)
    for sport, series in SERIES.items():
        evs = settled_events(series, since)
        print(sport, len(evs), "settled total events")
        for i, e in enumerate(evs):
            try:
                g = espn_game(sport, e["a"], e["b"], e["day"])
                if not g:
                    continue
                kt = ts(g["kickoff"])
                cs = candles([m["ticker"] for m in e["markets"]], kt - 7 * 86400, kt)
                snaps = {n: snapshot(e["markets"], cs, kt - n * 86400) for n in DAYS}
                snaps[0] = snapshot(e["markets"], cs, kt - 1800)
                wx = None
                if not g["indoor"] and g["city"]:
                    ll = geocode(g["city"], g["state"])
                    if ll:
                        wx = weather(ll[0], ll[1], g["kickoff"])
                rows.append({"sport": sport, "event": e["event"], "game": g["name"], "kickoff": g["kickoff"],
                             "indoor": g["indoor"], "venue": g["venue"], "points": g["points"], "wx": wx,
                             "snaps": snaps, "markets": {m["ticker"]: m["result"] for m in e["markets"]},
                             "series": {sn["ticker"]: cs.get(sn["ticker"], []) for sn in snaps.values() if sn}})
            except Exception as ex:
                print("skip", e["event"], ex)
            if i % 50 == 0:
                print(sport, i, len(rows))
    return rows


def trade(r, n):
    """Buy the Under N days out on the rung nearest 50/50; returns per-$ results for hold/sell/half."""
    e = r["snaps"].get(n)
    if not e:
        return None
    cost_p = 1 - e["bid"]
    cost = cost_p + FEE * cost_p * (1 - cost_p)
    win = r["markets"].get(e["ticker"]) == "no"
    hold = (1 if win else 0) - cost
    kq = quote_at(r["series"].get(e["ticker"], []), ts(r["kickoff"]) - 1800)
    if kq:
        sp = 1 - kq[2]                       # sell No = hit the No bid = 1 - yes ask
        sell = sp - FEE * sp * (1 - sp) - cost
    else:
        sell = hold                          # no quote near kickoff: had to hold
    k0 = r["snaps"].get(0)
    move = (k0["total"] - e["total"]) if k0 and k0.get("total") is not None and e.get("total") is not None else None
    return {"cost": cost, "hold": hold, "sell": sell, "half": (hold + sell) / 2, "win": win, "move": move,
            "entry_total": e.get("total"), "points": r["points"]}


def summarize(trades):
    if not trades:
        return None
    n = len(trades)
    st = sum(t["cost"] for t in trades)
    out = {"n": n, "under_hit": sum(t["win"] for t in trades) / n,
           "need": st / n}
    for k in ("hold", "sell", "half"):
        out[k] = sum(t[k] for t in trades) / st
    mv = [t["move"] for t in trades if t["move"] is not None]
    out["move"] = sum(mv) / len(mv) if mv else None
    var = sum(t["cost"] * (1 - t["cost"]) for t in trades)
    out["z"] = (sum(t["win"] for t in trades) - st) / math.sqrt(var) if var else 0
    return out


def md_row(name, sm):
    if not sm:
        return f"| {name} | 0 | | | | | | | |"
    mv = f"{sm['move']:+.1f}" if sm["move"] is not None else "–"
    return (f"| {name} | {sm['n']} | {sm['under_hit']:.0%} | {sm['need']:.0%} | {sm['hold']:+.1%} | {sm['sell']:+.1%} | "
            f"{sm['half']:+.1%} | {mv} | {sm['z']:+.2f} |")


def report(rows):
    L = ["# Weather unders backtest (Kalshi football totals)", "",
         f"Run {datetime.now(timezone.utc):%b %d, %Y}. {len(rows)} games with Kalshi prices and an ESPN result "
         f"({sum(r['sport'] == 'nfl' for r in rows)} NFL, {sum(r['sport'] == 'cfb' for r in rows)} college). "
         "Each bet buys the Under (No) on the Kalshi rung nearest 50/50 at the time, fee included. "
         "Weather = average over kickoff hour + 3 hours, as forecast N days before (Open-Meteo archive). "
         "**Hold** = to the final score; **Sell** = sell it all 30 min before kickoff; **Half** = half each. "
         "Returns are per $ risked. **Line move** = change in Kalshi's implied total from entry to kickoff (negative = moved toward the Under). "
         "|z| under 2 is within normal luck.", ""]
    for sport in ("nfl", "cfb", "all"):
        sr = [r for r in rows if sport == "all" or r["sport"] == sport]
        if not sr:
            continue
        L += [f"## {'NFL' if sport == 'nfl' else 'College' if sport == 'cfb' else 'NFL + college'}", ""]
        for n in DAYS:
            L += [f"### Bet {n} day{'s' if n > 1 else ''} before kickoff", "",
                  "| Games | Bets | Under hit | Needed | Hold | Sell before KO | Half/half | Line move | z |",
                  "|---|---|---|---|---|---|---|---|---|"]
            outdoor = [r for r in sr if not r["indoor"] and r["wx"] and r["wx"].get(n) and r["wx"][n]["wind"] is not None]
            fc = lambda r: r["wx"][n]
            groups = [
                ("Indoor (control)", [r for r in sr if r["indoor"]]),
                ("Outdoor, all", outdoor),
                ("Outdoor, calm (<10 mph)", [r for r in outdoor if fc(r)["wind"] < 10]),
                ("Wind 12+ mph forecast", [r for r in outdoor if fc(r)["wind"] >= 12]),
                ("Wind 15+ mph forecast", [r for r in outdoor if fc(r)["wind"] >= 15]),
                ("Wind 20+ mph forecast", [r for r in outdoor if fc(r)["wind"] >= 20]),
                ("Rain 0.05+ in/hr forecast", [r for r in outdoor if (fc(r)["rain"] or 0) >= 0.05]),
                ("Snow forecast", [r for r in outdoor if (fc(r)["snow"] or 0) > 0.05]),
                ("Any bad weather (wind 15+, rain, or snow)", [r for r in outdoor if fc(r)["wind"] >= 15 or (fc(r)["rain"] or 0) >= 0.05 or (fc(r)["snow"] or 0) > 0.05]),
            ]
            for name, g in groups:
                L.append(md_row(name, summarize([t for r in g if (t := trade(r, n))])))
            L.append("")
    # forecast accuracy
    acc = []
    for r in rows:
        if r["wx"] and r["wx"].get("actual") and r["wx"]["actual"]["wind"] is not None:
            for n in DAYS:
                if r["wx"].get(n) and r["wx"][n]["wind"] is not None:
                    acc.append((n, r["wx"][n]["wind"], r["wx"]["actual"]["wind"]))
    if acc:
        L += ["## How good are the wind forecasts?", "", "| Days out | Games | Avg miss (mph) | Forecast 15+ that ended 15+ |", "|---|---|---|---|"]
        for n in DAYS:
            a = [x for x in acc if x[0] == n]
            hi = [x for x in a if x[1] >= 15]
            L.append(f"| {n} | {len(a)} | {sum(abs(x[1] - x[2]) for x in a) / len(a):.1f} | "
                     f"{(sum(x[2] >= 15 for x in hi) / len(hi)) if hi else 0:.0%} of {len(hi)} |")
        L.append("")
    (ROOT / "WEATHER_BT.md").write_text("\n".join(L) + "\n")
    print("\n".join(L))


def main():
    rows = collect()
    report(rows)


if __name__ == "__main__":
    main()
