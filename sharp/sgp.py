"""Same-game parlay checker for Novig (NFL, practice only: never bets).

Novig's parlay prices come from market makers. Dec 20 test (NE @ KC) suggested they
use rough correlation guesses: QB + his #2 receiver priced like a #3, and QB + an
OPPOSING receiver priced as if the legs work against each other, while this season's
box scores show almost no link. This module checks every QB + receiver 2-leg parlay:

  1. fair chance of each leg from the sharp sportsbooks (ev.fair_over at the main
     line, moved to Novig's line with a normal curve),
  2. how often the two legs hit together, from this season's ESPN box scores
     (phi correlation by receiver type: own #1-#4, opposing top 3),
  3. Novig's live parlay price (free public quote endpoint, no key),
  4. value = fair joint chance / Novig price - 1. +5% or more is logged as a pick.

Picks are graded from ESPN box scores. Website only.
"""
from __future__ import annotations

import logging
import math
import re
import statistics as st
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from statistics import NormalDist

import requests

from . import espn, ev

log = logging.getLogger(__name__)

NOVIG = "https://api.novig.com"
NOVIG_TYPE = {"player_pass_yds": "PASSING_YARDS", "player_reception_yds": "RECEIVING_YARDS"}
MIN_EV = 0.05          # log as a pick at +5% or more
MAX_EV = 0.60          # bigger "edges" are almost always a bad match or stale price
MAX_QUOTES = 140       # Novig allows ~1 quote a second
TIME_BUDGET = 150      # seconds of quoting per scan (the props step has a 9-minute limit)
MIN_GAMES = 6          # games a player needs in the logs to be ranked / measured
N = NormalDist()


def nm(s: str) -> str:
    return espn.norm(s or "")


# ---------------- correlation from box scores ----------------

def _team_index(logs: dict) -> tuple[dict, dict]:
    """(latest team per player, receiver rank per (team, player) by season rec yds/game)."""
    nfl = logs.get("nfl") or {}
    team = {p: rows[-1]["team"] for p, rows in nfl.items() if rows}
    by_team = defaultdict(list)
    for p, rows in nfl.items():
        if (len(rows) >= MIN_GAMES and st.mean(r.get("player_pass_yds") or 0 for r in rows) < 20     # not QBs
                and st.mean(r.get("player_rush_yds") or 0 for r in rows) <= 25):                     # not RBs
            by_team[rows[-1]["team"]].append((st.mean(r.get("player_reception_yds") or 0 for r in rows), p))
    rank = {}
    for t, lst in by_team.items():
        for i, (_, p) in enumerate(sorted(lst, reverse=True)[:4]):
            rank[(t, p)] = i + 1
    return team, rank


def correlations(logs: dict) -> dict:
    """phi between "QB over his median passing yards" and "receiver over his median
    receiving yards", by receiver type. {cat: {"phi", "ratio", "n"}}."""
    nfl = logs.get("nfl") or {}
    med = {p: {k: st.median(r.get(k) or 0 for r in rows) for k in ("player_pass_yds", "player_reception_yds")}
           for p, rows in nfl.items() if len(rows) >= MIN_GAMES}
    _, rank = _team_index(logs)
    games = defaultdict(dict)
    for p, rows in nfl.items():
        for r in rows:
            games[(r["game"], r["team"])][p] = r
    by_game = defaultdict(list)
    for (g, t), pl in games.items():
        by_game[g].append((t, pl))
    cnt = defaultdict(lambda: [0, 0, 0, 0])
    for (g, t), pl in games.items():
        qbs = [(r.get("player_pass_yds") or 0, p) for p, r in pl.items() if (r.get("player_pass_yds") or 0) > 50 and p in med]
        if not qbs:
            continue
        qy, qb = max(qbs)
        qo = qy > med[qb]["player_pass_yds"]
        for t2, pl2 in by_game[g]:
            for p, r in pl2.items():
                k = rank.get((t2, p))
                if not k or p not in med or p == qb:
                    continue
                cat = f"own{k}" if t2 == t else ("opp" if k <= 3 else None)
                if not cat:
                    continue
                wo = (r.get("player_reception_yds") or 0) > med[p]["player_reception_yds"]
                c = cnt[cat]
                c[0] += 1; c[1] += qo; c[2] += wo; c[3] += qo and wo
    out = {}
    for cat, (n, a, b, ab) in cnt.items():
        pa, pb, pab = a / n, b / n, ab / n
        den = math.sqrt(pa * (1 - pa) * pb * (1 - pb)) or 1
        out[cat] = {"phi": round((pab - pa * pb) / den, 4), "ratio": round(pab / (pa * pb), 3) if pa * pb else 1.0, "n": n}
    return out


def joint(p1: float, p2: float, phi: float) -> float:
    j = p1 * p2 + phi * math.sqrt(p1 * (1 - p1) * p2 * (1 - p2))
    return min(max(j, max(0.0, p1 + p2 - 1)), min(p1, p2))


# ---------------- fair price per leg ----------------

def sd_for(mk: str, line: float) -> float:
    return 65.0 if mk == "player_pass_yds" else max(14.0, 0.55 * line + 9)


def fair_at(line0: float, p0: float, strike: float, mk: str) -> float:
    """Chance of going over `strike`, given P(over line0) = p0 (normal curve)."""
    sd = sd_for(mk, line0)
    mu = line0 + sd * N.inv_cdf(min(max(p0, 0.02), 0.98))
    return 1 - N.cdf((strike - mu) / sd)


def main_lines(event: dict) -> dict:
    """{(player_norm, mk): (player, line, p_over)} at the line whose fair is nearest 50%."""
    best = {}
    for (player, mk, line), books in ev.offers(event).items():
        if mk not in NOVIG_TYPE:
            continue
        fo = ev.fair_over(books)
        if not fo:
            continue
        k = (nm(player), mk)
        if k not in best or abs(fo[0] - 0.5) < abs(best[k][2] - 0.5):
            best[k] = (player, line, fo[0])
    return best


# ---------------- Novig ----------------

def _novig_get(path: str, params: dict) -> dict:
    r = requests.get(NOVIG + path, params=params, timeout=30)
    r.raise_for_status()
    return r.json()


def novig_props(now: datetime) -> tuple[list, list]:
    """(NFL events, passing/receiving yards markets) from Novig's public catalog."""
    evs = _novig_get("/v3/public/catalog/events", {"league": "NFL", "limit": 500}).get("items") or []
    mkts, after = [], None
    for _ in range(10):
        p = {"league": "NFL", "marketType": "PASSING_YARDS,RECEIVING_YARDS", "limit": 5000}
        if after:
            p["after"] = after
        j = _novig_get("/v3/public/catalog/markets", p)
        mkts += j.get("items") or []
        after = j.get("next")
        if not after:
            break
    return evs, [m for m in mkts if m.get("status") == "OPEN"]


DESC = re.compile(r"^(.+?)\s+([\d.]+)\s+(PASSING_YARDS|RECEIVING_YARDS)$")


def novig_index(evs: list, mkts: list) -> dict:
    """{novig_event_id: {"desc", "start", "legs": {(player_norm, mk): [(strike, over_outcome_id), ...]}}}"""
    out = {e["eventId"]: {"desc": e.get("description", ""), "start": e.get("startsTs"), "legs": defaultdict(list)}
           for e in evs}
    back = {v: k for k, v in NOVIG_TYPE.items()}
    for m in mkts:
        mt = DESC.match(m.get("description") or "")
        e = out.get(m.get("eventId"))
        if not mt or e is None:
            continue
        over = next((o["outcomeId"] for o in m.get("outcomes") or [] if o.get("side") == "OVER"), None)
        if over:
            e["legs"][(nm(mt.group(1)), back[mt.group(3)])].append((float(m.get("strike") or mt.group(2)), over))
    return out


def match_event(odds_ev: dict, nidx: dict) -> dict | None:
    away, home = odds_ev.get("away_team", ""), odds_ev.get("home_team", "")
    start = datetime.fromisoformat(odds_ev["commence_time"].replace("Z", "+00:00")).timestamp() * 1000
    for e in nidx.values():
        d = e["desc"]
        if " @ " not in d:
            continue
        a, h = d.split(" @ ", 1)
        if espn._same_team(a, away) and espn._same_team(h, home) and abs((e["start"] or 0) - start) < 12 * 3600e3:
            return e
    return None


def quote(outcome_ids: list[str]) -> float | None:
    for attempt in range(3):
        try:
            r = requests.post(f"{NOVIG}/rfq/v2/quote/unauthenticated", json={"outcomeIds": outcome_ids}, timeout=20)
        except requests.RequestException:
            time.sleep(2)
            continue
        if r.status_code == 429:
            time.sleep(float(r.headers.get("Retry-After") or 2))
            continue
        if r.status_code != 200:
            return None
        try:
            return float(r.json()["price"])
        except (KeyError, ValueError, TypeError):
            return None
    return None


# ---------------- scan ----------------

def is_rb(logs: dict, p: str) -> bool:
    rows = (logs.get("nfl") or {}).get(p) or []
    return len(rows) >= 3 and st.mean(r.get("player_rush_yds") or 0 for r in rows) > 25


def pairs_for(odds_ev: dict, logs: dict, corr: dict) -> list[dict]:
    """Every QB + receiver 2-leg combo we can price, before the Novig quote."""
    team, _ = _team_index(logs)
    lines = main_lines(odds_ev)
    qbs = defaultdict(list)
    for (p, mk), (player, line, pf) in lines.items():
        if mk == "player_pass_yds" and team.get(p):
            qbs[team[p]].append((line, p, player, pf))
    # Receiver #1-#4 by TODAY's receiving-yards line (Dec 26): the books' current view of each
    # role, so injuries, returns and depth-chart changes count. (The correlation numbers are
    # still measured with season-average ranks: there are no old lines to rank by.)
    # Running backs are left out (Dec 26): QB over + RB receiving over hit together 1.15x as
    # often as unrelated legs this season vs 1.23x for WR/TE, and Novig prices teammates alike.
    by_team = defaultdict(list)
    for (p, mk), (player, line, pf) in lines.items():
        if mk == "player_reception_yds" and team.get(p) and not is_rb(logs, p):
            by_team[team[p]].append((line, p))
    rank = {(t, p): i + 1 for t, lst in by_team.items() for i, (_, p) in enumerate(sorted(lst, reverse=True)[:4])}
    out = []
    for t, lst in qbs.items():
        line_q, pq, qname, pfq = max(lst)                      # the starter has the highest line
        for (p, mk), (player, line, pf) in lines.items():
            if mk != "player_reception_yds" or not team.get(p):
                continue
            k = rank.get((team[p], p))
            if not k:
                continue
            cat = f"own{k}" if team[p] == t else ("opp" if k <= 3 else None)
            if not cat or cat not in corr:
                continue
            out.append({"qb": qname, "qb_n": pq, "qb_line": line_q, "qb_p": pfq,
                        "wr": player, "wr_n": p, "wr_line": line, "wr_p": pf, "wr_team": team[p], "cat": cat})
    return out


def scan(events: list[dict], logs: dict, now: datetime, nidx: dict | None = None, quote_fn=quote,
         sleep: float = 1.05) -> tuple[list[dict], list[dict], dict]:
    """(picks, board of every quoted pair, correlations)."""
    corr = correlations(logs)
    if nidx is None:
        nidx = novig_index(*novig_props(now))
    board, t0, nq = [], time.time(), 0
    for odds_ev in events:
        if datetime.fromisoformat(odds_ev["commence_time"].replace("Z", "+00:00")) <= now:
            continue
        ne = match_event(odds_ev, nidx)
        if not ne:
            continue
        for c in pairs_for(odds_ev, logs, corr):
            if nq >= MAX_QUOTES or time.time() - t0 > TIME_BUDGET:
                break
            legs = []
            for who, mk in (("qb", "player_pass_yds"), ("wr", "player_reception_yds")):
                opts = ne["legs"].get((c[f"{who}_n"], mk)) or []
                base = c[f"{who}_line"]
                near = min(opts, key=lambda x: abs(x[0] - base), default=None)
                if not near or abs(near[0] - base) > max(6.0, 0.08 * base):
                    break
                legs.append((who, mk, near[0], near[1], fair_at(base, c[f"{who}_p"], near[0], mk)))
            if len(legs) != 2:
                continue
            price = quote_fn([legs[0][3], legs[1][3]])
            nq += 1
            if sleep:
                time.sleep(sleep)
            if not price or not 0.03 < price < 0.95:
                continue
            p1, p2 = legs[0][4], legs[1][4]
            phi = corr[c["cat"]]["phi"]
            fj = joint(p1, p2, phi)
            # what Novig's price assumes about the link, vs unrelated legs
            board.append({
                "id": f"{odds_ev['id'][:10]}-{c['qb_n']}-{legs[0][2]}-{c['wr_n']}-{legs[1][2]}",
                "event_id": odds_ev["id"], "game": f"{odds_ev['away_team']} @ {odds_ev['home_team']}",
                "start": odds_ev["commence_time"], "sport": "nfl", "cat": c["cat"],
                "legs": [{"player": c["qb"], "market": "player_pass_yds", "line": legs[0][2], "fair": round(p1, 4)},
                         {"player": c["wr"], "market": "player_reception_yds", "line": legs[1][2], "fair": round(p2, 4),
                          "team": c["wr_team"]}],
                "price": round(price, 4), "fair_joint": round(fj, 4), "phi": phi,
                "novig_ratio": round(price / (p1 * p2), 3), "true_ratio": round(fj / (p1 * p2), 3),
                "ev": round(fj / price - 1, 4)})
    picks = [b for b in board if MIN_EV <= b["ev"] <= MAX_EV]
    log.info("sgp: %d pairs quoted, %d at +%d%% or more", len(board), len(picks), round(MIN_EV * 100))
    return picks, board, corr


# ---------------- record / grade / site ----------------

def pair_key(e: dict) -> tuple:
    """One pick per QB + receiver per game (Dec 23): the same two players at a slightly
    different line is the same bet and would count one game's result twice."""
    return (e["event_id"], nm(e["legs"][0]["player"]), nm(e["legs"][1]["player"]))


def record(book: list, picks: list[dict], now: datetime) -> list[dict]:
    have = {e["id"] for e in book} | {pair_key(e) for e in book}
    new = []
    for p in sorted(picks, key=lambda x: -x["ev"]):          # best line of each pair first
        if p["id"] in have or pair_key(p) in have:
            continue
        e = {**p, "found_at": now.isoformat(), "result": None}
        book.append(e)
        have |= {e["id"], pair_key(e)}
        new.append(e)
    return new


def grade(book: list, box_fn=espn.actual, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    n = 0
    for e in book:
        if e.get("result") is not None:
            continue
        if datetime.fromisoformat(e["start"].replace("Z", "+00:00")) > now - timedelta(hours=4):
            continue
        vals = []
        try:
            for l in e["legs"]:
                vals.append(box_fn({"sport": "nfl", "game": e["game"], "start": e["start"],
                                    "player": l["player"], "market": l["market"]}))
        except Exception as ex:
            log.warning("sgp grade %s: %s", e["id"], ex)
            continue
        if any(v is None for v in vals):
            continue
        for l, v in zip(e["legs"], vals):
            l["actual"] = v
        if any(v == "DNP" for v in vals):
            e["result"] = "VOID"
        else:
            e["result"] = "WIN" if all(v > l["line"] for l, v in zip(e["legs"], vals)) else "LOSS"
        n += 1
    return n


def units(e: dict) -> float:
    if e.get("result") == "WIN":
        return 1 / e["price"] - 1
    if e.get("result") == "LOSS":
        return -1.0
    return 0.0


def summary(rows: list[dict]) -> dict:
    done = [e for e in rows if e.get("result") in ("WIN", "LOSS")]
    u = sum(units(e) for e in done)
    return {"n": len(done), "w": sum(e["result"] == "WIN" for e in done), "l": sum(e["result"] == "LOSS" for e in done),
            "units": round(u, 2), "roi": round(u / len(done), 4) if done else 0.0,
            "expected_w": round(sum(e["fair_joint"] for e in done), 2),
            "pending": sum(1 for e in rows if e.get("result") is None)}


def site_data(book: list, board: list, corr: dict, now: datetime, scanned_at: str | None) -> dict:
    open_ = sorted([e for e in book if e.get("result") is None and e["start"] > now.isoformat()],
                   key=lambda e: -e["ev"])
    by_cat = {c: summary([e for e in book if e["cat"] == c]) for c in sorted({e["cat"] for e in book})}
    return {"updated": now.isoformat(), "scanned_at": scanned_at, "record": summary(book), "by_cat": by_cat,
            "open": open_, "recent": sorted([e for e in book if e.get("result")], key=lambda e: e["start"])[::-1][:40],
            "board": sorted(board, key=lambda b: -b["ev"])[:60], "correlations": corr, "min_ev": MIN_EV}
