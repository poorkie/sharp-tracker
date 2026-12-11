from datetime import datetime, timezone

from sharp import espn, ev

NOW = datetime(2026, 12, 1, 17, 0, tzinfo=timezone.utc)


def _event(pin=(-150, 130), fd=(-145, 120), dk=(-140, 118), pp=-137, novig_under=None, novig_over=None):
    def mk(key, o, u, desc="Donovan Mitchell", pt=26.5):
        outs = [{"name": "Over", "description": desc, "price": o, "point": pt}]
        if u is not None:
            outs.append({"name": "Under", "description": desc, "price": u, "point": pt})
        return {"key": key, "markets": [{"key": "player_points", "outcomes": outs}]}
    books = [mk("pinnacle", *pin), mk("fanduel", *fd), mk("draftkings", *dk), mk("prizepicks", pp, pp)]
    if novig_over or novig_under:
        books.append(mk("novig", novig_over or -500, novig_under or -105))
    return {"id": "evt1234567890", "sport": "nba", "commence_time": "2026-12-02T00:10:00Z",
            "home_team": "Cleveland Cavaliers", "away_team": "Indiana Pacers", "bookmakers": books}


def test_fair_and_dfs_pick():
    e = _event()
    picks = ev.find([e], NOW)
    over = [p for p in picks if p["app"] == "prizepicks" and p["side"] == "Over"]
    assert len(over) == 1
    p = over[0]["fair_p"]
    assert 0.56 < p < 0.59                      # ~57% after removing the vig
    assert over[0]["grade"] == "B" and over[0]["kind"] == "dfs"
    assert not [x for x in picks if x["side"] == "Under" and x["app"] == "prizepicks"]
    assert "Sharp books make Over 26.5 about" in ev.write_up(over[0])


def test_no_pick_when_coinflip_or_too_few_books():
    assert ev.find([_event(pin=(-110, -110), fd=(-112, -108), dk=(-110, -110))], NOW) == []
    e = _event()
    e["bookmakers"] = [b for b in e["bookmakers"] if b["key"] in ("fanduel", "prizepicks")]
    assert ev.find([e], NOW) == []


def test_exchange_ev():
    picks = ev.find([_event(novig_over=-110)], NOW)   # fair ~58% at -110 (52.4%) -> EV ~ +11%
    nv = [p for p in picks if p["app"] == "novig"]
    assert len(nv) == 1 and nv[0]["edge"] > 0.08 and nv[0]["kind"] == "exchange"


def test_record_dedupe_and_movement_and_grade():
    book = []
    e = _event()
    new = ev.record(book, ev.find([e], NOW), [e], NOW, stats_fn=lambda pk: {"n": 0})
    assert len(new) == 1
    assert ev.record(book, ev.find([e], NOW), [e], NOW) == []          # no duplicate
    e2 = _event(pin=(-170, 145))                                      # market moves toward Over
    ev.record(book, [], [e2], NOW)
    assert book[0]["fair_now"] > book[0]["fair_p"]
    assert ev.grade(book, lambda pk: 31.0, now=datetime(2026, 12, 2, 6, tzinfo=timezone.utc)) == 1 and book[0]["result"] == "WIN"
    s = ev.summary(book)
    assert s["w"] == 1 and s["units"] > 0.8 and s["moved_our_way_pp"] > 0


def test_espn_box_parse(monkeypatch):
    summ = {"boxscore": {"players": [{"statistics": [{
        "labels": ["MIN", "FG", "3PT", "FT", "REB", "AST", "PTS"],
        "athletes": [{"athlete": {"displayName": "Donovan Mitchell"}, "stats": ["36", "10-20", "4-9", "3-3", "5", "6", "27"]},
                     {"athlete": {"displayName": "Bench Guy Jr."}, "didNotPlay": True, "stats": []}]}]}]}}
    monkeypatch.setattr(espn, "_get", lambda url, params=None: summ)
    b = espn.box("nba", "1")
    m = b["donovan mitchell"]
    assert m["player_points"] == 27 and m["player_threes"] == 4 and m["player_points_rebounds_assists"] == 38
    assert "bench guy" not in b
    logs = {"nba": {"donovan mitchell": [{"date": f"2026-11-{d:02d}T00:00Z", "player_points": v}
                                         for d, v in zip(range(10, 20), [20, 30, 28, 25, 31, 22, 27, 29, 18, 33])]}}
    f = espn.form(logs, {"sport": "nba", "player": "Donovan Mitchell", "market": "player_points",
                         "line": 26.5, "side": "Over", "start": "2026-12-02T00:10:00Z"})
    assert f["n"] == 10 and f["hits"] == 6 and f["avg5"] == 25.8


def test_novig_uses_order_book_and_polymarket_needs_two_sides():
    e = _event(novig_over=+150)                         # Odds API says +150: don't trust it
    key = ("donovan mitchell", "player_points", 26.5)
    assert [p for p in ev.find([e], NOW, novig={}) if p["app"] == "novig"] == []
    book = {key: [{"Over": (0.50, 300.0)}]}                 # real ask 50c (+100), $300 available
    nv = [p for p in ev.find([e], NOW, novig=book) if p["app"] == "novig"]
    assert len(nv) == 1 and nv[0]["price"] == -100 and nv[0]["size_usd"] == 300.0
    assert [p for p in ev.find([e], NOW, novig={key: [{"Over": (0.50, 5.0)}]}) if p["app"] == "novig"] == []  # too thin
    pm = _event()
    pm["bookmakers"].append({"key": "polymarket", "markets": [{"key": "player_points", "outcomes": [
        {"name": "Over", "description": "Donovan Mitchell", "price": 150, "point": 26.5},
        {"name": "Under", "description": "Donovan Mitchell", "price": -9900, "point": 26.5}]}]})
    assert [p for p in ev.find([pm], NOW) if p["app"] == "polymarket"] == []


def test_kalshi_prop_from_order_book():
    e = _event()
    kb = {("donovan mitchell", "player_points", 26.5): [{"Over": (0.52, 400.0), "Under": (0.50, 10.0), "when": 0}]}
    k = [p for p in ev.find([e], NOW, novig={}, kalshi=kb) if p["app"] == "kalshi"]
    assert len(k) == 1 and k[0]["side"] == "Over" and k[0]["size_usd"] == 400.0     # Under too thin
    assert "after Kalshi's fee" in ev.write_up(k[0])


def test_ladder_math_and_rungs():
    from sharp import ladder
    # Poisson-ish: mean 5 -> P(6+) ~ 38%
    assert 0.37 < ladder.sf(6, 5.0, 1.0) < 0.39
    # fitted mean reproduces the main line
    mu = ladder.fit_mean(26.5, 0.58, 1.9)
    assert abs(ladder.sf(27, mu, 1.9) - 0.58) < 0.005 and 27 < mu < 29
    e = _event()                                         # Mitchell main 26.5, fair Over ~57%
    pn = ("donovan mitchell", "player_points")
    kalshi = {pn + (29.5,): [{"Over": (0.30, 200.0), "when": 0}],   # 30+: cheap
              pn + (34.5,): [{"Over": (0.20, 200.0), "when": 0}]}   # 35+: overpriced
    e["alt_bookmakers"] = [{"key": "fanduel", "markets": [{"key": "player_points_alternate", "outcomes": [
        {"name": "Over", "description": "Donovan Mitchell", "point": 29.5, "price": 160}]}]}]
    lads, picks = ladder.build([e], kalshi, {}, {"player_points": 1.9})
    assert len(lads) == 1 and [r["x"] for r in lads[0]["rungs"]] == [30, 35]
    r30, r35 = lads[0]["rungs"]
    assert r30["kalshi"]["buy"] and not r35["kalshi"]["buy"]
    assert len(picks) == 1 and picks[0]["kind"] == "rung" and picks[0]["line"] == 29.5
    assert "30+" in ev.write_up(picks[0]) and "Fanduel +160" in ev.write_up(picks[0])
    # sportsbook cheaper than Kalshi -> no buy even if the model likes it
    e["alt_bookmakers"][0]["markets"][0]["outcomes"][0]["price"] = 300
    assert ladder.build([e], kalshi, {}, {"player_points": 1.9})[1] == []


def test_due_slot_runs_once_per_day():
    import ev_run
    t = datetime(2026, 12, 2, 16, 45, tzinfo=timezone.utc)          # 10:45 CT
    assert ev_run.due_slot(t, {}, {}) == "morning"
    assert ev_run.due_slot(t, {}, {"slots_done": {"morning": "2026-12-02"}}) is None
    assert ev_run.due_slot(datetime(2026, 12, 2, 10, 20, tzinfo=timezone.utc), {}, {}) == "grade"   # 4:20 CT
    assert ev_run.due_slot(datetime(2026, 12, 3, 0, 40, tzinfo=timezone.utc), {}, {}) == "closing"  # 6:40pm CT
    assert ev_run.due_slot(datetime(2026, 12, 2, 20, 0, tzinfo=timezone.utc), {}, {}) is None       # 2pm CT


def test_pmus_props_parse_and_pick(monkeypatch):
    start = "2026-12-02T00:10:00Z"

    def fake(url, params):
        if url.endswith("/events"):
            if params["offset"]:
                return {"events": []}, {}
            return {"events": [{"slug": "nba-ind-cle-2026-12-01", "title": "IND Pacers vs. CLE Cavaliers", "startTime": start},
                               {"slug": "nba-champ-2027", "title": "NBA Champion", "startTime": start}]}, {}
        return {"event": {"markets": [
            {"marketType": "props", "active": True, "slug": "astatc-x-pts-donmit-gte27", "feeCoefficient": 0.11,
             "question": "Will Donovan Mitchell record at least 27 points in IND Pacers vs. CLE Cavaliers?",
             "bestAskQuote": {"value": "0.4800"}, "bestBidQuote": {"value": "0.4600"}},
            {"marketType": "props", "active": True, "slug": "astatc-x-stl-donmit-gte2",
             "question": "Will Donovan Mitchell record at least 2 steals in IND Pacers vs. CLE Cavaliers?",
             "bestAskQuote": {"value": "0.5"}, "bestBidQuote": {"value": "0.45"}}]}}, {}
    monkeypatch.setattr(ev, "_get", fake)
    book = ev.pmus_book(("nba",), now=NOW)
    k = ("donovan mitchell", "player_points", 26.5)
    assert list(book) == [k]                                     # steals ignored, futures ignored
    over = book[k][0]["Over"][0]
    assert abs(over - (0.48 + 0.11 * 0.48 * 0.52)) < 1e-4      # fee included (market coef 0.11 > 0.095)
    assert abs(book[k][0]["Under"][0] - (0.54 + 0.11 * 0.54 * 0.46)) < 1e-4
    picks = [p for p in ev.find([_event()], NOW, novig={}, kalshi={}, pmus=book) if p["app"] == "pmus"]
    assert len(picks) == 1 and picks[0]["side"] == "Over" and picks[0]["url"].endswith("nba-ind-cle-2026-12-01")
    assert "after Polymarket US's fee" in ev.write_up(picks[0])


def test_pmus_verify_needs_real_size(monkeypatch):
    pk = {"app": "pmus", "pm_market": "m1", "side": "Over", "fair_p": 0.60, "kind": "exchange",
          "player": "X", "stat": "Points", "line": 9.5, "price": 100, "edge": 0.1}
    books = {"m1": {"offers": [{"px": {"value": "0.50"}, "qty": "4"}, {"px": {"value": "0.55"}, "qty": "500"}]}}
    monkeypatch.setattr(ev, "_get", lambda url, params: ({"marketData": books[url.split("/")[-2]]}, {}))
    assert ev.pmus_verify([dict(pk)], pause=0) == []                      # only $2 at the best price
    books["m1"]["offers"][0]["qty"] = "100"                               # $50 at 50c
    out = ev.pmus_verify([dict(pk)], pause=0)
    assert len(out) == 1 and out[0]["size_usd"] == 50.0 and out[0]["edge"] > 0.1
    assert ev.pmus_verify([{**pk, "app": "novig"}], pause=0)[0]["app"] == "novig"


def test_novig_joins_fair_price_but_not_for_its_own_picks():
    e = _event()                                    # sharp books: Over ~57%
    key = ("donovan mitchell", "player_points", 26.5)
    deep = {key: [{"Over": (0.66, 500.0), "Under": (0.36, 400.0)}]}      # Novig says Over ~65%
    base = [p for p in ev.find([e], NOW, novig={}) if p["app"] == "prizepicks"][0]["fair_p"]
    withn = [p for p in ev.find([e], NOW, novig=deep) if p["app"] == "prizepicks"][0]
    assert withn["fair_p"] > base and any(b["book"] == "novig" for b in withn["books"])
    thin = {key: [{"Over": (0.66, 50.0), "Under": (0.36, 400.0)}]}       # < $100 on one side: ignored
    assert [p for p in ev.find([e], NOW, novig=thin) if p["app"] == "prizepicks"][0]["fair_p"] == base
    cheap = {key: [{"Over": (0.50, 500.0), "Under": (0.52, 400.0)}]}     # Novig's own Over at 50c
    nv = [p for p in ev.find([e], NOW, novig=cheap) if p["app"] == "novig"][0]
    assert nv["fair_p"] == base and not any(b["book"] == "novig" for b in nv["books"])


def _td_event(pin=(140, -170), circa=(145, -175), fd_yes=150):
    def mk(key, yes, no):
        outs = [{"name": "Yes", "description": "Bijan Robinson", "price": yes}]
        if no is not None:
            outs.append({"name": "No", "description": "Bijan Robinson", "price": no})
        return {"key": key, "markets": [{"key": "player_anytime_td", "outcomes": outs}]}
    books = [mk("pinnacle", *pin), mk("circasports", *circa), mk("fanduel", fd_yes, None)]
    return {"id": "nflevt123456", "sport": "nfl", "commence_time": "2026-12-06T18:00:00Z",
            "home_team": "Atlanta Falcons", "away_team": "Tampa Bay Buccaneers", "bookmakers": books}


def test_td_yes_no_maps_to_over_under():
    t = ev.offers(_td_event())
    k = ("Bijan Robinson", "player_anytime_td", 0.5)
    assert t[k]["pinnacle"] == {"Over": 140, "Under": -170}
    assert t[k]["fanduel"] == {"Over": 150}            # Yes-only: not used for the fair price


def test_td_fair_needs_sharp_two_sided():
    books = ev.offers(_td_event())[("Bijan Robinson", "player_anytime_td", 0.5)]
    only_pin = {"pinnacle": books["pinnacle"], "fanduel": books["fanduel"]}
    assert ev.fair_over(only_pin, yes_no=True)          # Pinnacle alone is enough for Yes/No
    assert ev.fair_over(only_pin) is None               # but not for normal props
    assert ev.fair_over({"fanduel": books["fanduel"]}, yes_no=True) is None


def test_td_kalshi_pick_and_writeup():
    e = _td_event()
    when = datetime(2026, 12, 6, 18, 0, tzinfo=timezone.utc).timestamp()
    kalshi = {(ev._pname("Bijan Robinson"), "player_anytime_td", 0.5):
              [{"Over": (0.36, 200.0), "protected": True, "ticker": "KXNFLTD-X", "when": when}]}
    picks = [p for p in ev.find([e], NOW, kalshi=kalshi) if p["app"] == "kalshi"]
    assert len(picks) == 1 and picks[0]["side"] == "Over" and picks[0]["kind"] == "exchange"
    assert 0.38 < picks[0]["fair_p"] < 0.41
    assert "scoring a TD" in ev.write_up(picks[0])


def test_espn_td_sum(monkeypatch):
    body = {"boxscore": {"players": [{"statistics": [
        {"name": "rushing", "labels": ["CAR", "YDS", "TD"],
         "athletes": [{"athlete": {"displayName": "Bijan Robinson"}, "stats": ["18", "92", "1"]}]},
        {"name": "receiving", "labels": ["REC", "YDS", "TD"],
         "athletes": [{"athlete": {"displayName": "Bijan Robinson"}, "stats": ["4", "31", "1"]},
                      {"athlete": {"displayName": "Drake London"}, "stats": ["6", "77", "0"]}]},
        {"name": "passing", "labels": ["C/ATT", "YDS", "TD"],
         "athletes": [{"athlete": {"displayName": "Kirk Cousins"}, "stats": ["20/30", "250", "2"]}]}]}]}}
    monkeypatch.setattr(espn, "_get", lambda url, params=None: body)
    b = espn.box("nfl", "1")
    assert b[espn.norm("Bijan Robinson")]["player_anytime_td"] == 2
    assert b[espn.norm("Drake London")]["player_anytime_td"] == 0
    assert b[espn.norm("Kirk Cousins")]["player_anytime_td"] == 0   # passing TDs don't count


def test_closing_slot_can_be_paused():
    from datetime import datetime, timezone
    import ev_run
    t = datetime(2026, 12, 11, 0, 40, tzinfo=timezone.utc)          # 6:40pm Central: closing window
    meta = {"slots_done": {"grade": "2026-12-10", "soccer": "2026-12-10", "morning": "2026-12-10", "pretip": "2026-12-10"}}
    assert ev_run.due_slot(t, {}, meta) == "closing"
    assert ev_run.due_slot(t, {"closing": False}, meta) is None


def test_dedupe_one_row_per_bet():
    base = {"game": "A @ B", "player": "X", "market": "player_points", "line": 24.5, "side": "Over", "found_at": "t"}
    rows = [dict(base, app_name="Kalshi", price=-110, edge=0.04, kind="exchange"),
            dict(base, app_name="Novig", price=-105, edge=0.06, kind="exchange"),
            dict(base, side="Under", app_name="Novig", price=100, edge=0.03, kind="exchange")]
    d = ev.dedupe(rows)
    over = next(r for r in d if r["side"] == "Over")
    assert len(d) == 2 and over["app_name"] == "Novig" and over["also"][0]["app_name"] == "Kalshi"


def test_fair_needs_a_sharp_book():
    soft = {"draftkings": {"Over": -110, "Under": -110}, "betmgm": {"Over": -115, "Under": -105},
            "bovada": {"Over": -110, "Under": -110}, "williamhill_us": {"Over": -110, "Under": -110}}
    assert ev.fair_over(soft) is None
    assert ev.fair_over({**soft, "fanduel": {"Over": -120, "Under": 100}}) is not None
