from datetime import datetime, timedelta, timezone

from sharp import climb

NOW = datetime(2026, 12, 11, 19, 0, tzinfo=timezone.utc)      # 2pm Eastern: inside a look window
START = (NOW + timedelta(hours=5)).isoformat().replace("+00:00", "Z")


def _game(pin_home=-120, pin_away=104, nv_home=-108, nv_away=-112, total=(227.5, -105, -115), nv_total=(227.5, 100, -125)):
    def bk(key, h, a, t):
        return {"key": key, "markets": [
            {"key": "h2h", "outcomes": [{"name": "Celtics", "price": h}, {"name": "Knicks", "price": a}]},
            {"key": "totals", "outcomes": [{"name": "Over", "price": t[1], "point": t[0]},
                                           {"name": "Under", "price": t[2], "point": t[0]}]}]}
    return {"id": "g1", "sport_key": "basketball_nba", "commence_time": START, "home_team": "Celtics", "away_team": "Knicks",
            "bookmakers": [bk("pinnacle", pin_home, pin_away, total), bk("novig", nv_home, nv_away, nv_total),
                           bk("draftkings", -200, 170, total)]}


def test_candidates_band_and_edge():
    c = climb.candidates([_game()], NOW)
    names = [(x["label"], x["book"]) for x in c]
    # Pinnacle Celtics -120 / +104 -> ~53.6% fair; Novig -108 = 51.9% to pay: +3% edge, in band
    assert ("Celtics to win", "novig") in names
    assert all(x["book"] in climb.BOOKS for x in c)                  # never DraftKings
    assert all(climb.LO <= x["price"] <= -100 or 100 <= x["price"] <= climb.HI for x in c)
    assert all(x["ev"] >= climb.MIN_EV for x in c)
    assert c == sorted(c, key=lambda x: (-x["fair"], -x["ev"]))
    # Novig Over 227.5 +100 vs Pinnacle fair ~48.9%: negative, not listed
    assert ("Over 227.5", "novig") not in names


def test_out_of_band_and_started():
    assert climb.candidates([_game(nv_home=-150, nv_away=125)], NOW) == [] or all(
        x["label"] != "Celtics to win" for x in climb.candidates([_game(nv_home=-150, nv_away=125)], NOW))
    g = _game()
    g["commence_time"] = (NOW + timedelta(minutes=5)).isoformat()
    assert climb.candidates([g], NOW) == []


def test_fee_lowers_payout():
    assert climb.cost_dec("polymarket_us", 100) < climb.cost_dec("novig", 100) == 2.0


def test_settle():
    st = {"home": "Celtics", "away": "Knicks"}
    sc = {"completed": True, "scores": [{"name": "Celtics", "score": "110"}, {"name": "Knicks", "score": "104"}]}
    assert climb.settle({**st, "market": "h2h", "name": "Celtics"}, sc) == "WIN"
    assert climb.settle({**st, "market": "h2h", "name": "Knicks"}, sc) == "LOSS"
    assert climb.settle({**st, "market": "spreads", "name": "Knicks", "point": 6.0}, sc) == "PUSH"
    assert climb.settle({**st, "market": "spreads", "name": "Celtics", "point": -5.5}, sc) == "WIN"
    assert climb.settle({**st, "market": "totals", "name": "Under", "point": 213.5}, sc) == "LOSS"
    assert climb.settle({**st, "market": "totals", "name": "Over", "point": 213.5}, sc) == "WIN"
    assert climb.settle({**st, "market": "h2h", "name": "Celtics"}, {"completed": False}) is None


def test_climb_flow(monkeypatch):
    monkeypatch.setattr(climb, "LOOK_HOURS_ET", ((0, 24),))           # look any hour in this test
    def game_at(now):
        g = _game()
        g["commence_time"] = (now + timedelta(hours=5)).isoformat()
        return g
    monkeypatch.setattr(climb, "look", lambda key, now, sports=None: (climb.candidates([game_at(now)], now), 9000))
    sent = []
    st = {}
    assert climb.run(st, NOW, "k", lambda t, b: sent.append(t))
    a = st["attempts"][-1]
    s1 = a["steps"][0]
    assert s1["stake"] == 10.0 and s1["result"] is None and "step 1" in sent[0]
    assert not climb.run(st, NOW + timedelta(minutes=30), "k")          # riding, game not over: nothing
    win = {"id": "g1", "completed": True, "scores": [{"name": "Celtics", "score": "110"}, {"name": "Knicks", "score": "100"}]}
    monkeypatch.setattr(climb, "scores", lambda key, sk: [win])
    later = NOW + timedelta(hours=8)
    climb.run(st, later, "k")
    assert s1["result"] == "WIN" and a["bank"] == round(10 * s1["dec"], 2) and a["status"] == "climbing"
    climb.run(st, later + timedelta(hours=2), "k")                     # next step rolls the whole bank
    assert a["steps"][1]["stake"] == a["bank"]
    lose = {"id": "g1", "completed": True, "scores": [{"name": "Celtics", "score": "90"}, {"name": "Knicks", "score": "100"}]}
    monkeypatch.setattr(climb, "scores", lambda key, sk: [lose])
    climb.run(st, later + timedelta(hours=10), "k")
    assert a["status"] == "busted" and a["bank"] == 0
    climb.run(st, later + timedelta(hours=11), "k")                    # a fresh $10 climb
    assert st["attempts"][-1]["n"] == 2 and st["attempts"][-1]["steps"][0]["stake"] == 10.0
    sd = climb.site_data(st, later + timedelta(hours=11))
    assert sd["stats"]["climbs"] == 1 and sd["stats"]["longest"] == 1 and sd["current"]["n"] == 2


def test_look_windows(monkeypatch):
    monkeypatch.setattr(climb, "look", lambda key, now, sports=None: ([], 9000))
    st = {}
    assert not climb.run(st, datetime(2026, 12, 11, 17, 0, tzinfo=timezone.utc), "k")   # noon ET: no look
    assert "last_look" not in st
    assert climb.run(st, datetime(2026, 12, 11, 13, 30, tzinfo=timezone.utc), "k")      # 8:30am ET: looks


def _fav_game(gid, home, away, pin_h, pin_a, nv_h, start):
    def bk(key, h, a):
        return {"key": key, "markets": [{"key": "h2h", "outcomes": [{"name": home, "price": h}, {"name": away, "price": a}]}]}
    return {"id": gid, "sport_key": "icehockey_nhl", "commence_time": start, "home_team": home, "away_team": away,
            "bookmakers": [bk("pinnacle", pin_h, pin_a), bk("novig", nv_h, 150)]}


def test_parlay_ticket_and_grading(monkeypatch):
    t1 = (NOW + timedelta(hours=1)).isoformat()
    t2 = (NOW + timedelta(hours=5)).isoformat()
    games = [_fav_game("a", "Jets", "Sharks", -230, 205, -195, t1), _fav_game("b", "Stars", "Ducks", -220, 196, -190, t2),
             _fav_game("c", "Oilers", "Kraken", -150, 135, -150, t1)]
    found = climb.candidates(games, NOW, climb.ALL_BANDS)
    tk = climb.make_ticket(found)
    assert tk and [l["event_id"] for l in tk["legs"]] == ["a", "b"] and tk["rollable"]
    assert abs(tk["dec"] - tk["legs"][0]["dec"] * tk["legs"][1]["dec"]) < 1e-3 and 100 < tk["price"] < 160
    monkeypatch.setattr(climb, "LOOK_HOURS_ET", ((0, 24),))
    st = {}
    climb.run(st, NOW, "k", mode="parlay", looker=lambda n: (found, 9000))
    step = st["attempts"][-1]["steps"][0]
    assert step["legs"] and step["stake"] == 10.0
    sc = {"a": {"id": "a", "completed": True, "scores": [{"name": "Jets", "score": "4"}, {"name": "Sharks", "score": "1"}]},
          "b": {"id": "b", "completed": True, "scores": [{"name": "Stars", "score": "2"}, {"name": "Ducks", "score": "3"}]}}
    monkeypatch.setattr(climb, "scores", lambda key, sk: list(sc.values()))
    climb.run(st, NOW + timedelta(hours=4), "k", mode="parlay")       # leg 1 won, leg 2 not started: still riding
    assert step["result"] is None and step["legs"][0]["result"] == "WIN"
    climb.run(st, NOW + timedelta(hours=9), "k", mode="parlay")
    assert step["result"] == "LOSS" and st["attempts"][-1]["status"] == "busted"


def test_parlay_same_app_only():
    t = (NOW + timedelta(hours=2)).isoformat()
    a = climb.candidates([_fav_game("a", "Jets", "Sharks", -230, 205, -195, t)], NOW, climb.ALL_BANDS)
    b = [dict(x, book="polymarket_us", book_name="Polymarket US", event_id="b") for x in a]
    assert climb.make_ticket(a + b) is None                            # Novig leg + Polymarket leg: no ticket


def test_parlay_picks_strongest_pair_about_2x():
    def c(eid, price, fair, ev, book="novig"):
        dec = 1 + (100 / -price if price < 0 else price / 100)
        return {"event_id": eid, "book": book, "book_name": "Novig", "price": price, "dec": dec, "fair": fair,
                "ev": ev, "label": eid, "game": eid, "start": NOW.isoformat()}
    found = [c("a", -400, 0.79, -0.01), c("b", -130, 0.56, -0.005), c("d", -200, 0.66, -0.01),
             c("e", -200, 0.665, -0.002), c("f", -300, 0.70, -0.06)]               # f: too far below fair
    tk = climb.make_ticket(sorted(found, key=lambda x: -x["fair"]))
    assert sorted(l["event_id"] for l in tk["legs"]) == ["a", "e"]     # 1.88x, 52.5% beats a+b (44%) and d+e (44%)
    assert 1.85 <= tk["dec"] <= 2.35 and tk["ev"] < 0


def test_multi_leg_matches_brute_force():
    import itertools, math, random
    rnd = random.Random(7)
    found = []
    for i in range(22):
        am = -rnd.randint(125, 1500)
        dec = 1 + 100 / -am
        fair = min(0.97, (1 / dec) * (1 + rnd.uniform(-0.03, 0.01)))
        found.append({"event_id": f"e{i % 18}", "book": "novig", "book_name": "Novig", "price": am, "dec": dec,
                      "fair": fair, "ev": fair * dec - 1, "label": f"L{i}", "game": f"g{i}", "start": NOW.isoformat()})
    for n, mode in ((3, "p3_2x"), (3, "p3_grow"), (4, "p4_2x")):
        lo, hi = climb.MODES[mode]["target"]
        ok = [c for c in found if c["ev"] >= climb.PARLAY_MIN_EV]
        best = max((combo for combo in itertools.combinations(ok, n)
                    if len({c["event_id"] for c in combo}) == n and lo <= math.prod(c["dec"] for c in combo) <= hi),
                   key=lambda combo: math.prod(c["fair"] for c in combo), default=None)
        tk = climb.make_ticket(found, n, (lo, hi))
        if best is None:
            assert tk is None
        else:
            assert tk and abs(tk["fair"] - round(math.prod(c["fair"] for c in best), 4)) < 0.01, mode
            assert lo <= tk["dec"] <= hi and len(tk["legs"]) == n


def test_flat_stake_never_busts_and_scores_history(monkeypatch):
    monkeypatch.setattr(climb, "_grade", lambda step, key, now: ("LOSS", 0.0))
    st = {"attempts": [{"n": 1, "started": None, "status": "busted", "bank": 0, "peak": 20, "goals": [],
                        "steps": [{"dec": 2.0, "fair": 0.48, "result": "WIN", "stake": 10},
                                  {"dec": 2.1, "fair": 0.47, "result": "LOSS", "stake": 20}]}]}
    r = climb.flat_record(st, 100)
    assert (r["w"], r["l"], r["profit"]) == (1, 1, 0.0)
    a = {"n": 2, "started": None, "status": "climbing", "bank": 10, "peak": 10, "goals": [],
         "steps": [{"dec": 2.0, "fair": 0.5, "result": None, "stake": 100, "label": "x", "game": "g",
                    "legs": [{"start": "2026-12-20T00:00:00+00:00", "result": None, "dec": 2.0}]}]}
    st["attempts"].append(a)
    later = datetime(2026, 12, 21, tzinfo=timezone.utc)
    assert climb.run(st, later, "key", mode="parlay", flat=100)
    assert a["status"] == "climbing" and a["steps"][0]["pnl"] == -100
    assert climb.flat_record(st, 100)["profit"] == -100.0


def _fav(eid, price, fair, start):
    dec = 1 + 100 / -price
    return {"event_id": eid, "book": "novig", "book_name": "Novig", "price": price, "dec": dec, "fair": fair,
            "ev": fair * dec - 1, "label": eid, "game": eid, "start": start.isoformat(), "sport_key": "basketball_nba",
            "market": "h2h", "name": eid, "point": None}


def test_ticket_swaps_until_locked():
    base = datetime(2026, 12, 30, 20, 0, tzinfo=timezone.utc)          # 3pm ET, inside the look window
    g = base + timedelta(hours=4)
    weak = [_fav("a", -200, 0.655, g), _fav("b", -200, 0.655, g)]
    strong = weak + [_fav("c", -400, 0.80, g), _fav("d", -150, 0.62, g)]
    st = {"attempts": []}
    assert climb.run(st, base, "k", mode="parlay", looker=lambda n: (weak, 99999), flat=100)
    t = st["attempts"][-1]["steps"][-1]
    assert t["lock_at"] == (g - climb.LOCK_BEFORE).isoformat() and t["swaps"] == 0
    later = base + timedelta(hours=1, minutes=1)
    assert climb.run(st, later, "k", mode="parlay", looker=lambda n: (strong, 99999), flat=100)
    t = st["attempts"][-1]["steps"][-1]
    assert t["swaps"] == 1 and "c" in {l["event_id"] for l in t["legs"]} and t["stake"] == 100 and t["fair"] > 0.5
    locked = g - timedelta(minutes=10)                                  # past the lock: no more swaps
    assert not climb.run(st, locked, "k", mode="parlay", looker=lambda n: (weak, 99999), flat=100)
    assert st["attempts"][-1]["steps"][-1]["swaps"] == 1
