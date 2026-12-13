from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from fx_trading_platform.config.settings import RiskSettings, TradeManagementSettings
from fx_trading_platform.financial_engineering.thesis import ThesisState
from fx_trading_platform.mt5.models import SymbolSpec
from fx_trading_platform.risk_management.risk_manager import PortfolioRiskManager
from fx_trading_platform.technical_analysis.market_structure import SwingPoint
from fx_trading_platform.technical_analysis.mtf_analyzer import MultiTimeframeAnalyzer
from fx_trading_platform.trade_monitoring.intelligence import (
    IntelligenceState, ManagedTrade, PositionContext, TradeManagementIntelligenceEngine,
)
from fx_trading_platform.trade_monitoring.management import ReversalEvidence

OPENED = datetime(2026, 1, 5, 8, tzinfo=timezone.utc)
SPEC = SymbolSpec("EURUSD", "EURUSD", 5, .00001, .00001, 1, 100000, .01, 100, .01, 2, 2, 4)
RISK = RiskSettings()
ADAPTIVE = TradeManagementSettings(adaptive_management_enabled=True, dynamic_management_enabled=False)
STRONG_OPPOSITION = ReversalEvidence({
    "opposing_bos_or_choch": 35, "opposing_displacement": 25, "momentum_deterioration": 15,
})


@pytest.fixture
def inputs():
    bars = pd.DataFrame({"open": [1.1]*30, "close": [1.1]*30, "low": [1.099]*30, "high": [1.101]*30})
    mtf = MultiTimeframeAnalyzer().analyze_all("EURUSD", {"H1": bars, "M5": bars})
    reference = mtf.timeframes["H1"]
    m5 = replace(mtf.timeframes["M5"], indicators=replace(reference.indicators, atr_14=.0002,
                                                          close=1.1017, macd_hist=.0001))
    h1 = replace(reference, structure=replace(reference.structure, trend="BULLISH", last_swing_high=1.10295))
    mtf = replace(mtf, htf_bias="BULLISH", primary_bias="BULLISH", entry_bias="BULLISH",
                  timeframes={"H1": h1, "M5": m5})
    position = ManagedTrade("BUY", 1.1, 1.099, 1.1, 1.102, 1.1017, .04, OPENED, thesis_level=1.0995)
    return position, PositionContext(mtf), m5


def evaluate(inputs, state, *, minute=20, position=None, bar=None, settings=ADAPTIVE, **kwargs):
    initial, context, default_bar = inputs
    now = OPENED + timedelta(minutes=minute)
    return TradeManagementIntelligenceEngine().evaluate(
        settings, RISK, state, position or initial, context, SPEC, now,
        spread_ok=True, bar=bar or default_bar, bar_key=(now - timedelta(minutes=5)).isoformat(), **kwargs,
    )


def test_strengthening_and_ordinary_pullback_hold(inputs):
    state = IntelligenceState()
    assert evaluate(inputs, state).thesis.state == ThesisState.STRENGTHENING
    small_pullback = replace(inputs[0], quote=1.1004)
    report = evaluate(inputs, state, minute=25, position=small_pullback,
                      evidence=ReversalEvidence({"momentum_deterioration": 15}))
    assert report.thesis.state == ThesisState.HEALTHY
    assert report.management.action == "HOLD"


def test_confirmed_invalidation_and_emergency_priority(inputs):
    state = IntelligenceState()
    position = replace(inputs[0], current_sl=1.099, quote=1.0994)
    bar = replace(inputs[2], indicators=replace(inputs[2].indicators, close=1.0994))
    args = dict(position=position, bar=bar, evidence=STRONG_OPPOSITION)
    assert evaluate(inputs, state, **args).thesis.state == ThesisState.DETERIORATING
    assert evaluate(inputs, state, **args).management.action == "HOLD"
    result = evaluate(inputs, state, minute=25, **args)
    assert result.thesis.state == ThesisState.INVALIDATED
    assert result.management.action == "THESIS_EXIT"
    assert evaluate(inputs, state, minute=25, emergency=True, **args).management.action == "HOLD"


def test_trailing_stop_respects_a_confirmed_post_entry_swing(inputs):
    swing = SwingPoint(20, (OPENED + timedelta(minutes=5)).isoformat(), 1.1005, "LOW", "HL")
    bar = replace(inputs[2], structure=replace(inputs[2].structure, swings=[swing]))
    decision = evaluate(inputs, IntelligenceState(), bar=bar).management
    assert decision.action == "TRAIL_STOP"
    assert decision.stop == 1.1004
    protected = replace(inputs[0], current_sl=1.1005)
    assert evaluate(inputs, IntelligenceState(), position=protected, bar=bar).management.action != "TRAIL_STOP"


def test_adaptive_target_extends_once_protected_and_confirmed(inputs):
    state = IntelligenceState()
    assert evaluate(inputs, state).management.action == "HOLD"
    decision = evaluate(inputs, state, minute=25).management
    assert decision.action == "ADJUST_TARGET" and decision.target == 1.10285


def test_partial_profit_and_stagnation_require_evidence(inputs):
    state = IntelligenceState()
    position = replace(inputs[0], quote=1.1028, target=1.103)
    decision = evaluate(inputs, state, position=position).management
    assert decision.action == "PARTIAL_TP" and decision.close_volume == .02
    state = IntelligenceState(progress_at=OPENED.isoformat(), best_closed_r=1.0)
    stalled = replace(inputs[0], quote=1.1001, current_sl=1.099)
    bar = replace(inputs[2], indicators=replace(inputs[2].indicators, close=1.1001))
    args = dict(position=stalled, bar=bar, evidence=STRONG_OPPOSITION)
    assert evaluate(inputs, state, minute=65, **args).management.action == "HOLD"
    assert evaluate(inputs, state, minute=70, **args).management.action == "TIME_EXIT"


def test_management_risk_rejects_stop_widening_and_emergency():
    args = dict(direction="BUY", quote=1.1017, current_stop=1.1, current_target=1.103,
                position_volume=.04, spec=SPEC)
    assert PortfolioRiskManager.validate_management(**args, proposed_stop=1.1004) is None
    assert "improve" in PortfolioRiskManager.validate_management(**args, proposed_stop=1.099)
    assert "Emergency" in PortfolioRiskManager.validate_management(**args, close_volume=.02, emergency=True)
    assert PortfolioRiskManager.validate_management(**args, close_volume=.02) is None


def test_trend_shadow_holds_m5_pullback_and_exits_on_h1_break(inputs):
    initial, context, m5 = inputs
    position = replace(initial, current_sl=1.099, quote=1.0994, setup_thesis={
        "strategy": "trend_following", "timeframe": "H1", "level": 1.0993, "expectation": "Swing holds",
    })
    engine, state = TradeManagementIntelligenceEngine(), IntelligenceState()
    m5 = replace(m5, indicators=replace(m5.indicators, close=1.0994))

    def compare(minute, h1_start, h1_close):
        now = OPENED + timedelta(minutes=minute)
        h1 = context.mtf.timeframes["H1"]
        h1 = replace(h1, last_bar_time=(OPENED + timedelta(minutes=h1_start)).isoformat(),
                     indicators=replace(h1.indicators, close=h1_close))
        market = replace(context, mtf=replace(context.mtf, timeframes={**context.mtf.timeframes, "H1": h1}))
        return engine.compare(
            ADAPTIVE, RISK, state, position, market, SPEC, now, spread_ok=True, shadow=True,
            bar=m5, bar_key=(now - timedelta(minutes=5)).isoformat(), evidence=STRONG_OPPOSITION,
        )

    compare(60, 0, 1.1000)
    pullback = compare(65, 0, 1.1000)
    assert pullback.management.action == "THESIS_EXIT"
    assert pullback.references["setup_thesis_shadow"]["candidate"]["action"] == "HOLD"
    invalidated = compare(120, 60, 1.0992)
    assert invalidated.references["setup_thesis_shadow"]["candidate"]["action"] == "THESIS_EXIT"


@pytest.mark.parametrize(("direction", "closes"), [
    ("BUY", (1.0999, 1.1001, 1.0999, 1.0998)),
    ("SELL", (1.1001, 1.0999, 1.1001, 1.1002)),
])
def test_breakout_shadow_requires_failed_reclaim(inputs, direction, closes):
    initial, context, bar = inputs
    buy = direction == "BUY"
    stop, target = (1.099, 1.102) if buy else (1.101, 1.098)
    position = replace(initial, direction=direction, entry=1.1002 if buy else 1.0998, initial_sl=stop,
                       current_sl=stop, target=target, thesis_level=None, setup_thesis={
                           "strategy": "breakout_retest", "timeframe": "M5", "level": 1.1, "expectation": "Reclaim",
                       })
    engine, state = TradeManagementIntelligenceEngine(), IntelligenceState()
    for index, close in enumerate(closes):
        start = OPENED + timedelta(minutes=index * 5)
        closed = replace(bar, last_bar_time=start.isoformat(), indicators=replace(bar.indicators, close=close))
        result = engine.compare(
            ADAPTIVE, RISK, state, replace(position, quote=close), context, SPEC, start + timedelta(minutes=5),
            spread_ok=True, bar=closed, bar_key=start.isoformat(), shadow=True,
        )
        assert result.management.action == "HOLD"
        expected = "THESIS_EXIT" if index == 3 else "HOLD"
        assert result.references["setup_thesis_shadow"]["candidate"]["action"] == expected


@pytest.mark.parametrize("dynamic", [False, True])
def test_replay_applies_management_only_after_closed_evidence(monkeypatch, dynamic):
    from fx_trading_platform.backtesting.backtest_engine import BacktestConfig, BacktestEngine, management_metrics
    from fx_trading_platform.config.instruments import get_instrument_definition
    from fx_trading_platform.config.settings import AppSettings, SessionSettings
    from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS
    from fx_trading_platform.signals.signal_engine import SignalDecision, SignalEngine, UnifiedSignal

    frames = {}
    for tf in BacktestEngine.required_timeframes:
        times = pd.date_range(end=OPENED + (timedelta(minutes=15) if tf == "M5" else timedelta()),
                              periods=100, freq=timedelta(seconds=TIMEFRAME_SECONDS[tf]))
        frames[tf] = pd.DataFrame(dict(timestamp=times, open=1.1000, high=1.1002, low=1.0998, close=1.1, spread=12))
    m5 = frames["M5"]
    m5.loc[m5.timestamp == OPENED, ["high", "close"]] = [1.1018, 1.1017]
    m5.loc[m5.timestamp > OPENED, ["open", "high", "low", "close"]] = [1.1018, 1.1019, 1.1003, 1.1017]
    m5.loc[m5.timestamp == OPENED + timedelta(minutes=15), "high"] = 1.103
    if dynamic:
        m5.loc[m5.timestamp >= OPENED, ["high", "close"]] = [1.10232, 1.10220]
        m5.loc[m5.timestamp > OPENED, ["open", "low"]] = [1.10222, 1.1020]
        m5.loc[m5.timestamp >= OPENED + timedelta(minutes=10), "high"] = 1.1027

    def scripted_signal(self, definition, snapshot, *args, **kwargs):
        decision = SignalDecision.BUY if snapshot.tick.time == OPENED else SignalDecision.WAIT
        thesis = {"strategy": "trend_following", "timeframe": "H1", "level": 1.0998, "expectation": "Swing holds"}
        return UnifiedSignal("graded", "EURUSD", "EURUSD", "BUY", decision, 85, .85, "trend_following",
                             1.10012, 1.09912, 1.10237, None, 2.25, "H1", {}, {"position_thesis": thesis}, "Test setup",
                             "DEMO", snapshot.tick.time.isoformat())

    analyze = MultiTimeframeAnalyzer.analyze_timeframe

    def confirmed_structure(self, timeframe, frame):
        report = analyze(self, timeframe, frame)
        if dynamic and timeframe == "H1":
            return replace(report, structure=replace(report.structure, last_swing_high=1.10272))
        if timeframe == "M5" and pd.Timestamp(frame.timestamp.iloc[-1]) >= OPENED:
            swing = SwingPoint(20, OPENED.isoformat(), 1.1007, "LOW", "HL")
            if dynamic:
                if pd.Timestamp(frame.timestamp.iloc[-1]) > OPENED:
                    swing = replace(swing, price=1.10122)
                return replace(report, indicators=replace(report.indicators, atr_14=.0002, atr_ratio=1,
                                                          macd_hist=.0001, adx_14=25, plus_di_14=30, minus_di_14=10),
                               structure=replace(report.structure, trend="BULLISH", swings=[swing]),
                               ha_candles=((1.101, 1.1012, 1.101, 1.1012),) * 2)
            return replace(report, indicators=replace(report.indicators, atr_14=.0002),
                           structure=replace(report.structure, swings=[swing]))
        return report

    monkeypatch.setattr(SignalEngine, "evaluate", scripted_signal)
    monkeypatch.setattr(MultiTimeframeAnalyzer, "analyze_timeframe", confirmed_structure)
    settings = AppSettings(sessions=SessionSettings(enforce_sessions=False), trade_management=TradeManagementSettings(
        adaptive_management_enabled=True, breakeven_enabled=False, reversal_enabled=False,
    ))
    backtest = BacktestEngine(settings=settings, load_saved_settings=False)
    config = BacktestConfig(warmup_bars=30, slippage_points=0 if dynamic else 1)
    definition = get_instrument_definition("EURUSD")
    result = backtest.run(frames, definition, SPEC, config, dynamic_policy=dynamic)
    trade, = result.trades
    if dynamic:
        expansions = [event for event in trade.management_history if event.get("decision", {}).get("action") == "EXPAND_TARGET"]
        assert len(expansions) == 1, [(event.get("initial_target"), event.get("decision")) for event in trade.management_history]
        expansion = expansions[0]
        assert pd.Timestamp(expansion["at"]) == OPENED + timedelta(minutes=10)
        assert expansion["decision"]["stop"] == 1.10112
        assert trade.tp_price == trade.exit_price == 1.10262 and trade.exit_reason == "TP"
        assert trade.highest_r == pytest.approx(2.5)
        assert management_metrics(result)["Average winner MFE captured (%)"] > 90
        baseline_trade, = backtest.run(frames, definition, SPEC, config, dynamic_policy=False).trades
        assert baseline_trade.entry_time == trade.entry_time and baseline_trade.entry_price == trade.entry_price
        assert baseline_trade.exit_reason == "TP" and baseline_trade.exit_price == 1.10237
        assert baseline_trade.r_multiple < trade.r_multiple
        policies = backtest.compare_management(frames, definition, SPEC, config)
        assert len(policies) == 4
        for result in policies.values():
            matched, = result.trades
            assert (matched.entry_time, matched.entry_price, matched.sl_price, matched.volume) == (
                trade.entry_time, trade.entry_price, trade.sl_price, trade.volume)
            assert result.equity_curve[-1] == pytest.approx(config.initial_balance + matched.net_profit, abs=.01)
        assert management_metrics(policies["Dynamic"])["Final fills beyond prior TP"] == 1
        return
    trail, = [event for event in trade.management_history if event.get("decision", {}).get("action") == "TRAIL_STOP"]
    assert pd.Timestamp(trail["at"]) == OPENED + timedelta(minutes=5)
    assert trade.exit_reason == "SL" and trade.exit_price == 1.10059
    assert trade.sl_price == 1.09912 and trade.commission < 0
    comparison, = result.thesis_comparisons
    assert comparison["Comparison"] == "Tightened stop exit"
    assert comparison["24h original bracket outcome"] == "Original target first"
    assert comparison["Hold minus exit (account currency)"] > 0


@pytest.mark.parametrize("direction", ["BUY", "SELL"])
def test_dynamic_expansion_advances_stop_and_repeats_beyond_entry_target_cap(inputs, direction):
    _, context, frame = inputs
    settings = ADAPTIVE.model_copy(update={"dynamic_management_enabled": True})
    side = 1 if direction == "BUY" else -1
    aligned = "BULLISH" if side > 0 else "BEARISH"
    price = lambda multiple: round(1.1 + side * multiple * .001, 5)
    state = IntelligenceState(target_adjustments=2)
    stop, target = price(0), price(2)
    for index, target_r in enumerate((2.5, 3, 3.5, 4, 4.5, 5, 5.5)):
        at = 20 + index * 10
        quote = round(target - side * .0002, 5)
        swing = SwingPoint(20, (OPENED + timedelta(minutes=at - 10)).isoformat(), price(target_r - 1.4),
                           "LOW" if side > 0 else "HIGH", "HL" if side > 0 else "LH")
        ha = ((price(1), max(price(1), price(1.2)), min(price(1), price(1.2)), price(1.2)),) * 2
        bar = replace(frame, ha_candles=ha, structure=replace(frame.structure, trend=aligned, swings=[swing]),
                      indicators=replace(frame.indicators, close=quote, macd_hist=side * .0001, adx_14=25,
                                         plus_di_14=30 if side > 0 else 10, minus_di_14=10 if side > 0 else 30))
        reference = context.mtf.timeframes["H1"]
        reference = replace(reference, structure=replace(reference.structure, last_swing_high=price(target_r + .1),
                                                          last_swing_low=price(target_r + .1)))
        market = replace(context, mtf=replace(context.mtf, timeframes={"H1": reference, "M5": bar}))
        position = ManagedTrade(direction, 1.1, price(-1), stop, target, quote, .04, OPENED)
        if not index:
            first = replace(position, quote=price(1.4))
            assert evaluate((first, market, bar), state, minute=at, settings=settings,
                            previous_bar=bar).management.action != "EXPAND_TARGET"
        else:
            evaluate((position, market, bar), state, minute=at, settings=settings, previous_bar=bar)
        if not index:
            blackout = evaluate((position, replace(market, blackout=True), bar), replace(state),
                                minute=at + 5, settings=settings, previous_bar=bar)
            assert blackout.management.action == "HOLD"
        result = evaluate((position, market, bar), state, minute=at + 5, settings=settings, previous_bar=bar)
        decision = result.management
        assert (decision.action, decision.target, decision.stop) == ("EXPAND_TARGET", price(target_r), price(target_r - 1.5))
        assert PortfolioRiskManager.validate_management(direction=direction, quote=quote, current_stop=stop,
                                                        current_target=target, position_volume=position.volume, spec=SPEC,
                                                        entry_price=position.entry, proposed_stop=decision.stop,
                                                        proposed_target=decision.target) is None
        assert side * (decision.stop - stop) > 0
        stop, target = decision.stop, decision.target


@pytest.mark.parametrize("losing", [False, True])
@pytest.mark.parametrize("direction", ["BUY", "SELL"])
def test_dynamic_confirmed_exit_before_broker_stop(inputs, losing, direction):
    frame = inputs[2]
    settings = ADAPTIVE.model_copy(update={"dynamic_management_enabled": True})
    side = 1 if direction == "BUY" else -1
    price = lambda multiple: round(1.1 + side * multiple * .001, 5)
    stop = price(-1 if losing else 4)
    position = ManagedTrade(direction, 1.1, price(-1), stop, price(2 if losing else 5.5),
                            price(-.55 if losing else 4.8), .04, OPENED, thesis_level=price(-.45))
    state = IntelligenceState()
    context = PositionContext(blackout=True)
    opposing = replace(frame, structure=replace(frame.structure, bos_bearish=side > 0, bos_bullish=side < 0),
                       indicators=replace(frame.indicators, macd_hist=-side * .0002, close=position.quote,
                                          plus_di_14=10 if side > 0 else 30, minus_di_14=30 if side > 0 else 10),
                       ha_candles=((price(.2), max(price(.2), price(0)), min(price(.2), price(0)), price(0)),) * 2)
    previous = replace(frame, indicators=replace(frame.indicators, macd_hist=side * .0001,
                                                   close=position.quote + side * .0002))
    args = dict(settings=settings, evidence=STRONG_OPPOSITION, previous_bar=previous)
    first = evaluate((position, context, opposing), state, **args)
    assert first.management.action == "HOLD"
    assert first.references["reversal_assessment"] == "Developing reversal"
    repeated = evaluate((position, context, opposing), state, **args)
    assert repeated.management.action == "HOLD"
    bar_start = OPENED + timedelta(minutes=20)
    opposing = replace(opposing, last_bar_time=bar_start.isoformat())
    position = replace(position, setup_thesis={"strategy": "breakout_retest", "timeframe": "M5",
                                               "level": price(-.45), "expectation": "Breakout level holds"})
    engine = TradeManagementIntelligenceEngine()
    decisions = [engine.compare(
        settings, RISK, replace(state), position, context, SPEC, bar_start + timedelta(minutes=5),
        spread_ok=True, bar=opposing, bar_key=bar_start.isoformat(), evidence=STRONG_OPPOSITION,
        previous_bar=previous, shadow=shadow,
    ) for shadow in (True, False)]
    confirmed, live = decisions
    assert confirmed.management == live.management  # DEMO/replay shadow has no authority over orders.
    assert confirmed.management.action == ("THESIS_EXIT" if losing else "REVERSAL")
    assert confirmed.references["runner_shadow"]["proposal"]["action"] == confirmed.management.action
    assert confirmed.references["runner_shadow"]["condition"] == "Confirmed reversal"
    assert confirmed.management.current_r == pytest.approx(-.55 if losing else 4.8)
    assert side * (position.quote - stop) > 0


def test_dynamic_ordinary_pullback_and_isolated_heikin_ashi_candle_hold(inputs):
    position, _, frame = inputs
    position = replace(position, quote=1.1008, target=1.102, current_sl=1.1002)
    opposing_ha = replace(frame, ha_candles=((1.101, 1.101, 1.1007, 1.1007),) * 2)
    settings = ADAPTIVE.model_copy(update={"dynamic_management_enabled": True})
    report = evaluate((position, PositionContext(), opposing_ha), IntelligenceState(activated=True),
                      settings=settings, previous_bar=frame)
    assert report.management.action == "HOLD"
    assert report.thesis.state == ThesisState.HEALTHY


@pytest.mark.parametrize("side", [1, -1])
def test_heikin_ashi_exhaustion_does_not_confirm_an_early_exit(inputs, side):
    _, _, frame = inputs
    direction = "BUY" if side > 0 else "SELL"
    price = lambda multiple: round(1.1 + side * multiple * .001, 5)
    position = ManagedTrade(direction, 1.1, price(-1), price(.5), price(4), price(2), .04, OPENED)
    settings = ADAPTIVE.model_copy(update={"dynamic_management_enabled": True})
    structure = replace(frame.structure, bos_bearish=side > 0, bos_bullish=side < 0)
    indicators = replace(frame.indicators, macd_hist=-side * .0002, close=position.quote,
                         plus_di_14=10 if side > 0 else 30, minus_di_14=30 if side > 0 else 10)
    previous = replace(frame, indicators=replace(frame.indicators, macd_hist=side * .0001,
                                                close=position.quote + side * .0002))

    def candle(open_, close, extreme):
        prices = [price(value) for value in (open_, close, extreme)]
        return prices[0], max(prices), min(prices), prices[1]

    context = PositionContext()
    prior = candle(0, .4, .4)
    exhausted = replace(frame, structure=structure, indicators=indicators,
                        ha_candles=(prior, candle(.4, .45, .7)))
    reversal = replace(exhausted, ha_candles=(prior, candle(.4, 0, 0)))
    state = IntelligenceState(activated=True)
    args = dict(settings=settings, evidence=STRONG_OPPOSITION, previous_bar=previous)
    for minute in (20, 25):
        report = evaluate((position, context, exhausted), state, minute=minute, **args)
        assert report.management.action != "REVERSAL"
        assert state.confirmed_opposition_bars == 0
    first = evaluate((position, context, reversal), state, minute=30, **args)
    assert first.management.action != "REVERSAL"
    assert state.confirmed_opposition_bars == 1
    second = evaluate((position, context, reversal), state, minute=35, **args)
    assert second.management.action == "REVERSAL"


@pytest.mark.parametrize("strategy", ["supply_demand", "support_resistance"])
def test_zone_break_requires_contiguous_closes_and_is_shadow_only(inputs, strategy):
    from fx_trading_platform.financial_engineering.setup_thesis import SetupConfirmation, entry_thesis
    from fx_trading_platform.strategies.base import StrategyResult

    position, context, _ = inputs
    lead = StrategyResult(strategy, "BUY", (1.0995, 1.1001), 1.0995, 1.099, 1.103, None, "H1", .8,
                          evidence={"support_level": 1.0995})
    thesis = entry_thesis(lead, context.mtf)
    assert thesis["shadow_only"] and thesis["level"] == 1.0995
    state = SetupConfirmation()
    h1 = context.mtf.timeframes["H1"]
    for hour in (0, 2, 3):
        start = OPENED + timedelta(hours=hour)
        frame = replace(h1, last_bar_time=start.isoformat(), indicators=replace(h1.indicators, close=1.0994))
        assert state.observe(thesis, frame, OPENED, start + timedelta(hours=1), 1)
        assert state.invalidated == (hour == 3)

    baseline = evaluate(inputs, IntelligenceState())
    comparison = evaluate(inputs, IntelligenceState(), position=replace(position, setup_thesis=thesis))
    assert baseline.management == comparison.management


@pytest.mark.parametrize("side", [1, -1])
def test_runner_price_discovery_and_monotone_retention(inputs, side):
    _, context, frame = inputs
    aligned = "BULLISH" if side > 0 else "BEARISH"
    context = replace(context, mtf=replace(context.mtf, htf_bias=aligned, primary_bias=aligned,
                                          entry_bias=aligned, timeframes={}))
    settings = TradeManagementSettings()
    state = IntelligenceState()
    def price(r):
        return round(1.1 + side * r * .001, 5)

    position = ManagedTrade("BUY" if side > 0 else "SELL", 1.1, price(-1), price(0), price(2), price(1.55), .04, OPENED)
    for index in range(48):
        quote = price(1.55 + .2 * index)
        position = replace(position, quote=quote)
        ha = (quote - side * .00015, max(quote, quote - side * .00015),
              min(quote, quote - side * .00015), quote)
        bar = replace(frame, ha_candles=(ha, ha), structure=replace(frame.structure, trend=aligned),
                      indicators=replace(frame.indicators, close=quote, atr_ratio=1, macd_hist=side * .0001,
                                         adx_14=30, plus_di_14=20 + side * 10, minus_di_14=20 - side * 10))
        previous = replace(bar, indicators=replace(bar.indicators, close=quote - side * .0002))
        args = (position, context, bar)
        kwargs = dict(minute=20 + index * 5, previous_bar=previous, settings=settings)
        live = evaluate(args, replace(state), **kwargs)
        assert live.management.action != "EXPAND_TARGET"
        report = evaluate(args, state, runner_research="adaptive", **kwargs)
        proposal = report.references["runner_shadow"]
        assert proposal["active"] == (index > 0)
        assert state.runner_bars == index + 1
        assert evaluate(args, state, **kwargs).references["runner_shadow"]["confirmations"] == index + 1
        decision = report.management
        if decision.stop or decision.target:
            assert PortfolioRiskManager.validate_management(
                direction=position.direction, quote=quote, current_stop=position.current_sl,
                current_target=position.target, position_volume=.04, spec=SPEC, proposed_stop=decision.stop,
                proposed_target=decision.target, entry_price=position.entry) is None
        if decision.target:
            assert proposal["objective_type"] == "Projected"
            assert side * (decision.target - position.target) > 0
            state.last_extension_bar = report.bar
            state.target_extensions += 1
        position = replace(position, current_sl=decision.stop or position.current_sl,
                           target=decision.target or position.target)
    assert state.target_extensions > 10
    assert side * (position.current_sl - position.entry) > .009
    for ratio, change in ((3, .0002), (1, -.00003)):
        altered = replace(bar, indicators=replace(bar.indicators, atr_ratio=ratio,
                          close=previous.indicators.close + side * change))
        check = evaluate((position, context, altered), replace(state), settings=settings,
                         previous_bar=previous, minute=260, runner_research="adaptive")
        assert not check.references["runner_shadow"]["active"]
        assert check.management.action not in {"EXPAND_TARGET", "REVERSAL"}


@pytest.mark.parametrize("side", (1, -1))
def test_gold_runner_respects_spread_costs_and_protection(inputs, side):
    _, context, frame = inputs
    spec = SymbolSpec("XAUUSD", "XAUUSD", 2, .01, .01, 1, 100, .01, 100, .01, 10, 20, 4)
    bias = "BULLISH" if side > 0 else "BEARISH"
    context = replace(context, mtf=replace(context.mtf, htf_bias=bias, primary_bias=bias,
                                          entry_bias=bias, timeframes={}))
    entry = 2500.
    quote = entry + side * 90
    position = ManagedTrade("BUY" if side > 0 else "SELL", entry, entry - side * 10, entry + side * 60,
                            quote + side * 2, quote, .1, OPENED, cost_distance=.25)
    ha = (quote - side, max(quote, quote - side), min(quote, quote - side), quote)
    bar = replace(frame, ha_candles=(ha, ha), structure=replace(frame.structure, trend=bias),
                  indicators=replace(frame.indicators, close=quote, atr_ratio=1.2, atr_14=2, macd_hist=side,
                                     adx_14=35, plus_di_14=20 + side * 10, minus_di_14=20 - side * 10))
    previous = replace(bar, indicators=replace(bar.indicators, close=quote - side * 2))
    state = IntelligenceState()
    def assess(minute, spread_ok, trade=position):
        now = OPENED + timedelta(minutes=minute)
        return TradeManagementIntelligenceEngine().evaluate(
            TradeManagementSettings(), RISK, state, trade, context, spec, now,
            spread_ok=spread_ok, bar=bar, previous_bar=previous, runner_research="adaptive",
            bar_key=(now - timedelta(minutes=5)).isoformat())
    assess(10, True)
    assert assess(15, False).management.action == "HOLD"
    report = assess(15, True)
    assert report.management.action == "EXPAND_TARGET"
    assert report.references["runner_shadow"]["protected_r"] == pytest.approx(5.975)
    assert 7.9 < side * (report.management.stop - entry) / 10 < 8
    shock = assess(15, True, replace(position, quote=quote - side * 2.1))
    assert not shock.references["runner_shadow"]["active"]
    assert shock.management.action not in {"EXPAND_TARGET", "REVERSAL"}
    assert assess(15, True, replace(position, target=quote + side * .05)).management.action == "HOLD"
    assert assess(15, True, replace(position, quote=position.current_sl)).management.action == "HOLD"
