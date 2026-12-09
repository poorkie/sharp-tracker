"""Weather unders practice tracker (no money): NFL + college football totals on Kalshi.

Each run (every 10 min with the scan, but it only does work when something is due):
  1. Daily look (from 9am CT): every open Kalshi NFL / college total for a game in
     the next 6 days. For each game the first time it's seen, and again the first
     time its forecast turns bad, log a practice Under on the Kalshi rung nearest
     50/50: price, Kalshi's implied total, and the kickoff-hour forecast
     (Open-Meteo) for wind, rain and snow. Indoor and calm games are logged too:
     they're the comparison.
  2. 20-60 min before kickoff: the price you could sell that Under for, and the
     implied total then (did the line move toward the Under?).
  3. After the game: Kalshi's result.
Record: hold to the end, sell it all before kickoff, or half and half; for
bad-weather games vs calm outdoor vs indoor.
"""
from __future__ import annotations

import logging
import math
import re
from datetime import datetime, timedelta, timezone

import requests

log = logging.getLogger(__name__)

K = "https://api.elections.kalshi.com/trade-api/v2"
ESPN = "https://site.api.espn.com/apis/site/v2/sports/football"
SERIES = {"nfl": "KXNFLTOTAL", "cfb": "KXNCAAFTOTAL"}
FEE = 0.07
WIND_BAD = 15.0          # mph, average over the game
RAIN_BAD = 0.05          # inches per hour
SNOW_BAD = 0.05          # inches per hour
DAYS_AHEAD = 6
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

_s = requests.Session()
_s.headers["User-Agent"] = "Mozilla/5.0 sharp-tracker"


def _get(url, params=None):
    try:
        r = _s.get(url, params=params, timeout=30)
        return r.json() if r.ok else None
    except (requests.RequestException, ValueError):
        return None


def _ts(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def _words(name):
    return [w for w in re.sub(r"[^a-z ]", " ", (name or "").lower().replace("&", " ")).split() if w not in ("the", "of")]


def team_match(kname, comp):
    t = comp.get("team") or {}
    k = _words(kname)
    for f in ("location", "shortDisplayName", "displayName", "name", "abbreviation"):
        if _words(t.get(f)) == k:
            return True
    disp = _words(t.get("displayName"))
    return bool(k) and disp[:len(k)] == k


def fee(p):
    return FEE * p * (1 - p)


# ---------------- Kalshi ----------------

def open_events(series):
    out, cursor = [], None
    for _ in range(10):
        p = {"series_ticker": series, "status": "open", "limit": 200, "with_nested_markets": "true"}
        if cursor:
            p["cursor"] = cursor
        b = _get(f"{K}/events", p) or {}
        out += b.get("events") or []
        cursor = b.get("cursor")
        if not cursor:
            break
    return out


def parse_event(e):
    ms = [m for m in e.get("markets") or [] if m.get("strike_type") == "greater"]
    if not ms:
        return None
    m = re.search(r"in the (.+?) vs (.+?) (?:Pro Football|college football|College Football|football) game "
                  r"originally scheduled for (\w+ \d+, \d{4})", ms[0].get("rules_primary") or "")
    if not m:
        return None
    return {"event": e["event_ticker"], "a": m.group(1), "b": m.group(2),
            "day": datetime.strptime(m.group(3), "%b %d, %Y").replace(tzinfo=timezone.utc), "markets": ms}


def snapshot(markets):
    """Live: implied total + the rung nearest 50/50 (yes bid/ask)."""
    rows = []
    for m in markets:
        bid, ask = float(m.get("yes_bid_dollars") or 0), float(m.get("yes_ask_dollars") or 0)
        if 0 < bid < ask < 1 and ask - bid <= 0.10 and m.get("floor_strike") is not None:
            rows.append((float(m["floor_strike"]), (bid + ask) / 2, bid, ask, m["ticker"]))
    if len(rows) < 2:
        return None
    rows.sort()
    near = min(rows, key=lambda r: abs(r[1] - 0.5))
    total = None
    for (s1, p1, *_), (s2, p2, *_) in zip(rows, rows[1:]):
        if p1 >= 0.5 >= p2 and p1 != p2:
            total = round(s1 + (p1 - 0.5) / (p1 - p2) * (s2 - s1), 1)
            break
    return {"total": total, "strike": near[0], "bid": near[2], "ask": near[3], "ticker": near[4]}


def market(ticker):
    return (_get(f"{K}/markets/{ticker}") or {}).get("market")


# ---------------- ESPN + weather ----------------

def find_game(sport, a, b, day):
    path = "nfl" if sport == "nfl" else "college-football"
    for d in (day, day + timedelta(days=1), day - timedelta(days=1)):
        p = {"dates": d.strftime("%Y%m%d")}
        if sport == "cfb":
            p.update({"groups": "80", "limit": "400"})
        for ev in (_get(f"{ESPN}/{path}/scoreboard", p) or {}).get("events", []):
            comp = (ev.get("competitions") or [{}])[0]
            cs = comp.get("competitors") or []
            if len(cs) == 2 and ((team_match(a, cs[0]) and team_match(b, cs[1])) or
                                 (team_match(a, cs[1]) and team_match(b, cs[0]))):
                v = comp.get("venue") or {}
                addr = v.get("address") or {}
                return {"kickoff": ev["date"], "indoor": bool(v.get("indoor")), "venue": v.get("fullName"),
                        "city": addr.get("city"), "state": addr.get("state"), "name": ev.get("shortName"),
                        "espn_id": ev["id"]}
    return None


def geocode(city, state, cache):
    key = f"{city}|{state}"
    if key in cache:
        return cache[key]
    full = STATES.get(state or "", state)
    res = None
    for r in (_get("https://geocoding-api.open-meteo.com/v1/search",
                   {"name": city, "count": 10, "countryCode": "US"}) or {}).get("results") or []:
        if not full or r.get("admin1") == full:
            res = [r["latitude"], r["longitude"]]
            break
    cache[key] = res
    return res


def forecast(lat, lon, kickoff_iso):
    k = _ts(kickoff_iso)
    want = {(k + timedelta(hours=h)).strftime("%Y-%m-%dT%H:00") for h in range(4)}
    b = _get("https://api.open-meteo.com/v1/forecast", {
        "latitude": lat, "longitude": lon, "hourly": "wind_speed_10m,wind_gusts_10m,precipitation,snowfall,temperature_2m",
        "wind_speed_unit": "mph", "precipitation_unit": "inch", "temperature_unit": "fahrenheit",
        "timezone": "GMT", "forecast_days": 16})
    hr = (b or {}).get("hourly") or {}
    idx = [i for i, t in enumerate(hr.get("time") or []) if t in want]
    if not idx:
        return None

    def avg(v):
        xs = [hr[v][i] for i in idx if hr.get(v) and hr[v][i] is not None]
        return round(sum(xs) / len(xs), 2) if xs else None
    return {"wind": avg("wind_speed_10m"), "gust": avg("wind_gusts_10m"), "rain": avg("precipitation"),
            "snow": avg("snowfall"), "temp": avg("temperature_2m")}


def is_bad(fc):
    if not fc:
        return False
    return (fc.get("wind") or 0) >= WIND_BAD or (fc.get("rain") or 0) >= RAIN_BAD or (fc.get("snow") or 0) >= SNOW_BAD


def why(fc):
    if not fc:
        return ""
    bits = []
    if (fc.get("wind") or 0) >= WIND_BAD:
        bits.append(f"wind {fc['wind']:.0f} mph")
    if (fc.get("rain") or 0) >= RAIN_BAD:
        bits.append(f"rain {fc['rain']:.2f} in/hr")
    if (fc.get("snow") or 0) >= SNOW_BAD:
        bits.append(f"snow {fc['snow']:.2f} in/hr")
    return ", ".join(bits)


# ---------------- tracker ----------------

def daily(state, now):
    """Log entries for upcoming games (first sighting + first time the forecast turns bad)."""
    games = state.setdefault("games", {})
    geo = state.setdefault("geo", {})
    entries = state.setdefault("entries", [])
    have = {(e["event"], e["kind"]) for e in entries}
    n_new = 0
    for sport, series in SERIES.items():
        for e in open_events(series):
            pe = parse_event(e)
            if not pe or pe["day"] > now + timedelta(days=DAYS_AHEAD + 1):
                continue
            g = games.get(pe["event"])
            if not g:
                info = find_game(sport, pe["a"], pe["b"], pe["day"])
                if not info:
                    continue
                g = games[pe["event"]] = {"sport": sport, **info}
            ko = _ts(g["kickoff"])
            if not now < ko - timedelta(hours=2) or ko > now + timedelta(days=DAYS_AHEAD):
                continue
            fc = None
            if not g["indoor"] and g.get("city"):
                ll = geocode(g["city"], g.get("state"), geo)
                fc = forecast(*ll, g["kickoff"]) if ll else None
            g.setdefault("forecasts", {})[now.date().isoformat()] = fc
            snap = snapshot(pe["markets"])
            if not snap:
                continue
            kinds = []
            if (pe["event"], "first") not in have:
                kinds.append("first")
            if is_bad(fc) and (pe["event"], "flag") not in have:
                kinds.append("flag")
            for kind in kinds:
                no_cost = 1 - snap["bid"]
                entries.append({"event": pe["event"], "kind": kind, "sport": sport, "game": g["name"],
                                "venue": g["venue"], "indoor": g["indoor"], "kickoff": g["kickoff"],
                                "logged_at": now.isoformat(), "days_out": round((ko - now).total_seconds() / 86400, 1),
                                "forecast": fc, "bad": is_bad(fc), "why": why(fc),
                                "ticker": snap["ticker"], "strike": snap["strike"], "total_in": snap["total"],
                                "cost": round(no_cost + fee(no_cost), 4),
                                "exit": None, "total_out": None, "result": None, "points": None})
                have.add((pe["event"], kind))
                n_new += 1
    state["last_daily"] = now.isoformat()
    return n_new


def exits(state, now):
    """20-60 min before kickoff: what the Under could be sold for, and the implied total."""
    n = 0
    for e in state.get("entries", []):
        if e["exit"] is not None:
            continue
        mins = (_ts(e["kickoff"]) - now).total_seconds() / 60
        if 15 <= mins <= 60:
            m = market(e["ticker"])
            if not m:
                continue
            ask = float(m.get("yes_ask_dollars") or 0)
            if 0 < ask < 1:
                sp = 1 - ask
                e["exit"] = round(sp - fee(sp), 4)
                e["exit_at"] = now.isoformat()
            ev = _get(f"{K}/events/{e['event']}", {"with_nested_markets": "true"}) or {}
            snap = snapshot((ev.get("event") or {}).get("markets") or ev.get("markets") or [])
            e["total_out"] = snap["total"] if snap else None
            n += 1
    return n


def settle(state, now):
    n = 0
    for e in state.get("entries", []):
        if e["result"] is not None or now < _ts(e["kickoff"]) + timedelta(hours=3, minutes=30):
            continue
        m = market(e["ticker"])
        if m and m.get("result") in ("yes", "no"):
            e["result"] = "WIN" if m["result"] == "no" else "LOSS"      # we hold the Under (No)
            n += 1
    return n


def pnl(e):
    """Per $1 risked: hold, sell before kickoff, half and half."""
    if e["result"] is None:
        return None
    hold = ((1 if e["result"] == "WIN" else 0) - e["cost"]) / e["cost"]
    sell = (e["exit"] - e["cost"]) / e["cost"] if e["exit"] is not None else hold
    return {"hold": hold, "sell": sell, "half": (hold + sell) / 2}


def group(rows):
    done = [(e, p) for e in rows if (p := pnl(e))]
    out = {"n": len(done), "pending": sum(e["result"] is None for e in rows)}
    if done:
        out["under_hit"] = round(sum(e["result"] == "WIN" for e, _ in done) / len(done), 3)
        for k in ("hold", "sell", "half"):
            out[k] = round(sum(p[k] for _, p in done) / len(done), 4)
        mv = [e["total_out"] - e["total_in"] for e, _ in done if e.get("total_out") is not None and e.get("total_in") is not None]
        out["move"] = round(sum(mv) / len(mv), 2) if mv else None
    return out


def site_data(state, now):
    es = state.get("entries", [])
    first = [e for e in es if e["kind"] == "first"]
    flags = [e for e in es if e["kind"] == "flag"]
    games = state.get("games", {})

    def latest(e):
        fcs = {k: v for k, v in (games.get(e["event"], {}).get("forecasts") or {}).items() if v}
        return fcs[max(fcs)] if fcs else None
    upcoming = sorted([dict(e, latest_forecast=latest(e)) for e in flags if _ts(e["kickoff"]) > now],
                      key=lambda e: e["kickoff"])
    graded = sorted([e for e in es if e["result"] is not None], key=lambda e: e["kickoff"], reverse=True)[:80]
    return {"updated": now.isoformat(),
            "rules": {"wind": WIND_BAD, "rain": RAIN_BAD, "snow": SNOW_BAD},
            "upcoming": upcoming,
            "groups": {"Bad-weather forecast (flagged)": group(flags),
                       "Bad weather, NFL only": group([e for e in flags if e["sport"] == "nfl"]),
                       "Bad weather, college only": group([e for e in flags if e["sport"] == "cfb"]),
                       "Outdoor, calm (comparison)": group([e for e in first if not e["indoor"] and not e["bad"]]),
                       "Indoor (comparison)": group([e for e in first if e["indoor"]])},
            "graded": graded}


def run(state, now):
    """Does only what's due. Returns True if anything changed."""
    from zoneinfo import ZoneInfo
    ct = now.astimezone(ZoneInfo("America/Chicago"))
    changed = False
    last = state.get("last_daily")
    if ct.hour >= 9 and (not last or _ts(last).astimezone(ZoneInfo("America/Chicago")).date() < ct.date()):
        n = daily(state, now)
        log.info("weather: daily look, %d new practice entries", n)
        changed = True
    if exits(state, now):
        changed = True
    if settle(state, now):
        changed = True
    return changed
