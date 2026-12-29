from datetime import datetime, timedelta, timezone

from sharp import climb, xev

NOW = datetime(2026, 12, 30, 18, 0, tzinfo=timezone.utc)


def c(name, ev, price=-110, book="novig", point=None, market="spreads", start=None, eid="e1"):
    dec = 1 + (100 / -price if price < 0 else price / 100)
    return {"event_id": eid, "sport_key": "basketball_nba", "game": "A @ B", "home": "B", "away": "A",
            "start": (start or NOW + timedelta(hours=3)).isoformat(), "market": market, "name": name, "point": point,
            "label": f"{name} {point}", "book": book, "book_name": climb.BOOKS[book], "price": price, "dec": dec,
            "fair": round((1 + ev) / dec, 4), "ev": ev}


def test_pick_best_per_side_and_filters():
    found = [c("A", 0.025, point=-3.5), c("A", 0.04, point=-4.5, book="kalshi"), c("B", 0.01, point=3.5),
             c("A", 0.05, price=-450, market="h2h"), c("B", 0.06, market="totals", point=220.5,
                                                     start=NOW + timedelta(minutes=5))]
    p = xev.pick(found, NOW)
    assert [(x["name"], x["book"], x["ev"]) for x in p] == [("A", "kalshi", 0.04)]   # -450 too short, B 1% too small, late start


def test_record_once_grade_and_summary(monkeypatch):
    book = []
    p = xev.pick([c("A", 0.03, point=-3.5, start=NOW - timedelta(hours=4))], NOW - timedelta(hours=6))
    assert len(xev.record(book, p, NOW)) == 1 and xev.record(book, p, NOW) == []
    monkeypatch.setattr(climb, "scores", lambda key, sk: [{"id": "e1", "completed": True,
        "scores": [{"name": "A", "score": "110"}, {"name": "B", "score": "100"}]}])
    assert xev.grade(book, "k", NOW) == 1
    assert book[0]["result"] == "WIN" and book[0]["pnl"] == round(100 * (book[0]["dec"] - 1), 2)
    s = xev.summary(book)
    assert s["w"] == 1 and s["profit"] > 0
    d = xev.site_data(book, {"now": p}, NOW)
    assert d["record"]["n"] == 1 and "Kalshi" not in d["by_book"]


def test_ladders_ignore_kalshi():
    k = c("A", 0.0, price=-300, book="kalshi", market="h2h")
    n = c("B", 0.0, price=-300, book="novig", market="h2h", eid="e2")
    n2 = c("C", 0.0, price=-200, book="novig", market="h2h", eid="e3")
    tk = climb.make_ticket([k, n, n2], 2, (1.85, 2.35))
    assert tk and all(l["book"] == "novig" for l in tk["legs"])
