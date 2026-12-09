import pytest
from pydantic import ValidationError

from fx_trading_platform.config.settings import RiskSettings, TradeManagementSettings
from fx_trading_platform.mt5.models import SymbolSpec
from fx_trading_platform.signals.sl_tp_calculator import graded_target, target_price


@pytest.mark.parametrize(("score", "grade", "ratio"), [
    (79.99, "WEAK", 1.5), (80.0, "MEDIUM", 2.25), (89.99, "MEDIUM", 2.25), (90.0, "STRONG", 3.0),
])
def test_default_grades(score, grade, ratio):
    settings = TradeManagementSettings()
    assert RiskSettings().min_risk_reward == 1.5
    assert graded_target(score, settings.target_rr, settings.max_target_rr) == (grade, ratio)


def test_broker_tick_rounding_stays_inside_maximum():
    spec = SymbolSpec("EURUSD", "EURUSD", 5, .00001, .00001, 1, 100000, .01, 100, .01, 0, 1, 4)
    assert target_price("BUY", 1.1, 1.09999, 2.25, spec, maximum=2.25) == 1.10002
    assert target_price("SELL", 1.1, 1.10001, 2.25, spec, maximum=2.25) == 1.09998
    with pytest.raises(ValidationError):
        TradeManagementSettings(target_rr=3, max_target_rr=2)
