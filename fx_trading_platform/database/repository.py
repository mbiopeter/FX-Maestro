"""Parameterized SQLite repository with transaction safety and recovery checks."""

from __future__ import annotations

import json
import hashlib
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator, Sequence

import pandas as pd

from fx_trading_platform.database.schema import initialize_database
from fx_trading_platform.financial_engineering.quantitative import (
    CalibrationFold, CalibrationResult, QuantitativeObservation, session_at,
)

if TYPE_CHECKING:
    from fx_trading_platform.backtesting.backtest_engine import BacktestResult
    from fx_trading_platform.financial_engineering.director import FinancialAnalysis
    from fx_trading_platform.financial_engineering.optimization import ConfigurationProposal
    from fx_trading_platform.financial_engineering.reviews import PostTradeReview
    from fx_trading_platform.financial_engineering.thesis import ThesisAssessment


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _to_json(data: Any) -> str:
    return json.dumps(data, default=str, ensure_ascii=False)


class TradingRepository:
    """Thread-safe SQLite repository for all trading platform state and audit trails."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._lock = threading.RLock()
        initialize_database(db_path)

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """Context-managed transactional SQLite connection."""
        with self._lock:
            conn = sqlite3.connect(str(self.db_path), timeout=30.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA busy_timeout = 10000;")
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def bind_ledger(self, mode, account):
        """Pin a legacy mode only if all available historical account bindings agree."""
        identity = (account.server, account.login, account.currency, account.trade_mode)
        if (not account.server or not account.currency or account.login <= 0
                or account.trade_mode not in (0, 2) or mode != ("LIVE" if account.is_real else "DEMO")):
            return False
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            bound = conn.execute("SELECT server,login,currency,trade_mode FROM account_guard WHERE mode=?",
                                 (mode,)).fetchone()
            if bound:
                return tuple(bound) == identity
            previous = conn.execute(
                """SELECT DISTINCT json_extract(i.entry_json, '$.account_binding')
                   FROM position_intelligence i JOIN trades t ON t.trade_id=i.trade_id WHERE t.mode=?""",
                (mode,),
            )
            if any(row[0] and json.loads(row[0]) != [account.login, account.server] for row in previous):
                return False
            conn.execute("INSERT INTO account_guard VALUES (?,?,?,?,?,'',0,0,0,0)", (mode, *identity))
            return True

    def health_check(self) -> dict[str, Any]:
        """Run PRAGMA integrity_check and return table row summary."""
        with self.connection() as conn:
            row = conn.execute("PRAGMA integrity_check;").fetchone()
            integrity = row[0] if row else "unknown"
            tables = [
                r["name"]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            ]
        return {"ok": integrity == "ok", "integrity": integrity, "table_count": len(tables), "tables": tables}

    # ------------------------------------------------------------------
    # Market Data
    # ------------------------------------------------------------------
    def upsert_market_data(self, symbol: str, timeframe: str, df: pd.DataFrame) -> int:
        """Persist OHLCV bars idempotently using UNIQUE(symbol, timeframe, timestamp)."""
        if df.empty:
            return 0
        rows = []
        for idx, rec in df.iterrows():
            ts = rec.get("timestamp", idx)
            if hasattr(ts, "isoformat"):
                ts_str = ts.strftime("%Y-%m-%dT%H:%M:%SZ") if getattr(ts, "tzinfo", None) else f"{ts.strftime('%Y-%m-%dT%H:%M:%S')}Z"
            else:
                ts_str = str(ts)
            rows.append(
                (
                    symbol,
                    timeframe,
                    ts_str,
                    float(rec["open"]),
                    float(rec["high"]),
                    float(rec["low"]),
                    float(rec["close"]),
                    int(rec.get("tick_volume", 0)),
                    int(rec.get("spread", 0)),
                    int(rec.get("real_volume", 0)),
                )
            )
        with self.connection() as conn:
            conn.executemany(
                """
                INSERT INTO market_data
                    (symbol, timeframe, timestamp, open, high, low, close, tick_volume, spread, real_volume)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(symbol, timeframe, timestamp) DO UPDATE SET
                    open = excluded.open,
                    high = excluded.high,
                    low = excluded.low,
                    close = excluded.close,
                    tick_volume = excluded.tick_volume,
                    spread = excluded.spread,
                    real_volume = excluded.real_volume
                """,
                rows,
            )
        return len(rows)

    def get_market_data(
        self, symbol: str, timeframe: str, limit: int = 500, *, through: datetime | None = None,
    ) -> pd.DataFrame:
        """Load cached OHLCV bars sorted chronologically ascending."""
        cutoff = " AND timestamp <= ?" if through is not None else ""
        params: tuple[object, ...] = (symbol, timeframe, limit)
        if through is not None:
            timestamp = through.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            params = (symbol, timeframe, timestamp, limit)
        with self.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT timestamp, open, high, low, close, tick_volume, spread, real_volume
                FROM market_data
                WHERE symbol = ? AND timeframe = ?{cutoff}
                ORDER BY timestamp DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
        if not rows:
            return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "tick_volume", "spread", "real_volume"])
        df = pd.DataFrame([dict(r) for r in rows])
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        df = df.sort_values("timestamp").reset_index(drop=True)
        return df

    def get_latest_bar_timestamp(self, symbol: str, timeframe: str) -> str | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT MAX(timestamp) AS ts FROM market_data WHERE symbol = ? AND timeframe = ?",
                (symbol, timeframe),
            ).fetchone()
        return row["ts"] if row and row["ts"] else None

    # ------------------------------------------------------------------
    # Technical, Fundamental, News, Calendar, Currency Strength
    # ------------------------------------------------------------------
    def insert_technical_analysis(self, record: dict[str, Any]) -> int:
        with self.connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO technical_analysis (
                    symbol, timeframe, timestamp, market_condition, trend_direction, trend_strength,
                    ema_20, ema_50, ema_100, ema_200, atr, rsi, adx, macd, macd_signal,
                    structure_json, liquidity_json, zones_json, smc_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["symbol"],
                    record["timeframe"],
                    record["timestamp"],
                    record["market_condition"],
                    record["trend_direction"],
                    float(record["trend_strength"]),
                    record.get("ema_20"),
                    record.get("ema_50"),
                    record.get("ema_100"),
                    record.get("ema_200"),
                    record.get("atr"),
                    record.get("rsi"),
                    record.get("adx"),
                    record.get("macd"),
                    record.get("macd_signal"),
                    _to_json(record.get("structure", {})),
                    _to_json(record.get("liquidity", {})),
                    _to_json(record.get("zones", {})),
                    _to_json(record.get("smc", {})),
                ),
            )
            return int(cur.lastrowid)

    def insert_fundamental_analysis(self, record: dict[str, Any]) -> int:
        with self.connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO fundamental_analysis (entity, asset_type, outlook, bias_score, summary, drivers_json, analyzed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record["entity"],
                    record["asset_type"],
                    record["outlook"],
                    float(record["bias_score"]),
                    record["summary"],
                    _to_json(record.get("drivers", {})),
                    record.get("analyzed_at", _utc_now_iso()),
                ),
            )
            return int(cur.lastrowid)

    def upsert_news_article(self, article: dict[str, Any]) -> bool:
        """Insert a news article if its deduplication hash does not exist."""
        with self.connection() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO news_articles (
                    article_hash, title, source, source_credibility, published_at, url, summary,
                    currencies_json, instruments_json, importance, expected_impact, sentiment, is_confirmed, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    article["article_hash"],
                    article["title"],
                    article["source"],
                    float(article.get("source_credibility", 0.5)),
                    article["published_at"],
                    article.get("url"),
                    article.get("summary"),
                    _to_json(article.get("currencies", [])),
                    _to_json(article.get("instruments", [])),
                    article.get("importance", "MEDIUM"),
                    article.get("expected_impact", "NEUTRAL"),
                    article.get("sentiment", "NEUTRAL"),
                    1 if article.get("is_confirmed", True) else 0,
                    _to_json(article.get("raw", {})),
                ),
            )
            return cur.rowcount > 0

    def get_recent_news(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM news_articles ORDER BY published_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def upsert_economic_event(self, event: dict[str, Any]) -> None:
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO economic_events (
                    event_hash, title, country, currency, scheduled_at, importance,
                    actual, forecast, previous, source, impact_direction, status, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(event_hash) DO UPDATE SET
                    actual = COALESCE(excluded.actual, economic_events.actual),
                    forecast = COALESCE(excluded.forecast, economic_events.forecast),
                    previous = COALESCE(excluded.previous, economic_events.previous),
                    impact_direction = excluded.impact_direction,
                    status = excluded.status,
                    updated_at = excluded.updated_at
                """,
                (
                    event["event_hash"],
                    event["title"],
                    event.get("country"),
                    event["currency"],
                    event["scheduled_at"],
                    event.get("importance", "MEDIUM"),
                    event.get("actual"),
                    event.get("forecast"),
                    event.get("previous"),
                    event["source"],
                    event.get("impact_direction", "NEUTRAL"),
                    event.get("status", "SCHEDULED"),
                    _utc_now_iso(),
                ),
            )

    def get_economic_events(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM economic_events ORDER BY scheduled_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def insert_currency_strength_batch(self, records: list[dict[str, Any]]) -> None:
        now = _utc_now_iso()
        with self.connection() as conn:
            conn.executemany(
                """
                INSERT INTO currency_strength (
                    currency, technical_score, fundamental_score, combined_score, rank, momentum_delta, details_json, calculated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        r["currency"],
                        float(r["technical_score"]),
                        float(r["fundamental_score"]),
                        float(r["combined_score"]),
                        int(r["rank"]),
                        float(r.get("momentum_delta", 0.0)),
                        _to_json(r.get("details", {})),
                        r.get("calculated_at", now),
                    )
                    for r in records
                ],
            )

    def get_latest_currency_strength(self) -> list[dict[str, Any]]:
        with self.connection() as conn:
            latest = conn.execute("SELECT MAX(calculated_at) AS ts FROM currency_strength").fetchone()
            if not latest or not latest["ts"]:
                return []
            rows = conn.execute(
                "SELECT * FROM currency_strength WHERE calculated_at = ? ORDER BY rank ASC",
                (latest["ts"],),
            ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Signals, Trades, Executions, Screenshots
    # ------------------------------------------------------------------
    def insert_signal(self, signal: dict[str, Any]) -> None:
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO signals (
                    signal_id, symbol, broker_symbol, direction, decision, score, confidence,
                    strategy_name, entry_price, sl_price, tp1_price, tp2_price, risk_reward,
                    timeframe, evidence_json, reason, mode, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    signal["signal_id"],
                    signal["symbol"],
                    signal["broker_symbol"],
                    signal["direction"],
                    signal["decision"],
                    float(signal["score"]),
                    float(signal["confidence"]),
                    signal["strategy_name"],
                    signal.get("entry_price"),
                    signal.get("sl_price"),
                    signal.get("tp1_price"),
                    signal.get("tp2_price"),
                    signal.get("risk_reward"),
                    signal["timeframe"],
                    _to_json(signal.get("evidence", {})),
                    signal["reason"],
                    signal.get("mode", "DEMO"),
                    signal.get("created_at", _utc_now_iso()),
                ),
            )

    def get_signals(self, limit: int = 100, decision: str | None = None) -> list[dict[str, Any]]:
        with self.connection() as conn:
            if decision:
                rows = conn.execute(
                    "SELECT * FROM signals WHERE decision = ? ORDER BY created_at DESC LIMIT ?",
                    (decision, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM signals ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    def get_signal(self, signal_id: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM signals WHERE signal_id = ?", (signal_id,)).fetchone()
        return dict(row) if row is not None else None

    def insert_trade(self, trade: dict[str, Any]) -> None:
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO trades (
                    trade_id, signal_id, ticket, magic_number, symbol, broker_symbol, direction,
                    volume, entry_price, sl_price, tp_price, tp2_price, current_price,
                    open_risk_amount, open_risk_pct, status, mode, strategy_name, opened_at, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trade["trade_id"],
                    trade.get("signal_id"),
                    trade.get("ticket"),
                    int(trade["magic_number"]),
                    trade["symbol"],
                    trade["broker_symbol"],
                    trade["direction"],
                    float(trade["volume"]),
                    float(trade["entry_price"]),
                    float(trade["sl_price"]),
                    float(trade["tp_price"]),
                    trade.get("tp2_price"),
                    trade.get("current_price", trade["entry_price"]),
                    float(trade.get("open_risk_amount", 0.0)),
                    float(trade.get("open_risk_pct", 0.0)),
                    trade.get("status", "OPEN"),
                    trade.get("mode", "DEMO"),
                    trade["strategy_name"],
                    trade.get("opened_at", _utc_now_iso()),
                    _to_json({"initial_sl": trade["sl_price"], **trade.get("metadata", {})}),
                ),
            )

    def update_trade_on_close(
        self,
        trade_id: str,
        close_price: float,
        profit: float,
        commission: float,
        swap: float,
        r_multiple: float | None,
        close_reason: str,
        closed_at: str | None = None,
        *, broker_deals: list[dict] | None = None,
    ) -> bool:
        with self.connection() as conn:
            result = conn.execute(
                """
                UPDATE trades
                SET status = 'CLOSED',
                    close_price = ?,
                    current_price = ?,
                    profit = ?,
                    commission = ?,
                    swap = ?,
                    r_multiple = ?,
                    close_reason = ?,
                    closed_at = ?,
                    metadata_json = CASE WHEN ? IS NULL THEN metadata_json
                        ELSE json_set(coalesce(metadata_json,'{}'),'$.broker_deals',json(?)) END
                WHERE trade_id = ? AND status = 'OPEN'
                """,
                (
                    close_price,
                    close_price,
                    profit,
                    commission,
                    swap,
                    r_multiple,
                    close_reason,
                    closed_at or _utc_now_iso(),
                    int(bool(broker_deals)) if broker_deals else None, _to_json(broker_deals),
                    trade_id,
                ),
            )
            return result.rowcount == 1

    def update_trade_live_state(
        self,
        trade_id: str,
        current_price: float,
        profit: float,
        sl_price: float | None = None,
        volume: float | None = None,
        tp_price: float | None = None,
    ) -> None:
        with self.connection() as conn:
            conn.execute(
                """
                UPDATE trades
                SET metadata_json = CASE
                        WHEN json_extract(metadata_json, '$.initial_sl') IS NOT NULL THEN metadata_json
                        WHEN (direction = 'BUY' AND sl_price > 0 AND sl_price < entry_price)
                          OR (direction = 'SELL' AND sl_price > entry_price)
                        THEN json_set(COALESCE(metadata_json, '{}'), '$.initial_sl', sl_price)
                        ELSE metadata_json END,
                    current_price = ?,
                    profit = ?,
                    sl_price = COALESCE(?, sl_price),
                    tp_price = COALESCE(?, tp_price),
                    volume = COALESCE(?, volume)
                WHERE trade_id = ?
                """,
                (current_price, profit, sl_price, tp_price, volume, trade_id),
            )

    def has_filled_opportunity(self, key: str, mode: str, magic: int, symbol: str) -> bool:
        with self.connection() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM trades WHERE mode = ? AND magic_number = ? AND symbol = ?
                    AND json_extract(metadata_json, '$.opportunity_key') = ?
                LIMIT 1
                """,
                (mode, magic, symbol, key),
            ).fetchone()
        return row is not None

    def mark_partial_taken(self, trade_id: str) -> None:
        with self.connection() as conn:
            conn.execute(
                "UPDATE trades SET metadata_json = json_set(metadata_json, '$.partial_taken', 1) WHERE trade_id = ?",
                (trade_id,),
            )

    def get_open_trades(self, mode: str | None = None) -> list[dict[str, Any]]:
        with self.connection() as conn:
            if mode:
                rows = conn.execute(
                    "SELECT * FROM trades WHERE status = 'OPEN' AND mode = ? ORDER BY opened_at DESC",
                    (mode,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM trades WHERE status = 'OPEN' ORDER BY opened_at DESC"
                ).fetchall()
        return [dict(r) for r in rows]

    def get_trades(self, limit: int = 200, mode: str | None = None) -> list[dict[str, Any]]:
        with self.connection() as conn:
            if mode:
                rows = conn.execute(
                    "SELECT * FROM trades WHERE mode = ? ORDER BY opened_at DESC LIMIT ?",
                    (mode, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM trades ORDER BY opened_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    def insert_trade_execution(self, execution: dict[str, Any]) -> int:
        with self.connection() as conn:
            return self._insert_trade_execution(conn, execution)

    def record_entry_attempt(self, signal_id: str, mode: str, execution: dict[str, Any]) -> None:
        """Append the same attempt to execution history and the originating signal."""
        with self.connection() as conn:
            changed = conn.execute(
                """UPDATE signals SET evidence_json = json_insert(
                       json_insert(evidence_json, '$.execution_attempts', json('[]')),
                       '$.execution_attempts[#]', json(?)
                   ) WHERE signal_id=? AND mode=?""",
                (_to_json(execution["raw"]), signal_id, mode),
            ).rowcount
            if changed:
                self._insert_trade_execution(conn, {**execution, "signal_id": signal_id})

    @staticmethod
    def _insert_trade_execution(conn: sqlite3.Connection, execution: dict[str, Any]) -> int:
        # Shared by plain execution records and the management intent transaction.
        cur = conn.execute(
            """
            INSERT INTO trade_executions (
                trade_id, signal_id, ticket, order_id, deal_id, action_type, symbol, direction,
                requested_volume, filled_volume, requested_price, executed_price, sl_price, tp_price,
                slippage_points, retcode, comment, status, executed_at, raw_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                execution.get("trade_id"),
                execution.get("signal_id"),
                execution.get("ticket"),
                execution.get("order_id"),
                execution.get("deal_id"),
                execution["action_type"],
                execution["symbol"],
                execution["direction"],
                float(execution["requested_volume"]),
                float(execution.get("filled_volume", 0.0)),
                execution.get("requested_price"),
                execution.get("executed_price"),
                execution.get("sl_price"),
                execution.get("tp_price"),
                float(execution.get("slippage_points", 0.0)),
                int(execution["retcode"]),
                execution.get("comment"),
                execution["status"],
                execution.get("executed_at", _utc_now_iso()),
                _to_json(execution.get("raw", {})),
            ),
        )
        return int(cur.lastrowid)

    def initialize_position_intelligence(self, trade_id: str, entry: dict, observed_at: str) -> None:
        with self.connection() as conn:
            trade = conn.execute(
                """SELECT direction, entry_price, sl_price, tp_price, opened_at, volume,
                          open_risk_amount, open_risk_pct, strategy_name, metadata_json
                   FROM trades WHERE trade_id=?""", (trade_id,),
            ).fetchone()
            if trade is None:
                return
            original = dict(trade)
            metadata = json.loads(original.pop("metadata_json") or "{}")
            original["initial_sl"] = metadata.get("initial_sl", original.pop("sl_price"))
            original["recorded_tp"] = metadata.get("initial_tp", original.pop("tp_price"))
            original["open_risk_amount"] = metadata.get("initial_risk", original["open_risk_amount"])
            original["recorded_volume"] = original.pop("volume")
            prior = conn.execute(
                "SELECT state FROM financial_thesis_events WHERE trade_id=? ORDER BY id DESC LIMIT 1", (trade_id,),
            ).fetchone()
            state = {"health": prior["state"]} if prior is not None else {}
            conn.execute(
                """INSERT OR IGNORE INTO position_intelligence (trade_id, entry_json, state_json, observed_at)
                   VALUES (?, ?, ?, ?)""", (trade_id, _to_json({**original, **entry}), _to_json(state), observed_at),
            )

    def get_position_intelligence(self, trade_id: str) -> dict | None:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM position_intelligence WHERE trade_id = ?", (trade_id,)).fetchone()
            adjustments, extensions, advancements, extension_bar = conn.execute(
                """SELECT count(CASE WHEN action='ADJUST_TARGET' THEN 1 END),
                          count(CASE WHEN action='EXPAND_TARGET' THEN 1 END),
                          count(CASE WHEN abs(json_extract(broker_json, '$.verified_sl') -
                                              json_extract(request_json, '$.sl_before')) > 1e-9 THEN 1 END),
                          max(CASE WHEN action='EXPAND_TARGET' THEN json_extract(request_json, '$.bar') END)
                   FROM position_management_intents WHERE trade_id=? AND status='CONFIRMED'""", (trade_id,),
            ).fetchone()
        if row is None:
            return None
        return {"entry": json.loads(row["entry_json"]), "state": json.loads(row["state_json"]),
                "assessment": json.loads(row["assessment_json"]), "observed_at": row["observed_at"],
                "target_adjustments": adjustments, "target_extensions": extensions,
                "stop_advancements": advancements, "last_extension_bar": extension_bar or ""}

    def save_position_assessment(self, trade_id: str, observed_at: str, state: dict, assessment: dict) -> None:
        document = _to_json(assessment)
        assessment = json.loads(document)
        thesis = assessment["thesis"]
        health = thesis["state"] if thesis else "UNAVAILABLE"
        decision = assessment["management"]["action"]
        with self.connection() as conn:
            row = conn.execute("SELECT assessment_json FROM position_intelligence WHERE trade_id = ?", (trade_id,)).fetchone()
            previous = json.loads(row[0]) if row else {}
            updated = conn.execute(
                """UPDATE position_intelligence SET state_json=?, assessment_json=?, observed_at=?
                   WHERE trade_id=? AND observed_at <= ?""",
                (_to_json(state), document, observed_at, trade_id, observed_at),
            )
            if not updated.rowcount:
                return
            previous_shadow = previous.get("references", {}).get("setup_thesis_shadow") or {}
            current_shadow = assessment.get("references", {}).get("setup_thesis_shadow") or {}
            def runner_vote(row):
                runner = row.get("references", {}).get("runner_shadow", {})
                decision = runner.get("proposal", {})
                return (runner.get("active"), runner.get("condition"), decision.get("action"),
                        decision.get("target"), row.get("management_settings"))

            if (runner_vote(previous), previous.get("bar"), previous.get("thesis"), previous.get("management", {}).get("action"),
                previous_shadow.get("closed_bar"), previous_shadow.get("candidate", {}).get("action")) != (
                runner_vote(assessment), assessment["bar"], thesis, decision, current_shadow.get("closed_bar"),
                current_shadow.get("candidate", {}).get("action"),
            ):
                conn.execute(
                    """INSERT INTO position_management_events (trade_id, observed_at, state, action, evidence_json)
                       VALUES (?, ?, ?, ?, ?)""", (trade_id, observed_at, health, decision, document),
                )
            if thesis and (previous.get("thesis") or {}).get("state") != health:
                prior = conn.execute(
                    "SELECT state FROM financial_thesis_events WHERE trade_id=? ORDER BY id DESC LIMIT 1", (trade_id,),
                ).fetchone()
                if prior is None or prior["state"] != health:
                    conn.execute(
                        """INSERT INTO financial_thesis_events (trade_id, observed_at, state, thesis_json)
                           VALUES (?, ?, ?, ?)""", (trade_id, observed_at, health, _to_json(thesis)),
                    )

    def get_position_management_history(self, trade_id: str, limit: int = 50) -> tuple[list[dict], list[dict]]:
        with self.connection() as conn:
            evidence = conn.execute(
                "SELECT * FROM position_management_events WHERE trade_id=? ORDER BY id DESC LIMIT ?", (trade_id, limit),
            ).fetchall()
            attempts = conn.execute(
                """SELECT * FROM position_management_intents WHERE trade_id=?
                   ORDER BY created_at DESC, rowid DESC LIMIT ?""", (trade_id, limit),
            ).fetchall()
        return [dict(row) for row in evidence], [dict(row) for row in attempts]

    def reserve_management_intent(self, intent: dict) -> bool:
        with self.connection() as conn:
            inserted = conn.execute(
                """INSERT OR IGNORE INTO position_management_intents
                   (intent_id, trade_id, opportunity, action, status, created_at, updated_at, request_json)
                   SELECT ?, ?, ?, ?, 'PENDING', ?, ?, ? FROM trades WHERE trade_id=? AND status='OPEN'""",
                (intent["id"], intent["trade_id"], intent["opportunity"], intent["action"], intent["at"], intent["at"],
                 _to_json(intent["request"]), intent["trade_id"]),
            )
            return inserted.rowcount == 1

    def pending_management_intent(self, trade_id: str) -> dict | None:
        with self.connection() as conn:
            row = conn.execute(
                """SELECT * FROM position_management_intents WHERE trade_id=? AND status IN ('PENDING', 'UNCERTAIN')""",
                (trade_id,),
            ).fetchone()
        return dict(row) if row else None

    def finish_management_intent(self, intent_id: str, status: str, broker: dict, execution: dict | None = None) -> bool:
        with self.connection() as conn:
            result = conn.execute(
                """UPDATE position_management_intents SET status=?, broker_json=?, updated_at=?
                   WHERE intent_id=? AND status IN ('PENDING', 'UNCERTAIN')""",
                (status, _to_json(broker), _utc_now_iso(), intent_id),
            )
            if result.rowcount and execution is not None:
                self._insert_trade_execution(conn, execution)
                if execution["action_type"] == "PARTIAL_TP" and execution["filled_volume"] > 0:
                    conn.execute(
                        """UPDATE trades SET metadata_json=json_set(metadata_json, '$.partial_taken', 1)
                           WHERE trade_id=?""", (execution["trade_id"],),
                    )
            return result.rowcount == 1

    def get_trade_executions(self, mode: str, limit: int = 100, *, trade_id: str | None = None) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                """SELECT e.* FROM trade_executions e
                   LEFT JOIN trades t ON t.trade_id = e.trade_id
                   LEFT JOIN signals s ON s.signal_id = e.signal_id
                   WHERE coalesce(t.mode, s.mode) = ? AND (? IS NULL OR e.trade_id = ?)
                   ORDER BY e.executed_at DESC, e.id DESC LIMIT ?""",
                (mode, trade_id, trade_id, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def insert_screenshot(self, record: dict[str, Any]) -> int:
        with self.connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO screenshots (signal_id, trade_id, symbol, stage, timeframe, file_path, created_at, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.get("signal_id"),
                    record.get("trade_id"),
                    record["symbol"],
                    record["stage"],
                    record["timeframe"],
                    record["file_path"],
                    record.get("created_at", _utc_now_iso()),
                    _to_json(record.get("metadata", {})),
                ),
            )
            return int(cur.lastrowid)

    def get_screenshots(self, signal_id: str | None = None, trade_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        with self.connection() as conn:
            if signal_id:
                rows = conn.execute(
                    "SELECT * FROM screenshots WHERE signal_id = ? ORDER BY created_at DESC LIMIT ?",
                    (signal_id, limit),
                ).fetchall()
            elif trade_id:
                rows = conn.execute(
                    "SELECT * FROM screenshots WHERE trade_id = ? ORDER BY created_at DESC LIMIT ?",
                    (trade_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM screenshots ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Account Snapshots, Risk Events, Strategy Performance, Logs, Config
    # ------------------------------------------------------------------
    def insert_account_snapshot(self, snap: dict[str, Any]) -> int:
        with self.connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO account_snapshots (
                    balance, equity, margin, free_margin, margin_level, floating_pl,
                    daily_realized_pl, daily_drawdown_pct, max_drawdown_pct, open_positions_count, mode, captured_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    float(snap["balance"]),
                    float(snap["equity"]),
                    float(snap["margin"]),
                    float(snap["free_margin"]),
                    float(snap["margin_level"]),
                    float(snap["floating_pl"]),
                    float(snap.get("daily_realized_pl", 0.0)),
                    float(snap.get("daily_drawdown_pct", 0.0)),
                    float(snap.get("max_drawdown_pct", 0.0)),
                    int(snap.get("open_positions_count", 0)),
                    snap.get("mode", "DEMO"),
                    snap.get("captured_at", _utc_now_iso()),
                ),
            )
            return int(cur.lastrowid)

    def get_latest_account_snapshot(self) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM account_snapshots ORDER BY captured_at DESC, id DESC LIMIT 1").fetchone()
        return dict(row) if row else None

    def insert_financial_analyses(self, analyses: Sequence[FinancialAnalysis]) -> None:
        if analyses:
            recorded_at = datetime.now(timezone.utc)
            with self.connection() as conn:
                conn.executemany(
                    """INSERT OR IGNORE INTO financial_analysis_snapshots
                    (signal_id, symbol, mode, observed_at, document_json) VALUES (?, ?, ?, ?, ?)""",
                    [(r.signal_id, r.symbol, r.mode, r.as_of.isoformat(), _to_json(asdict(r))) for r in analyses],
                )
                conn.executemany(
                    """INSERT OR IGNORE INTO financial_snapshot_availability (signal_id, available_at)
                       VALUES (?, ?)""", [(r.signal_id, max(r.as_of, recorded_at).isoformat()) for r in analyses],
                )

    def get_financial_analysis(self, signal_id: str) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT document_json FROM financial_analysis_snapshots WHERE signal_id = ?", (signal_id,)
            ).fetchone()
        return json.loads(row["document_json"]) if row else None

    def get_latest_financial_analyses(self, mode: str) -> dict[str, dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                """SELECT symbol, document_json FROM (
                    SELECT symbol, document_json,
                           row_number() OVER (PARTITION BY symbol ORDER BY observed_at DESC, rowid DESC) AS rank
                    FROM financial_analysis_snapshots WHERE mode = ?
                ) WHERE rank = 1""", (mode,),
            ).fetchall()
        return {row["symbol"]: json.loads(row["document_json"]) for row in rows}

    def get_quantitative_observations(self, mode: str, as_of: datetime, *, policy=None, account=None) -> list[QuantitativeObservation]:
        from fx_trading_platform.financial_engineering.quantitative import spread_band

        with self.connection() as conn:
            rows = conn.execute(
                """SELECT o.*, v.available_at, json_extract(a.document_json, '$.regime.volatility') AS volatility,
                          json_extract(a.document_json, '$.execution.spread_as_stop_fraction') AS spread_fraction,
                          json_extract(t.metadata_json, '$.management_policy') AS policy, t.direction,
                          json_extract(s.evidence_json, '$.decision_context') AS context,
                          json_extract(r.review_json, '$.experience.mfe_r') AS mfe,
                          json_extract(r.review_json, '$.experience.mae_r') AS mae,
                          json_extract(r.review_json, '$.enriched_at') AS enriched
                   FROM financial_quantitative_observations o
                   JOIN trades t ON t.trade_id=o.trade_id
                   JOIN financial_analysis_snapshots a ON a.signal_id=t.signal_id
                   JOIN financial_outcome_availability v ON v.trade_id = o.trade_id
                   JOIN financial_trade_reviews r ON r.trade_id=o.trade_id AND r.mode=o.mode
                   LEFT JOIN signals s ON s.signal_id=t.signal_id AND s.mode=t.mode
                   WHERE o.mode = ? AND julianday(o.outcome_at) < julianday(?) AND julianday(v.available_at) < julianday(?)
                   ORDER BY o.outcome_at, o.trade_id""", (mode, as_of.isoformat(), as_of.isoformat()),
            ).fetchall()
        observations = []
        for row in rows:
            context = json.loads(row["context"] or "{}")
            if policy and context.get("policy") != policy:
                continue
            if account and context.get("account") != list(account):
                continue
            decision_at = datetime.fromisoformat(row["decision_at"])
            outcome_at = max(datetime.fromisoformat(row["outcome_at"]), datetime.fromisoformat(row["available_at"]))
            if row["enriched"]:
                outcome_at = max(outcome_at, datetime.fromisoformat(row["enriched"]))
            if outcome_at < decision_at or outcome_at >= as_of:
                continue
            observations.append(QuantitativeObservation(
                row["symbol"], row["strategy_name"], session_at(decision_at), row["regime"], row["fundamentals"],
                decision_at, outcome_at, float(row["score"]), float(row["net_pnl"]), row["realized_r"], mode,
                row["volatility"], spread_band(row["spread_fraction"]), row["policy"],
                context.get("policy"), row["direction"], context.get("momentum"), context.get("structure"),
                context.get("confirmation"), row["mfe"], row["mae"], row["trade_id"],
                context.get("htf"), context.get("ha_follow_through"),
            ))
        return observations

    def get_financial_archive(self, mode: str, symbol: str, start: datetime, end: datetime) -> list[tuple[datetime, dict]]:
        with self.connection() as conn:
            rows = conn.execute(
                """SELECT v.available_at, a.document_json FROM financial_analysis_snapshots a
                   JOIN financial_snapshot_availability v ON v.signal_id = a.signal_id
                   WHERE a.mode = ? AND a.symbol = ? AND julianday(v.available_at) BETWEEN julianday(?) AND julianday(?)
                   ORDER BY v.available_at, a.observed_at, a.signal_id""", (mode, symbol, start.isoformat(), end.isoformat()),
            ).fetchall()
        return [(datetime.fromisoformat(row["available_at"]), json.loads(row["document_json"])) for row in rows]

    def save_calibration(self, model: CalibrationResult) -> str:
        report = _to_json(asdict(model))
        model_id = hashlib.sha256(report.encode("utf-8")).hexdigest()
        with self.connection() as conn:
            conn.execute(
                """INSERT OR IGNORE INTO financial_model_versions
                   (model_id, mode, fitted_as_of, report_json) VALUES (?, ?, ?, ?)""",
                (model_id, model.mode, model.fitted_as_of.isoformat(), report),
            )
        return model_id

    def latest_calibration(self, mode: str, as_of: datetime, policy=None) -> tuple[str, CalibrationResult] | None:
        with self.connection() as conn:
            row = conn.execute(
                """SELECT model_id, report_json FROM financial_model_versions
                   WHERE mode = ? AND julianday(fitted_as_of) <= julianday(?)
                   AND (? IS NULL OR json_extract(report_json,'$.policy_version')=?)
                   ORDER BY fitted_as_of DESC, rowid DESC LIMIT 1""", (mode, as_of.isoformat(), policy, policy),
            ).fetchone()
        if row is None:
            return None
        document = json.loads(row["report_json"])
        document["fitted_as_of"] = datetime.fromisoformat(document["fitted_as_of"])
        document["folds"] = tuple(CalibrationFold(
            **{**fold, "cutoff": datetime.fromisoformat(fold["cutoff"]), "until": datetime.fromisoformat(fold["until"])}
        ) for fold in document["folds"])
        document["score_range"] = tuple(document["score_range"])
        if document["brier_improvement_95"] is not None:
            document["brier_improvement_95"] = tuple(document["brier_improvement_95"])
        return row["model_id"], CalibrationResult(**document)

    def save_replay_research(self, result: BacktestResult, start: datetime, end: datetime, settings: dict) -> str:
        document = {
            "start": start.isoformat(), "end": end.isoformat(), "settings": settings,
            "metrics": asdict(result.metrics), "observations": [asdict(row) for row in result.quantitative_observations()],
            "thesis_comparisons": result.thesis_comparisons,
            "trades": [asdict(trade) for trade in result.trades],
        }
        report = _to_json(document)
        run_id = hashlib.sha256(report.encode("utf-8")).hexdigest()
        with self.connection() as conn:
            conn.execute(
                """INSERT OR IGNORE INTO financial_replay_research_runs (run_id, symbol, recorded_at, report_json)
                   VALUES (?, ?, ?, ?)""", (run_id, result.metrics.symbol, _utc_now_iso(), report),
            )
        return run_id

    def get_latest_replay_research(self) -> tuple[str, list[QuantitativeObservation]] | None:
        with self.connection() as conn:
            row = conn.execute(
                """SELECT symbol, report_json FROM financial_replay_research_runs
                   ORDER BY recorded_at DESC, rowid DESC LIMIT 1"""
            ).fetchone()
        if row is None:
            return None
        observations = [
            QuantitativeObservation(**{**item, "decision_at": datetime.fromisoformat(item["decision_at"]),
                                       "outcome_at": datetime.fromisoformat(item["outcome_at"])})
            for item in json.loads(row["report_json"])["observations"]
        ]
        return row["symbol"], observations

    def latest_replay_thesis_comparisons(self) -> list[dict]:
        with self.connection() as conn:
            rows = conn.execute(
                """SELECT symbol, report_json FROM (
                    SELECT symbol, report_json,
                           row_number() OVER (PARTITION BY symbol ORDER BY recorded_at DESC, rowid DESC) AS rank
                    FROM financial_replay_research_runs
                ) WHERE rank = 1"""
            ).fetchall()
        return [{**comparison, "Symbol": row["symbol"]} for row in rows
                for comparison in json.loads(row["report_json"]).get("thesis_comparisons", [])]

    def get_open_theses(self, mode: str) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                """SELECT t.*, a.document_json AS entry_analysis_json, h.state AS thesis_state
                   FROM trades t LEFT JOIN financial_analysis_snapshots a ON a.signal_id = t.signal_id
                   LEFT JOIN financial_thesis_events h ON h.id = (
                       SELECT max(e.id) FROM financial_thesis_events e WHERE e.trade_id = t.trade_id
                   ) WHERE t.mode = ? AND t.status = 'OPEN'""", (mode,),
            ).fetchall()
        return [dict(row) for row in rows]

    def insert_thesis_transition(self, trade_id: str, as_of: datetime, assessment: ThesisAssessment) -> None:
        with self.connection() as conn:
            conn.execute(
                """INSERT INTO financial_thesis_events (trade_id, observed_at, state, thesis_json)
                   SELECT ?, ?, ?, ? WHERE NOT EXISTS (
                       SELECT 1 FROM financial_thesis_events WHERE trade_id = ? AND
                       id = (SELECT max(id) FROM financial_thesis_events WHERE trade_id = ?)
                       AND (state = ? OR julianday(observed_at) >= julianday(?))
                   )""",
                (trade_id, as_of.isoformat(), assessment.state, _to_json(asdict(assessment)), trade_id, trade_id,
                 assessment.state, as_of.isoformat()),
            )

    def get_unreviewed_trades(self, mode: str, as_of: datetime, limit: int = 50) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                """SELECT t.*, s.evidence_json AS signal_json, a.document_json AS entry_analysis_json, h.state AS thesis_state
                   FROM trades t LEFT JOIN signals s ON s.signal_id=t.signal_id AND s.mode=t.mode
                   LEFT JOIN financial_analysis_snapshots a ON a.signal_id = t.signal_id AND a.mode=t.mode
                   LEFT JOIN financial_thesis_events h ON h.id = (
                       SELECT max(e.id) FROM financial_thesis_events e WHERE e.trade_id = t.trade_id
                       AND julianday(e.observed_at) <= julianday(t.closed_at)
                   ) WHERE t.mode = ? AND t.status = 'CLOSED' AND julianday(t.closed_at) <= julianday(?)
                   AND NOT EXISTS (SELECT 1 FROM financial_trade_reviews r WHERE r.trade_id = t.trade_id
                                   AND json_type(r.review_json,'$.experience')='object')
                   ORDER BY t.closed_at LIMIT ?""", (mode, as_of.isoformat(), limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def insert_trade_review(self, review: PostTradeReview, horizon_hours: int = 24) -> None:
        with self.connection() as conn:
            inserted = conn.execute(
                """INSERT OR IGNORE INTO financial_trade_reviews (trade_id, mode, closed_at, review_json)
                   VALUES (?, ?, ?, ?)""", (review.trade_id, review.mode, review.closed_at, _to_json(asdict(review))),
            )
            if not inserted.rowcount and review.experience:
                # Backfill only the missing extension. Preserve the original review and outcome availability.
                conn.execute(
                    """UPDATE financial_trade_reviews SET review_json=json_set(review_json,
                       '$.experience',json(?),'$.enriched_at',?) WHERE trade_id=? AND mode=?
                       AND json_extract(review_json,'$.experience') IS NULL""",
                    (_to_json(review.experience), datetime.now(timezone.utc).isoformat(), review.trade_id, review.mode),
                )
            if inserted.rowcount == 1:
                conn.execute(
                    "INSERT INTO financial_outcome_availability (trade_id, available_at) VALUES (?, ?)",
                    (review.trade_id, datetime.now(timezone.utc).isoformat()),
                )

            memory = review.experience or {}
            stop, target = memory.get("initial_sl"), memory.get("initial_tp")
            entry, actual = memory.get("entry_price"), memory.get("close_price")
            side = 1 if review.direction == "BUY" else -1
            if (all(v and v > 0 for v in (stop, target, entry, actual)) and side * (entry-stop) > 0
                    and side * (target-entry) > 0 and side * (actual-stop) > 0 and side * (target-actual) > 0
                    and not review.exit_reason.lower().startswith(("[tp", "tp", "take profit"))):
                closed = datetime.fromisoformat(review.closed_at).timestamp()
                conn.execute(
                    """INSERT OR IGNORE INTO financial_exit_observations
                       (trade_id, mode, symbol, side, closed, deadline, actual_exit, original_stop,
                        original_target, distance, state) VALUES (?,?,?,?,?,?,?,?,?,?,'WATCH')""",
                    (review.trade_id, review.mode, review.symbol, side, closed, closed + 3600 * horizon_hours,
                     actual, stop, target, abs(entry - stop)),
                )

    def get_exit_observations(self, mode, now):
        with self.connection() as conn:
            rows = conn.execute(
                """SELECT o.*, t.strategy_name FROM financial_exit_observations o JOIN trades t USING(trade_id)
                   WHERE o.mode=? AND o.closed<? AND coalesce(last_tick,closed)<? ORDER BY o.closed DESC""",
                (mode, now.timestamp(), now.timestamp()),
            )
            return [{**dict(row), "state": "UNRESOLVED" if row["state"] == "WATCH"
                     and row["deadline"] < now.timestamp() else row["state"]} for row in rows]

    def get_trade_reviews(self, mode: str, limit: int = 50) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT review_json FROM financial_trade_reviews WHERE mode = ? ORDER BY closed_at DESC LIMIT ?",
                (mode, limit),
            ).fetchall()
        return [json.loads(row["review_json"]) for row in rows]

    def reserve_holdout(self, symbol, start, end, protocol):
        """Consume the entire test window before reading its outcomes, including on interrupted runs."""
        if start.utcoffset() is None or end.utcoffset() is None or start >= end:
            raise ValueError("Invalid test interval")
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            overlap = conn.execute(
                "SELECT 1 FROM financial_holdouts WHERE symbol=? AND start_at<=? AND end_at>=?",
                (symbol, end.timestamp(), start.timestamp()),
            ).fetchone()
            if overlap:
                raise ValueError("This instrument already used part of the test window. Wait for fresh history.")
            conn.execute("INSERT INTO financial_holdouts VALUES (?,?,?,?,?)",
                         (symbol, start.timestamp(), end.timestamp(), _to_json(protocol), _utc_now_iso()))

    def save_policy_comparison(self, symbol, report):
        document = _to_json(report)
        run_id = hashlib.sha256(document.encode()).hexdigest()
        with self.connection() as conn:
            conn.execute("INSERT OR IGNORE INTO financial_policy_comparisons VALUES (?,?,?,?)",
                         (run_id, symbol, _utc_now_iso(), document))
        return run_id

    def latest_policy_comparison(self, symbol):
        with self.connection() as conn:
            row = conn.execute("""SELECT report_json FROM financial_policy_comparisons WHERE symbol=?
                                  ORDER BY recorded_at DESC,rowid DESC LIMIT 1""", (symbol,)).fetchone()
        return json.loads(row[0]) if row else None

    def save_configuration_proposal(self, proposal: ConfigurationProposal) -> None:
        with self.connection() as conn:
            conn.execute(
                """INSERT OR IGNORE INTO financial_configuration_proposals
                   (proposal_id, created_at, status, proposal_json) VALUES (?, ?, ?, ?)""",
                (proposal.proposal_id, _utc_now_iso(), "PENDING" if proposal.eligible else "INSUFFICIENT_EVIDENCE",
                 _to_json(asdict(proposal))),
            )

    def get_configuration_proposals(self, limit: int = 10) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                """SELECT status, proposal_json FROM financial_configuration_proposals
                   ORDER BY created_at DESC, rowid DESC LIMIT ?""", (limit,),
            ).fetchall()
        return [{**json.loads(row["proposal_json"]), "status": row["status"]} for row in rows]

    def approve_configuration_proposal(self, proposal_id: str, current: dict, *, confirmed: bool) -> None:
        from fx_trading_platform.config.settings import SignalSettings
        from fx_trading_platform.strategies.additional import ADDITIONAL_STRATEGIES

        if confirmed is not True:
            raise ValueError("Explicit approval is required.")
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT proposal_json FROM financial_configuration_proposals WHERE proposal_id = ? AND status = 'PENDING'",
                (proposal_id,),
            ).fetchone()
            if row is None:
                raise ValueError("The proposal is unavailable for approval.")
            proposal = json.loads(row["proposal_json"])
            if current != proposal["settings_before"]:
                raise ValueError("Settings changed since this proposal was researched. Run fresh research.")
            for key, expected in proposal["stored_configuration"].items():
                saved = conn.execute("SELECT value_json FROM bot_configuration WHERE key = ?", (key,)).fetchone()
                if (json.loads(saved["value_json"]) if saved else None) != expected:
                    raise ValueError("Saved settings changed since this proposal was researched.")
            score = proposal["proposed_minimum_score"]
            paired = {row["window"]: row.get("paired", {}) for row in proposal["evidence"]}
            if not all(paired.get(name, {}).get("days", 0) >= 30 and paired[name].get("interval")
                       and paired[name]["interval"][0] > 0 for name in ("validation", "test")):
                raise ValueError("Fresh paired validation and test evidence required.")
            if not proposal["eligible"]:
                raise ValueError("The proposal does not meet the research requirements.")
            revised = dict(current["signals"])
            period = proposal.get("strategy_period_change")
            if period is None:
                if score != min(100., revised["min_signal_score"] + 2.5) or score <= revised["min_signal_score"]:
                    raise ValueError("The threshold proposal is invalid.")
                revised["min_signal_score"] = score
            else:
                name = period["strategy"]
                strategy = next((cls for cls in ADDITIONAL_STRATEGIES if cls.name == name), None)
                if strategy is None or not revised["enabled_strategies"].get(name):
                    raise ValueError("The strategy is unavailable for period optimization.")
                periods = revised["strategy_periods"]
                current_period = periods.get(name, strategy.default_period)
                expected = min(19 if name == "sessionbreak" else 120, current_period + 2)
                if period["current"] != current_period or period["proposed"] != expected or expected <= current_period:
                    raise ValueError("The lookback proposal is invalid.")
                revised["strategy_periods"] = {**periods, name: expected}
            revised = SignalSettings.model_validate(revised).model_dump(mode="json")
            stamp = _utc_now_iso()
            conn.execute(
                """INSERT INTO bot_configuration (key, value_json, updated_at, updated_by) VALUES (?, ?, ?, ?)
                   ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json,
                   updated_at = excluded.updated_at, updated_by = excluded.updated_by""",
                ("signal_settings", _to_json(revised), stamp, f"approved_research:{proposal_id}"),
            )
            conn.execute(
                "UPDATE financial_configuration_proposals SET status = 'APPLIED', approved_at = ? WHERE proposal_id = ?",
                (stamp, proposal_id),
            )

    def insert_risk_event(
        self,
        event_type: str,
        severity: str,
        message: str,
        action_taken: str,
        symbol: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> int:
        with self.connection() as conn:
            cur = conn.execute(
                """
                INSERT INTO risk_events (event_type, severity, symbol, message, details_json, action_taken)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (event_type, severity, symbol, message, _to_json(details or {}), action_taken),
            )
            return int(cur.lastrowid)

    def get_risk_events(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute("SELECT * FROM risk_events ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def upsert_strategy_performance(self, metrics: dict[str, Any]) -> None:
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO strategy_performance (
                    strategy_name, symbol, mode, total_trades, winning_trades, losing_trades,
                    win_rate, profit_factor, net_profit, expectancy, avg_r_multiple,
                    max_drawdown_pct, sharpe_ratio, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(strategy_name, symbol, mode) DO UPDATE SET
                    total_trades = excluded.total_trades,
                    winning_trades = excluded.winning_trades,
                    losing_trades = excluded.losing_trades,
                    win_rate = excluded.win_rate,
                    profit_factor = excluded.profit_factor,
                    net_profit = excluded.net_profit,
                    expectancy = excluded.expectancy,
                    avg_r_multiple = excluded.avg_r_multiple,
                    max_drawdown_pct = excluded.max_drawdown_pct,
                    sharpe_ratio = excluded.sharpe_ratio,
                    updated_at = excluded.updated_at
                """,
                (
                    metrics["strategy_name"],
                    metrics["symbol"],
                    metrics["mode"],
                    int(metrics["total_trades"]),
                    int(metrics["winning_trades"]),
                    int(metrics["losing_trades"]),
                    float(metrics["win_rate"]),
                    float(metrics["profit_factor"]),
                    float(metrics["net_profit"]),
                    float(metrics["expectancy"]),
                    float(metrics["avg_r_multiple"]),
                    float(metrics["max_drawdown_pct"]),
                    float(metrics["sharpe_ratio"]),
                    _utc_now_iso(),
                ),
            )

    def insert_system_log(
        self,
        level: str,
        module: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> int:
        with self.connection() as conn:
            cur = conn.execute(
                "INSERT INTO system_logs (level, module, message, details_json) VALUES (?, ?, ?, ?)",
                (level, module, message, _to_json(details or {})),
            )
            return int(cur.lastrowid)

    def get_system_logs(self, limit: int = 100, level: str | None = None) -> list[dict[str, Any]]:
        with self.connection() as conn:
            if level:
                rows = conn.execute(
                    "SELECT * FROM system_logs WHERE level = ? ORDER BY id DESC LIMIT ?",
                    (level, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM system_logs ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(r) for r in rows]

    def set_config(self, key: str, value: Any, updated_by: str = "system") -> None:
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO bot_configuration (key, value_json, updated_at, updated_by)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at,
                    updated_by = excluded.updated_by
                """,
                (key, _to_json(value), _utc_now_iso(), updated_by),
            )

    def get_config(self, key: str, default: Any = None) -> Any:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT value_json FROM bot_configuration WHERE key = ?",
                (key,),
            ).fetchone()
        if not row:
            return default
        return json.loads(row["value_json"])
