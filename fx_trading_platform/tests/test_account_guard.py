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


def test_crash_recovery_requires_tag_and_both_brackets(tmp_path):
    from types import SimpleNamespace

    from fx_trading_platform.application.orchestrator import TradingOrchestrator
    from fx_trading_platform.config.settings import AppSettings
    from fx_trading_platform.tests.mock_mt5 import MockMT5Backend

    broker = MockMT5Backend()
    settings = AppSettings(base_dir=tmp_path)
    orch = TradingOrchestrator(settings, mt5_backend=broker)
    assert orch.mt5_client.connect()
    signal = SimpleNamespace(signal_id="s", opportunity_key="a", mode="DEMO")
    orch.repository.insert_signal(dict(signal_id="s", symbol="EURUSD", broker_symbol="EURUSDm",
                                       direction="BUY", decision="BUY", score=80, confidence=.8,
                                       strategy_name="test", timeframe="H1", reason="test"))
    request = dict(action=1, symbol="EURUSDm", type=0, volume=.1, sl=1.08, tp=1.10,
                   magic=settings.mt5.magic_number, comment="FXAI:recover")
    assert orch.executor._reserve(signal, "recover", request)
    broker.order_send(request)
    restarted = TradingOrchestrator(settings, mt5_backend=broker)
    assert restarted.mt5_client.connect()
    account = restarted.mt5_client.get_account_info()
    broker._positions[-1].sl = 0
    restarted.executor.reconcile_entry(account)
    signal.opportunity_key = "b"
    assert not restarted.executor._reserve(signal, "other", request)
    broker._positions[-1].sl = request["sl"]
    restarted.executor.reconcile_entry(account)
    restarted.executor.reconcile_entry(account)
    assert len(restarted.repository.get_open_trades("DEMO")) == 1
    assert len(broker.sent_requests) == 1
    assert restarted.executor._reserve(signal, "other", request)


def test_legacy_account_evidence_prevents_wrong_first_binding(tmp_path):
    repo = TradingRepository(tmp_path / "db")
    a = AccountInfoData(1, "broker", "USD", 100, 100, 0, 100, 0, 0, 100, 0, True)
    repo.insert_trade(dict(trade_id="old", ticket=1, magic_number=1, symbol="EURUSD",
                           broker_symbol="EURUSD", direction="BUY", volume=.1, entry_price=1.2,
                           sl_price=1.1, tp_price=1.4, strategy_name="test"))
    repo.initialize_position_intelligence("old", {"account_binding": [1, "broker"]}, "2026-01-01")
    assert not repo.bind_ledger("DEMO", replace(a, login=2))
    assert repo.bind_ledger("DEMO", a)
    assert not TradingRepository(tmp_path / "db").bind_ledger("DEMO", replace(a, currency="EUR"))


def test_running_engine_dispatches_info_off_cycle_and_drains_on_stop(tmp_path, monkeypatch):
    from threading import current_thread

    from fx_trading_platform.application.orchestrator import TradingOrchestrator
    from fx_trading_platform.config.settings import AppSettings
    from fx_trading_platform.tests.mock_mt5 import MockMT5Backend

    orch = TradingOrchestrator(AppSettings(base_dir=tmp_path), mt5_backend=MockMT5Backend(),
                               news_http_getter=lambda *_: "", calendar_http_getter=lambda *_: "[]")
    threads = []
    monkeypatch.setattr(orch.notifier, "_deliver", lambda *args: threads.append(current_thread().name))
    assert orch.start(interval_seconds=240)
    try:
        orch.notifier.notify("Signal", "Test")
    finally:
        orch.stop(wait=True)
    assert sum(name.startswith("fx-reports") for name in threads) >= 2
