"""Synthetic BUY and SELL scenarios through the production decision path."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from fx_trading_platform.config.instruments import get_instrument_definition
from fx_trading_platform.config.settings import MT5Settings, RiskSettings, SignalSettings, TradingMode
from fx_trading_platform.fundamental_analysis.fundamental_engine import InstrumentFundamentalContext
from fx_trading_platform.market_data.data_service import MarketSnapshot
from fx_trading_platform.mt5 import MT5Client, SymbolMapper
from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS
from fx_trading_platform.mt5.models import SymbolSpec, TickData
from fx_trading_platform.signals.signal_engine import SignalDecision, SignalEngine
from fx_trading_platform.strategies import ALL_STRATEGIES
from fx_trading_platform.strategies.market import StrategyContext
from fx_trading_platform.technical_analysis.mtf_analyzer import MarketCondition, MTFAnalysisResult
from fx_trading_platform.tests.mock_mt5 import MockMT5Backend


NOW = datetime(2026, 4, 8, 7, 35, tzinfo=timezone.utc)


def bars(tf, close, width=.4):
    if isinstance(close, int):
        close = [100.] * close
    seconds = TIMEFRAME_SECONDS[tf]
    last = datetime.fromtimestamp((int(NOW.timestamp()) // seconds - 1) * seconds, timezone.utc)
    values = np.asarray(close, dtype=float)
    return pd.DataFrame(dict(timestamp=pd.date_range(end=last, periods=len(values), freq=f"{seconds}s"),
                             open=values - .08, high=values + width, low=values - width, close=values,
                             tick_volume=100))


def candles(frame, position, values):
    frame.loc[frame.index[position], ["open", "high", "low", "close"]] = values


def momentum_close(tf, count, end):
    return bars(tf, np.linspace(end - 4, end, count) + np.sin(np.arange(count) * .8) * .15)


def trigger(tf, price):
    frame = bars(tf, 65, .1)
    candles(frame, -2, (price - .35, price - .2, price - .4, price - .3))
    candles(frame, -1, (price - .32, price + .06, price - .35, price))
    return frame


def setup(name):
    relative = {}
    condition = MarketCondition.STRONGLY_BULLISH
    if name == "donchian_turtle":
        daily = bars("M15", 65)
        candles(daily, -1, (100., 101.2, 99.9, 101.))
        return {"M15": daily, "M5": momentum_close("M5", 60, 101), "H1": bars("H1", 65)}, 101., condition, relative
    if name in ("time_series_momentum", "ma_trend"):
        h = bars("H1", np.linspace(88, 101, 220))
        m = bars("M15", np.linspace(97, 100.7, 65), .3)
        candles(m, -1, (100.65, 101.3, 100.6, 101.2))
        return {"H1": h, "M15": m, "M5": trigger("M5", 101.2)}, 101.2, condition, relative
    if name == "compression":
        m = bars("M15", 65, 1.)
        m.loc[40:, ["high", "low"]] = [100.5, 99.5]
        candles(m, -1, (100., 101.8, 99.9, 101.6))
        return {"M15": m, "M5": trigger("M5", 101.6)}, 101.6, MarketCondition.BREAKING_OUT, relative
    if name == "currency_momentum":
        relative = {"intraday": {"gap": .7, "previous_gap": .65, "direction": 1}}
        return {"H4": momentum_close("H4", 65, 101.2), "M15": trigger("M15", 101.2)}, 101.2, condition, relative
    if name == "opening_range":
        m15, m5 = bars("M15", 65, .35), bars("M5", 65, .25)
        # London opens at 07:00 UTC in April.
        candles(m15, -2, (100., 101.0, 99.75, 100.6))
        candles(m5, -4, (100.6, 101.65, 100.58, 101.61))
        candles(m5, -3, (101.60, 101.65, 100.93, 101.01))
        candles(m5, -2, (101.01, 101.15, 100.95, 101.07))
        candles(m5, -1, (101.07, 101.28, 101.05, 101.25))
        h1 = bars("H1", 65)
        return {"H1": h1, "M15": m15, "M5": m5}, 101.25, MarketCondition.BREAKING_OUT, relative
    if name in ("mean_reversion", "rsi_reversion"):
        h1 = bars("H1", 65)
        for i in (-16, -8):
            candles(h1, i, (100.8, 102.2, 100.6, 101.9))
        for i in (-12, -4):
            candles(h1, i, (99., 99.3, 97.8, 98.8))
        m15 = bars("M15", [100.] * 48 + list(np.linspace(100., 98.35, 15)) + [97.94, 98.75], .14)
        m5 = trigger("M5", 98.75)
        return {"H1": h1, "M15": m15, "M5": m5}, 98.75, MarketCondition.SIDEWAYS, relative
    if name == "fibonacci_trend":
        h1 = bars("H1", np.linspace(88., 108., 240), .20)
        for i, vals in {
            -18: (106.0, 107.3, 105.9, 106.3),
            -13: (106.2, 106.4, 105.0, 105.4),
            -7: (109.5, 111.0, 109.4, 110.6),
            -6: (109.4, 109.8, 108.9, 109.2),
            -5: (108.8, 109.0, 108.2, 108.4),
            -4: (108.4, 108.6, 108.02, 108.2),
            -3: (108.25, 108.5, 108.12, 108.30),
            -2: (108.3, 108.49, 108.2, 108.4),
            -1: (108.4, 108.7, 108.34, 108.60),
        }.items():
            candles(h1, i, vals)
        return {"H1": h1, "M5": trigger("M5", 108.6)}, 108.6, condition, relative
    raise AssertionError(name)


def market(name, side):
    frames, price, condition, relative = setup(name)
    trend = "BULLISH" if side > 0 else "BEARISH"
    if side < 0:
        for df in frames.values():
            df[["open", "close"]] = 200 - df[["open", "close"]]
            df[["high", "low"]] = 200 - df[["low", "high"]].to_numpy()
        price = 200 - price
        relative = {name: {key: -val for key, val in values.items()} for name, values in relative.items()}
        if condition == MarketCondition.STRONGLY_BULLISH:
            condition = MarketCondition.STRONGLY_BEARISH
    adx = 17 if name in ("mean_reversion", "rsi_reversion") else 29
    indicators = SimpleNamespace(adx_14=adx, macd_hist=side * .05, atr_14=.6,
                                 trend_direction=trend, trend_strength=.9)
    analysis = SimpleNamespace(condition=condition, indicators=indicators, structure=SimpleNamespace(trend=trend))
    mtf = MTFAnalysisResult("EURUSD", dict.fromkeys(frames, analysis), trend, trend, trend, 1., condition, False, frames)
    return mtf, price, relative


@pytest.mark.parametrize("strategy", ALL_STRATEGIES, ids=lambda cls: cls.name)
@pytest.mark.parametrize("side", [1, -1], ids=["buy", "sell"])
def test_each_rule_has_confirmed_mirrored_setups(strategy, side):
    mtf, price, relative = market(strategy.name, side)
    context = StrategyContext(NOW, relative)
    result = strategy().evaluate(mtf, price, context)
    assert result.direction == ("BUY" if side > 0 else "SELL"), result.evidence
    assert side * (result.invalidation_price - result.proposed_sl) > 0
    assert strategy().evaluate(mtf, result.invalidation_price, context).direction == "NONE"
    assert strategy().evaluate(mtf, price, StrategyContext(NOW - timedelta(days=1000), relative)).direction == "NONE"


@pytest.mark.parametrize("mode", list(TradingMode))
def test_donchian_production_signal_and_quote_gate(mode):
    mtf, price, relative = market("donchian_turtle", 1)
    spec = SymbolSpec("fx.EURUSDm", "EURUSD", 4, .0001, .0001, 10., 100000., .01, 200., .01, 0, 10, 4)
    tick = TickData(spec.broker_symbol, price - .0005, price + .0005, price, NOW)
    snapshot = MarketSnapshot("EURUSD", spec.broker_symbol, spec, tick, tick.spread_price, 10, False, True, 0)
    engine = SignalEngine(SignalSettings())
    data = (get_instrument_definition("EURUSD"), snapshot, mtf,
            InstrumentFundamentalContext("EURUSD", "BULLISH", .8, True, "fixture", .9), .3)
    signal = engine.evaluate(*data, now_utc=NOW, mode=mode, relative_strength=relative, risk_settings=RiskSettings())
    assert signal.decision == SignalDecision.BUY, signal.reason
    assert signal.strategy_name == "donchian_turtle"
    assert signal.evidence["position_thesis"]["timeframe"] == "M15"
    assert signal.opportunity_key == engine.evaluate(*data, now_utc=NOW, mode=mode).opportunity_key
    blocked = engine.evaluate(*data, now_utc=NOW, mode=mode, news_blackout=(True, "Event blackout"))
    assert blocked.decision == SignalDecision.REJECT
    assert "Event blackout" in blocked.reason
    if mode == TradingMode.DEMO:
        probe = blocked.evidence["demo_candidates"]["donchian_turtle"]
        assert probe["blackout"] and probe["decision"] == "REJECT"
        assert probe["components"] == blocked.score_breakdown
    else:
        assert "demo_candidates" not in blocked.evidence


def test_entire_catalogue_classifies_exotic_and_excludes_unrelated_assets():
    backend = MockMT5Backend()
    base = vars(backend._specs["EURUSDm"])
    for name, ccy, mode in (("prefixNZDSEK.x", "NZD", 0), ("NZDSEK-index", "NZD", 4), ("crypto.BTCUSD", "BTC", 2), ("metal.XALUSD", "XAL", 0)):
        quote = "USD" if ccy in ("BTC", "XAL") else "SEK"
        backend._specs[name] = SimpleNamespace(**{**base, "name": name, "currency_base": ccy,
                                                "currency_profit": quote, "trade_calc_mode": mode, "visible": False})
    client = MT5Client(MT5Settings(), backend)
    assert client.connect()
    mapper = SymbolMapper(client)
    mapped = mapper.discover(now=backend._now)
    assert mapped["NZDSEK"].broker_symbol == "prefixNZDSEK.x"
    assert mapped["NZDSEK"].definition.is_exotic
    assert "BTCUSD" not in mapped
    assert "XALUSD" not in mapped
    assert mapper.get("NZDSEK-index") is None


def test_opening_sessions_shift_independently_for_dst():
    from fx_trading_platform.strategies.production import OpeningRange

    engine = OpeningRange()
    cases = ((2, 3, {"London": 8, "New York": 13}),
             (3, 16, {"London": 8, "New York": 12}),
             (4, 8, {"London": 7, "New York": 12}))
    for month, day, expected in cases:
        now = datetime(2026, month, day, 12, tzinfo=timezone.utc)
        assert {name: at.hour for name, at in engine.openings(now)} == expected


def test_currency_graph_skips_currencies_without_independent_peers():
    from fx_trading_platform.currency_strength.relative_momentum import _ranks

    levels = {"EUR": .5, "USD": .2, "GBP": 0., "JPY": -.5}
    names = list(levels)
    relationships = [(base, quote, levels[base] - levels[quote], (levels[base] - levels[quote]) / 2)
                     for i, base in enumerate(names) for quote in names[i + 1:]]
    ranks = _ranks([*relationships, ("USD", "NOK", .9, .8)], min_peers=3)
    assert set(ranks) == set(levels)
    assert ranks["EUR"][0] > ranks["USD"][0] > ranks["JPY"][0]
    assert ranks["EUR"][0] - ranks["JPY"][0] == pytest.approx(1.)


def test_discovery_refreshes_after_reconnection():
    backend = MockMT5Backend()
    client = MT5Client(MT5Settings(), backend)
    assert client.connect()
    mapper = SymbolMapper(client)
    assert "SEKJPY" not in mapper.discover(now=backend._now)
    base = vars(backend._specs["USDJPYm"])
    backend._specs["xSEKJPY.a"] = SimpleNamespace(**{**base, "name": "xSEKJPY.a", "currency_base": "SEK"})
    client.disconnect()
    assert client.connect()
    mapper.refresh(client.get_account_info(), backend._now, interval_seconds=900)
    assert mapper.get("SEKJPY").broker_symbol == "xSEKJPY.a"


def test_conflicting_native_signals_abstain_and_agreement_does_not_inflate(monkeypatch):
    from dataclasses import replace

    from fx_trading_platform.strategies.production import DonchianTurtle, FibonacciTrend

    mtf, price, relative = market("donchian_turtle", 1)
    original = DonchianTurtle().evaluate(mtf, price, StrategyContext(NOW, relative))
    spec = SymbolSpec("EURUSDm", "EURUSD", 4, .0001, .0001, 10., 100000., .01, 200., .01, 0, 10, 4)
    tick = TickData(spec.broker_symbol, price - .0005, price + .0005, price, NOW)
    snapshot = MarketSnapshot("EURUSD", spec.broker_symbol, spec, tick, tick.spread_price, 10, False, True, 0)
    engine = SignalEngine(SignalSettings(strategy_rules={"direction_margin": 10}))
    data = (get_instrument_definition("EURUSD"), snapshot, mtf,
            InstrumentFundamentalContext("EURUSD", "NEUTRAL", 0., True, "fixture", .9), 0.)
    single = engine.evaluate(*data, now_utc=NOW)
    assert single.decision == SignalDecision.BUY
    duplicate = replace(original, strategy_name="fibonacci_trend")
    monkeypatch.setattr(FibonacciTrend, "evaluate", lambda *_: duplicate)
    agreed = engine.evaluate(*data, now_utc=NOW)
    assert agreed.score == single.score
    assert set(agreed.agreeing_strategies) == {"donchian_turtle", "fibonacci_trend"}
    opposite = replace(
        duplicate, direction="SELL", invalidation_price=2 * price - duplicate.invalidation_price,
        proposed_sl=2 * price - duplicate.proposed_sl, proposed_tp1=2 * price - duplicate.proposed_tp1,
        evidence={k: v for k, v in duplicate.evidence.items() if k != "reclaim"},
    )
    monkeypatch.setattr(FibonacciTrend, "evaluate", lambda *_: opposite)
    conflict = engine.evaluate(*data, now_utc=NOW)
    assert conflict.decision == SignalDecision.WAIT
    assert "Opposing valid strategies" in conflict.reason
    assert {r["side"] for r in conflict.evidence["demo_candidates"].values()} == {"BUY", "SELL"}


@pytest.mark.parametrize("direction,expected,opposing", [
    ("BUY", "BULLISH", "BEARISH"), ("SELL", "BEARISH", "BULLISH"),
])
def test_regime_cannot_supply_alignment_or_reward_opposite_trend(direction, expected, opposing):
    from fx_trading_platform.signals.strategy_entry import native_scores
    result = SimpleNamespace(direction=direction, timeframe="M15", strategy_name="ma_trend", confidence=.88)
    fund = SimpleNamespace(has_data=True, outlook="NEUTRAL", news_quality_score=0.)
    def scores(bias, regime):
        mtf = SimpleNamespace(timeframes={}, primary_bias=bias,
                              overall_condition=MarketCondition["STRONGLY_"+regime])
        return native_scores(result, mtf, fund, 0., None, SignalSettings().weights, 2., 1.5)

    aligned = scores(expected, expected)
    conflicting = scores(opposing, expected)
    opposite = scores(opposing, opposing)
    assert aligned["higher_timeframe_alignment"] > conflicting["higher_timeframe_alignment"]
    assert conflicting["higher_timeframe_alignment"] == opposite["higher_timeframe_alignment"]
    assert conflicting["momentum_volatility"] > opposite["momentum_volatility"]
    assert aligned["news_quality_impact"] == 0.
