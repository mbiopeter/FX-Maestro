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
ADAPTIVE = TradeManagementSettings(adaptive_management_enabled=True)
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


def evaluate(inputs, state, *, minute=20, position=None, bar=None, **kwargs):
    initial, context, default_bar = inputs
    now = OPENED + timedelta(minutes=minute)
    return TradeManagementIntelligenceEngine().evaluate(
        ADAPTIVE, RISK, state, position or initial, context, SPEC, now,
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
    stalled = replace(inputs[0], quote=1.1004, current_sl=1.099)
    bar = replace(inputs[2], indicators=replace(inputs[2].indicators, close=1.1004))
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


def test_replay_applies_trailing_stop_only_after_closed_evidence(monkeypatch):
    from fx_trading_platform.backtesting.backtest_engine import BacktestConfig, BacktestEngine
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

    def scripted_signal(self, definition, snapshot, *args, **kwargs):
        decision = SignalDecision.BUY if snapshot.tick.time == OPENED else SignalDecision.WAIT
        thesis = {"strategy": "trend_following", "timeframe": "H1", "level": 1.0998, "expectation": "Swing holds"}
        return UnifiedSignal("graded", "EURUSD", "EURUSD", "BUY", decision, 85, .85, "trend_following",
                             1.10012, 1.09912, 1.10237, None, 2.25, "H1", {}, {"position_thesis": thesis}, "Test setup",
                             "DEMO", snapshot.tick.time.isoformat())

    analyze = MultiTimeframeAnalyzer.analyze_timeframe

    def confirmed_structure(self, timeframe, frame):
        report = analyze(self, timeframe, frame)
        if timeframe == "M5" and pd.Timestamp(frame.timestamp.iloc[-1]) >= OPENED:
            swing = SwingPoint(20, OPENED.isoformat(), 1.1007, "LOW", "HL")
            return replace(report, indicators=replace(report.indicators, atr_14=.0002),
                           structure=replace(report.structure, swings=[swing]))
        return report

    monkeypatch.setattr(SignalEngine, "evaluate", scripted_signal)
    monkeypatch.setattr(MultiTimeframeAnalyzer, "analyze_timeframe", confirmed_structure)
    settings = AppSettings(sessions=SessionSettings(enforce_sessions=False), trade_management=TradeManagementSettings(
        adaptive_management_enabled=True, breakeven_enabled=False, reversal_enabled=False,
    ))
    backtest = BacktestEngine(settings=settings, load_saved_settings=False)
    result = backtest.run(frames, get_instrument_definition("EURUSD"), SPEC,
                          BacktestConfig(warmup_bars=30, slippage_points=1))
    trade, = result.trades
    trail, = [event for event in trade.management_history if event.get("decision", {}).get("action") == "TRAIL_STOP"]
    assert pd.Timestamp(trail["at"]) == OPENED + timedelta(minutes=5)
    assert trade.exit_reason == "SL" and trade.exit_price == 1.10059
    assert trade.sl_price == 1.09912 and trade.commission < 0
    comparison, = result.thesis_comparisons
    assert comparison["Comparison"] == "Tightened stop exit"
    assert comparison["24h original bracket outcome"] == "Original target first"
    assert comparison["Hold minus exit (account currency)"] > 0
