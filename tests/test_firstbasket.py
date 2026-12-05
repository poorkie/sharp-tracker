import random
from datetime import datetime, timedelta, timezone

from sharp import firstbasket as fb


def _summary():
    """Trimmed ESPN summary in the shape the probe printed."""
    ath = lambda i, n, s, pos="F": {"athlete": {"id": i, "displayName": n, "position": {"abbreviation": pos}}, "starter": s, "didNotPlay": False}
    return {
        "header": {"id": "401", "competitions": [{"date": "2026-12-04T00:10Z", "status": {"type": {"completed": True}},
                   "competitors": [{"homeAway": "home", "team": {"id": "1", "abbreviation": "ATL", "displayName": "Atlanta Hawks"}},
                                   {"homeAway": "away", "team": {"id": "20", "abbreviation": "PHI", "displayName": "Philadelphia 76ers"}}]}]},
        "boxscore": {"players": [
            {"team": {"id": "20"}, "statistics": [{"athletes": [ath("3059318", "Joel Embiid", True, "C"), ath("4431678", "Tyrese Maxey", True, "G"),
                                                               ath("5124612", "VJ Edgecombe", True, "G"), ath("9", "Bench Guy", False)]}]},
            {"team": {"id": "1"}, "statistics": [{"athletes": [ath("4431680", "Onyeka Okongwu", True, "C"), ath("4278039", "Nickeil Alexander-Walker", True, "G")]}]}]},
        "plays": [
            {"type": {"text": "Jumpball"}, "team": {"id": "1"}, "period": {"number": 1},
             "participants": [{"athlete": {"id": "4431680"}}, {"athlete": {"id": "3059318"}}, {"athlete": {"id": "4278039"}}]},
            {"type": {"text": "Driving Layup Shot"}, "team": {"id": "1"}, "period": {"number": 1}, "shootingPlay": True, "scoringPlay": False,
             "participants": [{"athlete": {"id": "4278039"}}]},
            {"type": {"text": "Free Throw - 1 of 2"}, "team": {"id": "20"}, "period": {"number": 1}, "shootingPlay": True, "scoringPlay": True,
             "participants": [{"athlete": {"id": "4431678"}}]},
            {"type": {"text": "Cutting Dunk Shot"}, "team": {"id": "20"}, "period": {"number": 1}, "shootingPlay": True, "scoringPlay": True,
             "participants": [{"athlete": {"id": "5124612"}}, {"athlete": {"id": "3059318"}}]}]}


def test_opening_parse():
    g = fb.opening(_summary())
    assert g["tip"] == {"jumpers": {"1": "4431680", "20": "3059318"}, "winner": "1"}
    assert g["shots"][0] == ["1", "4278039", 0, 0] and g["shots"][1][3] == 1
    assert fb._first_fg(g) == ("20", "5124612")          # the free throw doesn't count
    assert g["players"]["9"]["starter"] is False


def _season(n_games=260, seed=1):
    """Synthetic league: 6 teams; on each team player 0 jumps and wins 70% (team A's
    jumper wins 85%), player 1 takes half the opening shots."""
    rnd = random.Random(seed)
    teams = [str(t) for t in range(6)]
    pid = lambda t, i: f"{t}-{i}"
    jump_skill = dict(zip(teams, [2.0, 1.0, 0.3, -0.3, -1.0, -2.0]))     # log-odds tip strength
    games, d = {}, datetime(2026, 10, 21, tzinfo=timezone.utc)
    for k in range(n_games):
        h, a = rnd.sample(teams, 2)
        p_h = 1 / (1 + 2.718 ** (jump_skill[a] - jump_skill[h]))
        win = h if rnd.random() < p_h else a
        players = {pid(t, i): {"name": f"Guy {'abcdef'[int(t)]}{'abcdefg'[i]}", "team": t, "starter": i < 5, "pos": "C" if i == 0 else "G"}
                   for t in (h, a) for i in range(7)}
        shots, poss = [], win
        for _ in range(12):
            w = [1, 5, 1, 1, 2]
            shooter = rnd.choices(range(5), weights=w)[0]
            made = rnd.random() < 0.5
            shots.append([poss, pid(poss, shooter), int(made), 0])
            poss = a if poss == h else h
        games[str(k)] = {"id": str(k), "date": (d + timedelta(hours=8 * k)).isoformat(),
                         "teams": {h: {"abbr": h, "name": f"Team {'abcdef'[int(h)]}x", "home": True}, a: {"abbr": a, "name": f"Team {'abcdef'[int(a)]}x", "home": False}},
                         "players": players, "tip": {"jumpers": {h: pid(h, 0), a: pid(a, 0)}, "winner": win}, "shots": shots}
    return games


def test_model_learns_tip_and_shooter():
    games = _season()
    m = fb.Model(list(games.values()))
    assert m.tip_rate("0-0") > 0.75 and m.tip_rate("5-0") < 0.25
    st = {t: [f"{t}-{i}" for i in range(5)] for t in ("0", "1")}
    pr = m.predict("1", "0", st)
    assert pr["tip"] < 0.4                                   # team 0's jumper usually wins
    p = pr["players"]
    assert p["0-1"] == max(p[x] for x in st["0"])             # the main early shooter
    assert 0.9 < sum(p.values()) + m.bench <= 1.0001


def test_backtest_beats_even_split():
    bt = fb.backtest(_season(400), warmup=100)
    assert bt["games"] > 200 and bt["improvement"] > 0
    assert bt["tip_picks_right"] > 0.5


def test_for_event_maps_book_names():
    games = _season()
    m = fb.Model(list(games.values()))
    out = fb.for_event(m, "Team bx", "Team ax", ["Guy ab", "Guy bb", "Guy ac", "Nobody"])
    assert out and set(out["players"]) == {"Guy ab", "Guy bb", "Guy ac"}
    assert out["players"]["Guy ab"] > out["players"]["Guy bb"]      # team 0 wins the tip more
