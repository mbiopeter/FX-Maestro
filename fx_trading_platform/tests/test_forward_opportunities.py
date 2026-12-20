import hmac
import json
import sqlite3

import pytest

from fx_trading_platform.backtesting.forward import START, advance, initialize, receive
from fx_trading_platform.backtesting.opportunities import confirm, feasibility, identify
from fx_trading_platform.signals import forward_feed


def sample(at=START):
    bars = [[START-900*i, 100., 101., 99., 100.] for i in range(30, 0, -1)]
    bars[-1][2:] = [102., 99., 101.5]
    return dict(mode="DEMO", symbol="EURUSD", at=at, bid=101.5, ask=101.51,
                contract=[.01, .01, .1, .01, .01, 100., 0, 4], bars=bars,
                rank=0, gap=0, regime="unknown", macro=None, blackout=False,
                decision="WAIT", five=[START, 101.5])


def test_completed_bars_only_and_stages():
    snap = sample()
    event = next(e for e in identify(snap) if e["name"] == "donchian_turtle")
    assert not list(identify(dict(snap, at=START-1)))
    assert confirm(event, snap, "essential") == "ready"
    assert confirm(event, snap, "location") == "developing"
    snap.update(at=START+300, five=[START+300, 101.4])
    assert confirm(event, snap, "location") == "ready"
    assert confirm(event, dict(snap, five=[START+300, 100]), "location") == "failed_break"
    assert confirm(event, dict(snap, ask=108., bid=107.99), "location") == "late"
    assert confirm(event, dict(snap, at=START+900), "location") == "expired"
    assert confirm(event, dict(snap, macro=-1), "location") == "contradiction"
    assert confirm(event, dict(snap, bid=98.), "essential") == "breach"
    assert feasibility(event, dict(snap, ask=snap["bid"]))[1] == "quote"
    levels, veto = feasibility(event, snap)
    assert not veto and levels["lots"]*levels["risk"]*.1/.01 <= 50


@pytest.mark.parametrize("side", [-1, 1])
def test_occupancy_stop_restart_and_gap(tmp_path, side):
    path = tmp_path/"private.sqlite"
    snap = sample()
    snap.update(bars=[], native=dict(name="ma_trend", key="abc", side=side,
                stop=101.5-side*2, invalid=101.5-side*1.8, anchor=101.5, goal=101.5+side*6,
                expiry=START+900, floor=1.5, volatility=2.))
    with sqlite3.connect(path) as db:
        initialize(db)
        for dt in (0, 1):
            for symbol in ("EURUSD", "GBPUSD", "AUDJPY"):
                advance(db, dict(snap, at=START+dt, symbol=symbol))
    with sqlite3.connect(path) as db:
        initialize(db)
        assert [s for s, in db.execute("select state from setups order by id")] == ["open","overlap","open"]
        advance(db, dict(snap, at=START+2, bid=101.5-side*3, ask=101.51-side*3))
        advance(db, dict(snap, at=START+302))
        assert db.execute("select count(*) from setups").fetchone()[0] == 3
        detail = json.loads(db.execute("select detail from setups where state='closed'").fetchone()[0])
        assert detail["result"] < -1 and detail["stress"] < detail["result"]
        assert db.execute("select state from setups where symbol='AUDJPY'").fetchone()[0] == "unresolved"


def test_authenticated_demo_only_and_duplicate_suppression():
    db = sqlite3.connect(":memory:")
    initialize(db)
    secret = b"x"*32
    for mode, key, now in (("DEMO", b"y", START), ("LIVE", secret, START), ("DEMO", secret, START+61),
                           ("DEMO", secret, START), ("DEMO", secret, START)):
        payload = json.dumps(dict(sample(), mode=mode)).encode()
        receive(db, hmac.digest(key, payload, "sha256")+payload, secret, now)
    assert db.execute("select count from scans").fetchone() == (1,)
    assert db.execute("select count(*) from setups where strategy='donchian_turtle'").fetchone() == (2,)


def test_native_publication(monkeypatch):
    from fx_trading_platform.tests.test_production_strategies import (
        NOW, market, MarketSnapshot, SymbolSpec, TickData, SignalEngine, SignalSettings,
        get_instrument_definition, InstrumentFundamentalContext, TradingMode)
    mtf, price, relative = market("donchian_turtle", 1)
    spec = SymbolSpec("fx.EURUSDm", "EURUSD", 4, .0001, .0001, 10., 100000., .01, 200., .01, 0, 10, 4)
    tick = TickData(spec.broker_symbol, price-.0005, price+.0005, price, NOW)
    data = MarketSnapshot("EURUSD", spec.broker_symbol, spec, tick, .001, 10, False, True, 0)
    engine = SignalEngine(SignalSettings())
    packets = []

    class Link:
        def sendto(self, data, target):
            packets.append(json.loads(data[32:]))

    monkeypatch.setattr(forward_feed, "channel", lambda: (Link(), b"x"*32))
    for mode in TradingMode:
        sig = engine.evaluate(get_instrument_definition("EURUSD"), data, mtf,
                              InstrumentFundamentalContext("EURUSD", "BULLISH", .8, True, "fixture", .9),
                              .3, now_utc=NOW, mode=mode, relative_strength=relative)
        assert sig.evidence["confidence_basis"]["probability"] is None
        assert "entry_confirmation" in sig.evidence["confidence_basis"]["excluded"]
    assert len(packets) == 1 and packets[0]["native"]["name"] == "donchian_turtle"


def test_sealed_weeks_and_minimum_history(tmp_path):
    from fx_trading_platform.backtesting.forward_report import report, WEEK, calibration, contrast
    path = tmp_path/"study.sqlite"
    with sqlite3.connect(path) as db:
        initialize(db)
        advance(db, sample())
        db.execute("update setups set detected=?", (START+17*WEEK,))
    assert report(path, START+20*WEEK)["strategies"]["donchian_turtle"]["location"]["candidates"] == 0
    assert report(path, START+24*WEEK)["strategies"]["donchian_turtle"]["location"]["candidates"] == 1
    rows = [dict(week=i, last=START+i*WEEK+60, phase="trend", result=1., state="closed")
            for i in range(31) for _ in range(4)]
    assert not calibration(rows[:120])["calibrated"]
    assert calibration(rows)["calibrated"] == 4
    assert contrast(rows, rows)["delta"] == 0
