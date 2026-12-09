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
