from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from fx_trading_platform.config.settings import RiskSettings, SessionSettings
from fx_trading_platform.database.repository import TradingRepository
from fx_trading_platform.mt5.models import AccountInfoData
from fx_trading_platform.risk_management.risk_manager import PortfolioRiskManager


def test_restart_and_account_change(tmp_path):
    def restart():
        return PortfolioRiskManager(RiskSettings(), SessionSettings(), TradingRepository(tmp_path / "db"), 1)

    now = datetime.now(timezone.utc)
    a = AccountInfoData(1, "broker", "USD", 100, 100, 0, 100, 0, 0, 100, 0, True)
    restart().update_equity_baselines(a, now)
    assert restart().update_equity_baselines(replace(a, balance=91, equity=91), now) == (9, 9)
    guard = restart()
    guard.update_equity_baselines(a, now)
    assert guard.daily_locked and guard.drawdown_locked
    guard.update_equity_baselines(a, now + timedelta(days=1))
    assert not guard.daily_locked and guard.drawdown_locked
    with pytest.raises(ValueError, match="another broker"):
        restart().update_equity_baselines(replace(a, server="other"), now)
