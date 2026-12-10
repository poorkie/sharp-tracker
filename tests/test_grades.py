from sharp import grades


def test_pregame_grade_rules():
    base = {"n_people": 3, "entry_price": 0.50, "book_fair": 0.52, "max_prob": 0.53}
    assert grades.pregame(base) == ("A", [])
    g, why = grades.pregame({**base, "n_people": 2})
    assert g == "B" and "3+" in why[0]
    assert grades.pregame({**base, "book_fair": 0.48})[0] == "B"          # paying more than fair
    assert grades.pregame({**base, "max_prob": 0.46})[0] == "B"           # price ran past Elite entry + 3c
    assert grades.pregame({**base, "book_fair": None})[0] == "A"          # no books: that check is skipped
    assert grades.pregame({"n_wallets": 4, "entry_price": 0.5})[0] == "A"  # old entries: wallets as people


def test_ingame_upgrade_rules():
    dota = {"sport": "dota2", "elite_price": 0.60, "grade": "B"}
    assert grades.ingame_upgrade(dota, 2, 0.62, 0.61)
    assert not grades.ingame_upgrade(dota, 2, 0.65, 0.61)                 # price ran >3c
    nba = {"sport": "nba", "elite_price": 0.60, "grade": "B"}
    assert not grades.ingame_upgrade(nba, 2, 0.60, 0.60)                  # NBA needs 3
    assert grades.ingame_upgrade(nba, 3, 0.61, 0.60)
    assert not grades.ingame_upgrade({**nba, "grade": "A"}, 3, 0.61, 0.60)


def test_grade_summary_uses_upgrade_price():
    rows = [{"result": "WIN", "a_price": 0.5, "fill_price": 0.4, "grade": "A"},
            {"result": "LOSS", "a_price": 0.5, "fill_price": 0.4, "grade": "A"},
            {"result": None, "a_price": 0.5, "grade": "A"}]
    s = grades.summary(rows, "a_price")
    assert s["w"] == 1 and s["l"] == 1 and s["units"] == 0.0 and s["pending"] == 1


def test_a_plus_label():
    from sharp.grades import is_plus, label
    assert label({"grade": "A", "n_people": 4}) == "A+"
    assert label({"grade": "A", "n_wallets": 5}) == "A+"
    assert label({"grade": "A", "n_people": 3}) == "A"
    assert label({"grade": "B", "n_people": 6}) == "B" and not is_plus({"grade": "B", "n_people": 6})
