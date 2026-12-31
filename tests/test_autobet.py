import base64
from datetime import datetime, timezone

import pytest

from sharp import autobet

CFG = {"autobet": {"enabled": True, "mode": "practice", "sports": ["dota2", "lol", "atp", "wta"], "min_elites": 3,
                   "max_under_ref": 0.10,
                   "price_band": [0.35, 0.65], "max_over_ref": 0.03, "stake_usd": 5, "daily_loss_limit": 50,
                   "max_bets_per_day": 10}}
NOW = datetime(2026, 12, 4, 14, 0, tzinfo=timezone.utc)
MKT = {"sport": "dota2", "market_type": "child_moneyline"}


def pick(**kw):
    p = {"id": "p1", "sport": "dota2", "pick": "Team A (Map 2)", "idx": 0, "elite_wallets": ["a", "b", "c"],
         "elite_price": 0.50, "fill_price": 0.51, "event_title": "A vs B", "url": "u"}
    p.update(kw)
    return p


def q(ask=0.52, size=500):
    return lambda m, i: {"status": "ok", "ticker": "KXDOTA2MAP-X-2-A", "ask": ask, "ask_size": size, "fee": 0.017}


@pytest.fixture(autouse=True)
def no_env(monkeypatch):
    monkeypatch.delenv("AUTOBET_MODE", raising=False)


def test_filter():
    assert autobet.eligible(pick(), CFG) is None
    assert "Elites" in autobet.eligible(pick(elite_wallets=["a", "b"]), CFG)
    assert autobet.eligible(pick(sport="nba"), CFG) == "sport"
    assert "price" in autobet.eligible(pick(fill_price=0.70), CFG)
    assert autobet.eligible(pick(fill_price=0.70, a_price=0.60), CFG) is None   # upgrade price counts


def test_practice_bet_and_limits():
    log = []
    b = autobet.maybe_bet(pick(), MKT, CFG, log, None, NOW, q(0.52))
    assert b["mode"] == "practice" and b["filled"] == 9 and b["limit"] == 0.54 and b["cost"] == 4.68
    assert autobet.maybe_bet(pick(), MKT, CFG, log, None, NOW, q()) is None        # one bet per pick
    b2 = autobet.maybe_bet(pick(id="p2"), MKT, CFG, log, None, NOW, q(0.56))
    assert b2["skipped"].startswith("Kalshi price 0.56 above limit")
    assert autobet.maybe_bet(pick(id="p3", elite_wallets=["a"]), MKT, CFG, log, None, NOW, q()) is None
    log = [{"pick_id": f"x{i}", "day": "2026-12-04", "filled": 9, "cost": 4.68, "pnl": -4.75} for i in range(10)]
    b3 = autobet.maybe_bet(pick(id="p4"), MKT, CFG, log, None, NOW, q())
    assert "daily" in b3["skipped"] and not b3["filled"]


def test_live_order_and_grade(monkeypatch):
    class FakeKalshi:
        def buy_yes_ioc(self, ticker, count, limit, cid):
            assert ticker == "KXDOTA2MAP-X-2-A" and count == 9 and limit == 0.54
            return {"order_id": "o1", "filled": 9.0, "avg_price": 0.52, "cost": 4.68, "fees": 0.15, "remaining": 0.0}
    monkeypatch.setenv("AUTOBET_MODE", "live")
    log = []
    b = autobet.maybe_bet(pick(), MKT, CFG, log, FakeKalshi(), NOW, q())
    assert b["mode"] == "live" and b["filled"] == 9 and b["order_id"] == "o1" and b["fees"] == 0.15
    assert autobet.grade(log, [{"id": "p1", "result": "WIN"}]) == 1 and b["pnl"] == round(9 - 4.68 - 0.15, 2)
    s = autobet.summary(log)["live"]
    assert s["w"] == 1 and s["pnl"] == 4.17
    no_key = autobet.maybe_bet(pick(id="p9"), MKT, CFG, [], None, NOW, q())
    assert no_key["mode"] == "practice" and no_key["filled"] == 9      # no key yet: practices


def test_signature_verifies():
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    k = autobet.Kalshi("kid", pem)
    h = k._headers("POST", "/trade-api/v2/portfolio/orders?x=1")
    msg = f"{h['KALSHI-ACCESS-TIMESTAMP']}POST/trade-api/v2/portfolio/orders".encode()
    key.public_key().verify(base64.b64decode(h["KALSHI-ACCESS-SIGNATURE"]), msg,
                            padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.DIGEST_LENGTH),
                            hashes.SHA256())
    assert h["KALSHI-ACCESS-KEY"] == "kid"


def test_skips_suspiciously_cheap_kalshi():
    b = autobet.maybe_bet(pick(fill_price=0.54), MKT, CFG, [], None, NOW, q(0.38))
    assert "possible mismatch" in b["skipped"] and not b["filled"]


def test_pem_survives_one_line_paste():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    for variant in (pem, pem.replace("\n", " "), pem.replace("\n", "\\n"), '"' + pem.replace("\n", " ") + '"'):
        assert autobet.Kalshi("kid", variant).key.private_numbers() == key.private_numbers()


def test_worker_counts_late_elites_on_existing_pick(monkeypatch):
    import worker
    from sharp import ingame
    cfg = {"ingame": {"max_delay_minutes": 15, "min_usd": 200, "live_max_delay_s": 300},
           "autobet": dict(CFG["autobet"], mode="practice")}
    now = datetime(2026, 12, 5, 11, 55, tzinfo=timezone.utc)
    existing = {"id": "p1", "cid": "c1", "idx": 0, "elite_wallets": ["w1"], "sport": "dota2", "pick": "Aurora (Map 2)",
                "elite_price": 0.51, "fill_price": 0.51, "result": None, "url": "u", "event_title": "e"}
    late = [{"w": f"w{i}", "cid": "c1", "idx": 0, "ts_last": int(now.timestamp()) - 400, "usd": 300,
             "elite_price": 0.5, "grade": {}} for i in (2, 3)]
    stale_new = [{"w": "w9", "cid": "c2", "idx": 0, "ts_last": int(now.timestamp()) - 400, "usd": 300,
                  "elite_price": 0.5, "grade": {}}]
    seen = {}
    monkeypatch.setattr(api_mod := __import__("sharp.api", fromlist=["x"]), "trades_for_conditions", lambda *a, **k: [])
    monkeypatch.setattr(ingame, "detect", lambda *a, **k: late + stale_new)

    def fake_record(book, sigs, live, now_, cfg_):
        seen["sigs"] = sigs
        for s_ in sigs:
            if s_["cid"] == "c1":
                book[0]["elite_wallets"].append(s_["w"])
        return []
    monkeypatch.setattr(ingame, "record", fake_record)
    bets = []
    monkeypatch.setattr(autobet, "maybe_bet", lambda e, m, c, l, k, n: bets.append(e["id"]) or None)
    monkeypatch.setattr(worker, "save_bets", lambda x, *a: None)
    st = worker.State(cfg)
    st.book, st.live = [existing], {"c1": {"sport": "dota2"}, "c2": {"sport": "dota2"}}
    worker.loop_once(st, [])
    assert [s_["w"] for s_ in seen["sigs"]] == ["w2", "w3"]        # late joiners kept, stale new bet dropped
    assert bets == ["p1"]                                            # grew 1 -> 3 Elites: auto-bet checked


def test_v2_order_request_and_parse(monkeypatch):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    k = autobet.Kalshi("kid", pem)
    sent = {}

    class R:
        status_code = 201
        def json(self):
            return {"order_id": "o9", "fill_count": "2.00", "remaining_count": "0.00",
                    "average_fill_price": "0.5100", "average_fee_paid": "0.0175", "ts_ms": 1}
    def req(method, url, headers, json, timeout):
        sent.update(method=method, url=url, body=json, headers=headers)
        return R()
    monkeypatch.setattr(k.s, "request", req)
    o = k.buy_yes_ioc("KXDOTA2MAP-X-2-A", 2, 0.53, "cid1")
    assert sent["url"].endswith("/trade-api/v2/portfolio/events/orders") and sent["method"] == "POST"
    assert sent["body"] == {"ticker": "KXDOTA2MAP-X-2-A", "side": "bid", "count": "2.00", "price": "0.5300",
                            "time_in_force": "immediate_or_cancel", "self_trade_prevention_type": "taker_at_cross",
                            "client_order_id": "cid1"}
    assert o == {"order_id": "o9", "filled": 2.0, "avg_price": 0.51, "cost": 1.02, "fees": 0.04, "remaining": 0.0}


def test_problem_alert_cooldown(monkeypatch):
    import worker
    sent = []
    monkeypatch.setattr(worker, "DRY", True)
    monkeypatch.setattr(worker.notify, "send", lambda ch, t, b, u: sent.append(t))
    worker._CHANNELS[:] = ["ntfy"]
    worker._last_problem.clear()
    worker.problem("Kalshi order", "410 gone")
    worker.problem("Kalshi order", "410 gone again")          # within the hour: no second alert
    worker.problem("GitHub token", "401")
    assert sent == ["⚠️ Watcher problem: Kalshi order", "⚠️ Watcher problem: GitHub token"]
    worker._CHANNELS[:] = []


def test_grade_and_dedupe_follow_replaced_pick_id():
    # the scan logged the pick, the bet used its id, then the watcher's copy
    # (same market side, new id) replaced it in the book
    b = {"pick_id": "0x010d8ad1-1-1797018617", "filled": 25, "cost": 10.0, "fees": 0.42,
         "result": None, "pnl": None, "mode": "live"}
    book = [{"id": "0x010d8ad1-1-1797018678", "result": "WIN"},
            {"id": "0x010d8ad1-0-1797018600", "result": "LOSS"}]
    assert autobet.grade([b], book) == 1
    assert b["result"] == "WIN" and b["pnl"] == round(25 - 10.0 - 0.42, 2)
    assert autobet.side_key("p1") == "p1"
    same_side = pick(id="0x010d8ad1-1-1797018678")
    assert autobet.maybe_bet(same_side, MKT, CFG, [b], None, NOW, q()) is None


# ---------------- EPL: 2-Elite override, Kalshi soccer mapping, NO orders ----------------

EPL_CFG = {"autobet": {**CFG["autobet"], "sports": ["dota2", "epl"], "sport_rules": {"epl": {"min_elites": 2}}}}


def test_epl_two_elites_ok_but_not_dota():
    p = pick(sport="epl", elite_wallets=["a", "b"], pick="No draw", idx=1)
    assert autobet.eligible(p, EPL_CFG) is None
    assert "Elites" in autobet.eligible(pick(elite_wallets=["a", "b"]), EPL_CFG)
    assert "Elites" in autobet.eligible(pick(sport="epl", elite_wallets=["a"]), EPL_CFG)


def test_epl_live_no_order(monkeypatch):
    seen = {}

    class FakeKalshi:
        def buy_no_ioc(self, ticker, count, limit, cid):
            seen.update(ticker=ticker, count=count, limit=limit)
            return {"order_id": "o2", "filled": 18.0, "avg_price": 0.54, "cost": 9.72, "fees": 0.3, "remaining": 0.0}

        def buy_yes_ioc(self, *a):
            raise AssertionError("a No pick must buy NO")
    monkeypatch.setenv("AUTOBET_MODE", "live")
    cfg = {"autobet": {**EPL_CFG["autobet"], "stake_usd": 10}}
    quote = lambda m, i: {"status": "ok", "ticker": "KXEPLGAME-26DEC14HULTOT-TIE", "side": "no", "ask": 0.54,
                          "ask_size": 300, "fee": 0.017}
    log = []
    b = autobet.maybe_bet(pick(id="e1", sport="epl", elite_wallets=["a", "b"], pick="No draw", idx=1,
                               fill_price=0.53), {"sport": "epl"}, cfg, log, FakeKalshi(), NOW, quote)
    assert seen == {"ticker": "KXEPLGAME-26DEC14HULTOT-TIE", "count": 17, "limit": 0.56}
    assert b["filled"] == 18 and b["kalshi"]["side"] == "no"


def test_buy_no_body():
    k = autobet.Kalshi.__new__(autobet.Kalshi)
    sent = {}
    k.call = lambda method, path, body: sent.update(body) or {"fill_count": "10.00", "average_fill_price": "0.4500",
                                                              "average_fee_paid": "0.0170"}
    o = k.buy_no_ioc("T-TIE", 10, 0.56, "cid")
    assert sent["side"] == "ask" and sent["price"] == "0.4400"
    assert o["avg_price"] == 0.55 and o["cost"] == 5.5 and o["fees"] == 0.17


def test_kalshi_soccer_quote(monkeypatch):
    from sharp import venues
    ev = "KXEPLGAME-26DEC14HULTOT"
    mk = lambda code, name, **kw: {"event_ticker": ev, "ticker": f"{ev}-{code}", "yes_sub_title": name,
                                   "occurrence_datetime": "2026-12-14T20:00:00Z", **kw}
    mkts = [mk("HUL", "Hull City", yes_ask_dollars="0.40", yes_ask_size_fp="50", yes_bid_dollars="0.38"),
            mk("TOT", "Tottenham", yes_ask_dollars="0.35", yes_bid_dollars="0.33", no_ask_dollars="0.67",
               yes_bid_size_fp="80"),
            mk("TIE", "Tie", yes_ask_dollars="0.17", yes_bid_dollars="0.15", no_ask_dollars="0.85")]
    monkeypatch.setattr(venues, "_kalshi_open", lambda s: mkts)
    monkeypatch.setattr(venues, "_get", lambda url, params=None: {"market": next(x for x in mkts if url.endswith(x["ticker"]))})
    base = {"sport": "epl", "market_type": "moneyline", "outcomes": ["Yes", "No"],
            "event_title": "Hull City AFC vs. Tottenham Hotspur FC", "game_start": "2026-12-14T20:00:00+00:00"}
    r = venues.kalshi_quote({**base, "question": "Will Tottenham Hotspur FC win on 2026-12-14?"}, 1)
    assert r["status"] == "ok" and r["ticker"].endswith("-TOT") and r["side"] == "no" and r["ask"] == 0.67
    r = venues.kalshi_quote({**base, "question": "Will Hull City AFC win on 2026-12-14?"}, 0)
    assert r["ticker"].endswith("-HUL") and r["side"] == "yes" and r["ask"] == 0.40
    r = venues.kalshi_quote({**base, "question": "Will Hull City AFC vs. Tottenham Hotspur FC end in a draw?"}, 1)
    assert r["ticker"].endswith("-TIE") and r["ask"] == 0.85
    r = venues.kalshi_quote({**base, "event_title": "Leeds United FC vs. Everton FC",
                             "question": "Will Leeds United FC win on 2026-12-14?"}, 0)
    assert r["status"] == "no_match"


def test_shadow_bets_everything_but_never_orders():
    cfg = {**CFG, "shadow": {"enabled": True, "stake_usd": 10}}
    log = []
    b = autobet.shadow_bet(pick(sport="nba", elite_wallets=["a"], fill_price=0.80), MKT, cfg, log, NOW,
                           lambda m, i: {"status": "ok", "ticker": "T", "ask": 0.81, "ask_size": 5})
    assert b["mode"] == "shadow" and b["filled"] == 5 and b["wanted"] == 12 and b["cost"] == 4.05
    assert autobet.shadow_bet(pick(), MKT, cfg, log, NOW, q()) is None               # one per pick
    s = autobet.shadow_bet(pick(id="p9"), MKT, cfg, log, NOW, q(0.60))
    assert s["skipped"].startswith("Kalshi price 0.60 above")
    autobet.grade(log, [{"id": "p1", "result": "WIN"}])
    sm = autobet.shadow_summary(log)
    assert sm["all"]["w"] == 1 and sm["all"]["bets"] == 1 and sm["all"]["full_fills"] == 0 and "nba" in sm["by_sport"]
    assert autobet.shadow_bet(pick(id="p8"), MKT, {**CFG}, log, NOW, q()) is None    # off unless enabled


def test_soccer_markets_of_one_game_are_not_mixed_up():
    # Dec 30: "Liverpool to win" and "Draw" share cid[:10] and idx 0; the live
    # bet was graded with the Draw's LOSS though Liverpool won
    b = {"pick_id": "0x02c52166-0-1798662020", "pick": "Liverpool FC to win", "filled": 23, "cost": 8.74,
         "fees": 0.38, "result": None, "pnl": None, "mode": "live"}
    book = [{"id": "0x02c52166-0-1798662041", "pick": "Liverpool FC to win", "result": "WIN"},
            {"id": "0x02c52166-0-1798662349", "pick": "Draw", "result": "LOSS"}]
    assert autobet.grade([b], book) == 1
    assert b["result"] == "WIN" and b["pnl"] == round(23 - 8.74 - 0.38, 2)
    assert not autobet.same_side(b["pick_id"], b["pick"], "0x02c52166-0-1798662349", "Draw")
    # betting still stays conservative: no second bet on any market of that game side
    draw = pick(id="0x02c52166-0-1798662349", pick="Draw")
    assert autobet.maybe_bet(draw, MKT, CFG, [b], None, NOW, q()) is None
    again = pick(id="0x02c52166-0-1798662999", pick="Liverpool FC to win")
    assert autobet.maybe_bet(again, MKT, CFG, [b], None, NOW, q()) is None
