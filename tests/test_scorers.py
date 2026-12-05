from datetime import datetime, timezone

from sharp import scorers

NOW = datetime(2026, 12, 6, 15, 0, tzinfo=timezone.utc)


def _yes(desc, price):
    return {"name": "Yes", "description": desc, "price": price}


def _nfl_event(fanatics_any=150):
    # 14 named players + both D/STs on the first TD board, every book the same
    # except where a test changes it
    names = [f"Player {c}" for c in "ABCDEFGHIJKLMN"]
    first_px = [450, 550, 650, 750, 850, 900, 1000, 1100, 1300, 1500, 1800, 2000, 2500, 3000]
    any_px = [-120, 110, 150, 180, 220, 250, 300, 350, 400, 450, 550, 650, 800, 900]

    def book(key, any_override=None, two_way=False):
        first = [_yes(n, p) for n, p in zip(names, first_px)] + [_yes("Home D/ST", 2500), _yes("Away D/ST", 2500)]
        anyt = []
        for n, p in zip(names, any_px):
            if any_override and n in any_override:
                p = any_override[n]
            anyt.append(_yes(n, p))
            if two_way:
                q = scorers.american_to_prob(p) * 0.93
                anyt.append({"name": "No", "description": n, "price": round(-100 * (1 - q) / q) if q < .5 else round(100 * q / (1 - q))})
        return {"key": key, "markets": [{"key": "player_1st_td", "outcomes": first},
                                        {"key": "player_anytime_td", "outcomes": anyt}]}
    books = [book("fanduel", two_way=True), book("draftkings"), book("betmgm"), book("williamhill_us"),
             book("fanatics", any_override={"Player C": fanatics_any})]
    return {"id": "nflgame0001xyz", "sport": "nfl", "commence_time": "2026-12-06T18:00:00Z",
            "home_team": "New York Giants", "away_team": "San Francisco 49ers", "bookmakers": books}


def test_quotes_parse_yes_no():
    q = scorers.quotes(_nfl_event())
    assert q["player_anytime_td"]["Player A"]["fanduel"]["Yes"] == -120
    assert "No" in q["player_anytime_td"]["Player A"]["fanduel"]
    assert "Home D/ST" in q["player_1st_td"]


def test_no_pick_when_books_agree():
    picks, board = scorers.analyze([_nfl_event()])
    assert picks == []
    assert board and board[0]["players"][0]["player"] == "Player A"
    a = board[0]["players"][0]
    # first TD fair: scaled to the book's total, so well under the raw 18% implied by +450
    assert 0.10 < a["player_1st_td"]["fair"] < 0.18
    # anytime fair under the raw implied 54.5% (cut removed)
    assert 0.45 < a["player_anytime_td"]["fair"] < 0.545


def test_outlier_book_is_a_pick():
    picks, _ = scorers.analyze([_nfl_event(fanatics_any=260)])
    p = [x for x in picks if x["player"] == "Player C" and x["market"] == "player_anytime_td"]
    assert len(p) == 1
    assert p[0]["book"] == "fanatics" and p[0]["price"] == 260 and p[0]["edge"] >= 0.10 and p[0]["grade"] == "A"
    assert "Fanatics" in p[0]["quotes"]


def test_defense_never_a_pick_and_offshore_never_bettable():
    e = _nfl_event()
    e["bookmakers"].append({"key": "bovada", "markets": [{"key": "player_anytime_td",
                                                          "outcomes": [_yes("Player A", 500)]}]})
    picks, _ = scorers.analyze([e])
    assert not [x for x in picks if x["book"] == "bovada"]
    assert not [x for x in picks if "D/ST" in x["player"]]


def test_first_basket_field():
    names = [f"Hooper {i}" for i in range(10)]
    px = [350, 450, 500, 600, 700, 800, 900, 1000, 1200, 1400]
    books = []
    for key in ("fanduel", "draftkings", "betmgm", "espnbet"):
        p = list(px)
        if key == "espnbet":
            p[0] = 600          # way longer than everyone else on the favorite
        books.append({"key": key, "markets": [{"key": "player_first_basket",
                                               "outcomes": [_yes(n, x) for n, x in zip(names, p)]}]})
    e = {"id": "nbagame0001xyz", "sport": "nba", "commence_time": "2026-12-06T00:30:00Z",
         "home_team": "Detroit Pistons", "away_team": "Boston Celtics", "bookmakers": books}
    picks, board = scorers.analyze([e])
    assert [p["player"] for p in picks] == ["Hooper 0"] and picks[0]["book"] == "espnbet"
    fair = board[0]["players"][0]["player_first_basket"]["fair"]
    assert 0.15 < fair < 0.22


def test_record_and_grade():
    picks, board = scorers.analyze([_nfl_event(fanatics_any=260)])
    book = []
    assert len(scorers.record(book, picks, board, NOW)) == len(picks)
    assert scorers.record(book, picks, board, NOW) == []        # same picks not added twice
    later = datetime(2026, 12, 7, 3, 0, tzinfo=timezone.utc)
    n = scorers.grade(book, later, result_fn=lambda e: "WIN")
    assert n == len(book) and all(e["result"] == "WIN" for e in book)
    s = scorers.summary(book)
    assert s["w"] == len(book) and s["units"] > 0
    site = scorers.site_data(book, {"nfl": board}, NOW, {})
    assert site["nfl"]["record"]["w"] == len(book) and site["nba"]["open"] == []


def test_espn_parsers(monkeypatch):
    nfl = {"scoringPlays": [
        {"type": {"text": "Field Goal Good"}, "text": "Jake Elliott 45 Yd Field Goal"},
        {"type": {"text": "Passing Touchdown"}, "text": "A.J. Brown 20 Yd pass from Jalen Hurts (Jake Elliott Kick)"},
        {"type": {"text": "Rushing Touchdown"}, "text": "Saquon Barkley 5 Yd Run (Jake Elliott Kick)"}]}
    nba = {"plays": [
        {"scoringPlay": False, "text": "Jayson Tatum misses 26-foot three point jumper"},
        {"scoringPlay": True, "text": "Jalen Duren makes free throw 1 of 2"},
        {"scoringPlay": True, "text": "Cade Cunningham makes 12-foot pullup jump shot"}]}
    monkeypatch.setattr(scorers.espn, "_get", lambda url, params=None: nfl if "football" in url else nba)
    assert scorers.touchdowns("1") == ["aj brown", "saquon barkley"]
    assert scorers.first_baskets("2") == ("jalen duren", "cade cunningham")
