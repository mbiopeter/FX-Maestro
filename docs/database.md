# Database and data management

The default database is `fx_trading_platform/data/trading_platform.db` in a source checkout. Resolve relative storage against BASE_DIR. The Windows package normally uses ProgramData. [Schema](../fx_trading_platform/database/schema.py) defines version 9. [TradingRepository](../fx_trading_platform/database/repository.py) opens parameterized transactions, enables foreign keys, sets busy handling and rolls back on exceptions. Initialization requests WAL and NORMAL synchronous mode on the initializing connection. No schema version alone certifies that every additional base table exists.

## Relationships

Lines show principal foreign keys. A trade imported from broker synchronization can lack a signal. A check or rejected execution can lack a trade. Advisory snapshots and entry intents also correlate by ID at application level.

```mermaid
erDiagram
    SIGNALS |o--o{ TRADES : motivates
    SIGNALS |o--o{ TRADE_EXECUTIONS : checks
    TRADES |o--o{ TRADE_EXECUTIONS : records
    SIGNALS |o--o{ SCREENSHOTS : captures
    TRADES |o--o{ SCREENSHOTS : illustrates
    TRADES ||--o| POSITION_INTELLIGENCE : initializes
    TRADES ||--o{ POSITION_MANAGEMENT_EVENTS : observes
    TRADES ||--o{ POSITION_MANAGEMENT_INTENTS : proposes
    TRADES ||--o{ FINANCIAL_THESIS_EVENTS : tracks
    TRADES ||--o| FINANCIAL_TRADE_REVIEWS : reviews
    FINANCIAL_TRADE_REVIEWS ||--o| FINANCIAL_OUTCOME_AVAILABILITY : dates
    FINANCIAL_ANALYSIS_SNAPSHOTS ||--o| FINANCIAL_SNAPSHOT_AVAILABILITY : dates
```

| Tables or view | Keys, contents and access patterns |
|---|---|
| `schema_migrations`, `bot_configuration` | Applied version markers and saved JSON configuration by key. See [precedence](configuration.md). |
| `market_data` | Unique symbol, timeframe and UTC bar timestamp. OHLC, volume and spread. Indexed recent-window reads and upserts. Forming bars can be stored. Filter by close before analysis. |
| `technical_analysis`, `fundamental_analysis`, `currency_strength` | Symbol/frame, entity and time-oriented analytical history. |
| `news_articles`, `economic_events` | Unique article/event hashes. Publication and schedule indexes. Use observation time when interpreting releases. |
| `signals`, `trades` | Signal ID and evidence JSON, trade ID, globally unique broker ticket, signal link, mode, magic, brackets, volume, metadata and closure amounts. Indexed by signal creation and trade status/mode/open time. |
| `entry_intents`, `trade_executions`, `screenshots` | Mode/opportunity reservation, request and outcome telemetry, audit records and file links. Partial unique index `one_pending_entry` enforces one unresolved entry per mode. |
| `account_guard`, `account_snapshots`, `risk_events`, `system_logs` | Durable identity, equity baselines and locks by mode, timestamped account, risk and operational evidence. No global account key on every legacy record. |
| `position_intelligence`, `position_management_events`, `position_management_intents` | Original entry and mutable assessment, ordered events and durable requests. Unique trade/opportunity plus one pending or uncertain mutation per trade. |
| `financial_analysis_snapshots`, `financial_snapshot_availability`, `financial_thesis_events` | Director documents by signal ID, earliest availability and thesis history by trade. |
| `financial_trade_reviews`, `financial_outcome_availability`, `financial_quantitative_observations` | Review and availability by trade ID. The last object is a view joining closed trades to same-mode decision documents. Repository queries add outcome availability. |
| `strategy_performance`, `financial_model_versions`, `financial_configuration_proposals`, `financial_replay_research_runs` | Summary storage, fitted calibration records, approval evidence and archived replay research. |
| `shadow_setups` | Hypothetical watch states by mode/setup, indexed by mode/symbol/state. Keep separate from broker results. |

Base DDL runs on initialization. Financial and management extensions run under an immediate transaction, followed by idempotent version inserts. Existing files can be upgraded on open. A clean version table cannot substitute for integrity, ownership and data checks.

## Backup and restore

Stop all launchers and writers. Verify broker protection independently. Make a separate private backup of configuration, screenshots, logs and backtest files. The following Python example uses SQLite's online backup API on an existing source database and refuses an existing destination. Adjust both paths to your installation.

```python
import sqlite3
from contextlib import closing
from pathlib import Path

source = Path("fx_trading_platform/data/trading_platform.db").resolve(strict=True)
backup = Path("ledger-backup.db")
with backup.open("xb"):
    pass
with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src:
    with closing(sqlite3.connect(backup)) as dst:
        src.backup(dst)
        if dst.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise RuntimeError("Integrity check failed")
        if dst.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("Foreign key check failed")
```

Store the backup outside the checkout. Preserve WAL and SHM sidecars with any forensic copy. Never copy only the main file while writers run. For restoration keep the current files intact, place the verified backup in a fresh private directory and point DATABASE_PATH at that copy. Use the matching code revision. Inspect identity, open trades, pending intents, receipts and risk locks against broker history before restarting any scheduler. A stale backup can omit a fill or peak and make repeat execution possible.

### Read-only inspection

Run against the intended backup using a read-only SQLite client. Review results locally.

```sql
SELECT max(version) FROM schema_migrations;
SELECT mode, status, count(*) FROM trades GROUP BY mode, status;
SELECT mode, state, count(*) FROM entry_intents GROUP BY mode, state;
SELECT mode, daily_locked, drawdown_locked FROM account_guard;
SELECT symbol, timeframe, count(*), max(timestamp)
FROM market_data GROUP BY symbol, timeframe;
```

[Documentation index](README.md)
