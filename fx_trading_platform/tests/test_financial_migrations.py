import sqlite3

from fx_trading_platform.database.repository import TradingRepository
from fx_trading_platform.database.schema import SCHEMA_SQL, SCHEMA_VERSION


def test_financial_migration_preserves_existing_configuration(tmp_path):
    path = tmp_path / "legacy.db"
    with sqlite3.connect(path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.execute("INSERT INTO schema_migrations (version) VALUES (1)")
        conn.execute("CREATE TABLE financial_replay_research_runs (report_json TEXT)")
        conn.execute("INSERT INTO financial_replay_research_runs VALUES ('{ }')")
        conn.execute("INSERT INTO bot_configuration (key, value_json) VALUES ('sentinel', '42')")
    repo = TradingRepository(path)
    TradingRepository(path)
    assert repo.get_config("sentinel") == 42
    assert repo.get_financial_analysis("unknown") is None
    with repo.connection() as conn:
        assert [row[0] for row in conn.execute("SELECT version FROM schema_migrations ORDER BY version")] == list(range(1, SCHEMA_VERSION + 1))

        assert conn.execute("SELECT report_json FROM financial_replay_research_runs").fetchone()[0] == "{ }"


def test_fresh_schema_omits_retired_research_tables(tmp_path):
    repo = TradingRepository(tmp_path / "new.db")
    with repo.connection() as conn:
        names = {row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert not names & {
        "financial_replay_research_runs", "financial_configuration_proposals",
        "financial_holdouts", "financial_policy_comparisons",
    }
