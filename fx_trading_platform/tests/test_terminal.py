"""Regression coverage for the shared terminal lifecycle and dashboard routes."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Event, Thread

import pandas as pd
from streamlit.testing.v1 import AppTest
from streamlit.web import bootstrap

from fx_trading_platform.application import terminal
from fx_trading_platform.application.orchestrator import BotStatus, CycleSummary, TradingOrchestrator
from fx_trading_platform.config import AppSettings, TradingMode
from fx_trading_platform.mt5.client import TIMEFRAME_MAP
from fx_trading_platform.tests.mock_mt5 import MockMT5Backend, MockMT5Config, generate_synthetic_ohlcv


def make_orchestrator(settings):
    settings.notifications.desktop_enabled = False
    return TradingOrchestrator(
        settings=settings,
        mt5_backend=MockMT5Backend(),
        news_http_getter=lambda url, timeout: "<rss><channel></channel></rss>",
        calendar_http_getter=lambda url, timeout: "[]",
    )


def test_combined_terminal_lifecycle_and_duplicate_engine(tmp_path, monkeypatch):
    settings = AppSettings(base_dir=tmp_path)
    settings.ensure_directories()
    orch = make_orchestrator(settings)
    duplicate = make_orchestrator(settings)
    monkeypatch.setattr(terminal, "TradingOrchestrator", lambda settings: orch)
    monkeypatch.setattr(bootstrap, "load_config_options", lambda **kwargs: None)
    opened = []

    def check_server_start(path, *args):
        assert path.endswith("app.py")
        assert terminal.active_orchestrator is orch
        assert orch.settings.trading_mode == TradingMode.DEMO
        assert orch.mt5_client.is_connected
        job = orch._scheduler.get_job("trading_cycle")
        assert job.trigger.interval == timedelta(seconds=240)
        assert orch.next_scan_at == job.next_run_time
        assert job.max_instances == 1 and job.coalesce
        assert not duplicate.start()
        assert "already owns" in duplicate.start_error
        orch.stop()
        assert orch.start()
        assert orch._scheduler.get_job("trading_cycle").trigger.interval == timedelta(seconds=240)
        opened.append(path)

    monkeypatch.setattr(bootstrap, "run", check_server_start)
    assert terminal.launch_terminal(settings) == 0
    assert opened and terminal.active_orchestrator is None
    assert not orch.mt5_client.is_connected


def test_manual_and_scheduled_scans_do_not_overlap(tmp_path, monkeypatch):
    settings = AppSettings(base_dir=tmp_path)
    orch = make_orchestrator(settings)
    duplicate = make_orchestrator(settings)
    entered, leave = Event(), Event()

    def blocked_cycle(now, instruments_limit, *, scheduled):
        entered.set()
        leave.wait(timeout=5)
        return CycleSummary(now.isoformat(), True, 1, 0, 0, 0, 0)

    monkeypatch.setattr(orch, "_run_cycle", blocked_cycle)
    worker = Thread(target=orch._scheduled_cycle)
    worker.start()
    try:
        assert entered.wait(timeout=5)
        assert orch.run_cycle().errors == ["A scan is already in progress."]
        assert duplicate.run_cycle().errors == ["A scan is already in progress."]
    finally:
        leave.set()
        worker.join(timeout=5)
    assert not worker.is_alive()
    assert orch.run_cycle().instruments_scanned == 1


def test_real_account_order_guard_covers_management_actions(tmp_path, monkeypatch):
    backend = MockMT5Backend(MockMT5Config(trade_mode=2))
    orch = TradingOrchestrator(settings=AppSettings(base_dir=tmp_path), mt5_backend=backend)
    assert orch.mt5_client.connect()

    def unexpected_order(request):
        raise AssertionError("A DEMO client forwarded a real-account order")

    monkeypatch.setattr(backend, "order_send", unexpected_order)
    assert "SAFETY BLOCK" in orch.mt5_client.order_send({"action": 6}).comment


def test_dashboard_routes_and_live_data(tmp_path, monkeypatch):
    orch = make_orchestrator(AppSettings(base_dir=tmp_path))
    assert orch.initialize()
    monkeypatch.setattr(terminal, "active_orchestrator", orch)
    now = datetime.now(timezone.utc)
    orch.repository.insert_currency_strength_batch([{
        "currency": "USD", "rank": 1, "combined_score": 2.5,
        "technical_score": 2.0, "fundamental_score": 0.5,
    }])
    orch.repository.upsert_economic_event({
        "event_hash": "calendar-1", "title": "Employment data", "currency": "USD", "source": "Test calendar",
        "scheduled_at": (now + timedelta(hours=1)).isoformat(),
    })
    orch.repository.upsert_news_article({
        "article_hash": "news-1", "title": "Rates outlook <updated>",
        "source": "Test news", "published_at": now.isoformat(),
    })
    orch.repository.insert_signal({
        "signal_id": "terminal-signal", "symbol": "EURUSD", "broker_symbol": "EURUSDm",
        "direction": "BUY", "decision": "WAIT", "score": 65, "confidence": 0.65,
        "strategy_name": "trend_following", "timeframe": "M5", "reason": "Awaiting confirmation",
        "evidence": {"entry_reasons": ["Price < trigger"], "score_breakdown": {"trend": 15}},
    })

    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "dashboard" / "app.py")).run()
    assert not app.exception
    assert app.title[0].value == "Market Overview"
    assert any("Employment data" in item.value for item in app.markdown)
    assert any("Rates outlook &lt;updated&gt;" in item.value for item in app.markdown)
    assert any("ticker-strength" in item.value and "+2.50" in item.value for item in app.markdown)
    assert any("strength-row" in item.value and "+2.50" in item.value for item in app.markdown)
    assert all(button.label != "Scan now" for button in app.button)
    first_quotes = app.dataframe[0].value.set_index("Instrument")

    backend = orch.mt5_client._backend
    backend._ticks["EURUSDm"].bid = 1.125
    backend._ticks["EURUSDm"].ask = 1.1252
    backend._ticks["EURUSDm"].time = int(now.timestamp())
    app.run()
    assert not app.exception
    assert app.dataframe[0].value.set_index("Instrument").loc["EURUSD", "Bid"] == 1.125
    assert first_quotes.loc["EURUSD", "Bid"] != 1.125

    headings = {
        "Markets": "Live Market Monitor",
        "Signals": "Trading Signals",
        "Intelligence": "News and Fundamental Intelligence",
        "Positions": "Open Positions (Bot Managed)",
        "Performance": "Performance Analytics",
        "Journal": "Trade Journal",
        "Settings": "System Configuration",
        "Controls": "System Health & Operator Controls",
    }
    for route, heading in headings.items():
        app.segmented_control(key="terminal_navigation").set_value(route).run()
        assert not app.exception, route
        assert app.subheader[0].value == heading
        assert not app.get("json"), route
        if route == "Signals":
            assert any("Price &lt; trigger" in item.value for item in app.markdown)
        if route == "Controls":
            assert any("<dt>Mapped instruments</dt>" in item.value for item in app.markdown)

    app.segmented_control(key="terminal_navigation").set_value("Settings").run()
    assert "Strategies" not in app.segmented_control(key="terminal_navigation").options
    next(widget for widget in app.number_input if widget.label == "Max Simultaneous Trades").set_value(2)
    next(button for button in app.button if button.label == "Apply Risk Settings").click().run()
    assert not app.exception
    assert orch.risk_manager.risk.max_simultaneous_positions == 2
    assert orch.repository.get_config("risk_settings")["max_simultaneous_positions"] == 2
    assert any("Risk limits applied" in item.value for item in app.toast)


def test_paginated_signals_and_historical_trade_chart(tmp_path, monkeypatch):
    orch = make_orchestrator(AppSettings(base_dir=tmp_path))
    assert orch.initialize()
    monkeypatch.setattr(terminal, "active_orchestrator", orch)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    for index in range(16):
        orch.repository.insert_signal({
            "signal_id": f"sig-{index}", "symbol": "EURUSD", "broker_symbol": "EURUSDm",
            "direction": "SELL", "decision": "SELL", "score": 90, "confidence": .9,
            "entry_price": 1.105, "sl_price": 1.11, "tp1_price": 1.095,
            "strategy_name": "trend_following", "timeframe": "H1",
            "reason": "Recorded short setup", "created_at": (now - timedelta(minutes=index)).isoformat(),
        })
    orch.repository.insert_trade({
        "trade_id": "journal-short", "signal_id": "sig-0", "ticket": 44, "magic_number": 20261208,
        "symbol": "EURUSD", "broker_symbol": "EURUSDm", "direction": "SELL", "volume": .01,
        "entry_price": 1.105, "sl_price": 1.106, "tp_price": 1.095, "strategy_name": "trend_following",
        "opened_at": now.isoformat(), "status": "CLOSED",
    })
    bars = pd.DataFrame(generate_synthetic_ohlcv("EURUSDm", "H1", count=120, end_time=now + timedelta(hours=10)))
    bars["timestamp"] = pd.to_datetime(bars["time"], utc=True, unit="s")
    orch.repository.upsert_market_data("EURUSD", "H1", bars)
    assert orch.repository.get_market_data("EURUSD", "H1", through=now)["timestamp"].max() <= now

    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "dashboard" / "app.py")).run()
    assert not app.exception
    assert app.get("plotly_chart")
    app.segmented_control(key="terminal_navigation").set_value("Signals").run()
    assert len(app.dataframe[0].value) == 14
    app.button(key="signals_ALL_next").click().run()
    assert len(app.dataframe[0].value) == 2
    app.button(key="signals_ALL_prev").click().run()
    assert len(app.dataframe[0].value) == 14
    app.segmented_control(key="terminal_navigation").set_value("Journal").run()
    assert not app.exception
    chart = app.get("plotly_chart")[0]
    figure = json.loads(chart.proto.spec)
    assert any(trace.get("name") == "SHORT / SELL" for trace in figure["data"])
    assert any(item["text"] == "Planned stop" for item in figure["layout"]["annotations"])

    orch.mt5_client._backend.set_rates("EURUSDm", TIMEFRAME_MAP["H1"], bars.to_dict("records"))
    app.segmented_control(key="terminal_navigation").set_value("Performance").run()
    next(button for button in app.button if button.label == "Run Causal Historical Backtest").click().run()
    assert not app.exception
    assert any(heading.value == "Backtest Results" for heading in app.subheader)

    app.segmented_control(key="terminal_navigation").set_value("Controls").run()
    next(button for button in app.button if button.label == "Start Bot").click().run()
    try:
        assert orch.status == BotStatus.RUNNING
        next(button for button in app.button if button.label == "Pause").click().run()
        assert orch.status == BotStatus.PAUSED
        next(button for button in app.button if button.label == "Resume").click().run()
        assert orch.status == BotStatus.RUNNING
        next(button for button in app.button if button.label == "EMERGENCY STOP").click().run()
        assert orch.status == BotStatus.EMERGENCY_STOPPED
        next(button for button in app.button if button.label == "Close All Bot Positions").click().run()
        assert any("Enter the confirmation phrase" in item.value for item in app.toast)
        next(button for button in app.button if button.label == "Stop").click().run()
        assert not app.exception
        assert orch.status == BotStatus.STOPPED
    finally:
        if orch.next_scan_at:
            orch.stop(wait=True)
