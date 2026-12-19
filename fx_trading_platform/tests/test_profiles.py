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


@pytest.mark.parametrize("capital", [5, 10, 20, 50, 100, 500, 1000, 100000])
def test_structural_sizing_across_balances(capital):
    from fx_trading_platform.config.instruments import get_instrument_definition
    from fx_trading_platform.config.settings import SessionSettings
    from fx_trading_platform.mt5.models import SymbolSpec
    from fx_trading_platform.risk_management.risk_manager import PortfolioRiskManager

    account = replace(ACCOUNT, balance=capital, equity=capital, margin_free=capital)
    risk = propose(account, "Balanced", RiskSettings())
    manager = PortfolioRiskManager(risk, SessionSettings(), None, 1)
    spec = SymbolSpec("EURUSD", "EURUSD", 5, .00001, .00001, 1, 100000, .01, 100, .01, 2, 2, 4)
    lots, loss, reason = manager.calculate_position_size(capital, 1.101, 1.099, spec,
                                                        get_instrument_definition("EURUSD"), stressed_per_lot=210.)
    budget = capital*risk.risk_per_trade_pct/100
    if budget < 2.10:
        assert lots == 0 and "minimum" in reason
    else:
        assert lots >= .01 and loss <= budget and lots*210 <= budget


def test_small_account_gross_margin_is_not_cash_at_risk():
    account = replace(ACCOUNT, balance=10, equity=10, margin_free=10)
    risk = propose(account, "Small Account / Aggressive", RiskSettings())
    assert account.equity*risk.max_currency_margin_pct/100 == 8
    assert account.equity*risk.risk_per_trade_pct/100 == .10
    assert account.equity*100/risk.min_margin_level_pct == 4
