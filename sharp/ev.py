"""+EV player props: compare the apps you can bet on to the sharp books.

How a pick is found:
  1. Pull player props for upcoming games from The Odds API (one call per
     game: sportsbooks, DFS pick'em apps and exchanges together).
  2. Fair chance of each Over/Under = the sharp books' two-way prices at the
     same line with their cut removed (Pinnacle weighted most), averaged.
  3. Compare with what each of your apps offers on that exact line:
       - PrizePicks / Underdog / Pick6 (fixed payouts): a leg is worth
         playing when its fair chance beats the break-even for the slip
         (~54.2% for 5-6 pick flex, ~57.7% for a 2-pick power play).
       - Novig / Polymarket (exchanges, real odds): expected value from the
         price, at least +3%.
  4. Record each pick once, at the first price seen; later scans update the
     fair chance so we can see if the market moved our way; ESPN box scores
     grade it after the game.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta, timezone

import requests

from .odds import american_to_prob, prob_to_american

log = logging.getLogger(__name__)
ODDS = "https://api.the-odds-api.com/v4"

SPORTS = {
    "nba": {"key": "basketball_nba",
            "markets": ["player_points", "player_rebounds", "player_assists", "player_threes",
                        "player_points_rebounds_assists"]},
    "nfl": {"key": "americanfootball_nfl",
            "markets": ["player_pass_yds", "player_rush_yds", "player_reception_yds", "player_receptions"]},
            # anytime TD dropped Dec 11 (0-10 here; the Anytime TD tab covers it with a better long-shot method)
}
REGIONS = "us,us_ex,eu"          # us_dfs (PrizePicks / Underdog / Pick6) dropped Dec 11 to save credits
STAT_NAME = {"player_points": "Points", "player_rebounds": "Rebounds", "player_assists": "Assists",
             "player_threes": "3-Pointers", "player_points_rebounds_assists": "Pts+Reb+Ast",
             "player_pass_yds": "Pass Yds", "player_rush_yds": "Rush Yds",
             "player_reception_yds": "Rec Yds", "player_receptions": "Receptions",
             "player_anytime_td": "Anytime TD"}
YES_NO = {"player_anytime_td"}        # Yes/No markets: Yes = Over 0.5, No = Under 0.5
NO_ALT = {"player_anytime_td"}        # no *_alternate market for these

# sharp books and how much each counts toward the fair price
SHARP = {"pinnacle": 3.0, "circasports": 2.5, "fanduel": 2.5, "draftkings": 0.75, "betmgm": 0.75, "betrivers": 0.5,
         "bovada": 0.5, "betonlineag": 0.5, "williamhill_us": 0.5, "espnbet": 0.5, "fanatics": 0.5}
# Pinnacle and FanDuel move first on props; DraftKings rarely does (it limits sharp
# bettors), so it counts little. Novig's own order book joins the sharp side
# when real money is posted on both sides (see novig_fair).
NOVIG_WEIGHT = 2.0
NOVIG_SHARP_MIN_USD = 100
DFS = {"prizepicks": "PrizePicks", "underdog": "Underdog", "pick6": "DK Pick6"}
# "polymarket" in the Odds API is polymarket.com (international), which US
# users can't bet. Polymarket US props come from its own public API (pmus_book).
EXCHANGE = {"novig": "Novig", "kalshi": "Kalshi", "pmus": "Polymarket US"}

FLEX_BE = 0.542        # 5-6 pick flex break-even per leg
POWER2_BE = 0.577      # 2-pick power play (3x) break-even per leg
EXCH_MIN_EV = 0.03
MIN_BOOKS = 3          # sharp books needed at the same line (or Pinnacle + 1)


class Budget(Exception):
    pass


def _get(url: str, params: dict) -> tuple[object, dict]:
    for attempt in range(3):
        r = requests.get(url, params=params, timeout=30)
        if r.status_code == 429:
            time.sleep(2 + attempt * 3)
            continue
        if r.status_code == 401:
            raise Budget(r.text[:200])
        r.raise_for_status()
        return r.json(), r.headers
    r.raise_for_status()


def fetch(sport: str, api_key: str, now: datetime, hours: float, reserve: int,
          max_events: int = 20, only: set | None = None, alt: bool = True) -> tuple[list[dict], dict]:
    """Props for games starting in the next `hours`. Stops before the credit
    balance would fall under `reserve`."""
    cfg = SPORTS[sport]
    evs, hdr = _get(f"{ODDS}/sports/{cfg['key']}/events", {"apiKey": api_key})
    remaining = int(hdr.get("x-requests-remaining") or 0)
    soon = [e for e in evs if now < datetime.fromisoformat(e["commence_time"].replace("Z", "+00:00"))
            <= now + timedelta(hours=hours) and (only is None or e["id"] in only)][:max_events]
    cost = len(cfg["markets"]) * len(REGIONS.split(","))
    out = []
    for e in soon:
        if remaining - cost < reserve:
            log.warning("odds credits low (%d left, reserve %d): stopping", remaining, reserve)
            break
        try:
            body, hdr = _get(f"{ODDS}/sports/{cfg['key']}/events/{e['id']}/odds", {
                "apiKey": api_key, "regions": REGIONS, "markets": ",".join(cfg["markets"]),
                "oddsFormat": "american"})
        except requests.HTTPError as ex:
            log.warning("props %s: %s", e["id"], ex)
            continue
        remaining = int(hdr.get("x-requests-remaining") or remaining - cost)
        body["sport"] = sport
        # sportsbooks' alternate lines (one region: cheap) for the ladder check
        alt_mk = [m for m in cfg["markets"] if m not in NO_ALT]
        alt_cost = len(alt_mk)
        if alt and remaining - alt_cost >= reserve:
            try:
                alt, hdr = _get(f"{ODDS}/sports/{cfg['key']}/events/{e['id']}/odds", {
                    "apiKey": api_key, "regions": "us",
                    "markets": ",".join(m + "_alternate" for m in alt_mk), "oddsFormat": "american"})
                body["alt_bookmakers"] = alt.get("bookmakers", [])
                remaining = int(hdr.get("x-requests-remaining") or remaining - alt_cost)
            except requests.HTTPError as ex:
                log.warning("alt lines %s: %s", e["id"], ex)
        out.append(body)
    return out, {"remaining": remaining, "events": len(out)}


NOVIG = "https://api.novig.com/v3/public/catalog/markets"
NOVIG_TYPES = {"POINTS": "player_points", "REBOUNDS": "player_rebounds", "ASSISTS": "player_assists",
               "THREE_POINTERS_MADE": "player_threes", "POINTS_REBOUNDS_ASSISTS": "player_points_rebounds_assists",
               "PASSING_YARDS": "player_pass_yds", "RUSHING_YARDS": "player_rush_yds",
               "RECEIVING_YARDS": "player_reception_yds", "RECEPTIONS": "player_receptions"}
MIN_SIZE_USD = 20


def _pname(s: str) -> str:
    n = re.sub(r"[^a-z ]", "", (s or "").lower().replace("-", " "))
    return " ".join(w for w in n.split() if w not in ("jr", "sr", "ii", "iii", "iv"))


def novig_book() -> dict:
    """Novig's public order book: {(player, market, line): {"Over": (price, $size), "Under": ...}}.
    Novig only shows bids: buying Over = taking the best Under bid, so the
    Over costs 1 - (Under bid)."""
    out, cursor = {}, None
    for _ in range(15):
        params = {"limit": 2000}
        if cursor:
            params["cursor"] = cursor
        try:
            body, _ = _get(NOVIG, params)
        except Exception as e:
            log.warning("novig catalog: %s", e)
            break
        for m in body.get("items", []):
            mk = NOVIG_TYPES.get(m.get("marketType"))
            if not mk or m.get("status") != "OPEN" or (m.get("fee") or {}).get("charged") not in (None, "WHEN_LIVE"):
                continue
            player = (m.get("description") or "").split(" " + str(m.get("strike")))[0]
            bids = {}
            for o in m.get("outcomes", []):
                side = "Over" if o.get("name", "").startswith("Over") else "Under" if o.get("name", "").startswith("Under") else None
                b = o.get("bid") or {}
                if side and b.get("price"):
                    bids[side] = (float(b["price"]), float(b.get("qty") or 0))
            offers_ = {}
            for side, opp in (("Over", "Under"), ("Under", "Over")):
                if opp in bids:
                    px, qty = bids[opp]
                    cost = 1 - px
                    offers_[side] = (round(cost, 4), round(qty * cost / 100, 2))  # contracts pay 1 cent
            if offers_:
                offers_["when"] = (m.get("startsTs") or 0) / 1000
                offers_["ladder"] = (m.get("marketType") or "")
                out.setdefault((_pname(player), mk, float(m["strike"])), []).append(offers_)
        cursor = body.get("next")
        if not cursor:
            break
    return out


KALSHI = "https://api.elections.kalshi.com/trade-api/v2/markets"
KALSHI_SERIES = {   # "X+" markets: Yes = Over (X - 0.5), No = Under
    "player_points": ["KXNBAPTS", "KXNBAPTSPROT"], "player_rebounds": ["KXNBAREB", "KXNBAREBPROT"],
    "player_assists": ["KXNBAAST", "KXNBAASTPROT"], "player_threes": ["KXNBA3PT", "KXNBA3PTPROT"],
    "player_points_rebounds_assists": ["KXNBAPRA", "KXNBAPRAPROT"],
    "player_pass_yds": ["KXNFLPASSYDS"], "player_rush_yds": ["KXNFLRSHYDS"],
    "player_reception_yds": ["KXNFLRECYDS"], "player_receptions": ["KXNFLREC"],
    "player_anytime_td": ["KXNFLTD", "KXNFLTDPROT"]}
KALSHI_FEE = 0.07          # taker fee ~ 0.07 x P x (1-P) per $1 contract


def kalshi_book() -> dict:
    """Kalshi player props: {(player, market, line): {"Over": (cost incl. fee, $size), "Under": ...}}.
    Prefers the 'protected' version (refunded if the player sits) when both exist."""
    out = {}
    for mk, series_list in KALSHI_SERIES.items():
        for series in series_list:
            cursor = None
            for _ in range(10):
                params = {"series_ticker": series, "status": "open", "limit": 1000}
                if cursor:
                    params["cursor"] = cursor
                try:
                    body, _ = _get(KALSHI, params)
                except Exception as e:
                    log.warning("kalshi %s: %s", series, e)
                    break
                for m in body.get("markets", []):
                    if m.get("strike_type") != "greater" or m.get("floor_strike") is None:
                        continue
                    player = (m.get("title") or "").split(":")[0]
                    key = (_pname(player), mk, float(m["floor_strike"]))
                    try:
                        when = datetime.fromisoformat(m["occurrence_datetime"].replace("Z", "+00:00")).timestamp()
                    except Exception:
                        when = 0
                    if any(abs(x["when"] - when) < 6 * 3600 and x["protected"] for x in out.get(key, [])):
                        continue
                    sides = {}
                    ya, na = float(m.get("yes_ask_dollars") or 0), float(m.get("no_ask_dollars") or 0)
                    ys = float(m.get("yes_ask_size_fp") or 0)
                    ns = float(m.get("yes_bid_size_fp") or m.get("no_ask_size_fp") or 0)
                    if 0.02 < ya < 0.98:
                        sides["Over"] = (round(ya + KALSHI_FEE * ya * (1 - ya), 4), round(ys * ya, 2))
                    if 0.02 < na < 0.98:
                        sides["Under"] = (round(na + KALSHI_FEE * na * (1 - na), 4), round(ns * na, 2))
                    if sides:
                        entry = {**sides, "protected": series.endswith("PROT"), "ticker": m.get("ticker"), "when": when}
                        lst = [x for x in out.get(key, []) if abs(x["when"] - when) >= 6 * 3600]
                        out[key] = lst + [entry]
                cursor = body.get("cursor")
                if not cursor:
                    break
    return out


PMUS = "https://gateway.polymarket.us/v1"
PMUS_FEE_MIN = 0.095       # taker coefficient for accounts under $10k/month volume
PMUS_FEE_MIN_PROPS = 0.11  # prop markets list a 0.11 coefficient
PMUS_STATS = [("combined points, rebounds and assists", "player_points_rebounds_assists"),
              ("three-point", "player_threes"), ("rebound", "player_rebounds"), ("assist", "player_assists"),
              ("passing yards", "player_pass_yds"), ("rushing yards", "player_rush_yds"),
              ("receiving yards", "player_reception_yds"), ("reception", "player_receptions"),
              ("touchdown", "player_anytime_td"), ("points", "player_points")]


PMUS_MAX_PROPS = 1500
PMUS_VERIFY_MAX = 40          # order-book checks per run (each waits ~1s): keeps a scan well under its time limit


def pmus_book(sports=("nba", "nfl"), now: datetime | None = None, hours: float = 30) -> dict:
    """Polymarket US player props ("Will X record at least N points?").
    Yes = Over N-0.5 at the best ask; No = Under at 1 - best bid. Taker fee included."""
    now = now or datetime.now(timezone.utc)
    games = []
    for page in range(25):
        try:
            body, _ = _get(f"{PMUS}/events", {"active": "true", "closed": "false", "limit": 100, "offset": page * 100})
        except Exception as e:
            log.warning("pmus events: %s", e)
            break
        evs = body.get("events") or []
        if not evs:
            break
        for e in evs:
            slug = e.get("slug") or ""
            if slug.split("-")[0] in sports and " vs" in (e.get("title") or ""):
                try:
                    st = datetime.fromisoformat((e.get("startTime") or e.get("startDate")).replace("Z", "+00:00"))
                except Exception:
                    continue
                if now - timedelta(hours=1) < st < now + timedelta(hours=hours):
                    games.append((slug, st))
    out: dict = {}
    for slug, st in games:
        try:
            body, _ = _get(f"{PMUS}/events/slug/{slug}", {})
        except Exception as e:
            log.warning("pmus %s: %s", slug, e)
            continue
        ev_ = body.get("event") or body
        for m in ev_.get("markets", []):
            if m.get("marketType") != "props" or m.get("closed") or not m.get("active", True):
                continue
            q = m.get("question") or ""
            g = re.match(r"Will (.+?) (?:record|score) at least (\d+) (.+?) in ", q)
            if not g:
                continue
            stat = g.group(3).lower()
            mk = next((v for k, v in PMUS_STATS if k in stat), None)
            if not mk or "block" in stat or "steal" in stat:
                continue
            ask = float((m.get("bestAskQuote") or {}).get("value") or 0)
            bid = float((m.get("bestBidQuote") or {}).get("value") or 0)
            theta = max(float(m.get("feeCoefficient") or 0), PMUS_FEE_MIN)
            sides = {}
            if not (0.02 < bid < ask < 0.98) or ask - bid > 0.10:
                continue                      # one-sided or empty book: not a real price
            if 0.02 < ask < 0.98:
                sides["Over"] = (round(ask + theta * ask * (1 - ask), 4), None)
            if 0.02 < bid < 0.98:
                na = 1 - bid
                sides["Under"] = (round(na + theta * na * (1 - na), 4), None)
            if sides:
                key = (_pname(g.group(1)), mk, int(g.group(2)) - 0.5)
                out.setdefault(key, []).append({**sides, "when": st.timestamp(),
                                                "url": f"https://polymarket.us/event/{slug}", "market": m.get("slug")})
    log.info("polymarket US: %d games, %d props", len(games), len(out))
    if len(out) > PMUS_MAX_PROPS:                 # broken feed (Dec 10: 3,603 props, all at 3c)
        log.warning("polymarket US: %d props looks broken, skipping it this run", len(out))
        return {}
    return out


def pmus_verify(picks: list[dict], min_usd: float = MIN_SIZE_USD, pause: float = 1.2) -> list[dict]:
    """Polymarket US listings show a best price but not how much is offered,
    and many prop books are nearly empty. Check each Polymarket US pick's
    real order book; keep it only if >= min_usd is available at a price that
    still clears the bar (fee included)."""
    out, cache = [], {}
    for pk in picks:
        if pk["app"] != "pmus":
            out.append(pk)
            continue
        slug = pk.get("pm_market")
        if not slug:
            continue
        if slug not in cache and len(cache) >= PMUS_VERIFY_MAX:
            continue                          # out of checks this run: unverified = not a pick
        if slug not in cache:
            time.sleep(pause)
            try:
                body, _ = _get(f"{PMUS}/markets/{slug}/book", {})
                cache[slug] = body.get("marketData") or {}
            except Exception as e:
                log.warning("pmus book %s: %s", slug, e)
                cache[slug] = None
        book = cache[slug]
        if not book:
            continue
        yes = pk["side"] == "Over"
        levels = book.get("offers" if yes else "bids") or []
        levels = sorted(((float(l["px"]["value"]), float(l["qty"])) for l in levels),
                        key=lambda x: x[0], reverse=not yes)
        if not levels:
            continue
        px, qty = levels[0]
        cost = px if yes else 1 - px
        usd = round(qty * cost, 2)
        cost_fee = cost + PMUS_FEE_MIN_PROPS * cost * (1 - cost)
        evv = pk["fair_p"] / cost_fee - 1
        need = (0.06 if pk["kind"] == "rung" else EXCH_MIN_EV)
        if usd < min_usd or evv < need:
            log.info("pmus drop %s %s %s %g: $%.2f available, EV %+.1f%%", pk["player"], pk["stat"], pk["side"],
                     pk["line"], usd, 100 * evv)
            continue
        pk.update({"price": _american(cost_fee), "size_usd": usd, "edge": round(evv, 4)})
        out.append(pk)
    return out


def at(book: dict | None, key: tuple, start_iso: str, hours: float = 10) -> dict:
    """The order-book entry for this prop in the game starting at start_iso."""
    st = datetime.fromisoformat(start_iso.replace("Z", "+00:00")).timestamp()
    for x in (book or {}).get(key, []):
        if not x.get("when") or abs(x["when"] - st) <= hours * 3600:
            return x
    return {}


def _american(p: float) -> int:
    return round(-100 * p / (1 - p)) if p >= 0.5 else round(100 * (1 - p) / p)


def _devig(over: float, under: float) -> float:
    a, b = american_to_prob(over), american_to_prob(under)
    return a / (a + b)


def offers(event: dict) -> dict:
    """{(player, market, line): {book: {"Over": price, "Under": price}}}"""
    table: dict = {}
    for bk in event.get("bookmakers", []):
        for m in bk.get("markets", []):
            if m["key"] not in STAT_NAME:          # skip *_alternate (demons/goblins)
                continue
            yn = m["key"] in YES_NO
            for o in m.get("outcomes", []):
                name = {"Yes": "Over", "No": "Under"}.get(o.get("name")) if yn else o.get("name")
                point = 0.5 if yn else o.get("point")
                if name not in ("Over", "Under") or point is None:
                    continue
                k = (o.get("description", ""), m["key"], float(point))
                table.setdefault(k, {}).setdefault(bk["key"], {})[name] = o["price"]
    return table


def novig_fair(novig: dict | None, player: str, mk: str, line: float, start: str) -> list:
    """Novig as a sharp source: both sides offered with $100+ each and a tight
    spread. Returns [(book, weight, p_over, over_odds, under_odds)] or []."""
    if not novig:
        return []
    nb = at(novig, (_pname(player), mk, line), start)
    o, u = nb.get("Over"), nb.get("Under")
    if not o or not u or min(o[1], u[1]) < NOVIG_SHARP_MIN_USD or o[0] + u[0] - 1 > 0.05:
        return []
    return [("novig", NOVIG_WEIGHT, o[0] / (o[0] + u[0]), _american(o[0]), _american(u[0]))]


SHARP_ANCHORS = {"pinnacle", "fanduel", "circasports"}     # at least one must be in every fair price (Dec 11)


def fair_over(books: dict, extra: list | None = None, yes_no: bool = False) -> tuple[float, list] | None:
    """Weighted no-vig chance of the Over from the sharp books at this line."""
    used = list(extra or [])
    for bk, w in SHARP.items():
        s = books.get(bk) or {}
        if "Over" in s and "Under" in s and -1000 < s["Over"] < 1000 and -1000 < s["Under"] < 1000:
            used.append((bk, w, _devig(s["Over"], s["Under"]), s["Over"], s["Under"]))
    # enough sharp support: 3+ books, Pinnacle + 1 more, or (Yes/No props where only the
    # sharpest books price both sides) total weight of 3 (e.g. Pinnacle alone, Circa + Novig)
    if len(used) < MIN_BOOKS and not (len(used) >= 2 and any(u[0] == "pinnacle" for u in used)) \
            and not (yes_no and sum(u[1] for u in used) >= 3):
        return None
    if not any(u[0] in SHARP_ANCHORS for u in used):
        return None                     # soft books only (DraftKings, BetMGM, Bovada...): no fair price
    p = sum(w * q for _, w, q, _, _ in used) / sum(w for _, w, _, _, _ in used)
    return p, used


def find(events: list[dict], now: datetime, novig: dict | None = None, kalshi: dict | None = None,
         pmus: dict | None = None) -> list[dict]:
    picks = []
    stats = {"dfs_offers": 0, "dfs_best": 0.0, "exch_offers": 0}
    for ev in events:
        start = ev.get("commence_time")
        game = f"{ev.get('away_team')} @ {ev.get('home_team')}"
        for (player, mk, line), books in offers(ev).items():
            yn = mk in YES_NO
            fo = fair_over(books, novig_fair(novig, player, mk, line, start), yes_no=yn)
            if not fo:
                continue
            fo_ex = fair_over(books, yes_no=yn)              # without Novig, for judging Novig's own price
            for side in ("Over", "Under"):
                for app, label in {**DFS, **EXCHANGE}.items():
                    if app == "novig":
                        if not fo_ex:
                            continue
                        p_over, used = fo_ex
                    else:
                        p_over, used = fo
                    p = p_over if side == "Over" else 1 - p_over
                    two = books.get(app) or {}
                    price = two.get(side)
                    size = None
                    if app == "kalshi":
                        kb = at(kalshi, (_pname(player), mk, line), start)
                        nb = kb.get(side)
                        if not nb or nb[1] < MIN_SIZE_USD:
                            continue
                        price, size = _american(nb[0]), nb[1]
                    elif app == "pmus":
                        pb = at(pmus, (_pname(player), mk, line), start)
                        nb = pb.get(side)
                        if not nb:
                            continue
                        price, size = _american(nb[0]), None
                        two = {"url": pb.get("url"), "slug": pb.get("market")}
                    elif app == "novig" and novig is not None and mk in NOVIG_TYPES.values():
                        nb = at(novig, (_pname(player), mk, line), start).get(side)
                        if not nb or nb[0] <= 0.02 or nb[0] >= 0.98:
                            continue
                        price, size = _american(nb[0]), nb[1]
                        if size < MIN_SIZE_USD:
                            continue
                    elif app in EXCHANGE:
                        # needs a real two-sided market, not a stale one-sided quote
                        if "Over" not in two or "Under" not in two:
                            continue
                        tot = american_to_prob(two["Over"]) + american_to_prob(two["Under"])
                        if not 0.99 <= tot <= 1.10:
                            continue
                    if price is None:
                        continue
                    base = {"sport": ev["sport"], "event_id": ev["id"], "game": game, "start": start,
                            "player": player, "market": mk, "stat": STAT_NAME[mk], "line": line,
                            "side": side, "app": app, "app_name": label, "price": price,
                            "fair_p": round(p, 4), "fair_odds": prob_to_american(p),
                            "books": [{"book": b, "over": o, "under": u, "p": round(q if side == "Over" else 1 - q, 4)}
                                      for b, _, q, o, u in used]}
                    if size is not None:
                        base["size_usd"] = size
                    if app == "pmus" and two.get("url"):
                        base["url"], base["pm_market"] = two["url"], two.get("slug")
                    if app in DFS:
                        if abs(price + 137) > 3:         # non-standard payout: skip
                            continue
                        stats["dfs_offers"] += 1
                        stats["dfs_best"] = max(stats["dfs_best"], p)
                        if p >= FLEX_BE + 0.008:          # ~55%+: clears flex with a margin
                            picks.append({**base, "kind": "dfs", "edge": round(p - FLEX_BE, 4),
                                          "grade": "A" if p >= POWER2_BE else "B"})
                    else:
                        stats["exch_offers"] += 1
                        if not -400 <= price <= 400:
                            continue
                        dec = 1 + (price / 100 if price > 0 else 100 / -price)
                        evv = p * dec - 1
                        if EXCH_MIN_EV <= evv <= 0.25:     # bigger = stale/empty book
                            picks.append({**base, "kind": "exchange", "edge": round(evv, 4),
                                          "grade": "A" if evv >= 0.06 else "B"})
    log.info("compared %d standard pick'em offers (best fair %.1f%%), %d exchange offers",
             stats["dfs_offers"], 100 * stats["dfs_best"], stats["exch_offers"])
    for pk in picks:
        pk["id"] = f"{pk['event_id'][:10]}-{pk['player']}-{pk['market']}-{pk['line']}-{pk['side']}-{pk['app']}"
    return picks


def latest_fair(events: list[dict], novig: dict | None = None) -> dict:
    """{(event_id, player, market, line): fair Over chance} for line-movement checks."""
    out = {}
    for ev in events:
        for (player, mk, line), books in offers(ev).items():
            fo = fair_over(books, novig_fair(novig, player, mk, line, ev.get("commence_time")), yes_no=mk in YES_NO)
            if fo:
                out[(ev["id"], player, mk, line)] = fo[0]
    return out


def record(book: list, found: list[dict], events: list[dict], now: datetime, stats_fn=None,
           novig: dict | None = None) -> list[dict]:
    """Add new picks (first price seen) and refresh fair chance on open ones."""
    have = {e["id"]: e for e in book}
    fresh = latest_fair(events, novig)
    for e in book:
        if e.get("result") is None:
            q = fresh.get((e["event_id"], e["player"], e["market"], e["line"]))
            if q is not None:
                e["fair_now"] = round(q if e["side"] == "Over" else 1 - q, 4)
                e["fair_now_at"] = now.isoformat()
    new = []
    for pk in found:
        if pk["id"] in have:
            continue
        # one pick per player/stat/side across apps is fine; avoid both sides
        if any(e["event_id"] == pk["event_id"] and e["player"] == pk["player"] and e["market"] == pk["market"]
               and e["side"] != pk["side"] and e["line"] == pk["line"] for e in book):
            continue
        pk = {**pk, "found_at": now.isoformat(), "result": None, "actual": None}
        if stats_fn:
            try:
                pk["form"] = stats_fn(pk)
            except Exception as ex:
                log.warning("form %s: %s", pk["player"], ex)
        book.append(pk)
        have[pk["id"]] = pk
        new.append(pk)
    return new


def grade(book: list, box_fn, now: datetime | None = None) -> int:
    """box_fn(pick) -> actual stat number, None if not final yet, or 'DNP'."""
    n = 0
    for e in book:
        if e.get("result") is not None:
            continue
        try:
            if datetime.fromisoformat(e["start"].replace("Z", "+00:00")) > (now or datetime.now(timezone.utc)) - timedelta(hours=3):
                continue
            v = box_fn(e)
        except Exception as ex:
            log.warning("grade %s: %s", e["player"], ex)
            continue
        if v is None:
            continue
        if v == "DNP":
            e["result"] = "VOID"
        else:
            e["actual"] = v
            e["result"] = "PUSH" if v == e["line"] else (
                "WIN" if (v > e["line"]) == (e["side"] == "Over") else "LOSS")
        n += 1
    return n


def pnl_units(e: dict) -> float:
    """Units won for 1 unit staked. DFS legs are valued at the flex
    break-even (a leg 'pays' 1/0.542 - 1); exchange picks at their price."""
    if e["result"] not in ("WIN", "LOSS"):
        return 0.0
    if e["result"] == "LOSS":
        return -1.0
    if e["kind"] == "dfs":
        return 1 / FLEX_BE - 1
    p = e["price"]
    return p / 100 if p > 0 else 100 / -p


def summary(rows: list[dict]) -> dict:
    done = [r for r in rows if r["result"] in ("WIN", "LOSS")]
    w = sum(r["result"] == "WIN" for r in done)
    units = sum(pnl_units(r) for r in done)
    moved = [r for r in rows if r.get("fair_now") is not None]
    clv = sum(r["fair_now"] - r["fair_p"] for r in moved) / len(moved) if moved else None
    exp = sum(r["fair_p"] for r in done)
    return {"n": len(done), "w": w, "l": len(done) - w, "hit": round(w / len(done), 4) if done else None,
            "expected_hit": round(exp / len(done), 4) if done else None,
            "units": round(units, 2), "roi": round(units / len(done), 4) if done else 0.0,
            "pending": sum(r["result"] is None for r in rows),
            "moved_our_way_pp": round(100 * clv, 2) if clv is not None else None, "moved_n": len(moved)}


def dedupe(rows: list[dict]) -> list[dict]:
    """One row per bet (player, stat, line, side, game): the best-priced app, with the others under "also".
    The record counts each bet once."""
    groups: dict = {}
    for r in rows:
        groups.setdefault((r["game"], r["player"], r["market"], float(r["line"]), r["side"]), []).append(r)
    out = []
    for g in groups.values():
        g = sorted(g, key=lambda r: (-(r.get("edge") or 0), r.get("found_at") or ""))
        best = dict(g[0])
        best["also"] = [{"app_name": r["app_name"], "price": r.get("price"), "edge": r.get("edge"), "kind": r.get("kind")}
                        for r in g[1:]]
        out.append(best)
    return out


def site_data(book: list, now: datetime, meta: dict, ladders: list | None = None) -> dict:
    book = dedupe(book)

    def grp(key):
        g: dict = {}
        for r in book:
            g.setdefault(r[key], []).append(r)
        return {k: summary(v) for k, v in sorted(g.items())}
    upcoming = sorted([r for r in book if r["result"] is None
                       and datetime.fromisoformat(r["start"].replace("Z", "+00:00")) > now],
                      key=lambda r: (-r["edge"], r["start"]))
    recent = sorted([r for r in book if r["result"] is not None], key=lambda r: r["start"], reverse=True)[:150]
    return {"updated": now.isoformat(), "meta": meta, "record": summary(book),
            "ladders": [l for l in (ladders or [])
                        if datetime.fromisoformat(l["start"].replace("Z", "+00:00")) > now],
            "by_grade": grp("grade"), "by_kind": grp("kind"), "by_app": grp("app_name"), "by_sport": grp("sport"), "by_stat": grp("stat"), "by_side": grp("side"),
            "open": upcoming, "recent": recent,
            "rules": {"flex_be": FLEX_BE, "power2_be": POWER2_BE, "exch_min_ev": EXCH_MIN_EV}}


def write_up(e: dict) -> str:
    """Plain-English reasoning for a pick."""
    if e.get("kind") == "rung":
        from .ladder import write_up as rung_write_up
        return rung_write_up(e)
    books = sorted(e["books"], key=lambda b: -SHARP.get(b["book"], NOVIG_WEIGHT if b["book"] == "novig" else 0))[:3]
    bl = ", ".join(f"{b['book'].replace('ag', '').title()} {b['over'] if e['side'] == 'Over' else b['under']:+d}"
                   for b in books)
    if e["market"] in YES_NO:
        what = "him scoring a TD" if e["side"] == "Over" else "him NOT scoring a TD"
        s = f"Sharp books make {what} about {e['fair_p']:.0%} ({bl}). "
    else:
        s = f"Sharp books make {e['side']} {e['line']:g} about {e['fair_p']:.0%} ({bl}). "
    if e["kind"] == "dfs":
        s += (f"On {e['app_name']} it's a standard pick, which only needs ~{FLEX_BE:.0%} to pay in a 5-6 pick flex"
              + (f" and clears the {POWER2_BE:.0%} for a 2-pick power play." if e["fair_p"] >= POWER2_BE else "."))
    else:
        dec = 1 + (e["price"] / 100 if e["price"] > 0 else 100 / -e["price"])
        s += (f"{e['app_name']} pays {e['price']:+d} ({dec:.2f}x"
              + (", after Kalshi's fee" if e["app"] == "kalshi" else ", after Polymarket US's fee" if e["app"] == "pmus" else "")
              + f"), worth about {e['edge']:+.0%} per bet at that chance.")
    f = e.get("form") or {}
    if f.get("n"):
        s += (f" Form: averaging {f['avg5']:g} over his last {min(5, f['n'])} and {f['avg']:g} over {f['n']}; "
              + (f"scored in {f['hits']} of {f['n']}." if e["market"] in YES_NO and e["side"] == "Over" else
                 f"no TD in {f['hits']} of {f['n']}." if e["market"] in YES_NO else
                 f"{'over' if e['side'] == 'Over' else 'under'} {e['line']:g} in {f['hits']} of {f['n']}."))
    return s

