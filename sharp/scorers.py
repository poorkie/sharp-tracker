"""Scorer markets: NFL anytime TD + first TD, NBA first basket, NHL anytime goal.

Website only (docs/scorers.json: "First TD" and "First Basket" tabs).
No phone alerts, no auto-betting.

How the fair chance is worked out:
  Anytime TD    Books posting both Yes and No for a player: cut removed from the
                pair. Books posting only Yes: their cut is estimated from the same
                game's two-way prices (median over players), else DEFAULT_ANY_MARGIN.
  First TD /    One winner per game, so each book's board should add up to 100%.
  First basket  Each book's prices are scaled to its own total, minus the share of
                outcomes it doesn't list (no-TD game, defense/special-teams scores).
  Sharp books count most (same weights as the props scan). A price is judged
  against the fair chance from every OTHER book, so a book's own price can't
  make itself look good.

First basket rules differ: DraftKings and BetMGM count field goals only
("first field goal"); FanDuel and most others count a free throw too. A game
that opens with free throws can grade differently by book; we grade each pick
by its own book's rule.
"""
from __future__ import annotations

import logging
import math
import re
import statistics
from datetime import datetime, timedelta

import requests

from . import espn, soccer
from .ev import ODDS, SHARP, _get
from .odds import american_to_prob, prob_to_american

log = logging.getLogger(__name__)

SPORTS = {
    "nfl": {"key": "americanfootball_nfl", "markets": ["player_anytime_td"]},   # 1st TD dropped Dec 23
    "nba": {"key": "basketball_nba", "markets": ["player_first_basket"]},
    "nhl": {"key": "icehockey_nhl", "markets": ["player_goal_scorer_anytime"]},
    # soccer also pulls the match goal total (sets how many scorers each board should add up to)
    "epl": {"key": "soccer_epl", "markets": ["player_goal_scorer_anytime"], "extra": ["totals"]},
    "ucl": {"key": "soccer_uefa_champs_league", "markets": ["player_goal_scorer_anytime"], "extra": ["totals"]},
}
TAB = {"epl": "soccer", "ucl": "soccer"}       # site tab per sport (default: the sport itself)
SOCCER = set(soccer.LEAGUES)
REGIONS = "us,us_ex,eu"
NAMES = {"player_anytime_td": "Anytime TD", "player_1st_td": "First TD", "player_first_basket": "First Basket",
         "player_goal_scorer_anytime": "Anytime Goal"}
FIELD = {"player_1st_td", "player_first_basket"}            # one winner per game
FG_ONLY = {"draftkings", "betmgm"}                           # first basket = first field goal

BOOK_NAME = {"draftkings": "DraftKings", "fanduel": "FanDuel", "betmgm": "BetMGM", "williamhill_us": "Caesars",
             "espnbet": "ESPN Bet", "fanatics": "Fanatics", "betrivers": "BetRivers", "bovada": "Bovada",
             "betonlineag": "BetOnline", "pinnacle": "Pinnacle", "kalshi": "Kalshi", "novig": "Novig",
             "hardrockbet": "Hard Rock", "ballybet": "Bally Bet", "betparx": "betPARX", "bet365": "bet365",
             "mybookieag": "MyBookie", "lowvig": "LowVig", "fliff": "Fliff", "polymarket": "Polymarket"}
# can't be bet from the US (polymarket.com) or offshore: count toward the fair price, never a pick
# Apps the user can bet on (set from config ev.scorers.my_books). Fliff, Onyx and FanDuel Predicts
# aren't in the odds feed. Empty = any legal US book.
MY_BOOKS: set = {"novig", "polymarket_us", "kalshi"}
NOT_BETTABLE = {"polymarket", "bovada", "betonlineag", "mybookieag", "lowvig", "pinnacle", "betfair_ex_eu",
                "matchbook", "smarkets", "marathonbet", "onexbet", "sport888", "williamhill", "unibet_eu"}
WEIGHT = {**SHARP, "novig": 2.0, "kalshi": 1.0}
DEFAULT_W = 0.5
YES_ONLY_W = 0.5            # a one-sided price says less than a two-way one
DEFAULT_ANY_MARGIN = 0.10   # typical cut on the Yes side when only Yes is posted
KALSHI_FEE = 0.07
MIN_SOURCES = 3
MIN_FIELD = {"player_1st_td": 12, "player_first_basket": 8}   # names a book must list to trust its total

RULES = {   # EV bars: single-winner markets are noisier (bigger cut, long odds)
    "player_anytime_td": {"A": 0.10, "B": 0.05, "max_ev": 0.6, "min_fair": 0.05, "max_price": 1500},
    "player_1st_td": {"A": 0.20, "B": 0.10, "max_ev": 1.0, "min_fair": 0.02, "max_price": 3000},
    "player_first_basket": {"A": 0.15, "B": 0.08, "max_ev": 0.8, "min_fair": 0.03, "max_price": 2500},
    # hockey boards are 35+ players deep and books disagree most on depth guys: higher bar, no lottery tickets
    "player_goal_scorer_anytime": {"A": 0.12, "B": 0.08, "max_ev": 0.6, "min_fair": 0.08, "max_price": 1000},
}
NON_PLAYER = re.compile(r"d/st|defen[cs]e|special teams|no (touchdown|td|basket)|^none$|field goal|^any other", re.I)


def fetch(sport: str, api_key: str, now: datetime, hours: float, reserve: int,
          max_events: int = 20) -> tuple[list[dict], dict]:
    cfg = SPORTS[sport]
    evs, hdr = _get(f"{ODDS}/sports/{cfg['key']}/events", {"apiKey": api_key})
    remaining = int(hdr.get("x-requests-remaining") or 0)
    soon = [e for e in evs if now < datetime.fromisoformat(e["commence_time"].replace("Z", "+00:00"))
            <= now + timedelta(hours=hours)][:max_events]
    mkts = cfg["markets"] + cfg.get("extra", [])
    cost = len(mkts) * len(REGIONS.split(","))
    out = []
    for e in soon:
        if remaining - cost < reserve:
            log.warning("odds credits low (%d left, reserve %d): stopping scorer scan", remaining, reserve)
            break
        try:
            body, hdr = _get(f"{ODDS}/sports/{cfg['key']}/events/{e['id']}/odds", {
                "apiKey": api_key, "regions": REGIONS, "markets": ",".join(mkts), "oddsFormat": "american"})
        except requests.HTTPError as ex:
            log.warning("scorers %s: %s", e["id"], ex)
            continue
        remaining = int(hdr.get("x-requests-remaining") or remaining - cost)
        body["sport"] = sport
        out.append(body)
    if sport in KALSHI_GOAL and out:
        try:
            add_kalshi_goals(out, sport, _kalshi_goal_events(KALSHI_GOAL[sport]))
        except Exception as ex:                 # Kalshi down: the odds-feed board still works
            log.warning("kalshi %s goal markets: %s", sport, ex)
    return out, {"remaining": remaining, "events": len(out)}


# Kalshi's own soccer goal-scorer markets ("Joshua Zirkzee: 1+ goals"). The odds feed doesn't
# carry them (Dec 20: every EPL player showed no price on Novig / Polymarket US / Kalshi), so
# they're read straight from Kalshi's public API (free, no odds credits) and added as a book.
KALSHI_GOAL = {"epl": "KXEPLGOAL", "ucl": "KXUCLGOAL"}
KALSHI_API = "https://api.elections.kalshi.com/trade-api/v2"


def _kalshi_goal_events(series: str) -> list[dict]:
    out, cursor = [], None
    for _ in range(5):
        params = {"series_ticker": series, "status": "open", "with_nested_markets": "true", "limit": 100}
        if cursor:
            params["cursor"] = cursor
        r = requests.get(f"{KALSHI_API}/events", params=params, timeout=20)
        r.raise_for_status()
        j = r.json()
        out += j.get("events") or []
        cursor = j.get("cursor")
        if not cursor:
            break
    return out


def _kalshi_teams_match(kev: dict, home: str, away: str) -> bool:
    text = " ".join(str(kev.get(k) or "") for k in ("title", "sub_title"))
    parts = [x.strip() for x in re.split(r"\s+(?:vs\.?|v|at|@)\s+|:|,", text, flags=re.I) if x.strip()]
    return any(soccer.same_team(home, x) for x in parts) and any(soccer.same_team(away, x) for x in parts)


def add_kalshi_goals(events: list[dict], sport: str, kevents: list[dict]) -> int:
    """Add Kalshi's 1+ goal markets to each matching odds-feed event as book "kalshi".
    Player names are mapped onto the names the other books use. Returns players added."""
    mk = "player_goal_scorer_anytime"
    n = 0
    for ev in events:
        kev = next((k for k in kevents if _kalshi_teams_match(k, ev.get("home_team", ""), ev.get("away_team", ""))), None)
        if not kev:
            continue
        names = {o.get("description") for bk in ev.get("bookmakers", []) if bk.get("key") != "kalshi"
                 for m in bk.get("markets", []) if m.get("key") == mk for o in m.get("outcomes", [])} - {None}
        outs = []
        for m in kev.get("markets") or []:
            title = m.get("title") or ""
            if not re.search(r":\s*1\+", title) and not (m.get("ticker") or "").endswith("-1"):
                continue
            who = title.split(":")[0].strip()
            try:
                ask = float(m.get("yes_ask_dollars") or 0)
                size = float(m.get("yes_ask_size_fp") or 1)
            except (TypeError, ValueError):
                continue
            if not who or not (0.01 <= ask <= 0.95) or size <= 0:
                continue
            name = next((x for x in names if soccer.same_player(who, x)), who)
            price = round(100 * (1 - ask) / ask) if ask < 0.5 else round(-100 * ask / (1 - ask))
            outs.append({"name": "Yes", "description": name, "price": price})
        if outs:
            ev.setdefault("bookmakers", []).append({"key": "kalshi", "title": "Kalshi",
                                                    "markets": [{"key": mk, "outcomes": outs}]})
            n += len(outs)
    log.info("kalshi %s goal markets: %d players added across %d Kalshi events", sport, n, len(kevents))
    return n


def quotes(event: dict) -> dict:
    """{market: {player: {book: {"Yes": price, "No": price}}}}"""
    out: dict = {}
    for bk in event.get("bookmakers", []):
        for m in bk.get("markets", []):
            if m.get("key") not in NAMES:
                continue
            for o in m.get("outcomes", []):
                nm, desc = o.get("name") or "", o.get("description")
                if nm in ("Yes", "No") and desc:
                    player, side = desc, nm
                elif nm in ("Over", "Under") and desc:
                    player, side = desc, "Yes" if nm == "Over" else "No"
                elif not desc and nm:
                    player, side = nm, "Yes"
                else:
                    continue
                if o.get("price") is None:
                    continue
                out.setdefault(m["key"], {}).setdefault(player, {}).setdefault(bk["key"], {})[side] = o["price"]
    # Placeholder quotes (an empty exchange book shows Yes at -25000): a Yes shorter than
    # -1000 (91%+) isn't a real scorer price, and its No isn't either. Drop both.
    for board in out.values():
        for player, books in board.items():
            for b in [b for b, s in books.items() if s.get("Yes") is not None and s["Yes"] <= -1000]:
                del books[b]
    return out


def _is_player(name: str) -> bool:
    return not NON_PLAYER.search(name or "")


def _cost(book: str, price: float) -> float:
    """What $1 of payout costs, fees included."""
    p = american_to_prob(price)
    return p + KALSHI_FEE * p * (1 - p) if book == "kalshi" else p


# NHL anytime goal: expected number of different goal scorers in a game (about 6.1 goals a
# game incl. empty-netters, minus players who score twice). Used to take each Yes-only book's
# cut out of its whole board.
SCORERS_PER_GAME = {"player_goal_scorer_anytime": 5.4}
MIN_BOARD = 20          # players a book must list for the whole-board method


def power_k(probs: list[float], target: float) -> float | None:
    """k with sum(p**k) == target (k >= 1). Big k = the book pads long shots more."""
    if len(probs) < MIN_BOARD or sum(probs) <= target:
        return None
    lo, hi = 1.0, 4.0
    for _ in range(50):
        mid = (lo + hi) / 2
        if sum(p ** mid for p in probs) > target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def anytime_estimates(board: dict, target: float | None = None) -> dict:
    """{player: [(book, weight, fair_p)]} for a Yes/No market (anytime TD / goal).
    target: expected number of different scorers per game. When given, each Yes-only book's
    cut is removed with the power method over its whole board (pads long shots more than
    favourites, which is how books price these), instead of one flat margin."""
    two_way: dict = {}
    for player, books in board.items():
        for b, s in books.items():
            if "Yes" in s and "No" in s:
                a, n = american_to_prob(s["Yes"]), american_to_prob(s["No"])
                if 1.0 <= a + n <= 1.25:
                    two_way.setdefault(player, []).append((b, WEIGHT.get(b, DEFAULT_W), a / (a + n)))
    ref = {pl: sum(w * q for _, w, q in v) / sum(w for _, w, _ in v) for pl, v in two_way.items()}
    margins: dict = {}
    for player, books in board.items():
        if player not in ref or ref[player] <= 0.03:
            continue
        for b, s in books.items():
            if "Yes" in s and "No" not in s:
                margins.setdefault(b, []).append(american_to_prob(s["Yes"]) / ref[player] - 1)
    margin = {b: min(0.30, max(0.02, statistics.median(v))) for b, v in margins.items() if len(v) >= 3}
    kpow: dict = {}
    if target:
        yes_only: dict = {}
        for player, books in board.items():
            if not _is_player(player):
                continue
            for b, s in books.items():
                if "Yes" in s and "No" not in s:
                    yes_only.setdefault(b, []).append(american_to_prob(s["Yes"]))
        kpow = {b: k for b, ps in yes_only.items() if (k := power_k(ps, target))}
    out: dict = {}
    for player, books in board.items():
        est = list(two_way.get(player, []))
        for b, s in books.items():
            if "Yes" in s and "No" not in s:
                p = american_to_prob(s["Yes"])
                q = p ** kpow[b] if b in kpow else p / (1 + margin.get(b, DEFAULT_ANY_MARGIN))
                est.append((b, WEIGHT.get(b, DEFAULT_W) * YES_ONLY_W, q))
        if est:
            out[player] = est
    return out


def field_estimates(board: dict, market: str) -> dict:
    """{player: [(book, weight, fair_p)]} for a one-winner market: each book scaled to its own total."""
    per_book: dict = {}
    for player, books in board.items():
        for b, s in books.items():
            if "Yes" in s:
                per_book.setdefault(b, {})[player] = american_to_prob(s["Yes"])
    out: dict = {}
    for b, prices in per_book.items():
        players = [p for p in prices if _is_player(p)]
        if len(players) < MIN_FIELD[market]:
            continue
        if market == "player_1st_td":
            dst = sum(1 for p in prices if re.search(r"d/st|defen", p, re.I))
            no_td = any(re.search(r"no (touchdown|td)", p, re.I) for p in prices)
            cover = 1 - (0 if no_td else 0.01) - 0.05 * max(0, 2 - dst)
        else:
            cover = 1.0
        total = sum(prices.values())
        for p in players:
            out.setdefault(p, []).append((b, WEIGHT.get(b, DEFAULT_W), prices[p] / total * cover))
    return out


def _fair(est: list, skip: str | None = None) -> tuple[float, int] | None:
    use = [(b, w, q) for b, w, q in est if b != skip]
    if len(use) < MIN_SOURCES:
        return None
    return sum(w * q for _, w, q in use) / sum(w for _, w, _ in use), len(use)


MODEL_WEIGHT = 0.5          # first basket: fair = this x model + rest x books


def analyze(events: list[dict], model_fn=None, model_weight: float = MODEL_WEIGHT) -> tuple[list[dict], list[dict]]:
    """(picks, board). Board = each game's players with fair chances and best prices.
    model_fn(event, [player names]) -> {"players": {name: P}, ...} or None (first basket model)."""
    picks, board = [], []
    for ev in events:
        sport = ev.get("sport", "nfl")
        start = ev.get("commence_time")
        game = f"{ev.get('away_team')} @ {ev.get('home_team')}"
        q = quotes(ev)
        rows: dict = {}
        model = None
        if model_fn and "player_first_basket" in q:
            try:
                model = model_fn(ev, [p for p in q["player_first_basket"] if _is_player(p)])
            except Exception as ex:
                log.warning("first basket model %s: %s", game, ex)
        xg = None
        if sport in SOCCER:
            tgt, lam, src = soccer.target_scorers(ev)
            xg = {"goals": round(lam, 2), "scorers": round(tgt, 2), "source": src}
        for mk in SPORTS[sport]["markets"]:
            target = xg["scorers"] if xg else SCORERS_PER_GAME.get(mk)
            est = field_estimates(q.get(mk, {}), mk) if mk in FIELD else anytime_estimates(q.get(mk, {}), target)
            mp = (model or {}).get("players", {}) if mk == "player_first_basket" else {}
            for player, e in est.items():
                if not _is_player(player):
                    continue
                f = _fair(e)
                if not f:
                    continue
                m_p = mp.get(player)
                blend = (lambda books: model_weight * m_p + (1 - model_weight) * books) if m_p is not None else (lambda b: b)
                best = None
                for b, s in (q.get(mk, {}).get(player) or {}).items():
                    if "Yes" not in s or b in NOT_BETTABLE or (MY_BOOKS and b not in MY_BOOKS):
                        continue                # every book feeds the fair price; picks only on apps you have
                    fx = _fair(e, skip=b)
                    if not fx:
                        continue
                    fb_ = blend(fx[0])
                    evv = fb_ / _cost(b, s["Yes"]) - 1
                    if best is None or evv > best["ev"]:
                        best = {"book": b, "book_name": BOOK_NAME.get(b, b), "price": s["Yes"],
                                "ev": round(evv, 4), "fair_ex": round(fb_, 4), "books_ex": round(fx[0], 4), "n": fx[1]}
                cell = {"fair": round(blend(f[0]), 4), "n": f[1], "best": best}
                if m_p is not None:
                    cell.update({"model": m_p, "books": round(f[0], 4)})
                rows.setdefault(player, {"player": player})[mk] = cell
                r = RULES[mk]
                if best and f[0] >= r["min_fair"] and best["price"] <= r["max_price"] and r["B"] <= best["ev"] <= r["max_ev"]:
                    picks.append({
                        "id": f"{ev['id'][:10]}-{player}-{mk}", "event_id": ev["id"], "sport": sport, "game": game,
                        "start": start, "player": player, "market": mk, "stat": NAMES[mk], "book": best["book"],
                        "book_name": best["book_name"], "price": best["price"], "fair_p": best["fair_ex"],
                        "fair_odds": prob_to_american(best["fair_ex"]), "edge": best["ev"], "sources": best["n"],
                        "model_p": m_p, "books_p": best["books_ex"],
                        "grade": "A" if best["ev"] >= r["A"] else "B",
                        "quotes": {BOOK_NAME.get(b, b): s.get("Yes") for b, s in (q.get(mk, {}).get(player) or {}).items()
                                   if s.get("Yes") is not None}})
        lead = SPORTS[sport]["markets"][-1]           # sort by first TD / first basket chance
        top = sorted(rows.values(), key=lambda r: -max((r.get(m) or {}).get("fair", 0) for m in (lead,)))
        top = [r for r in top if r.get(lead)][:14] or top[:14]
        if top:
            g_ = {"event_id": ev["id"], "sport": sport, "game": game, "start": start, "players": top}
            if xg:
                g_["xg"] = xg
            if model:
                g_["model"] = {k: v for k, v in model.items() if k != "players"}
            board.append(g_)
    board.sort(key=lambda g: g["start"])
    return picks, board


# Anytime TD and anytime goal track Grade B only: Grade A (the biggest edges) went 4-35 on
# anytime TD; those are more often a wrong fair price than a real gift. Old A picks are in
# state/scorers_archive_grade_a.json.
B_ONLY = {"player_anytime_td", "player_goal_scorer_anytime"}


def record(book: list, found: list[dict], board: list[dict], now: datetime) -> list[dict]:
    """Add new picks at the first price seen; refresh fair chance on open ones."""
    fresh = {}
    for g in board:
        for r in g["players"]:
            for mk in NAMES:
                if r.get(mk):
                    fresh[f"{g['event_id'][:10]}-{r['player']}-{mk}"] = r[mk]["fair"]
    have = {e["id"] for e in book}
    for e in book:
        if e.get("result") is None and e["id"] in fresh:
            e["fair_now"], e["fair_now_at"] = fresh[e["id"]], now.isoformat()
    new = []
    for pk in found:
        if pk["id"] in have:
            continue
        if pk.get("grade") == "A" and pk.get("market") in B_ONLY:
            continue            # Grade A anytime TD / goal: not shown, not tracked (Dec 20)
        pk = {**pk, "found_at": now.isoformat(), "result": None}
        book.append(pk)
        have.add(pk["id"])
        new.append(pk)
    return new


# ---------------- grading (ESPN) ----------------

TD_SCORER = re.compile(r"^(.+?)\s+(?:\d+\s*(?:yd|yard|yds|yards)\b|fumble|blocked|interception|punt|kick)", re.I)
NBA_MAKER = re.compile(r"^(.+?)\s+makes\b", re.I)


def touchdowns(game_id: str) -> list[str] | None:
    """Normalized TD scorers in order; None if the feed has no scoring plays yet."""
    body = espn._get(f"{espn.BASE}/{espn.PATH['nfl']}/summary", {"event": game_id})
    plays = body.get("scoringPlays")
    if plays is None:
        return None
    out = []
    for p in plays:
        kind = ((p.get("type") or {}).get("text") or "") + " " + ((p.get("scoringType") or {}).get("name") or "")
        if "touchdown" not in kind.lower():
            continue
        m = TD_SCORER.match(p.get("text") or "")
        out.append(espn.norm(m.group(1)) if m else "")
    return out


def first_baskets(game_id: str) -> tuple[str | None, str | None] | None:
    """(first scorer incl. free throws, first field-goal scorer), normalized."""
    body = espn._get(f"{espn.BASE}/{espn.PATH['nba']}/summary", {"event": game_id})
    plays = body.get("plays")
    if not plays:
        return None
    first = first_fg = None
    for p in plays:
        if not p.get("scoringPlay"):
            continue
        m = NBA_MAKER.match(p.get("text") or "")
        if not m:
            continue
        who = espn.norm(m.group(1))
        ft = "free throw" in (p.get("text") or "").lower()
        first = first or who
        if not ft:
            first_fg = who
            break
    return first, first_fg


def result_for(pick: dict) -> str | None:
    sport = pick.get("sport", "nfl")
    if sport in SOCCER:
        return soccer.result_for(pick)
    g = espn.find_game(sport, pick["game"], pick["start"])
    if not g or not g["final"]:
        return None
    me = espn.norm(pick["player"])
    bx = espn.box(sport, g["id"])
    played = me in bx
    if sport == "nhl":          # goals in regulation + OT (shootout goals don't count); didn't play = void
        if not played:
            return "VOID"
        return "WIN" if (bx[me].get("player_goals") or 0) >= 1 else "LOSS"
    if sport == "nba":
        fb = first_baskets(g["id"])
        if fb is None:
            return None
        if not played:
            return "VOID"
        who = fb[1] if pick["book"] in FG_ONLY else fb[0]
        return "WIN" if who == me else "LOSS"
    tds = touchdowns(g["id"])
    if tds is None:
        return None
    if not played and me not in tds:
        return "VOID"
    if pick["market"] == "player_1st_td":
        return "WIN" if tds and tds[0] == me else "LOSS"
    return "WIN" if me in tds else "LOSS"


def grade(book: list, now: datetime, result_fn=result_for) -> int:
    n = 0
    for e in book:
        if e.get("result") is not None:
            continue
        if datetime.fromisoformat(e["start"].replace("Z", "+00:00")) > now - timedelta(hours=3):
            continue
        try:
            r = result_fn(e)
        except Exception as ex:
            log.warning("scorer grade %s: %s", e["player"], ex)
            continue
        if r:
            e["result"] = r
            n += 1
    return n


def units(e: dict) -> float:
    if e["result"] == "WIN":
        p = e["price"]
        return p / 100 if p > 0 else 100 / -p
    return -1.0 if e["result"] == "LOSS" else 0.0


def summary(rows: list[dict]) -> dict:
    done = [r for r in rows if r["result"] in ("WIN", "LOSS")]
    w = sum(r["result"] == "WIN" for r in done)
    u = sum(units(r) for r in done)
    return {"n": len(done), "w": w, "l": len(done) - w, "units": round(u, 2),
            "roi": round(u / len(done), 4) if done else 0.0,
            "expected_w": round(sum(r["fair_p"] for r in done), 2),
            "pending": sum(r["result"] is None for r in rows)}


def site_data(book: list, boards: dict, now: datetime, meta: dict) -> dict:
    """{"nfl": {...}, "nba": {...}} one block per tab."""
    future = lambda iso: datetime.fromisoformat(iso.replace("Z", "+00:00")) > now
    out = {"updated": now.isoformat(), "meta": meta, "rules": RULES}
    for tab in dict.fromkeys(TAB.get(sp, sp) for sp in SPORTS):
        sports = {sp for sp in SPORTS if TAB.get(sp, sp) == tab}
        sport = tab
        rows = [r for r in book if r.get("sport", "nfl") in sports]
        by: dict = {}
        for r in rows:
            by.setdefault(r["stat"], []).append(r)
        bk: dict = {}
        for r in rows:
            bk.setdefault(r["book_name"], []).append(r)
        out[sport] = {
            "record": summary(rows), "by_market": {k: summary(v) for k, v in sorted(by.items())},
            "by_book": {k: summary(v) for k, v in sorted(bk.items())},
            "open": sorted([r for r in rows if r["result"] is None and future(r["start"])],
                           key=lambda r: (-r["edge"], r["start"])),
            "board": sorted([g for sp in sports for g in boards.get(sp, []) if future(g["start"])], key=lambda g: g["start"]),
            "scanned_at": max([v for sp in sports if (v := (meta.get("scanned_at") or {}).get(sp))] or [None], key=lambda v: v or ""),
            "recent": sorted([r for r in rows if r["result"] is not None],
                             key=lambda r: r["start"], reverse=True)[:150]}
    return out
