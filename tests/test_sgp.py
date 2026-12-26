from datetime import datetime, timezone

from sharp import sgp

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


def _logs():
    rows = {}
    for i in range(8):
        g = f"g{i}"
        big = i % 2 == 0
        def r(team, opp, pas=0, rec=0):
            return {"game": g, "team": team, "opp": opp, "player_pass_yds": pas, "player_reception_yds": rec}
        rows.setdefault("patrick mahomes", []).append(r("Kansas City Chiefs", "X", 300 if big else 200))
        rows.setdefault("travis kelce", []).append(r("Kansas City Chiefs", "X", rec=80 if big else 30))
        rows.setdefault("rashee rice", []).append(r("Kansas City Chiefs", "X", rec=70 if big else 40))
        rows.setdefault("mack hollins", []).append(r("X", "Kansas City Chiefs", rec=40 if i % 4 < 2 else 15))
        rows.setdefault("drake maye", []).append(r("X", "Kansas City Chiefs", 250 if i % 4 < 2 else 180))
    return {"nfl": rows}


def _books(player, mk, line, over=-110, under=-110):
    return [{"key": b, "markets": [{"key": mk, "outcomes": [
        {"name": "Over", "description": player, "point": line, "price": over},
        {"name": "Under", "description": player, "point": line, "price": under}]}]}
            for b in ("pinnacle", "fanduel", "circasports")]


def test_correlation_and_joint():
    c = sgp.correlations(_logs())
    assert c["own1"]["phi"] > 0.5 and abs(c["opp"]["phi"]) < 0.6
    assert abs(sgp.joint(0.5, 0.5, 0.0) - 0.25) < 1e-9 and sgp.joint(0.5, 0.5, 0.3) > 0.3
    assert abs(sgp.fair_at(229.5, 0.5, 229.5, "player_pass_yds") - 0.5) < 1e-6
    assert sgp.fair_at(229.5, 0.5, 249.5, "player_pass_yds") < 0.5


def test_scan_record_grade():
    ev_ = {"id": "evt1234567890", "away_team": "New England Patriots", "home_team": "Kansas City Chiefs",
           "commence_time": "2026-12-22T01:15:00Z",
           "bookmakers": []}
    for bks in (_books("Patrick Mahomes", "player_pass_yds", 229.5),
                _books("Travis Kelce", "player_reception_yds", 41.5),
                _books("Mack Hollins", "player_reception_yds", 27.5)):
        for i, b in enumerate(bks):
            if i < len(ev_["bookmakers"]):
                ev_["bookmakers"][i]["markets"] += b["markets"]
            else:
                ev_["bookmakers"].append(b)
    nidx = sgp.novig_index(
        [{"eventId": "n1", "description": "New England Patriots @ Kansas City Chiefs", "startsTs": 1797902100000}],
        [{"eventId": "n1", "status": "OPEN", "description": d, "strike": s,
          "outcomes": [{"outcomeId": oid, "side": "OVER"}, {"outcomeId": oid + "u", "side": "UNDER"}]}
         for d, s, oid in (("Patrick Mahomes 229.5 PASSING_YARDS", "229.5", "qb"),
                           ("Travis Kelce 41.5 RECEIVING_YARDS", "41.5", "tk"),
                           ("Mack Hollins 27.5 RECEIVING_YARDS", "27.5", "mh"))])
    prices = {("qb", "tk"): 0.32, ("qb", "mh"): 0.236}
    picks, board, corr = sgp.scan([ev_], _logs(), NOW, nidx, quote_fn=lambda ids: prices[tuple(ids)], sleep=0)
    assert len(board) == 2
    hol = next(b for b in board if b["legs"][1]["player"] == "Mack Hollins")
    assert hol["cat"] == "opp" and hol["price"] == 0.236 and hol["ev"] > 0
    book = []
    assert sgp.record(book, picks, NOW) and sgp.record(book, picks, NOW) == []
    later = datetime(2026, 12, 23, tzinfo=timezone.utc)
    vals = {"Patrick Mahomes": 260, "Travis Kelce": 50, "Mack Hollins": 10}
    assert sgp.grade(book, lambda pk: vals[pk["player"]], later) == len(book)
    assert all(e["result"] in ("WIN", "LOSS") for e in book)
    d = sgp.site_data(book, board, corr, NOW, NOW.isoformat())
    assert d["record"]["n"] == len(book)


def test_one_pick_per_pair():
    base = {"event_id": "E", "game": "g", "start": "2026-12-22T01:15:00Z", "cat": "own2", "price": 0.3,
            "fair_joint": 0.34, "legs": [{"player": "Patrick Mahomes", "line": 229.5}, {"player": "Rashee Rice", "line": 34.5}]}
    a = {**base, "id": "a", "ev": 0.08}
    b = {**base, "id": "b", "ev": 0.12, "legs": [{"player": "Patrick Mahomes", "line": 224.5}, {"player": "Rashee Rice", "line": 36.5}]}
    book = []
    new = sgp.record(book, [a, b], NOW)
    assert [e["id"] for e in new] == ["b"]                     # the better line wins
    assert sgp.record(book, [{**a, "id": "c"}], NOW) == []     # later scans don't add the pair again


def test_receivers_ranked_by_todays_line():
    ev_ = {"id": "e", "away_team": "New England Patriots", "home_team": "Kansas City Chiefs",
           "commence_time": "2026-12-22T01:15:00Z", "bookmakers": []}
    for bks in (_books("Patrick Mahomes", "player_pass_yds", 229.5),
                _books("Travis Kelce", "player_reception_yds", 38.5),     # season #1, but a lower line today
                _books("Rashee Rice", "player_reception_yds", 55.5)):
        for i, b in enumerate(bks):
            if i < len(ev_["bookmakers"]):
                ev_["bookmakers"][i]["markets"] += b["markets"]
            else:
                ev_["bookmakers"].append(b)
    corr = {f"own{k}": {"phi": 0.1, "ratio": 1.2, "n": 9} for k in range(1, 5)}
    cats = {p["wr"]: p["cat"] for p in sgp.pairs_for(ev_, _logs(), corr)}
    assert cats == {"Rashee Rice": "own1", "Travis Kelce": "own2"}


def test_running_backs_not_ranked():
    logs = _logs()
    logs["nfl"]["isiah pacheco"] = [{"game": f"g{i}", "team": "Kansas City Chiefs", "opp": "X", "player_pass_yds": 0,
                                     "player_reception_yds": 40, "player_rush_yds": 70} for i in range(8)]
    ev_ = {"id": "e", "away_team": "New England Patriots", "home_team": "Kansas City Chiefs",
           "commence_time": "2026-12-22T01:15:00Z", "bookmakers": []}
    for bks in (_books("Patrick Mahomes", "player_pass_yds", 229.5), _books("Isiah Pacheco", "player_reception_yds", 60.5),
                _books("Travis Kelce", "player_reception_yds", 41.5)):
        for i, b in enumerate(bks):
            if i < len(ev_["bookmakers"]):
                ev_["bookmakers"][i]["markets"] += b["markets"]
            else:
                ev_["bookmakers"].append(b)
    corr = {f"own{k}": {"phi": 0.1, "ratio": 1.2, "n": 9} for k in range(1, 5)}
    cats = {p["wr"]: p["cat"] for p in sgp.pairs_for(ev_, logs, corr)}
    assert cats == {"Travis Kelce": "own1"}
