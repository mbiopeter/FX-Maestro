from dataclasses import replace

import pandas as pd
import pytest

from fx_trading_platform.config.settings import RiskSettings, TradeManagementSettings
from fx_trading_platform.mt5.models import SymbolSpec
from fx_trading_platform.signals.sl_tp_calculator import SLTPCalculator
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


def test_price_discovery_projects_a_swing_range_and_missing_structure_rejects():
    bars = pd.DataFrame({"open": [1.1]*30, "close": [1.1]*30, "low": [1.0998]*30, "high": [1.1002]*30})
    mtf = MultiTimeframeAnalyzer().analyze_all("EURUSD", {"H1": bars})
    ref = mtf.timeframes["H1"]
    structure = replace(ref.structure, swings=[], last_swing_high=1.101, last_swing_low=1.097)
    ref = replace(ref, structure=structure, liquidity=replace(ref.liquidity, nearest_bsl_target=None),
                  supply_demand=replace(ref.supply_demand, nearest_supply=None))
    signal = StrategyResult("breakout_retest", "BUY", None, 1.1005, 1.1005, None, None, "H1", .9)
    calculator = SLTPCalculator()
    plan = calculator.calculate("BUY", 1.1012, signal, replace(mtf, timeframes={"H1": ref}), SPEC)
    assert plan.valid and plan.target_basis == "H1 measured swing range"
    assert plan.tp1_price == pytest.approx(1.10496)

    missing = replace(ref, structure=replace(structure, last_swing_high=None))
    plan = calculator.calculate("BUY", 1.1012, signal, replace(mtf, timeframes={"H1": missing}), SPEC)
    assert not plan.valid and plan.reason == "No broker-valid structural objective"
