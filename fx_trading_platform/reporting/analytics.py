"""Read-only performance measures for recorded positions, signals, and broker activity."""

from __future__ import annotations

from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from statistics import mean
import sqlite3

from fx_trading_platform.config.instruments import get_instrument_definition
from fx_trading_platform.database.repository import TradingRepository
from fx_trading_platform.financial_engineering.quantitative import session_at
from fx_trading_platform.trade_monitoring.management_execution import MODIFICATIONS

SESSIONS = ("ASIA", "LONDON", "LONDON_NY_OVERLAP", "NEW_YORK", "ROLLOVER")
UTC = timezone.utc
NET_SQL = "round(t.profit + t.commission + t.swap, 8)"


@dataclass(frozen=True)
class PerformanceFilters:
    mode: str
    start: datetime | None = None
    end: datetime | None = None
    symbol: str | None = None
    strategy: str | None = None
    session: str | None = None
    direction: str | None = None

    def __post_init__(self):
        if self.mode not in ("DEMO", "LIVE"):
            raise ValueError("Choose the DEMO or LIVE ledger.")
        if any(value is not None and value.utcoffset() is None for value in (self.start, self.end)):
            raise ValueError("Performance dates require a time zone.")
        if self.start and self.end and self.start >= self.end:
            raise ValueError("The end of the date range must follow the start.")


@dataclass(frozen=True)
class PortfolioMetrics:
    mode: str
    total_trades: int
    win_rate: float
    profit_factor: float | None
    net_profit: float
    forex_vs_gold: dict
    periodic_pnl: dict


def _scope(filters, *, event, context, session_time):
    """Construct restrictions from internal SQL columns and bound user values."""
    conditions = [f"{context}.mode = :mode"]
    params = {"mode": filters.mode}
    for name, column in (("symbol", "symbol"), ("strategy", "strategy_name"), ("direction", "direction")):
        value = getattr(filters, name)
        if value:
            conditions.append(f"{context}.{column} = :{name}")
            params[name] = value
    for name, operator in (("start", ">="), ("end", "<")):
        value = getattr(filters, name)
        if value is not None:
            conditions.append(f"julianday({event}) {operator} julianday(:{name})")
            params[name] = value.isoformat()
    if filters.session:
        conditions.append(f"report_session({session_time}) = :session")
        params["session"] = filters.session
    return " AND ".join(conditions), params


def _utc_datetime(value):
    at = datetime.fromisoformat(value)
    return at.astimezone(UTC) if at.tzinfo else at.replace(tzinfo=UTC)


def _session(value):
    if not value:
        return None
    try:
        return session_at(_utc_datetime(value))
    except ValueError:
        return None


def _profit_factor(wins, losses):
    return wins / losses if losses else float("inf") if wins else None


def _summarize(rows):
    pnl = [row["net"] for row in rows]
    wins = [p for p in pnl if p > 0]
    losses = [p for p in pnl if p < 0]
    realized_r = [row["r_multiple"] for row in rows if row["r_multiple"] is not None]
    return {
        "Trades": len(pnl), "Wins": len(wins), "Losses": len(losses),
        "Breakeven": len(pnl) - len(wins) - len(losses),
        "Win rate %": len(wins) / len(pnl) * 100 if pnl else None,
        "Net P&L": sum(pnl), "Expectancy": mean(pnl) if pnl else None,
        "Profit factor": _profit_factor(sum(wins), -sum(losses)),
        "Commission": sum(row["commission"] for row in rows),
        "Swap": sum(row["swap"] for row in rows),
        "Mean realized R": mean(realized_r) if realized_r else None,
    }


def trade_breakdown(trades, group):
    groups = defaultdict(list)
    for row in trades:
        groups[row[group] or "Unknown"].append(row)
    return sorted(({group: name, **_summarize(rows)} for name, rows in groups.items()),
                  key=lambda row: row["Net P&L"], reverse=True)


def trade_curve(trades):
    by_close = defaultdict(float)
    for row in trades:
        at = _utc_datetime(row["at"])
        by_close[at] += row["net"]
    cumulative = peak = 0.0
    curve = []
    for at, pnl in sorted(by_close.items()):
        cumulative += pnl
        peak = max(peak, cumulative)
        curve.append({"Time": at, "Cumulative P&L": cumulative, "Drawdown": cumulative - peak})
    return curve


def trade_summary(trades, curve):
    ratios = []
    for row in trades:
        side = 1 if row["direction"] == "BUY" else -1
        stop, target, price = row["initial_sl"], row["initial_tp"], row["entry_price"]
        if not stop or not target or row["direction"] not in ("BUY", "SELL"):
            continue
        risk, reward = side * (price - stop), side * (target - price)
        if risk > 0 and reward > 0:
            ratios.append(reward / risk)
    return {
        **_summarize(trades),
        "Maximum drawdown": -min((point["Drawdown"] for point in curve), default=0.0),
        "Mean reward / risk": mean(ratios) if ratios else None,
        "Bracket coverage": len(ratios),
    }


def periodic_returns(trades, period):
    groups = defaultdict(list)
    for row in trades:
        day = _utc_datetime(row["at"]).date()
        if period == "Weekly":
            day -= timedelta(days=day.weekday())
        elif period == "Monthly":
            day = day.replace(day=1)
        groups[day].append(row)
    return [{"Period": day, **_summarize(rows)} for day, rows in sorted(groups.items())]


def _signal_stats(rows):
    counts = {name: sum(row["outcome"] == name for row in rows) for name in ("Correct", "Incorrect", "Flat")}
    scored = counts["Correct"] + counts["Incorrect"]
    return {
        "Signals": len(rows), **counts, "Unscored": len(rows) - sum(counts.values()),
        "Accuracy %": counts["Correct"] / scored * 100 if scored else None,
        "Linked positions": sum(row["linked"] for row in rows),
    }


def signal_breakdown(signals, group):
    groups = defaultdict(list)
    for row in signals:
        groups[row[group] or "Unknown"].append(row)
    return [{group: name, **_signal_stats(rows)} for name, rows in sorted(groups.items())]


def signal_summary(signals):
    return _signal_stats(signals)


class PerformanceAnalytics:
    def __init__(self, repository: TradingRepository) -> None:
        self._database_uri = f"{repository.db_path.resolve().as_uri()}?mode=ro"

    def compute(self, mode: str = "DEMO") -> PortfolioMetrics:
        """Overview summary without loading dashboard series or execution telemetry."""
        filters = PerformanceFilters(mode)
        rows = self._read(
            f"""SELECT t.symbol, count(*) AS trades, sum({NET_SQL} > 0) AS wins,
                       sum(max({NET_SQL}, 0)) AS gains, sum(min({NET_SQL}, 0)) AS losses,
                       sum({NET_SQL}) AS net,
                       sum(CASE WHEN julianday(t.closed_at) >= julianday('now', 'start of day')
                                THEN {NET_SQL} ELSE 0 END) AS today
                FROM trades t WHERE t.mode = ? AND t.status = 'CLOSED'
                GROUP BY t.symbol""", (filters.mode,),
        )
        assets = {key: {"trades": 0, "wins": 0, "net_profit": 0.0} for key in ("FOREX", "GOLD", "SILVER")}
        total = sum(row["trades"] for row in rows)
        for row in rows:
            defn = get_instrument_definition(row["symbol"])
            key = "GOLD" if defn and defn.is_gold else "SILVER" if defn and defn.is_metal else "FOREX"
            assets[key]["trades"] += row["trades"]
            assets[key]["wins"] += row["wins"]
            assets[key]["net_profit"] += row["net"]
        for group in assets.values():
            group["win_rate"] = group["wins"] / group["trades"] * 100 if group["trades"] else 0.0
        return PortfolioMetrics(
            mode, total, sum(row["wins"] for row in rows) / total * 100 if total else 0.0,
            _profit_factor(sum(row["gains"] for row in rows), -sum(row["losses"] for row in rows)),
            sum(row["net"] for row in rows), assets, {"today_pnl": sum(row["today"] for row in rows)},
        )

    def _read(self, sql, params):
        # Read from SQLite's WAL without taking the repository's trading-writer lock.
        with closing(sqlite3.connect(self._database_uri, uri=True, timeout=10)) as conn:
            conn.row_factory = sqlite3.Row
            conn.create_function("report_session", 1, _session, deterministic=True)
            return [dict(row) for row in conn.execute(sql, params)]

    def options(self, mode):
        rows = self._read("""
            SELECT symbol, strategy_name FROM trades WHERE mode = :mode
            UNION
            SELECT symbol, strategy_name FROM signals WHERE mode = :mode AND decision IN ('BUY', 'SELL')
        """, {"mode": mode})
        return tuple(sorted({row[column] for row in rows if row[column]}) for column in ("symbol", "strategy_name"))

    def currency(self, mode):
        rows = self._read("SELECT currency FROM account_guard WHERE mode = ?", (mode,))
        return rows[0]["currency"] if rows else None

    def trades(self, filters):
        where, params = _scope(filters, event="t.closed_at", context="t", session_time="t.opened_at")
        return self._read(f"""
            SELECT t.trade_id, t.symbol, t.strategy_name, t.direction, t.entry_price, t.r_multiple,
                   t.commission, t.swap, t.close_price, {NET_SQL} AS net,
                   t.closed_at AS at,
                   report_session(t.opened_at) AS session,
                   coalesce(json_extract(t.metadata_json, '$.initial_sl'),
                            json_extract(i.entry_json, '$.initial_sl')) AS initial_sl,
                   coalesce(json_extract(t.metadata_json, '$.initial_tp'),
                            CASE WHEN json_extract(i.entry_json, '$.provenance') = 'entry-time inputs'
                                 THEN json_extract(i.entry_json, '$.recorded_tp') END) AS initial_tp
            FROM trades t LEFT JOIN position_intelligence i USING (trade_id)
            WHERE t.status = 'CLOSED' AND julianday(t.closed_at) IS NOT NULL AND {where}
        """, params)

    def equity(self, filters):
        # Keep the first, last, and observed extrema of each display bucket.
        time = "julianday(captured_at)"
        start = f"AND {time} >= julianday(:start)" if filters.start else ""
        end = f"AND {time} < julianday(:end)" if filters.end else ""
        return self._read(f"""
            WITH samples AS (
                SELECT id, {time} AS stamp, balance, equity,
                       strftime('%Y-%m-%dT%H:%M:%f+00:00', captured_at) AS at
                FROM account_snapshots
                WHERE mode = :mode AND {time} IS NOT NULL {start} {end}
            ), bounds AS (
                SELECT min(stamp) AS first, max((max(stamp) - min(stamp)) / 500, 1.0/86400) AS step FROM samples
            ), buckets AS (
                SELECT samples.*, cast((stamp - first) / step AS integer) AS bucket
                FROM samples CROSS JOIN bounds
            ), ranked AS (
                SELECT *, row_number() OVER (PARTITION BY bucket ORDER BY stamp, id) AS first,
                       row_number() OVER (PARTITION BY bucket ORDER BY stamp DESC, id DESC) AS last,
                       row_number() OVER (PARTITION BY bucket ORDER BY equity, stamp, id) AS low,
                       row_number() OVER (PARTITION BY bucket ORDER BY equity DESC, stamp, id) AS high
                FROM buckets
            )
            SELECT at, balance, equity FROM ranked WHERE 1 IN (first, last, low, high) ORDER BY stamp, id
        """, {"mode": filters.mode, "start": filters.start.isoformat() if filters.start else None,
              "end": filters.end.isoformat() if filters.end else None})

    def signals(self, filters, as_of=None):
        where, params = _scope(filters, event="s.created_at", context="s", session_time="s.created_at")
        as_of = as_of or datetime.now(UTC)
        params["cutoff"] = min(as_of, filters.end or as_of).isoformat()
        return self._read(f"""
            WITH issued AS (
                SELECT s.signal_id, s.mode, s.symbol, s.strategy_name, s.direction, s.created_at,
                       report_session(s.created_at) AS session,
                       strftime('%Y-%m', s.created_at) AS month,
                       (unixepoch(s.created_at) / 300) * 300 - 300 AS start_bar
                FROM signals s WHERE s.decision IN ('BUY', 'SELL') AND s.direction = s.decision
                    AND julianday(s.created_at) IS NOT NULL
                    AND julianday(s.created_at) <= julianday(:cutoff) AND {where}
            )
            SELECT s.signal_id, s.symbol, s.strategy_name, s.direction, s.month, s.session,
                   EXISTS(SELECT 1 FROM trades t WHERE t.signal_id = s.signal_id AND t.mode = s.mode
                          AND t.ticket > 0 AND julianday(t.opened_at) <= julianday(:cutoff)) AS linked,
                   CASE WHEN first.close > 0 AND last.close > 0 AND (
                            SELECT count(*) FROM market_data m
                            WHERE m.symbol = s.symbol AND m.timeframe = 'M5'
                              AND m.timestamp BETWEEN first.timestamp AND last.timestamp
                              AND substr(m.timestamp, 18, 3) = '00Z'
                              AND cast(substr(m.timestamp, 15, 2) AS integer) % 5 = 0
                         ) = 13 THEN
                       CASE WHEN last.close = first.close THEN 'Flat'
                            WHEN (last.close > first.close) = (s.direction = 'BUY') THEN 'Correct'
                            ELSE 'Incorrect' END
                   END AS outcome
            FROM issued s
            LEFT JOIN market_data first ON first.symbol = s.symbol AND first.timeframe = 'M5'
                AND first.timestamp = strftime('%Y-%m-%dT%H:%M:%SZ', s.start_bar, 'unixepoch')
            LEFT JOIN market_data last ON last.symbol = s.symbol AND last.timeframe = 'M5'
                AND last.timestamp = strftime('%Y-%m-%dT%H:%M:%SZ', s.start_bar + 3600, 'unixepoch')
                AND s.start_bar + 3900 <= unixepoch(:cutoff)
        """, params)

    def executions(self, filters):
        # A successful entry has a trade link. Failed submissions can have only a signal link.
        query = """
            SELECT strftime('%Y-%m-%dT%H:%M:%f+00:00', e.executed_at) AS at,
                   e.symbol, e.status, e.retcode,
                   json_extract(e.raw_json, '$.execution_quality') AS quality
            FROM trade_executions e {join}
            WHERE e.action_type = 'OPEN_DEAL' AND {where}
        """
        trade, params = _scope(filters, event="e.executed_at", context="t", session_time="t.opened_at")
        signal, _ = _scope(filters, event="e.executed_at", context="s", session_time="s.created_at")
        return self._read(query.format(join="JOIN trades t USING (trade_id)", where=trade) + " UNION ALL " +
                          query.format(join="JOIN signals s USING (signal_id)",
                                       where=f"e.trade_id IS NULL AND {signal}") + " ORDER BY at", params)

    def management(self, filters):
        where, params = _scope(filters, event="t.closed_at", context="t", session_time="t.opened_at")
        actions = ", ".join(f"'{name}'" for name in sorted(MODIFICATIONS | {"PARTIAL_TP"}))
        return self._read(f"""
            SELECT e.trade_id, e.action_type,
                   json_extract(e.raw_json, '$.broker_confirmation.verified_sl') AS stop,
                   json_extract(e.raw_json, '$.broker_confirmation.verified_tp') AS target,
                   json_extract(e.raw_json, '$.sl_before') AS prior_stop,
                   json_extract(e.raw_json, '$.tp_before') AS prior_target
            FROM trade_executions e JOIN trades t USING (trade_id)
            WHERE t.status = 'CLOSED' AND julianday(t.closed_at) IS NOT NULL
              AND e.status IN ('FILLED', 'PARTIAL') AND e.action_type IN ({actions}) AND {where}
        """, params)


def management_breakdown(trades, activity):
    applied = defaultdict(set)
    confirmations = defaultdict(int)
    protected = defaultdict(set)
    extended = defaultdict(set)
    indexed = {row["trade_id"]: row for row in trades}
    for event in activity:
        trade_id, action = event["trade_id"], event["action_type"]
        trade = indexed.get(trade_id)
        if trade is None:
            continue
        applied[action].add(trade_id)
        confirmations[action] += 1
        side = 1 if trade["direction"] == "BUY" else -1
        if event["stop"] and side * (event["stop"] - trade["entry_price"]) >= 0:
            if not event["prior_stop"] or side * (event["stop"] - event["prior_stop"]) > 0:
                protected[action].add(trade_id)
        if event["target"] and event["prior_target"] and trade["close_price"]:
            if (side * (event["target"] - event["prior_target"]) > 0
                    and side * (trade["close_price"] - event["prior_target"]) > 0):
                extended[action].add(trade_id)
    treated = {trade_id for ids in applied.values() for trade_id in ids}
    cohorts = [
        {"Cohort": group, **_summarize(rows)}
        for group, rows in (
            ("Confirmed SL/TP action", [t for t in trades if t["trade_id"] in treated]),
            ("No confirmed SL/TP action recorded", [t for t in trades if t["trade_id"] not in treated]),
        )
    ]
    actions = [{
        "Action": action, "Confirmations": confirmations[action], "Stop moved to entry or better": len(protected[action]),
        "Closed beyond prior TP after extension": len(extended[action]),
        **_summarize([indexed[key] for key in sorted(ids)]),
    } for action, ids in sorted(applied.items())]
    return cohorts, actions
