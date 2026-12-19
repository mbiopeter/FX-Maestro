"""SQLite relational schema, indexes, and migration support."""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_VERSION = 12

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE IF NOT EXISTS shadow_setups (
    mode TEXT NOT NULL, setup TEXT NOT NULL, symbol TEXT NOT NULL, strategy TEXT NOT NULL,
    origin TEXT NOT NULL, regime TEXT, side INTEGER NOT NULL, detected REAL NOT NULL,
    last_tick REAL NOT NULL, state TEXT NOT NULL, anchor REAL NOT NULL, atr REAL NOT NULL,
    stop REAL NOT NULL, target REAL NOT NULL, entry REAL, mfe REAL DEFAULT 0, mae REAL DEFAULT 0,
    gross_r REAL, last_reason TEXT, PRIMARY KEY(mode,setup)
);
CREATE INDEX IF NOT EXISTS shadow_watch ON shadow_setups(mode,symbol,state);

CREATE TABLE IF NOT EXISTS entry_intents (
    mode TEXT NOT NULL, opportunity TEXT NOT NULL, trade_id TEXT UNIQUE NOT NULL,
    signal_id TEXT NOT NULL, request_json TEXT NOT NULL, state TEXT NOT NULL,
    broker_order INTEGER, broker_deal INTEGER, details TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(mode, opportunity)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_pending_entry ON entry_intents(mode)
    WHERE state IN ('SENDING','UNCERTAIN','UNPROTECTED');

CREATE TABLE IF NOT EXISTS account_guard (
    mode TEXT PRIMARY KEY, server TEXT NOT NULL, login INTEGER NOT NULL,
    currency TEXT NOT NULL, trade_mode INTEGER NOT NULL,
    day TEXT NOT NULL, baseline REAL NOT NULL, peak REAL NOT NULL,
    daily_locked INTEGER NOT NULL, drawdown_locked INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS drawdown_checkpoint (
    mode TEXT PRIMARY KEY REFERENCES account_guard(mode),
    deal_count INTEGER NOT NULL, digest TEXT NOT NULL, capital REAL NOT NULL,
    peak_basis REAL NOT NULL, day_basis REAL NOT NULL,
    daily_pct REAL NOT NULL, total_pct REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS market_data (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    open REAL NOT NULL,
    high REAL NOT NULL,
    low REAL NOT NULL,
    close REAL NOT NULL,
    tick_volume INTEGER NOT NULL DEFAULT 0,
    spread INTEGER NOT NULL DEFAULT 0,
    real_volume INTEGER NOT NULL DEFAULT 0,
    UNIQUE(symbol, timeframe, timestamp)
);
CREATE INDEX IF NOT EXISTS idx_market_data_lookup
    ON market_data(symbol, timeframe, timestamp DESC);

CREATE TABLE IF NOT EXISTS technical_analysis (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    market_condition TEXT NOT NULL,
    trend_direction TEXT NOT NULL,
    trend_strength REAL NOT NULL,
    ema_20 REAL,
    ema_50 REAL,
    ema_100 REAL,
    ema_200 REAL,
    atr REAL,
    rsi REAL,
    adx REAL,
    macd REAL,
    macd_signal REAL,
    structure_json TEXT NOT NULL DEFAULT '{}',
    liquidity_json TEXT NOT NULL DEFAULT '{}',
    zones_json TEXT NOT NULL DEFAULT '{}',
    smc_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE INDEX IF NOT EXISTS idx_ta_symbol_tf
    ON technical_analysis(symbol, timeframe, created_at DESC);

CREATE TABLE IF NOT EXISTS fundamental_analysis (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity TEXT NOT NULL,
    asset_type TEXT NOT NULL,
    outlook TEXT NOT NULL,
    bias_score REAL NOT NULL,
    summary TEXT NOT NULL,
    drivers_json TEXT NOT NULL DEFAULT '{}',
    analyzed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE INDEX IF NOT EXISTS idx_fa_entity_time
    ON fundamental_analysis(entity, analyzed_at DESC);

CREATE TABLE IF NOT EXISTS news_articles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    article_hash TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    source TEXT NOT NULL,
    source_credibility REAL NOT NULL,
    published_at TEXT NOT NULL,
    fetched_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    url TEXT,
    summary TEXT,
    currencies_json TEXT NOT NULL DEFAULT '[]',
    instruments_json TEXT NOT NULL DEFAULT '[]',
    importance TEXT NOT NULL,
    expected_impact TEXT NOT NULL,
    sentiment TEXT NOT NULL,
    is_confirmed INTEGER NOT NULL DEFAULT 1,
    raw_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_news_published
    ON news_articles(published_at DESC);

CREATE TABLE IF NOT EXISTS economic_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_hash TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    country TEXT,
    currency TEXT NOT NULL,
    scheduled_at TEXT NOT NULL,
    importance TEXT NOT NULL,
    actual TEXT,
    forecast TEXT,
    previous TEXT,
    source TEXT NOT NULL,
    impact_direction TEXT NOT NULL DEFAULT 'NEUTRAL',
    status TEXT NOT NULL DEFAULT 'SCHEDULED',
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE INDEX IF NOT EXISTS idx_econ_scheduled
    ON economic_events(scheduled_at ASC, currency);

CREATE TABLE IF NOT EXISTS currency_strength (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    currency TEXT NOT NULL,
    technical_score REAL NOT NULL,
    fundamental_score REAL NOT NULL,
    combined_score REAL NOT NULL,
    rank INTEGER NOT NULL,
    momentum_delta REAL NOT NULL DEFAULT 0.0,
    details_json TEXT NOT NULL DEFAULT '{}',
    calculated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE INDEX IF NOT EXISTS idx_cs_time
    ON currency_strength(calculated_at DESC, currency);

CREATE TABLE IF NOT EXISTS signals (
    signal_id TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    broker_symbol TEXT NOT NULL,
    direction TEXT NOT NULL,
    decision TEXT NOT NULL,
    score REAL NOT NULL,
    confidence REAL NOT NULL,
    strategy_name TEXT NOT NULL,
    entry_price REAL,
    sl_price REAL,
    tp1_price REAL,
    tp2_price REAL,
    risk_reward REAL,
    timeframe TEXT NOT NULL,
    evidence_json TEXT NOT NULL DEFAULT '{}',
    reason TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'DEMO',
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE INDEX IF NOT EXISTS idx_signals_created
    ON signals(created_at DESC, symbol, decision);

CREATE TABLE IF NOT EXISTS trades (
    trade_id TEXT PRIMARY KEY,
    signal_id TEXT REFERENCES signals(signal_id),
    ticket INTEGER UNIQUE,
    magic_number INTEGER NOT NULL,
    symbol TEXT NOT NULL,
    broker_symbol TEXT NOT NULL,
    direction TEXT NOT NULL,
    volume REAL NOT NULL,
    entry_price REAL NOT NULL,
    sl_price REAL NOT NULL,
    tp_price REAL NOT NULL,
    tp2_price REAL,
    current_price REAL,
    open_risk_amount REAL NOT NULL DEFAULT 0.0,
    open_risk_pct REAL NOT NULL DEFAULT 0.0,
    status TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'DEMO',
    strategy_name TEXT NOT NULL,
    opened_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    closed_at TEXT,
    close_price REAL,
    profit REAL NOT NULL DEFAULT 0.0,
    commission REAL NOT NULL DEFAULT 0.0,
    swap REAL NOT NULL DEFAULT 0.0,
    r_multiple REAL,
    close_reason TEXT,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_trades_status_mode
    ON trades(status, mode, opened_at DESC);

CREATE TABLE IF NOT EXISTS trade_executions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trade_id TEXT REFERENCES trades(trade_id),
    signal_id TEXT REFERENCES signals(signal_id),
    ticket INTEGER,
    order_id INTEGER,
    deal_id INTEGER,
    action_type TEXT NOT NULL,
    symbol TEXT NOT NULL,
    direction TEXT NOT NULL,
    requested_volume REAL NOT NULL,
    filled_volume REAL NOT NULL DEFAULT 0.0,
    requested_price REAL,
    executed_price REAL,
    sl_price REAL,
    tp_price REAL,
    slippage_points REAL NOT NULL DEFAULT 0.0,
    retcode INTEGER NOT NULL,
    comment TEXT,
    status TEXT NOT NULL,
    executed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    raw_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_exec_trade
    ON trade_executions(trade_id, executed_at DESC);

CREATE TABLE IF NOT EXISTS screenshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    signal_id TEXT REFERENCES signals(signal_id),
    trade_id TEXT REFERENCES trades(trade_id),
    symbol TEXT NOT NULL,
    stage TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    file_path TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    metadata_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_screenshots_links
    ON screenshots(signal_id, trade_id, created_at DESC);

CREATE TABLE IF NOT EXISTS account_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    balance REAL NOT NULL,
    equity REAL NOT NULL,
    margin REAL NOT NULL,
    free_margin REAL NOT NULL,
    margin_level REAL NOT NULL,
    floating_pl REAL NOT NULL,
    daily_realized_pl REAL NOT NULL DEFAULT 0.0,
    daily_drawdown_pct REAL NOT NULL DEFAULT 0.0,
    max_drawdown_pct REAL NOT NULL DEFAULT 0.0,
    open_positions_count INTEGER NOT NULL DEFAULT 0,
    mode TEXT NOT NULL DEFAULT 'DEMO',
    captured_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE INDEX IF NOT EXISTS idx_snapshots_time
    ON account_snapshots(captured_at DESC);

CREATE TABLE IF NOT EXISTS risk_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL,
    severity TEXT NOT NULL,
    symbol TEXT,
    message TEXT NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}',
    action_taken TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE INDEX IF NOT EXISTS idx_risk_events_time
    ON risk_events(created_at DESC);

CREATE TABLE IF NOT EXISTS strategy_performance (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    strategy_name TEXT NOT NULL,
    symbol TEXT NOT NULL,
    mode TEXT NOT NULL,
    total_trades INTEGER NOT NULL DEFAULT 0,
    winning_trades INTEGER NOT NULL DEFAULT 0,
    losing_trades INTEGER NOT NULL DEFAULT 0,
    win_rate REAL NOT NULL DEFAULT 0.0,
    profit_factor REAL NOT NULL DEFAULT 0.0,
    net_profit REAL NOT NULL DEFAULT 0.0,
    expectancy REAL NOT NULL DEFAULT 0.0,
    avg_r_multiple REAL NOT NULL DEFAULT 0.0,
    max_drawdown_pct REAL NOT NULL DEFAULT 0.0,
    sharpe_ratio REAL NOT NULL DEFAULT 0.0,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    UNIQUE(strategy_name, symbol, mode)
);

CREATE TABLE IF NOT EXISTS system_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    level TEXT NOT NULL,
    module TEXT NOT NULL,
    message TEXT NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE INDEX IF NOT EXISTS idx_system_logs_time
    ON system_logs(created_at DESC, level);

CREATE TABLE IF NOT EXISTS bot_configuration (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_by TEXT NOT NULL DEFAULT 'system'
);
"""

INTELLIGENCE_MIGRATION = """
CREATE TABLE IF NOT EXISTS financial_analysis_snapshots (
    signal_id TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    mode TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    document_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_financial_analysis_time
    ON financial_analysis_snapshots(mode, symbol, observed_at DESC);
"""

RESEARCH_MIGRATION = """
CREATE TABLE IF NOT EXISTS financial_model_versions (
    model_id TEXT PRIMARY KEY,
    mode TEXT NOT NULL,
    fitted_as_of TEXT NOT NULL,
    report_json TEXT NOT NULL
);
CREATE VIEW IF NOT EXISTS financial_quantitative_observations AS
SELECT t.trade_id, t.symbol, t.strategy_name,
       t.mode, a.observed_at AS decision_at, t.closed_at AS outcome_at,
       json_extract(a.document_json, '$.score') AS score,
       json_extract(a.document_json, '$.regime.primary') AS regime,
       json_extract(a.document_json, '$.macro.outlook') AS fundamentals,
       t.profit + coalesce(t.commission, 0) + coalesce(t.swap, 0) AS net_pnl,
       t.r_multiple AS realized_r
FROM trades t JOIN financial_analysis_snapshots a ON a.signal_id = t.signal_id AND a.mode = t.mode
WHERE t.status = 'CLOSED' AND t.closed_at IS NOT NULL;
"""

THESIS_MIGRATION = """
CREATE TABLE IF NOT EXISTS financial_thesis_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trade_id TEXT NOT NULL REFERENCES trades(trade_id),
    observed_at TEXT NOT NULL,
    state TEXT NOT NULL,
    thesis_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_financial_thesis_trade ON financial_thesis_events(trade_id, id DESC);
"""

REVIEW_MIGRATION = """
CREATE TABLE IF NOT EXISTS financial_trade_reviews (
    trade_id TEXT PRIMARY KEY REFERENCES trades(trade_id),
    mode TEXT NOT NULL,
    closed_at TEXT NOT NULL,
    review_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_financial_reviews_mode ON financial_trade_reviews(mode, closed_at DESC);
"""

AVAILABILITY_MIGRATION = """
CREATE TABLE IF NOT EXISTS financial_snapshot_availability (
    signal_id TEXT PRIMARY KEY REFERENCES financial_analysis_snapshots(signal_id),
    available_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS financial_outcome_availability (
    trade_id TEXT PRIMARY KEY REFERENCES financial_trade_reviews(trade_id),
    available_at TEXT NOT NULL
);
"""

POSITION_INTELLIGENCE_MIGRATION = """
CREATE TABLE IF NOT EXISTS position_intelligence (
    trade_id TEXT PRIMARY KEY REFERENCES trades(trade_id),
    entry_json TEXT NOT NULL,
    state_json TEXT NOT NULL DEFAULT '{}',
    assessment_json TEXT NOT NULL DEFAULT '{}',
    observed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS position_management_events (
    id INTEGER PRIMARY KEY,
    trade_id TEXT NOT NULL REFERENCES trades(trade_id),
    observed_at TEXT NOT NULL,
    state TEXT NOT NULL,
    action TEXT NOT NULL,
    evidence_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_position_management_history ON position_management_events(trade_id, id DESC);
CREATE TABLE IF NOT EXISTS position_management_intents (
    intent_id TEXT PRIMARY KEY,
    trade_id TEXT NOT NULL REFERENCES trades(trade_id),
    opportunity TEXT NOT NULL,
    action TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    request_json TEXT NOT NULL,
    broker_json TEXT NOT NULL DEFAULT '{}',
    UNIQUE(trade_id, opportunity)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_position_management_pending ON position_management_intents(trade_id)
    WHERE status IN ('PENDING', 'UNCERTAIN');
"""


EXPERIENCE_MIGRATION = """
CREATE TABLE IF NOT EXISTS financial_exit_observations (
    trade_id TEXT PRIMARY KEY REFERENCES financial_trade_reviews(trade_id),
    mode TEXT NOT NULL, symbol TEXT NOT NULL, side INTEGER NOT NULL, closed REAL NOT NULL,
    deadline REAL NOT NULL, actual_exit REAL NOT NULL, original_stop REAL NOT NULL,
    original_target REAL NOT NULL, distance REAL NOT NULL, state TEXT NOT NULL,
    samples INTEGER NOT NULL DEFAULT 0, last_tick REAL, quote REAL, difference_r REAL
);
CREATE INDEX IF NOT EXISTS idx_exit_watch ON financial_exit_observations(mode,state,symbol);
CREATE TABLE IF NOT EXISTS financial_shadow_decisions (
    signal_id TEXT PRIMARY KEY, mode TEXT NOT NULL, setup TEXT NOT NULL, observed_at TEXT NOT NULL,
    reason TEXT NOT NULL, policy TEXT, FOREIGN KEY(mode,setup) REFERENCES shadow_setups(mode,setup)
);
CREATE INDEX IF NOT EXISTS idx_shadow_decision ON financial_shadow_decisions(mode,setup);
"""


PERFORMANCE_MIGRATION = """
CREATE INDEX IF NOT EXISTS idx_performance_trade_close ON trades(mode, julianday(closed_at))
    WHERE status = 'CLOSED';
CREATE INDEX IF NOT EXISTS idx_performance_signal_time ON signals(mode, julianday(created_at))
    WHERE decision IN ('BUY', 'SELL');
CREATE INDEX IF NOT EXISTS idx_performance_trade_signal ON trades(signal_id, mode);
CREATE INDEX IF NOT EXISTS idx_performance_execution_signal ON trade_executions(signal_id)
    WHERE action_type = 'OPEN_DEAL' AND trade_id IS NULL;
CREATE INDEX IF NOT EXISTS idx_performance_account_time ON account_snapshots(mode, julianday(captured_at));
"""


def initialize_database(db_path: Path) -> None:
    """Create all tables, indexes, and record schema migration version."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    try:
        install_schema(conn)
    finally:
        conn.close()


def install_schema(conn: sqlite3.Connection) -> None:
    """Install the application's schema on a new or existing connection."""
    conn.executescript(SCHEMA_SQL)
    conn.executescript(
        "BEGIN IMMEDIATE;\n" + INTELLIGENCE_MIGRATION + RESEARCH_MIGRATION + THESIS_MIGRATION + REVIEW_MIGRATION
        + AVAILABILITY_MIGRATION
        + POSITION_INTELLIGENCE_MIGRATION + EXPERIENCE_MIGRATION + PERFORMANCE_MIGRATION
    )
    conn.executemany(
        "INSERT OR IGNORE INTO schema_migrations (version) VALUES (?)", ((v,) for v in range(1, SCHEMA_VERSION + 1)),
    )
    conn.commit()
