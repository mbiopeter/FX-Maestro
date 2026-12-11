from dataclasses import replace
from types import SimpleNamespace

import pandas as pd
import pytest

from fx_trading_platform.config.settings import RiskSettings, TradeManagementSettings
from fx_trading_platform.fundamental_analysis.fundamental_engine import InstrumentFundamentalContext
from fx_trading_platform.mt5.models import SymbolSpec
from fx_trading_platform.signals.entry_confirmation import confirmed_m5_retest
from fx_trading_platform.signals.signal_engine import _confirmed_objective_clearance
from fx_trading_platform.signals.sl_tp_calculator import SLTPCalculator, reprice_structural_bracket
from fx_trading_platform.strategies.base import StrategyResult
from fx_trading_platform.technical_analysis.mtf_analyzer import MultiTimeframeAnalyzer

SPEC = SymbolSpec("EURUSD", "EURUSD", 5, .00001, .00001, 1, 100000, .01, 100, .01, 0, 1, 4)


def test_monitoring_controls_default_on_and_old_r_settings_are_ignored():
    model = TradeManagementSettings.model_validate({"target_rr": 9, "activation_r": 8, "expansion_max_r": 2})
    assert all(value for value in model.model_dump().values() if isinstance(value, bool))
    assert RiskSettings().partial_tp_enabled
    assert not {"target_rr", "activation_r", "expansion_max_r"}.intersection(model.model_dump())
    assert not TradeManagementSettings(adaptive_management_enabled=False).adaptive_management_enabled


@pytest.mark.parametrize("side", [1, -1])
def test_bracket_prices_are_chosen_from_structure_and_reward_floor_only_filters(side):
    bars = pd.DataFrame({"open": [1.1]*30, "close": [1.1]*30, "low": [1.0998]*30, "high": [1.1002]*30})
    mtf = MultiTimeframeAnalyzer().analyze_all("EURUSD", {"H1": bars})
    ref = mtf.timeframes["H1"]
    direction = "BUY" if side > 0 else "SELL"
    stop_level, target_level = 1.1 - side * .001, 1.1 + side * .0024
    structure = replace(ref.structure, swings=[], last_swing_low=min(stop_level, target_level),
                        last_swing_high=max(stop_level, target_level))
    ref = replace(ref, structure=structure)
    mtf = replace(mtf, timeframes={"H1": ref})
    signal = StrategyResult("trend_following", direction, None, stop_level, None,
                            1.1 + side * .01, None, "H1", .9)
    calculator = SLTPCalculator()
    plan = calculator.calculate(direction, 1.1, signal, mtf, SPEC, min_risk_reward=1.5)
    rejected = calculator.calculate(direction, 1.1, signal, mtf, SPEC, min_risk_reward=3)
    assert plan.valid and not rejected.valid
    assert (plan.sl_price, plan.tp1_price) == (rejected.sl_price, rejected.tp1_price)
    assert side * (plan.sl_price - stop_level) < 0
    assert 0 < side * (target_level - plan.tp1_price) < .0001
    assert plan.tp2_price is None


@pytest.mark.parametrize("side", [1, -1])
def test_price_discovery_combines_strength_and_applies_floor_without_moving_stop(side):
    bars = pd.DataFrame({"open": [1.1]*30, "close": [1.1]*30, "low": [1.0998]*30, "high": [1.1002]*30})
    mtf = MultiTimeframeAnalyzer().analyze_all("EURUSD", {"H1": bars, "H4": bars, "D1": bars})
    outlook = "BULLISH" if side > 0 else "BEARISH"
    for timeframe, frame in mtf.timeframes.items():
        mtf.timeframes[timeframe] = replace(
            frame, indicators=replace(frame.indicators, trend_direction=outlook, atr_14=.001,
                                      macd_hist=0, adx_14=35),
            structure=replace(frame.structure, trend=outlook, swings=[], last_swing_high=1.1002, last_swing_low=1.0998),
        )
    mtf = replace(mtf, htf_bias=outlook)
    entry = 1.1 + side * .0008
    stop = 1.1 + side * .0001
    direction = "BUY" if side > 0 else "SELL"
    strategy = StrategyResult("breakout_retest", direction, None, stop, stop, None, None, "H1", .9)
    aligned = InstrumentFundamentalContext("EURUSD", outlook, side * .1, True, "", 1)
    opposing = replace(aligned, outlook="BEARISH" if side > 0 else "BULLISH", bias_score=-side * .64)
    calculator = SLTPCalculator()

    def plan(fundamentals, **overrides):
        return calculator.calculate(direction, entry, strategy, mtf, SPEC, **{
            "fundamentals": fundamentals, "discovery_bid": entry, **overrides,
        })

    strong, weak = plan(aligned), plan(opposing)
    assert strong.valid and strong.target_basis == "Price-discovery market strength"
    assert weak.reason == "Price-discovery target offers 1.80R below minimum 2.00"
    assert not weak.valid
    assert strong.sl_price == weak.sl_price
    assert strong.sl_price == pytest.approx(stop)
    assert strong.risk_reward == pytest.approx(2.2, abs=.02)
    assert weak.risk_reward == pytest.approx(1.8, abs=.02)
    assert strong.diagnostics["price_discovery"]["fundamental_strength"] > 0
    assert weak.diagnostics["price_discovery"]["fundamental_strength"] < 0
    assert plan(None).diagnostics["price_discovery"]["projected_rr"] <= 1.8
    assert not plan(aligned, discovery_bid=1.1).valid
    assert not plan(aligned, min_risk_reward=2.5).valid
    assert plan(opposing, min_risk_reward=1.5).valid

    h1 = mtf.timeframes["H1"]
    mtf.timeframes["H1"] = replace(h1, indicators=replace(h1.indicators, adx_14=15, atr_14=.0002))
    capped = plan(aligned)
    assert capped.diagnostics["price_discovery"]["technical_strength"] < strong.diagnostics["price_discovery"]["technical_strength"]
    assert capped.reward_distance <= .0008 + 1e-9
    assert not capped.valid
    mtf.timeframes["H1"] = h1

    # Unbroken H4/D1 levels keep the existing structural target policy.
    higher = mtf.timeframes["H4"]
    field = "last_swing_high" if side > 0 else "last_swing_low"
    mtf.timeframes["H4"] = replace(higher, structure=replace(higher.structure, **{field: entry + side * .002}))
    structural = plan(aligned)
    assert "price_discovery" not in structural.diagnostics
    assert structural.diagnostics["tp1"]["sources"][0]["timeframe"] == "H4"


@pytest.mark.parametrize("side", [1, -1])
def test_replay_preserves_near_target_and_uses_setup_stop_only_when_selected(side):
    bars = pd.DataFrame({"open": [1.1]*30, "close": [1.1]*30, "low": [1.0998]*30, "high": [1.1002]*30})
    mtf = MultiTimeframeAnalyzer().analyze_all("EURUSD", {"H1": bars, "H4": bars, "M15": bars})
    for timeframe, distance in (("H1", .001), ("H4", .003)):
        ref = mtf.timeframes[timeframe]
        stop, target = 1.1 - side * .001, 1.1 + side * distance
        mtf.timeframes[timeframe] = replace(
            ref, structure=replace(ref.structure, swings=[], last_swing_low=min(stop, target),
                                   last_swing_high=max(stop, target)),
        )
    invalidation = 1.1 - side * .0003
    direction = "BUY" if side > 0 else "SELL"
    strategy = StrategyResult("retest", direction, None, invalidation, 1.1 - side * .001,
                              None, None, "M15", .9)

    original = SLTPCalculator().calculate(direction, 1.1, strategy, mtf, SPEC, min_risk_reward=1.5)
    assert not original.valid
    assert original.diagnostics["stop"]["timeframe"] == "M15"
    assert original.diagnostics["tp1"]["sources"][0]["timeframe"] == "H1"
    assert original.diagnostics["tp2"]["sources"][0]["timeframe"] == "H4"
    assert original.diagnostics["tp1"]["rr"] < 1.5 < original.diagnostics["tp2"]["rr"]

    better_entry = 1.1 - side * .0004
    repriced = reprice_structural_bracket(original, side, better_entry, better_entry, SPEC, 1.5)
    assert repriced.valid
    assert repriced.diagnostics["tp1"]["rr"] > original.diagnostics["tp1"]["rr"]
    assert (repriced.sl_price, repriced.tp1_price, repriced.tp2_price) == (
        original.sl_price, original.tp1_price, original.tp2_price,
    )

    setup = SLTPCalculator(setup_stop=True).calculate(direction, 1.1, strategy, mtf, SPEC, min_risk_reward=1.5)
    assert setup.valid and setup.tp1_price == original.tp1_price
    assert side * (invalidation - setup.sl_price) > 0
    assert setup.diagnostics["stop"]["type"] == "setup invalidation with ATR buffer"


def test_m5_retest_requires_a_closed_contiguous_touch_and_hold():
    bars = pd.DataFrame({
        "timestamp": pd.date_range("2026-04-08T10:00:00Z", periods=3, freq="5min"),
        "open": [1.1, 1.0998, 1.1003], "close": [1.0998, 1.1004, 1.1002],
        "low": [1.0997, 1.0997, 1.1],
    })
    mtf = SimpleNamespace(closed_candles={"M5": bars})
    close = bars.timestamp.iloc[-1] + pd.Timedelta(minutes=5)
    retest = confirmed_m5_retest(mtf, "BUY", close, 1.1002)
    assert retest and retest.level == 1.1 and retest.reclaim_bar == bars.timestamp.iloc[1].isoformat()
    assert not confirmed_m5_retest(mtf, "BUY", close - pd.Timedelta(minutes=1), 1.1002)
    assert not confirmed_m5_retest(mtf, "BUY", close, 1.0999)
    assert not confirmed_m5_retest(mtf, "BUY", close + pd.Timedelta(minutes=5), 1.1002)
    bars.loc[2, "low"] = 1.1001
    assert not confirmed_m5_retest(mtf, "BUY", close, 1.1002)


def test_clearance_requires_two_closes_and_keeps_the_next_objective():
    bars = pd.DataFrame({"open": [1.1]*30, "close": [1.1]*30, "low": [1.0998]*30, "high": [1.1002]*30})
    mtf = MultiTimeframeAnalyzer().analyze_all("EURUSD", {"H1": bars, "H4": bars})
    for tf, level in (("H1", 1.101), ("H4", 1.107)):
        ref = mtf.timeframes[tf]
        mtf.timeframes[tf] = replace(ref, structure=replace(ref.structure, swings=[], last_swing_high=level))
    sequence = pd.DataFrame({
        "timestamp": pd.date_range("2026-04-08T10:00:00Z", periods=3, freq="5min"),
        "close": [1.1009, 1.1011, 1.1012],
    })
    mtf = replace(mtf, closed_candles={"M5": sequence})
    strategy = StrategyResult("breakout_retest", "BUY", None, 1.099, 1.099, None, None, "H1", .9)
    now = sequence.timestamp.iloc[-1] + pd.Timedelta(minutes=5)
    plan = SLTPCalculator().calculate("BUY", 1.1012, strategy, mtf, SPEC)
    cleared = _confirmed_objective_clearance(mtf, mtf, "BUY", now, 1.1012, plan)
    assert cleared and cleared.level == 1.101
    assert not _confirmed_objective_clearance(mtf, mtf, "BUY", now, 1.1009, plan)
    sequence.loc[1, "close"] = 1.1009
    assert not _confirmed_objective_clearance(mtf, mtf, "BUY", now, 1.1012, plan)
