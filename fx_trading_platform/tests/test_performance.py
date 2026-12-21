"""Regression coverage for recorded-data performance and dashboard filters."""

from datetime import datetime, timedelta, timezone
from math import isinf

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from fx_trading_platform.database import TradingRepository
from fx_trading_platform.reporting.analytics import (
    PerformanceAnalytics, PerformanceFilters, management_breakdown, periodic_returns,
    signal_summary, trade_curve, trade_summary,
)

AT = datetime(2025, 6, 2, 12, tzinfo=timezone.utc)


def signal(repo, key, *, mode="DEMO", direction="BUY", symbol="EURUSD", decision=None):
    repo.insert_signal(dict(signal_id=key, mode=mode, symbol=symbol, broker_symbol=symbol,
                            direction=direction, decision=decision or direction, score=80, confidence=.8,
                            strategy_name="breakout", timeframe="M5", reason="", created_at=AT.isoformat()))


def close(repo, key, pnl, *, ticket, at=AT, mode="DEMO", direction="BUY", symbol="EURUSD", linked=None,
          commission=0, swap=0, bracket=True):
    repo.insert_trade(dict(trade_id=key, ticket=ticket, mode=mode, symbol=symbol, broker_symbol=symbol,
                           signal_id=linked, direction=direction, strategy_name="breakout", magic_number=25,
                           volume=.1, entry_price=100, sl_price=99, tp_price=102,
                           opened_at=(AT - timedelta(hours=1)).isoformat(),
                           metadata={"initial_tp": 102} if bracket else {}))
    repo.update_trade_on_close(key, 103, pnl, commission, swap, None, "Broker close", at.isoformat())


def market(repo, symbol="EURUSD", *, change=1, gap=False):
    times = pd.date_range(AT - timedelta(minutes=5), periods=13, freq="5min")
    frame = pd.DataFrame({"timestamp": times, "open": 100., "high": 102., "low": 98., "close": 100.})
    frame.loc[12, "close"] += change
    repo.upsert_market_data(symbol, "M5", frame.drop(index=5) if gap else frame)


def test_realized_net_drawdown_and_mode_separation(tmp_path):
    repo = TradingRepository(tmp_path / "db")
    close(repo, "win", 100, ticket=1, commission=-5, swap=-1)
    close(repo, "loss", -65, ticket=2, commission=-5)
    close(repo, "flat", 5, ticket=3, commission=-5, at=AT + timedelta(hours=1), bracket=False)
    close(repo, "later-loss", -10, ticket=4, at=AT + timedelta(hours=1), direction="SELL")
    close(repo, "live", 999, ticket=5, mode="LIVE")
    close(repo, "legacy-simulation", 999, ticket=6, mode="BACKTEST")
    analytics = PerformanceAnalytics(repo)
    filters = PerformanceFilters("DEMO", AT, AT + timedelta(days=1), strategy="breakout", session="LONDON")
    trades = analytics.trades(filters)
    curve = trade_curve(trades)
    summary = trade_summary(trades, curve)
    assert (summary["Trades"], summary["Wins"], summary["Losses"], summary["Breakeven"]) == (4, 1, 2, 1)
    assert (summary["Win rate %"], summary["Net P&L"], summary["Expectancy"]) == (25, 14, 3.5)
    assert summary["Profit factor"] == 94 / 80
    assert (summary["Commission"], summary["Swap"]) == (-15, -1)
    assert (summary["Maximum drawdown"], summary["Mean reward / risk"], summary["Bracket coverage"]) == (10, 2, 2)
    assert [point["Cumulative P&L"] for point in curve] == [24, 14]
    assert periodic_returns(trades, "Weekly")[0]["Net P&L"] == 14
    assert len(analytics.trades(PerformanceFilters("DEMO", AT, AT + timedelta(hours=1),
                                                 symbol="EURUSD", direction="BUY"))) == 2
    assert not analytics.trades(PerformanceFilters("DEMO", session="ASIA"))
    assert isinf(analytics.compute("LIVE").profit_factor)
    with pytest.raises(ValueError):
        PerformanceFilters("BACKTEST")


def test_signal_accuracy_uses_closed_bars_and_preserves_unscored_signals(tmp_path):
    repo = TradingRepository(tmp_path / "db")
    market(repo)
    market(repo, "USDJPY", change=0)
    market(repo, "GBPUSD", gap=True)
    signal(repo, "correct")
    signal(repo, "incorrect", direction="SELL")
    signal(repo, "flat", symbol="USDJPY")
    signal(repo, "gap", symbol="GBPUSD")
    signal(repo, "wait", decision="WAIT")
    signal(repo, "live", mode="LIVE")
    close(repo, "linked", -20, ticket=21, linked="correct")
    analytics = PerformanceAnalytics(repo)
    filters = PerformanceFilters("DEMO")
    assert signal_summary(analytics.signals(filters, as_of=AT + timedelta(minutes=59)))["Unscored"] == 4
    assert signal_summary(analytics.signals(filters, as_of=AT + timedelta(hours=1))) == {
        "Signals": 4, "Correct": 1, "Incorrect": 1, "Flat": 1, "Unscored": 1,
        "Accuracy %": 50, "Linked positions": 1,
    }
    assert signal_summary(analytics.signals(
        PerformanceFilters("DEMO", end=AT + timedelta(minutes=45)), as_of=AT + timedelta(hours=3)
    ))["Unscored"] == 4
    assert len(analytics.signals(PerformanceFilters("LIVE", symbol="EURUSD", session="LONDON_NY_OVERLAP"),
                                 as_of=AT + timedelta(hours=2))) == 1


def test_execution_and_management_count_only_matching_broker_records(tmp_path):
    repo = TradingRepository(tmp_path / "db")
    signal(repo, "entry")
    close(repo, "closed", 25, ticket=1, linked="entry")
    close(repo, "other", -15, ticket=2, symbol="USDJPY")
    report = PerformanceAnalytics(repo)
    for action, status, link, raw in (
        ("OPEN_DEAL", "FILLED", "closed", {"execution_quality": {"adverse_slippage_points": -2}}),
        ("OPEN_DEAL", "REJECTED", None, {}),
        ("ORDER_CHECK", "REJECTED", None, {}),
        ("EXPAND_TARGET", "FILLED", "closed", {"sl_before": 99, "tp_before": 102,
                                              "broker_confirmation": {"verified_sl": 100.2, "verified_tp": 104}}),
        ("EXPAND_TARGET", "FILLED", "closed", {}),
        ("TRAIL_STOP", "REJECTED", "closed", {}),
    ):
        repo.insert_trade_execution(dict(action_type=action, status=status, trade_id=link, signal_id="entry",
                                         symbol="EURUSD", direction="BUY", requested_volume=.1, retcode=0,
                                         raw=raw, executed_at=AT.isoformat()))
    for mode, equity in (("LIVE", 100_000.), ("DEMO", 9_820.)):
        repo.insert_account_snapshot(dict(mode=mode, equity=equity, balance=equity + 10, margin=0.,
                                         free_margin=equity, margin_level=0., floating_pl=-10., captured_at=AT.isoformat()))
    filters = PerformanceFilters("DEMO", symbol="EURUSD")
    assert {row["status"] for row in report.executions(filters)} == {"FILLED", "REJECTED"}
    assert not report.executions(PerformanceFilters("LIVE"))
    cohorts, actions = management_breakdown(report.trades(filters), report.management(filters))
    assert [row["Trades"] for row in cohorts] == [1, 0]
    action, = actions
    assert (action["Trades"], action["Confirmations"], action["Stop moved to entry or better"]) == (1, 2, 1)
    assert action["Closed beyond prior TP after extension"] == 1
    assert [row["equity"] for row in report.equity(filters)] == [9_820.]


def _render(db_path):
    from pathlib import Path
    from types import SimpleNamespace

    import streamlit as st
    from fx_trading_platform.database import TradingRepository
    from fx_trading_platform.dashboard.performance import render_performance

    render_performance(st, SimpleNamespace(
        repository=TradingRepository(Path(db_path)),
        settings=SimpleNamespace(trading_mode=SimpleNamespace(value="DEMO")),
    ))


def test_performance_renders_real_metrics_and_filters_instrument(tmp_path):
    path = tmp_path / "db"
    repo = TradingRepository(path)
    signal(repo, "entry")
    market(repo)
    close(repo, "eur", 155, ticket=1, commission=-5, linked="entry")
    repo.insert_trade_execution(dict(
        trade_id="eur", action_type="OPEN_DEAL", status="FILLED", symbol="EURUSD", direction="BUY",
        requested_volume=.1, filled_volume=.1, retcode=10009, executed_at=AT.isoformat(),
    ))
    close(repo, "yen", -12, ticket=2, symbol="USDJPY")
    close(repo, "live", 42, ticket=3, mode="LIVE")
    app = AppTest.from_function(_render, args=(str(path),), default_timeout=30).run()
    assert not app.exception
    assert {m.label: m.value for m in app.metric}["Net P&L"] == "+138.00"
    assert len(app.get("plotly_chart")) == 3
    app.selectbox(key="performance_instrument_DEMO").select("EURUSD").run()
    assert not app.exception
    assert {m.label: m.value for m in app.metric}["Net P&L"] == "+150.00"
    app.selectbox(key="performance_mode").select("LIVE").run()
    assert not app.exception
    assert {m.label: m.value for m in app.metric}["Net P&L"] == "+42.00"
    app.selectbox(key="performance_mode").select("DEMO").run()
    app.session_state["performance_sections"] = "Signal accuracy"
    app.run()
    assert not app.exception
    assert {m.label: m.value for m in app.metric}["Directional accuracy"] == "100.0%"
    app.session_state["performance_sections"] = "Execution quality"
    app.run()
    assert not app.exception
    assert {m.label: m.value for m in app.metric}["Recorded fill rate"] == "100.0%"
    app.session_state["performance_sections"] = "SL / TP management"
    app.run()
    assert not app.exception
    assert app.dataframe[0].value["Trades"].tolist() == [0, 2]
