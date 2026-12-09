import sqlite3
from datetime import datetime, timezone

from fx_trading_platform.backtesting.backtest_engine import BacktestEngine, BacktestResult
from fx_trading_platform.database.repository import TradingRepository
from fx_trading_platform.database.schema import SCHEMA_SQL


def test_financial_migration_preserves_existing_configuration(tmp_path):
    path = tmp_path / "legacy.db"
    with sqlite3.connect(path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.execute("INSERT INTO schema_migrations (version) VALUES (1)")
        conn.execute("INSERT INTO bot_configuration (key, value_json) VALUES ('sentinel', '42')")
    repo = TradingRepository(path)
    TradingRepository(path)
    assert repo.get_config("sentinel") == 42
    assert repo.get_financial_analysis("unknown") is None
    with repo.connection() as conn:
        assert [row[0] for row in conn.execute("SELECT version FROM schema_migrations ORDER BY version")] == list(range(1, 10))

    at = datetime(2026, 12, 8, tzinfo=timezone.utc)
    metrics = BacktestEngine._compute_metrics("EURUSD", [], [10_000], 10_000)
    replay = BacktestResult(metrics, [], [10_000])
    assert repo.save_replay_research(replay, at, at, {}) == repo.save_replay_research(replay, at, at, {})
    assert repo.get_latest_replay_research() == ("EURUSD", [])
