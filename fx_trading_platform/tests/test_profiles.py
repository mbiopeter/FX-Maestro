from dataclasses import replace

import pytest

from fx_trading_platform.config.settings import RiskSettings
from fx_trading_platform.risk_management.profiles import PROFILES, propose
from fx_trading_platform.tests.test_cash_flow_drawdown import ACCOUNT


@pytest.mark.parametrize("capital", [5, 10, 20, 50, 100, 500, 1000, 100000])
@pytest.mark.parametrize("profile", PROFILES)
def test_profile(capital, profile):
    account = replace(ACCOUNT, balance=capital, equity=capital, margin_free=capital)
    current = RiskSettings(fixed_lot_size=.5)
    result = propose(account, profile, current)
    assert result.fixed_lot_size == 0 and current.fixed_lot_size == .5
    assert result.risk_per_trade_pct <= result.max_aggregate_open_risk_pct
    assert capital >= 100 or result.max_simultaneous_positions == 1
    with pytest.raises(ValueError):
        propose(replace(account, margin_free=0), profile, current)
