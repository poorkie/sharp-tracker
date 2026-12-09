"""Rung ladders: which "X+" rungs on one player are worth buying.

Kalshi (and sometimes Novig) sell ladders like "Sam LaPorta: 60+, 70+, 80+,
90+ receiving yards". Each rung is its own bet. To price every rung:

  1. Sharp books' main line, cut removed, gives P(Over main line).
  2. Each stat has a typical spread around a player's average (measured
     from ESPN box scores: variance / mean). With that spread we solve for
     the average that matches the sharp books' main line.
  3. That gives the chance of every rung (negative binomial distribution).
  4. A rung is a buy when, after fees, it costs less than its fair chance
     by MIN_EV, AND (if the sportsbooks sell the same rung) it's cheaper
     than their price too. That second check guards against the model's
     guess about the spread being off.
"""
from __future__ import annotations

import logging
import math
from statistics import median

from . import ev as E

log = logging.getLogger(__name__)

MIN_EV = 0.06
MAX_COST = 2 / 3      # no rung shorter than -200: heavy favourites (-300, -400) pay too little
GRADE_A_EV = 0.15
MIN_SIZE = 10
DEFAULT_RATIO = {"player_points": 1.9, "player_rebounds": 1.25, "player_assists": 1.3, "player_threes": 1.15,
                 "player_points_rebounds_assists": 2.0, "player_receptions": 1.1, "player_reception_yds": 14.0,
                 "player_rush_yds": 12.0, "player_pass_yds": 18.0,
                 "player_anytime_td": 1.0}
ALT_BOOKS = ("fanduel", "draftkings", "betmgm", "williamhill_us", "espnbet", "betrivers")


def dispersion(logs: dict) -> dict:
    """variance/mean per stat across players with 8+ games (median), from ESPN logs."""
    out = dict(DEFAULT_RATIO)
    for sport in ("nba", "nfl"):
        for mk in DEFAULT_RATIO:
            ratios = []
            for rows in (logs.get(sport) or {}).values():
                v = [r[mk] for r in rows if r.get(mk) is not None]
                if len(v) < 8:
                    continue
                m = sum(v) / len(v)
                if m < 1:
                    continue
                var = sum((x - m) ** 2 for x in v) / (len(v) - 1)
                ratios.append(var / m)
            if len(ratios) >= 25:
                out[mk] = round(max(1.0, min(40.0, median(ratios))), 2)
    return out


def sf(k: int, mu: float, ratio: float) -> float:
    """P(X >= k) for a count with mean mu and variance ratio*mu."""
    if k <= 0:
        return 1.0
    if ratio <= 1.02:                                   # Poisson
        term = math.exp(-mu)
        cdf = term
        for i in range(1, k):
            term *= mu / i
            cdf += term
        return max(0.0, 1 - cdf)
    p = 1 / ratio                                       # negative binomial
    n = mu * p / (1 - p)
    logp0 = n * math.log(p)
    cdf, logt = 0.0, logp0
    for i in range(k):
        if i > 0:
            logt += math.log((n + i - 1) / i) + math.log(1 - p)
        cdf += math.exp(logt)
    return max(0.0, 1 - cdf)


def fit_mean(line: float, p_over: float, ratio: float) -> float:
    k = math.floor(line) + 1
    lo, hi = 0.05, max(5.0, line * 3 + 20)
    for _ in range(60):
        mid = (lo + hi) / 2
        if sf(k, mid, ratio) < p_over:
            lo = mid
        else:
            hi = mid
    return round((lo + hi) / 2, 2)


def _alt_prices(ev_body: dict) -> dict:
    """{(player, market, line): (book, american)}: cheapest sportsbook price for the rung's Over."""
    out = {}
    for bk in ev_body.get("alt_bookmakers", []):
        if bk["key"] not in ALT_BOOKS:
            continue
        for m in bk.get("markets", []):
            mk = m["key"].replace("_alternate", "")
            for o in m.get("outcomes", []):
                if o.get("name") != "Over" or o.get("point") is None:
                    continue
                k = (E._pname(o.get("description", "")), mk, float(o["point"]))
                if k not in out or o["price"] > out[k][1]:
                    out[k] = (bk["key"], o["price"])
    return out


def build(events: list[dict], kalshi: dict, novig: dict, ratios: dict,
          pmus: dict | None = None) -> tuple[list[dict], list[dict]]:
    """Returns (ladders for the site, buy rungs as picks)."""
    ladders, picks = [], []
    diag = {"players": 0, "with_rungs": 0, "rungs": 0, "cands": []}
    for ev in events:
        start, game = ev.get("commence_time"), f"{ev.get('away_team')} @ {ev.get('home_team')}"
        alts = _alt_prices(ev)
        # best-supported sharp main line per player/stat
        mains: dict = {}
        for (player, mk, line), books in E.offers(ev).items():
            fo = E.fair_over(books)
            if not fo:
                continue
            w = sum(E.SHARP[u[0]] for u in fo[1])
            k = (player, mk)
            if k not in mains or w > mains[k][2]:
                mains[k] = (line, fo[0], w, fo[1])
        for (player, mk), (line, p_over, _, used) in mains.items():
            ratio = ratios.get(mk, DEFAULT_RATIO.get(mk, 1.5))
            mu = fit_mean(line, p_over, ratio)
            pn = E._pname(player)
            pmus = pmus or {}
            strikes = sorted({k[2] for k in list(kalshi) + list(novig) + list(pmus) if k[0] == pn and k[1] == mk})
            diag["players"] += 1
            diag["with_rungs"] += bool(strikes)
            rungs = []
            for s in strikes:
                kx = E.at(kalshi, (pn, mk, s), start).get("Over")
                nv = E.at(novig, (pn, mk, s), start).get("Over")
                pu_entry = E.at(pmus, (pn, mk, s), start)
                pu = pu_entry.get("Over")
                if not kx and not nv and not pu:
                    continue
                if min(q[0] for q in (kx, nv, pu) if q) > MAX_COST:
                    continue                      # every app prices it shorter than -200: not shown
                need = math.floor(s) + 1
                fair = sf(need, mu, ratio)
                alt = alts.get((pn, mk, s))
                alt_p = E.american_to_prob(alt[1]) if alt else None
                r = {"x": need, "line": s, "fair": round(fair, 4),
                     "book": {"book": alt[0], "price": alt[1], "p": round(alt_p, 4)} if alt else None}
                for app, quote in (("kalshi", kx), ("novig", nv), ("pmus", pu)):
                    if not quote:
                        continue
                    cost, size = quote
                    evv = fair / cost - 1
                    buy = (evv >= MIN_EV and (size is None or size >= MIN_SIZE) and 0.03 <= cost <= MAX_COST
                           and (alt_p is None or cost < alt_p) and evv <= 1.5)
                    r[app] = {"cost": cost, "size": size, "ev": round(evv, 4), "buy": buy}
                    diag["rungs"] += 1
                    diag["cands"].append((round(evv, 3), player, mk, need, app, cost, size, alt_p and round(alt_p, 3), round(fair, 3)))
                    if buy:
                        pk = {"sport": ev["sport"], "event_id": ev["id"], "game": game, "start": start,
                              "player": player, "market": mk, "stat": E.STAT_NAME[mk], "line": s, "side": "Over",
                              "app": app, "app_name": E.EXCHANGE[app], "price": E._american(cost), "size_usd": size,
                              "fair_p": round(fair, 4), "fair_odds": E.prob_to_american(fair), "kind": "rung",
                              "edge": round(evv, 4), "grade": "A" if evv >= GRADE_A_EV else "B",
                              "rung": {"need": need, "mean": mu, "main_line": line, "main_p": round(p_over, 4),
                                       "book": r["book"]},
                              "books": [{"book": b, "over": o, "under": u, "p": round(q, 4)} for b, _, q, o, u in used]}
                        pk["id"] = f"{ev['id'][:10]}-{player}-{mk}-{s}-Over-{app}-rung"
                        if app == "pmus":
                            pk["pm_market"], pk["url"] = pu_entry.get("market"), pu_entry.get("url")
                        picks.append(pk)
                rungs.append(r)
            if any((r.get(a) or {}).get("buy") for r in rungs for a in ("kalshi", "novig", "pmus")):
                best = max(max((r.get(a) or {}).get("ev", -1) for a in ("kalshi", "novig", "pmus")) for r in rungs)
                ladders.append({"sport": ev["sport"], "game": game, "start": start, "player": player,
                                "market": mk, "stat": E.STAT_NAME[mk], "mean": mu, "main_line": line,
                                "main_p": round(p_over, 4), "rungs": rungs, "best_ev": round(best, 4)})
    ladders.sort(key=lambda l: -l["best_ev"])
    log.info("ladders: %d player-stats priced, %d with Kalshi/Novig rungs, %d rung prices, %d buys",
             diag["players"], diag["with_rungs"], diag["rungs"], len(picks))
    for c in sorted(diag["cands"], reverse=True)[:12]:
        log.info("  top rung: ev %+.3f %s %s %d+ on %s cost %.2f size %s book %s fair %.3f", *c)
    return ladders[:40], picks


def write_up(e: dict) -> str:
    r = e["rung"]
    dec = 1 + (e["price"] / 100 if e["price"] > 0 else 100 / -e["price"])
    s = (f"Sharp books put {e['player']} Over {r['main_line']:g} {e['stat']} at {r['main_p']:.0%}, which works out "
         f"to an average of about {r['mean']:g} tonight. That makes {r['need']}+ about a {e['fair_p']:.0%} chance. "
         f"{e['app_name']} sells {r['need']}+ at {e['price']:+d} ({dec:.2f}x"
         + (", after Kalshi's fee" if e["app"] == "kalshi" else ", after Polymarket US's fee" if e["app"] == "pmus" else "")
         + f"), worth about {e['edge']:+.0%} per bet.")
    if r.get("book"):
        b = r["book"]
        s += f" Cheaper than the sportsbooks too ({b['book'].title()} {b['price']:+d})."
    return s
