from dataclasses import replace
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from fx_trading_platform.config.settings import RiskSettings, SessionSettings
from fx_trading_platform.database.repository import TradingRepository, account_database_path
from fx_trading_platform.mt5.models import AccountInfoData
from fx_trading_platform.risk_management.risk_manager import PortfolioRiskManager


NOW = datetime.now(timezone.utc)
ACCOUNT = AccountInfoData(1, "broker", "USD", 1000, 1000, 0, 1000, 0, 0, 100, 0, True)


class History:
    def __init__(self):
        self.deals = []
        self.account = ACCOUNT

    def add(self, kind, profit, fee=0):
        self.deals.append(SimpleNamespace(time=NOW, ticket=len(self.deals)+1, type=kind, profit=profit,
                                          commission=0., swap=0., fee=fee))

    def get_history_deals(self, *args, strict):
        assert strict
        return list(self.deals)

    def get_account_info(self):
        return self.account


def manager(path, history):
    account = history.account
    mode = "LIVE" if account.is_real else "DEMO"
    repo = TradingRepository(account_database_path(path, mode, account))
    return PortfolioRiskManager(RiskSettings(max_drawdown_pct=20), SessionSettings(), repo, 1, history)


def test_withdrawal_releases_verified_legacy_lock_then_restart(tmp_path):
    history = History()
    history.add(2, 1000)
    history.add(2, -888)
    history.account = replace(ACCOUNT, equity=112, balance=112)
    guard = manager(tmp_path / "ledger", history)
    assert guard._repo.bind_ledger("DEMO", ACCOUNT)
    with guard._repo.connection() as conn:
        conn.execute("UPDATE account_guard SET peak=1000,baseline=1000,day=?,drawdown_locked=1,daily_locked=1",
                     (NOW.date().isoformat(),))
    assert guard.update_equity_baselines(history.account, NOW) == (0, 0)
    assert not guard.daily_locked and not guard.drawdown_locked
    history.add(1, -22, fee=-1)
    history.account = replace(ACCOUNT, balance=89, equity=89)
    restarted = manager(tmp_path / "ledger", history)
    assert restarted.update_equity_baselines(history.account, NOW)[1] == pytest.approx(2300 / 112)
    assert restarted.drawdown_locked


@pytest.mark.parametrize("floating", [True, False])
def test_deposit_preserves_loss_and_genuine_lock(tmp_path, floating):
    history = History()
    history.add(2, 1000)
    guard = manager(tmp_path / "ledger", history)
    guard.update_equity_baselines(ACCOUNT, NOW)
    if not floating:
        history.add(0, -220)
    balance = 1000 if floating else 780
    history.account = replace(ACCOUNT, balance=balance, equity=780)
    assert guard.update_equity_baselines(history.account, NOW)[1] == 22
    history.add(2, 9000)
    history.account = replace(ACCOUNT, balance=balance+9000, equity=9780)
    guard = manager(tmp_path / "ledger", history)
    assert guard.update_equity_baselines(history.account, NOW)[1] == 22
    assert guard.drawdown_locked


@pytest.mark.parametrize("change", [dict(login=2), dict(server="other"), dict(currency="EUR"), dict(trade_mode=2)])
def test_switch_and_restore(tmp_path, change):
    history = History()
    original = replace(ACCOUNT, equity=750)
    history.account = original
    path = tmp_path / "ledger"
    guard = manager(path, history)
    guard.update_equity_baselines(original, NOW)
    assert guard.drawdown_locked
    history.account = replace(ACCOUNT, **change)
    other = manager(path, history)
    assert other.update_equity_baselines(history.account, NOW) == (0, 0)
    history.account = ACCOUNT
    restored = manager(path, history)
    restored.update_equity_baselines(ACCOUNT, NOW)
    assert restored.drawdown_locked


def test_incomplete_history_preserves_checkpoint(tmp_path):
    history = History()
    history.add(2, 1000)
    guard = manager(tmp_path / "ledger", history)
    guard.update_equity_baselines(ACCOUNT, NOW)
    history.deals.clear()
    guard.update_equity_baselines(ACCOUNT, NOW)
    assert guard.history_error
    with guard._repo.connection() as conn:
        assert conn.execute("SELECT deal_count FROM drawdown_checkpoint").fetchone()[0] == 1


def test_duplicate_and_conflicting_tickets(tmp_path):
    history = History()
    history.add(2, 1000)
    history.deals *= 2
    guard = manager(tmp_path / "ledger", history)
    assert guard.update_equity_baselines(ACCOUNT, NOW) == (0, 0)
    assert not guard.history_error
    history.deals.append(SimpleNamespace(**{**vars(history.deals[0]), "profit": 50}))
    guard.update_equity_baselines(ACCOUNT, NOW)
    assert "Conflicting" in guard.history_error


@pytest.mark.parametrize("pct", [.01, .03])
def test_withdrawal_with_small_floating_deficit(tmp_path, pct):
    history = History()
    history.add(2, 1000)
    history.add(2, -888)
    history.account = replace(ACCOUNT, balance=112, equity=112*(1-pct/100))
    guard = manager(tmp_path / "ledger", history)
    assert guard._repo.bind_ledger("DEMO", ACCOUNT)
    with guard._repo.connection() as conn:
        conn.execute("UPDATE account_guard SET peak=1000,baseline=1000,day=?,drawdown_locked=1",
                     (NOW.date().isoformat(),))
    assert guard.update_equity_baselines(history.account, NOW)[1] == pytest.approx(pct)
    assert not guard.drawdown_locked


def test_recovered_equity_keeps_original_activation(tmp_path):
    history = History()
    history.add(2, 1000)
    history.account = replace(ACCOUNT, equity=750)
    path = tmp_path / "ledger"
    guard = manager(path, history)
    guard.update_equity_baselines(history.account, NOW)
    history.account = ACCOUNT
    restored = manager(path, history)
    restored.update_equity_baselines(ACCOUNT, NOW)
    assert restored.drawdown_locked and restored.breach == guard.breach
    assert "25.00%" in restored.breach


def test_mixed_history_bracketed_withdrawal(tmp_path):
    from datetime import timedelta
    history = History()
    history.add(2, 1000)
    history.add(1, 105, fee=-5)
    history.add(2, -900)
    moment = NOW.replace(hour=12)
    for n, deal in enumerate(history.deals):
        deal.time = moment + timedelta(seconds=n*2)
    history.account = replace(ACCOUNT, balance=200, equity=200)
    guard = manager(tmp_path / "ledger", history)
    assert guard._repo.bind_ledger("DEMO", ACCOUNT)
    with guard._repo.connection() as conn:
        conn.execute("UPDATE account_guard SET peak=1100,baseline=1000,day=?,drawdown_locked=1",
                     (NOW.date().isoformat(),))
        for seconds, balance in ((3, 1100), (5, 200)):
            conn.execute("""INSERT INTO account_snapshots
                         (balance,equity,margin,free_margin,margin_level,floating_pl,captured_at)
                         VALUES(?,?,0,?,0,0,?)""",
                         (balance, balance, balance, (moment+timedelta(seconds=seconds)).isoformat()))
    assert guard.update_equity_baselines(history.account, moment + timedelta(seconds=6)) == (0, 0)
    assert not guard.drawdown_locked
    assert guard.settlements["net_realized"] == 100 and guard.settlements["net_external"] == 100
    history.add(5, 15)
    guard.update_equity_baselines(history.account, moment + timedelta(seconds=7))
    assert guard.history_error and guard.settlements is None
