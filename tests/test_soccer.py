import math

from sharp import scorers, soccer


def test_expected_goals_from_total():
    # fair 50/50 on 2.5 -> Poisson median: about 2.67 goals
    lam = soccer.lam_from_total(2.5, 0.5)
    assert 2.6 < lam < 2.75
    assert soccer.lam_from_total(3.5, 0.5) > soccer.lam_from_total(2.75, 0.5) > lam
    ev = {"bookmakers": [{"key": "pinnacle", "markets": [{"key": "totals", "outcomes": [
        {"name": "Over", "price": -101, "point": 2.75}, {"name": "Under", "price": -111, "point": 2.75}]}]}]}
    g, src = soccer.expected_goals(ev)
    assert src == "Pinnacle total" and 2.7 < g < 3.0
    t, lam2, _ = soccer.target_scorers(ev)
    assert math.isclose(t, lam2 * 0.97 * 0.90)
    assert soccer.expected_goals({"bookmakers": []})[1] == "league average"


def test_names():
    assert soccer.same_player("Igor Thiago Nascimento Rodrigues", "Igor Thiago")
    assert soccer.same_player("Antony Matheus dos Santos", "Antony")
    assert soccer.same_player("Martin Ødegaard", "Martin Odegaard")
    assert not soccer.same_player("Gabriel Jesus", "Gabriel Magalhaes")
    assert not soccer.same_player("Rodrigo Muniz", "Rodrigo Bentancur")
    assert soccer.same_team("ŠK Slovan Bratislava", "Slovan Bratislava")
    assert soccer.same_team("Feyenoord", "Feyenoord Rotterdam")
    assert not soccer.same_team("Manchester City", "Manchester United")
    assert not soccer.same_team("Real Madrid", "Atletico Madrid")
    assert soccer.same_team("Inter Milan", "Internazionale")
    assert soccer.same_team("Brighton and Hove Albion", "Brighton & Hove Albion")
    assert not soccer.same_team("Arsenal", "Chelsea")


def _summary():
    def goal(name, period=1, text="Goal", shootout=False):
        return {"scoringPlay": True, "shootout": shootout, "type": {"text": text}, "text": f"{text}! {name}",
                "period": {"number": period}, "participants": [{"athlete": {"displayName": name}}]}
    return {"rosters": [{"roster": [
                {"starter": True, "athlete": {"displayName": "Bukayo Saka"}},
                {"starter": True, "athlete": {"displayName": "Declan Rice"}},
                {"starter": False, "subbedIn": True, "athlete": {"displayName": "Gabriel Jesus"}},
                {"starter": False, "subbedIn": False, "athlete": {"displayName": "Ethan Nwaneri"}},
                {"starter": True, "athlete": {"displayName": "Igor Thiago"}}]}],
            "keyEvents": [goal("Bukayo Saka"), goal("Declan Rice", text="Own Goal"), goal("Gabriel Jesus", period=3),
                          {"scoringPlay": False, "type": {"text": "Yellow Card"}, "participants": []}]}


def test_grading(monkeypatch):
    monkeypatch.setattr(soccer.espn, "_get", lambda url, params=None: _summary())
    monkeypatch.setattr(soccer, "find_match", lambda *a: {"id": "1", "final": True})
    pk = {"sport": "epl", "game": "Brentford @ Arsenal", "start": "2026-12-12T15:00:00Z",
          "market": "player_goal_scorer_anytime", "book": "draftkings"}
    r = lambda name: scorers.result_for(pk | {"player": name})
    assert r("Bukayo Saka") == "WIN"
    assert r("Declan Rice") == "LOSS"                 # own goal doesn't count
    assert r("Gabriel Jesus") == "LOSS"               # extra-time goal doesn't count
    assert r("Ethan Nwaneri") == "VOID"               # never came on
    assert r("Igor Thiago Nascimento Rodrigues") == "LOSS"


def test_soccer_board_uses_match_total():
    names = [f"Player {i}" for i in range(30)]
    px = [200, 260, 330, 400] + [550] * 6 + [900] * 10 + [1800] * 10      # board sums to ~3.5

    def book(key, bump=None):
        outs = [{"name": "Yes", "description": n, "price": (bump or {}).get(n, p)} for n, p in zip(names, px)]
        return {"key": key, "markets": [{"key": "player_goal_scorer_anytime", "outcomes": outs}]}
    tot = {"key": "pinnacle", "markets": [{"key": "totals", "outcomes": [
        {"name": "Over", "price": -105, "point": 2.5}, {"name": "Under", "price": -105, "point": 2.5}]}]}
    ev = {"id": "eplmatch0001", "sport": "epl", "commence_time": "2026-12-12T15:00:00Z",
          "home_team": "Arsenal", "away_team": "Brentford",
          "bookmakers": [book("draftkings"), book("fanduel"), book("williamhill_us"), book("betmgm", {"Player 1": 450}), tot]}
    picks, board = scorers.analyze([ev])
    assert board[0]["xg"]["source"] == "Pinnacle total" and 2.2 < board[0]["xg"]["scorers"] < 2.5
    fair = {p["player"]: p["player_goal_scorer_anytime"]["fair"] for p in board[0]["players"]}
    assert fair["Player 0"] < 1 / 3                     # de-vigged below the posted +200
    assert [p["player"] for p in picks] == ["Player 1"] and picks[0]["book"] == "betmgm"


def test_pick_label_soccer_yes_no_is_readable():
    from sharp.markets import pick_label
    m = {"outcomes": ["Yes", "No"], "market_type": "moneyline",
         "question": "Will Coventry City FC win on 2026-12-13?"}
    assert pick_label(m, 0) == "Coventry City FC to win"
    assert pick_label(m, 1) == "Coventry City FC not to win"
    d = {"outcomes": ["Yes", "No"], "market_type": "moneyline",
         "question": "Will Coventry City FC vs. Aston Villa FC end in a draw?"}
    assert pick_label(d, 0) == "Draw"
    assert pick_label(d, 1) == "No draw"
    # team moneylines are unchanged
    assert pick_label({"outcomes": ["Knicks", "Nets"], "question": "Knicks vs. Nets"}, 0) == "Knicks"


def test_add_kalshi_goals():
    from sharp import scorers
    ev = {"home_team": "Arsenal", "away_team": "Manchester United", "bookmakers": [
        {"key": "pinnacle", "markets": [{"key": "player_goal_scorer_anytime", "outcomes": [
            {"name": "Yes", "description": "Joshua Zirkzee", "price": 300},
            {"name": "Yes", "description": "Mikel Merino Zazon", "price": 250}]}]}]}
    kev = [{"title": "Arsenal vs Manchester United", "markets": [
        {"ticker": "KXEPLGOAL-26DEC20ARSMUN-MUNJZIRKZ11-1", "title": "Joshua Zirkzee: 1+ goals", "yes_ask_dollars": "0.2500"},
        {"ticker": "KXEPLGOAL-26DEC20ARSMUN-MUNJZIRKZ11-2", "title": "Joshua Zirkzee: 2+ goals", "yes_ask_dollars": "0.0500"},
        {"ticker": "KXEPLGOAL-26DEC20ARSMUN-ARSMMERIN23-1", "title": "Mikel Merino: 1+ goals", "yes_ask_dollars": "0.3000"},
        {"ticker": "KXEPLGOAL-26DEC20ARSMUN-ARSX-1", "title": "Nobody Here: 1+ goals", "yes_ask_dollars": "0"}]},
           {"title": "Chelsea vs Aston Villa", "markets": [
        {"ticker": "X-1", "title": "Cole Palmer: 1+ goals", "yes_ask_dollars": "0.4"}]}]
    assert scorers.add_kalshi_goals([ev], "epl", kev) == 2
    k = next(b for b in ev["bookmakers"] if b["key"] == "kalshi")
    got = {o["description"]: o["price"] for o in k["markets"][0]["outcomes"]}
    assert got == {"Joshua Zirkzee": 300, "Mikel Merino Zazon": 233}
    q = scorers.quotes(ev)["player_goal_scorer_anytime"]
    assert q["Joshua Zirkzee"]["kalshi"] == {"Yes": 300}
