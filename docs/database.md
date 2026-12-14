# Database and data management

The default database is `fx_trading_platform/data/trading_platform.db` in a source checkout. Resolve relative storage against BASE_DIR. The Windows package normally uses ProgramData. [Schema](../fx_trading_platform/database/schema.py) defines version 11. [TradingRepository](../fx_trading_platform/database/repository.py) opens parameterized transactions, enables foreign keys, sets busy handling and rolls back on exceptions. Initialization requests WAL and NORMAL synchronous mode on the initializing connection. Version 11 adds reporting indexes for ledger activity. Existing databases retain archived rows from earlier releases.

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
| `strategy_performance`, `financial_model_versions` | Summary storage and fitted calibration records. |
| `shadow_setups` | Hypothetical watch states by mode/setup, indexed by mode/symbol/state. Keep separate from broker results. |

Base DDL runs on initialization. Financial and management extensions run under an immediate transaction, followed by idempotent version inserts. Existing files can be upgraded on open. A clean version table cannot substitute for integrity, ownership and data checks.

## Backup and restore

Use **Settings → Data Backup & Restore** to move the database between computers. The `.fxbackup` file carries trading and signal history, management records and intents, recorded performance data, historical intelligence, learning records, saved database configuration, and their relationships. It also retains supported archive tables if they exist. The destination applies its own schema migrations.

[See the export and restore controls in the dashboard guide.](dashboard.md#data-backup-and-restore)

1. On the source, enter and confirm a strong passphrase of at least 16 characters, then select **Create backup** and **Download backup**. Save the source fingerprint shown in Settings separately from the file. Keep the passphrase somewhere private.
2. Use the same FX-Maestro release on the destination. For a full migration, start with a fresh database and open the dashboard before connecting it to MT5. The dashboard-only launcher is `python -m fx_trading_platform.main --dashboard`. Use the terminal's configured Python environment, including the Wine environment if applicable.
3. Upload the file under **Restore database**, then enter the saved source fingerprint and passphrase. Select **Validate backup**. The summary counts new, identical, and conflicting records and shows compatibility or integrity issues. Identical records are skipped. Changed rows sharing a primary key or business identifier, such as a broker ticket or market bar, block the import. Use an empty destination if you need to restore a snapshot containing different versions of existing records.
4. Select **Restore validated backup**. FX-Maestro rechecks the destination, creates an encrypted safety backup beside the database in the `backups` folder, then applies all records in one transaction. A failed transaction rolls back. Save the safety backup's source fingerprint if you keep that file. It uses the passphrase entered for this restore. Restore the safety file into a fresh database to recover the exact pre-restore snapshot, subject to the same credential filtering.
5. Configure local credentials and paths on the new machine. Review the broker account, open trades, pending intents, receipts, and risk locks against broker history before starting the engine. For a migration with live positions, stop the old engine and verify broker-side protection before exporting.

The backup includes screenshot records and file references. Copy screenshot image files separately if you want to keep them. Environment files, on-disk logs, broker passwords, API tokens and other authentication secrets are outside the portable backup. FX-Maestro filters credential fields and recognized secret values from database configuration and diagnostics. Broker account binding remains part of the ledger and is needed to reconcile trades and risk locks.

AES-256-GCM authenticates and encrypts the database with a per-file key derived from the passphrase using scrypt. Each source signs backups with its locally generated Ed25519 key. The separately saved fingerprint pins the trusted source's public key on the destination. Only use a fingerprint obtained directly from an installation you trust. A file can travel between Windows, Linux and macOS without the original computer or its signing key. Losing the passphrase prevents recovery. The dashboard accepts files up to 200 MiB, with a 512 MiB unpacked database document limit. [Authenticated encryption](https://cryptography.io/en/stable/hazmat/primitives/aead/) · [Ed25519 signing](https://cryptography.io/en/stable/hazmat/primitives/asymmetric/ed25519/)

### Private SQLite copy for maintenance

For low-level maintenance, stop all launchers and writers. Verify broker protection independently. Keep configuration, screenshots and logs in a separate private copy. The following example uses SQLite's online backup API and refuses an existing destination. Keep this raw database copy private because it has no FX-Maestro encryption or credential filtering.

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
