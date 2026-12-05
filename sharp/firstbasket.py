"""NBA first basket model, built from ESPN play-by-play (free, public).

For each finished game we keep the opening: who jumped, which team got the
ball, the starters, and the first shooting plays. From that:

  1. Tip: each jumper's jump-ball record (smoothed toward 50%); the two
     jumpers' records give the chance each team gets the first possession.
  2. Which team scores first: the team with the ball first makes the first
     field goal about q of the time (fit from every game), adjusted a little
     by how often each team actually scores first beyond what the tip says.
  3. Who on that team: each starter's share of his team's first three shots
     (in games he started) times how often he makes those opening shots,
     shrunk toward league averages, split among tonight's five starters, with
     a small slice left for the bench.

  P(player scores first FG) = P(his team scores first) x his share.

The model predicts the first FIELD GOAL. Books that count a free throw too
differ only when the game opens at the line, so the same number is used.
"""
from __future__ import annotations

import logging
import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import requests

from .espn import norm

log = logging.getLogger(__name__)
BASE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
SEASON_START = datetime(2026, 10, 20, tzinfo=timezone.utc)
OPEN_SHOTS = 16          # shooting plays kept per game
FIRST_N = 3              # a team's first N field-goal tries count toward "who shoots first"

_s = requests.Session()
_s.headers["User-Agent"] = "Mozilla/5.0 sharp-tracker"


def _get(url: str, params: dict) -> dict:
    r = _s.get(url, params=params, timeout=30)
    r.raise_for_status()
    return r.json()


# ---------------- data ----------------

def opening(body: dict) -> dict | None:
    """One game's opening from an ESPN summary, or None if it isn't usable."""
    comp = ((body.get("header") or {}).get("competitions") or [{}])[0]
    if not (comp.get("status") or {}).get("type", {}).get("completed"):
        return None
    teams = {str(c["team"]["id"]): {"abbr": c["team"].get("abbreviation"), "name": c["team"].get("displayName"),
                                    "home": c.get("homeAway") == "home"} for c in comp.get("competitors", [])}
    players = {}
    for t in (body.get("boxscore") or {}).get("players", []):
        tid = str(t["team"]["id"])
        st0 = (t.get("statistics") or [{}])[0]
        labels = [str(x).upper() for x in (st0.get("labels") or st0.get("names") or [])]
        for a in st0.get("athletes", []):
            if a.get("didNotPlay"):
                continue
            ath = a.get("athlete") or {}
            box = dict(zip(labels, a.get("stats") or []))
            fga = mins = None
            try:
                fga = int(str(box.get("FG", "")).split("-")[1])
                mins = float(box.get("MIN"))
            except (IndexError, ValueError, TypeError):
                pass
            players[str(ath.get("id"))] = {"name": ath.get("displayName"), "team": tid, "starter": bool(a.get("starter")),
                                          "pos": (ath.get("position") or {}).get("abbreviation"), "fga": fga, "min": mins}
    plays = body.get("plays") or []
    if len(teams) != 2 or not players or not plays:
        return None
    tip = None
    for p in plays[:3]:
        if "jump" in ((p.get("type") or {}).get("text") or "").lower():
            ids = [str((x.get("athlete") or {}).get("id")) for x in (p.get("participants") or [])][:2]
            jumpers = {players[i]["team"]: i for i in ids if i in players}
            win = str((p.get("team") or {}).get("id") or "")
            if len(jumpers) == 2 and win in teams:
                tip = {"jumpers": jumpers, "winner": win}
            break
    shots = []
    for p in plays:
        if (p.get("period") or {}).get("number") != 1:
            break
        if not p.get("shootingPlay"):
            continue
        ids = [str((x.get("athlete") or {}).get("id")) for x in (p.get("participants") or [])]
        if not ids or ids[0] not in players:
            continue
        ft = "free throw" in ((p.get("type") or {}).get("text") or "").lower()
        shots.append([players[ids[0]]["team"], ids[0], 1 if p.get("scoringPlay") else 0, 1 if ft else 0])
        if len(shots) >= OPEN_SHOTS:
            break
    if not shots:
        return None
    return {"id": str((body.get("header") or {}).get("id") or comp.get("id")), "date": comp.get("date"),
            "teams": teams, "players": players, "tip": tip, "shots": shots}


def collect(games: dict, now: datetime, days: int | None = None) -> int:
    """Add finished games (since SEASON_START, or the last `days`) to games {id: opening}."""
    start = now - timedelta(days=days) if days else SEASON_START
    n, d = 0, start
    while d <= now:
        try:
            sb = _get(f"{BASE}/scoreboard", {"dates": d.strftime("%Y%m%d")})
        except Exception as e:
            log.warning("fb scoreboard %s: %s", d.date(), e)
            d += timedelta(days=1)
            continue
        for ev in sb.get("events", []):
            if ev["id"] in games or not (ev.get("status") or {}).get("type", {}).get("completed"):
                continue
            if (ev.get("season") or {}).get("type") not in (None, 2, 6):    # regular season + NBA Cup
                continue
            try:
                g = opening(_get(f"{BASE}/summary", {"event": ev["id"]}))
            except Exception as e:
                log.warning("fb summary %s: %s", ev["id"], e)
                continue
            if g:
                games[ev["id"]] = g
                n += 1
        d += timedelta(days=1)
    return n


# ---------------- model ----------------

def _first_fg(g: dict) -> tuple[str, str] | None:
    """(team, player) who made the game's first field goal."""
    for team, pid, made, ft in g["shots"]:
        if made and not ft:
            return team, pid
    return None


def _logit(p: float) -> float:
    p = min(max(p, 1e-4), 1 - 1e-4)
    return math.log(p / (1 - p))


def _sig(x: float) -> float:
    return 1 / (1 + math.exp(-x))


class Model:
    """Fit on a list of game openings (only games before the one being predicted)."""

    def __init__(self, games: list[dict], k_shrink: float = 10):
        self.n_games = len(games)
        self.k_shrink = k_shrink
        self.jump = defaultdict(lambda: [0, 0])                 # pid -> [wins, jumps]
        jump_team = defaultdict(lambda: defaultdict(int))       # team -> pid -> jumps
        q_hit = q_n = bench = fg_games = 0
        resid = defaultdict(lambda: [0.0, 0])                   # team -> [sum(actual - expected), n]
        self.att = defaultdict(int)                             # pid -> first-N tries (as a starter)
        self.mk = defaultdict(int)                              # pid -> makes on those tries
        self.gs = defaultdict(int)                              # pid -> games started (in data)
        self.fga = defaultdict(float)                           # pid -> full-game FGA in his starts
        self.recent = defaultdict(list)                         # team -> [(date, [starters])]
        self.name = {}
        self.team_of = {}
        self.team_name = {}
        self._ff = {}
        tot_att = tot_mk = 0
        for g in sorted(games, key=lambda g: g["date"]):
            for tid, t in g["teams"].items():
                self.team_name[tid] = t["name"]
            for pid, p in g["players"].items():
                self.name[pid] = p["name"]
                self.team_of[pid] = p["team"]
                if p["starter"]:
                    self.gs[pid] += 1
                    self.fga[pid] += p.get("fga") or 0
            for tid in g["teams"]:
                self.recent[tid].append((g["date"], [pid for pid, p in g["players"].items()
                                                     if p["team"] == tid and p["starter"]]))
            tip = g.get("tip")
            if tip:
                for tid, pid in tip["jumpers"].items():
                    self.jump[pid][1] += 1
                    self.jump[pid][0] += tip["winner"] == tid
                    jump_team[tid][pid] += 1
            ff = _first_fg(g)
            if ff:
                fg_games += 1
                if not g["players"][ff[1]]["starter"]:
                    bench += 1
                if tip:
                    q_n += 1
                    q_hit += ff[0] == tip["winner"]
            seen = defaultdict(int)
            for team, pid, made, ft in g["shots"]:
                if ft or seen[team] >= FIRST_N or not g["players"][pid]["starter"]:
                    if not ft:
                        seen[team] += 1
                    continue
                seen[team] += 1
                self.att[pid] += 1
                self.mk[pid] += made
                tot_att += 1
                tot_mk += made
            self._ff[g["id"]] = ff
        self.q = (q_hit + 30) / (q_n + 50)                       # shrunk toward 60%
        self.bench = (bench + 2) / (fg_games + 40)
        self.fg = (tot_mk + 20) / (tot_att + 40) if tot_att else 0.47
        # team residuals: did the team score first more than the tip says it should?
        for g in games:
            ff, tip = self._ff.get(g["id"]), g.get("tip")
            if not ff or not tip:
                continue
            for tid in g["teams"]:
                exp = self.q if tip["winner"] == tid else 1 - self.q
                resid[tid][0] += (ff[0] == tid) - exp
                resid[tid][1] += 1
        self.team_adj = {t: s / (n + 25) for t, (s, n) in resid.items()}   # shrunk; ~ +-0.05 at most
        self.jumper_of = {t: max(c, key=c.get) for t, c in jump_team.items() if c}
        self.jump_team = jump_team

    def tip_rate(self, pid: str | None) -> float:
        w, n = self.jump.get(pid, (0, 0)) if pid else (0, 0)
        return (w + 5) / (n + 10)

    def team_jumper(self, tid: str, starters: list[str]) -> str | None:
        c = self.jump_team.get(tid) or {}
        mine = [p for p in starters if c.get(p)]
        return max(mine, key=lambda p: c[p]) if mine else None

    def probable_starters(self, tid: str, last: int = 5) -> list[str]:
        cnt = defaultdict(int)
        for _, st in self.recent.get(tid, [])[-last:]:
            for p in st:
                cnt[p] += 1
        return [p for p, _ in sorted(cnt.items(), key=lambda x: -x[1])[:5]]

    def share(self, pid: str) -> float:
        """Unnormalized weight of a starter scoring his team's first field goal.
        Opening tries per start, shrunk toward what his full-game shot volume
        says (a 20-shot starter gets more of the first looks than an 8-shot one),
        times his make rate on opening shots (shrunk toward average)."""
        gs = self.gs.get(pid, 0)
        vol = self.fga.get(pid, 0) / gs if gs else 0.0
        prior = FIRST_N * (vol / 13.0) / 5 * 1.0 if vol else 0.6     # ~13 FGA = an average starter
        prior = min(max(prior, 0.15), 1.6)
        k = self.k_shrink
        att_rate = (self.att.get(pid, 0) + prior * k) / (gs + k)
        fg = (self.mk.get(pid, 0) + 8 * self.fg) / (self.att.get(pid, 0) + 8)
        return att_rate * fg

    def predict(self, home: str, away: str, starters: dict[str, list[str]]) -> dict:
        """{"tip": P(home gets ball), "team": {tid: P(scores first FG)}, "players": {pid: P}}."""
        jh = self.team_jumper(home, starters[home])
        ja = self.team_jumper(away, starters[away])
        rh, ra = self.tip_rate(jh), self.tip_rate(ja)
        p_tip = _sig(_logit(rh) - _logit(ra))
        p_home = p_tip * self.q + (1 - p_tip) * (1 - self.q)
        p_home = min(0.85, max(0.15, p_home + self.team_adj.get(home, 0) - self.team_adj.get(away, 0)))
        team = {home: p_home, away: 1 - p_home}
        out = {}
        for tid in (home, away):
            w = {p: self.share(p) for p in starters[tid]}
            tot = sum(w.values()) or 1
            for p, x in w.items():
                out[p] = team[tid] * (1 - self.bench) * x / tot
        return {"tip": p_tip, "team": team, "players": out, "jumpers": {home: jh, away: ja}}


# ---------------- backtest ----------------

def backtest(games: dict, warmup: int = 120, k_shrink: float = 10) -> dict:
    """Walk forward through the season: predict each game from earlier games only,
    with the starters who actually started. Scored on the first field goal."""
    gl = sorted(games.values(), key=lambda g: g["date"])
    by_day = defaultdict(list)
    for g in gl:
        by_day[g["date"][:10]].append(g)
    seen, ll_m, ll_u, n, tip_n, tip_hit, buckets = [], 0.0, 0.0, 0, 0, 0, defaultdict(lambda: [0.0, 0, 0])
    for day in sorted(by_day):
        if len(seen) >= warmup:
            m = Model(seen, k_shrink)
            for g in by_day[day]:
                ff = _first_fg(g)
                tids = list(g["teams"])
                home = next((t for t in tids if g["teams"][t]["home"]), tids[0])
                away = next(t for t in tids if t != home)
                st = {t: [p for p, x in g["players"].items() if x["team"] == t and x["starter"]] for t in tids}
                if not ff or any(len(v) != 5 for v in st.values()):
                    continue
                pr = m.predict(home, away, st)
                if g.get("tip"):
                    tip_n += 1
                    tip_hit += (pr["tip"] >= 0.5) == (g["tip"]["winner"] == home)
                bench_p = m.bench / 2
                p = pr["players"].get(ff[1], bench_p)
                ll_m += -math.log(max(p, 1e-4))
                ll_u += -math.log((1 - m.bench) / 10 if ff[1] in pr["players"] else bench_p)
                n += 1
                for pid, q in pr["players"].items():
                    b = buckets[min(int(q * 20), 9)]      # 5% buckets
                    b[0] += q
                    b[1] += 1
                    b[2] += pid == ff[1]
        seen.extend(by_day[day])
    cal = [{"bucket": f"{5 * i}-{5 * i + 5}%", "predicted": round(s / c, 4), "actual": round(h / c, 4), "n": c}
           for i, (s, c, h) in sorted(buckets.items()) if c]
    return {"games": n, "log_loss_model": round(ll_m / n, 4) if n else None,
            "log_loss_even_split": round(ll_u / n, 4) if n else None,
            "improvement": round((ll_u - ll_m) / ll_u, 4) if n else None,
            "tip_picks_right": round(tip_hit / tip_n, 4) if tip_n else None, "tip_games": tip_n,
            "calibration": cal}


# ---------------- tonight ----------------

def _same_team(a: str, b: str) -> bool:
    a, b = norm(a), norm(b)
    return a == b or a.split()[-1] == b.split()[-1]


def for_event(m: Model, home_name: str, away_name: str, book_players: list[str]) -> dict | None:
    """Model chances for a game on the board, keyed by the books' player names.
    Starters: players the books list who started for that team recently,
    filled from the team's usual starters."""
    def tid_for(name):
        return next((t for t, n in m.team_name.items() if _same_team(n, name)), None)
    home, away = tid_for(home_name), tid_for(away_name)
    if not home or not away or home == away:
        return None
    by_name = {norm(n): p for p, n in m.name.items()}
    listed = {norm(x): x for x in book_players}
    starters, used_names = {}, {}
    for tid in (home, away):
        usual = m.probable_starters(tid, last=5)
        recent = m.probable_starters(tid, last=10)
        # players the books list for this game and who start for this team
        st = [p for p in recent if norm(m.name.get(p, "")) in listed][:5]
        for p in usual:
            if len(st) >= 5:
                break
            if p not in st:
                st.append(p)
        if len(st) < 5:
            return None
        starters[tid] = st
    pr = m.predict(home, away, starters)
    out = {}
    for pid, q in pr["players"].items():
        nm = norm(m.name.get(pid, ""))
        if nm in listed:
            out[listed[nm]] = round(q, 4)
    return {"players": out, "tip_home": round(pr["tip"], 4), "home_first": round(pr["team"][home], 4),
            "starters": {m.team_name[t]: [m.name[p] for p in s] for t, s in starters.items()},
            "jumpers": {m.team_name[t]: m.name.get(p) for t, p in pr["jumpers"].items() if p}}
