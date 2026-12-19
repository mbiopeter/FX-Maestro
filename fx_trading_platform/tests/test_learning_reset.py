"""Verify the one-time reset against a temporary ledger and a simulated account."""

from contextlib import closing
import json
from pathlib import Path
import runpy
import sqlite3
from types import SimpleNamespace

import pytest

from fx_trading_platform.config.settings import MT5Settings
from fx_trading_platform.database.learning_reset import RESET_KEY, reset_learning
from fx_trading_platform.database.repository import TradingRepository
from fx_trading_platform.mt5 import MT5Client
from fx_trading_platform.tests.mock_mt5 import MockMT5Backend


def ledger(tmp_path):
    repository = TradingRepository(tmp_path / "trading.db")
    backend = MockMT5Backend()
    client = MT5Client(MT5Settings(), backend)
    assert client.connect()
    assert repository.bind_ledger("DEMO", client.get_account_info())
    repository.set_config("preferences", {"theme": "dark"})
    with repository.connection() as conn:
        conn.execute("UPDATE account_guard SET daily_locked=1")
        conn.execute("""
            INSERT INTO trades(trade_id,magic_number,symbol,broker_symbol,direction,volume,entry_price,sl_price,
                               tp_price,status,strategy_name,opened_at,closed_at,profit)
            VALUES('archived',5,'EURUSD','EURUSDm','BUY',0.1,1.1,1.0,1.2,'CLOSED','legacy','2026-03-31','2026-04-01',-1)
        """)
    return repository, backend, client


def test_reset_backup_and_one_time_marker(tmp_path):
    repository, backend, client = ledger(tmp_path)
    backup = tmp_path / "recovery.db"
    stamp, counts = reset_learning(repository.db_path, backup, client)
    assert counts["trades"] == 1
    assert repository.get_trades() == []
    assert repository.get_config("preferences") == {"theme": "dark"}
    state = repository.get_config(RESET_KEY)
    assert state["at"] == stamp and state["loss_streaks"]["DEMO"] == 1
    with repository.connection() as connection:
        assert connection.execute("SELECT daily_locked FROM account_guard").fetchone()[0] == 1
    with closing(sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True)) as restored:
        assert restored.execute("SELECT trade_id FROM trades").fetchall() == [("archived",)]
        assert json.loads(restored.execute("SELECT value_json FROM bot_configuration WHERE key='preferences'").fetchone()[0])
    restarted = TradingRepository(repository.db_path)
    assert restarted.get_config(RESET_KEY) == state
    importer = Path(__file__).resolve().parents[2] / "packaging/windows/import_trade_history.py"
    import_history = runpy.run_path(str(importer))["import_history"]
    assert import_history(backup, restarted.db_path) == (0, 1, None)
    assert restarted.get_trades() == []
    with pytest.raises(RuntimeError, match="already"):
        reset_learning(restarted.db_path, tmp_path / "duplicate.db", client)
    assert not backend.sent_requests


def test_reset_defers_when_pending_order_or_unavailable_order_book(tmp_path, monkeypatch):
    repository, backend, client = ledger(tmp_path)
    backend._orders.append(SimpleNamespace(ticket=156, symbol="EURUSDm", type=2,
                                           price_open=1.1, sl=1.0, tp=1.2))
    with pytest.raises(RuntimeError, match="pending orders"):
        reset_learning(repository.db_path, tmp_path / "pending.db", client)
    assert len(repository.get_trades()) == 1
    monkeypatch.setattr(backend, "orders_get", lambda **_: None)
    with pytest.raises(ConnectionError, match="unavailable"):
        reset_learning(repository.db_path, tmp_path / "unavailable.db", client)
    assert repository.get_config(RESET_KEY) is None


def test_reset_inventory_is_read_only_and_excludes_guards(tmp_path):
    from fx_trading_platform.database.learning_reset import inventory
    repository, _, _ = ledger(tmp_path)
    counts = inventory(repository.db_path)
    assert counts["trades"] == 1 and "market_data" in counts
    assert "account_guard" not in counts and "drawdown_checkpoint" not in counts
    assert len(repository.get_trades()) == 1 and repository.get_config(RESET_KEY) is None


def test_operational_baseline_preserves_guard_and_rejects_incomplete_history(tmp_path):
    from datetime import datetime, timezone
    from fx_trading_platform.database.learning_reset import operational_baseline
    repo, backend, client = ledger(tmp_path)
    account = client.get_account_info()
    now = datetime.now(timezone.utc)
    with repo.connection() as conn:
        with pytest.raises(RuntimeError, match="Missing broker"):
            operational_baseline(conn, client, now)
        backend._deals.append(SimpleNamespace(ticket=998, type=2, profit=account.balance,
                                              position_id=0, time=int(now.timestamp())-1))
        conn.execute("UPDATE account_guard SET day=?", (now.date().isoformat(),))
        baseline = operational_baseline(conn, client, now)
        assert baseline["equity"] == account.equity
        assert conn.execute("SELECT daily_locked FROM account_guard").fetchone()[0] == 1
