from datetime import datetime, timedelta, timezone

from sharp import weather

NOW = datetime(2026, 12, 9, 16, 0, tzinfo=timezone.utc)


def _m(strike, bid, ask, t=None):
    return {"ticker": t or f"T{strike}", "floor_strike": strike, "strike_type": "greater",
            "yes_bid_dollars": str(bid), "yes_ask_dollars": str(ask)}


def test_snapshot_and_bad_weather():
    s = weather.snapshot([_m(38.5, .70, .73), _m(41.5, .55, .58), _m(44.5, .40, .43), _m(47.5, .25, .28)])
    assert s["strike"] == 41.5 and 42 < s["total"] < 44
    assert weather.is_bad({"wind": 17, "rain": 0, "snow": 0}) and "wind 17 mph" in weather.why({"wind": 17})
    assert not weather.is_bad({"wind": 9, "rain": 0.01, "snow": 0})
    assert weather.is_bad({"wind": 5, "rain": 0, "snow": 0.1})
    assert not weather.is_bad(None)


def test_pnl_and_groups():
    base = {"event": "E", "kind": "flag", "sport": "nfl", "indoor": False, "bad": True, "kickoff": "2026-12-06T18:00Z",
            "cost": 0.5, "total_in": 44.0}
    win = dict(base, result="WIN", exit=0.58, total_out=42.0)
    loss = dict(base, result="LOSS", exit=0.45, total_out=45.0)
    p = weather.pnl(win)
    assert abs(p["hold"] - 1.0) < 1e-9 and abs(p["sell"] - 0.16) < 1e-9 and abs(p["half"] - 0.58) < 1e-9
    g = weather.group([win, loss, dict(base, result=None, exit=None)])
    assert g["n"] == 2 and g["pending"] == 1 and g["under_hit"] == 0.5 and g["move"] == -0.5
    nosell = dict(base, result="WIN", exit=None)
    assert weather.pnl(nosell)["sell"] == weather.pnl(nosell)["hold"]      # no exit price: held


def test_daily_logs_first_and_flag(monkeypatch):
    ev = {"event_ticker": "KXNFLTOTAL-26DEC13BUFGB", "markets": [
        dict(_m(38.5, .70, .73), rules_primary="If Buffalo and Green Bay collectively score more than 38.5 points in the "
             "Buffalo vs Green Bay Pro Football game originally scheduled for Dec 13, 2026, then the market resolves to Yes."),
        _m(41.5, .55, .58), _m(44.5, .40, .43)]}
    monkeypatch.setattr(weather, "open_events", lambda series: [ev] if series == "KXNFLTOTAL" else [])
    monkeypatch.setattr(weather, "find_game", lambda *a: {"kickoff": "2026-12-13T18:00Z", "indoor": False, "venue": "Lambeau Field",
                                                          "city": "Green Bay", "state": "WI", "name": "BUF @ GB", "espn_id": "1"})
    monkeypatch.setattr(weather, "geocode", lambda *a: [44.5, -88.06])
    monkeypatch.setattr(weather, "forecast", lambda *a: {"wind": 8, "rain": 0, "snow": 0})
    st = {}
    assert weather.daily(st, NOW) == 1 and st["entries"][0]["kind"] == "first" and not st["entries"][0]["bad"]
    assert abs(st["entries"][0]["cost"] - (0.45 + 0.07 * 0.45 * 0.55)) < 1e-4
    monkeypatch.setattr(weather, "forecast", lambda *a: {"wind": 19, "rain": 0, "snow": 0.1})
    assert weather.daily(st, NOW + timedelta(days=1)) == 1
    fl = st["entries"][1]
    assert fl["kind"] == "flag" and fl["bad"] and "wind 19" in fl["why"]
    assert weather.daily(st, NOW + timedelta(days=2)) == 0                    # once each
    sd = weather.site_data(st, NOW + timedelta(days=2))
    assert len(sd["upcoming"]) == 1 and sd["upcoming"][0]["latest_forecast"]["wind"] == 19
