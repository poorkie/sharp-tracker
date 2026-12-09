from datetime import datetime, timedelta, timezone

from sharp import matchup, parlay

NOW = datetime(2026, 12, 7, 17, 0, tzinfo=timezone.utc)


def _logs():
    """Star averages ~28 points; Wizards give up 20% more than usual, Celtics 20% less."""
    rows, others = [], {}
    d0 = datetime(2026, 10, 22, tzinfo=timezone.utc)
    opps = ["Washington Wizards", "Boston Celtics", "Utah Jazz", "Chicago Bulls"]
    for i in range(20):
        opp = opps[i % 4]
        base = {"Washington Wizards": 33, "Boston Celtics": 22}.get(opp, 28)
        rows.append({"date": (d0 + timedelta(days=2 * i)).isoformat()[:16] + "Z", "game": f"g{i}",
                     "team": "Cleveland Cavaliers", "opp": opp, "home": i % 2 == 0, "minutes": 35.0,
                     "player_points": float(base + (i % 3) - 1)})
    for j in range(6):
        nm = f"role player {j}"
        others[nm] = [{"date": r["date"], "game": r["game"], "team": "Cleveland Cavaliers", "opp": r["opp"],
                       "home": r["home"], "minutes": 25.0,
                       "player_points": {"Washington Wizards": 12.0, "Boston Celtics": 8.0}.get(r["opp"], 10.0)}
                      for r in rows]
    return {"nba": {"donovan mitchell": rows, **others}}


def _leg(side="Over", line=27.5, game="Cleveland Cavaliers @ Washington Wizards", fair=0.58, ev_id="evtA"):
    return {"id": f"{ev_id}-{side}-{line}", "sport": "nba", "event_id": ev_id, "game": game,
            "start": "2026-12-08T00:00Z", "player": "Donovan Mitchell", "market": "player_points",
            "stat": "Points", "line": line, "side": side, "app": "prizepicks", "app_name": "PrizePicks",
            "fair_p": fair}


def test_defense_factor_and_context():
    logs = _logs()
    dfn = matchup.defense(logs, "nba")
    wiz = dfn["player_points"]["Washington Wizards"]
    cel = dfn["player_points"]["Boston Celtics"]
    assert wiz["f"] > 1.05 and cel["f"] < 0.95 and cel["rank"] == 1
    c = matchup.context(logs, _leg(), dfn)
    assert c["opp"] == "Washington Wizards" and c["home"] is False
    assert c["vs_opp"]["hits"] == c["vs_opp"]["n"] == 5        # always 32-34 vs Washington
    assert c["signals"]["matchup"] and c["proj"] > 28
    assert c["score"] >= 3 and not c["against"]
    tough = matchup.context(logs, _leg(game="Boston Celtics @ Cleveland Cavaliers"), dfn)
    assert tough["opp"] == "Boston Celtics" and tough["home"] is True
    assert any("tough matchup" in a for a in tough["against"])
    assert "softest" in matchup.summary_line(c, _leg())


def test_ticket_math():
    hit, evv = parlay.ticket_ev("prizepicks", "power", [0.6, 0.6])
    assert abs(hit - 0.36) < 1e-9 and abs(evv - 0.08) < 1e-9
    hit, evv = parlay.ticket_ev("prizepicks", "flex", [0.5] * 5)
    assert evv < 0                                              # coin flips lose
    _, evv = parlay.ticket_ev("underdog", "power", [0.535, 0.535])
    assert abs(evv) < 0.01                                      # 3.5x 2-pick break-even ~53.5%


def test_build_one_leg_per_game_and_grade():
    legs = []
    for i, p in enumerate([0.62, 0.61, 0.60, 0.59, 0.58, 0.57, 0.56]):
        l = _leg(fair=p, ev_id=f"ev{i}")
        l["id"] = f"leg{i}"
        l["player"] = f"P{i}"
        l["strong"], l["score"], l["against"], l["ctx_line"] = True, 3, [], "x"
        legs.append(l)
    dup = dict(legs[0], id="dup", player="Other", fair_p=0.65)      # same game as leg0
    legs.append(dup)
    t = parlay.build(legs)
    two = next(x for x in t if x["app"] == "prizepicks" and x["kind"] == "power" and x["n"] == 2)
    assert set(two["legs"]) == {"dup", "leg1"}                    # never two legs from one game
    state = {}
    new = parlay.record(state, legs, t, NOW)
    assert new and parlay.record(state, legs, t, NOW) == []        # once per day
    res = {"dup": 30, "leg1": 30}
    n = parlay.grade(state, lambda e: res.get(e["id"], 0), NOW + timedelta(days=2))
    tk = next(x for x in state["tickets"] if x["legs"] == two["legs"])
    assert n > 0 and tk["result"] == "WIN" and tk["payout"] == 3
    sd = parlay.site_data(state, NOW + timedelta(days=2))
    assert sd["tickets"]["n"] >= 1


def test_site_all_splits_by_app():
    legs = []
    for i, app in enumerate(["prizepicks", "underdog", "underdog"]):
        l = _leg(fair=0.6, ev_id=f"e{i}")
        l.update(id=f"x{i}", app=app, player=f"P{i}", strong=True, score=2, against=[], ctx_line="")
        legs.append(l)
    state = {}
    parlay.record(state, legs, [], NOW)
    d = parlay.site_all(state, NOW)
    assert {l["app"] for l in d["underdog"]["pool"]} == {"underdog"} and len(d["underdog"]["pool"]) == 2
    assert [l["app"] for l in d["prizepicks"]["pool"]] == ["prizepicks"]
