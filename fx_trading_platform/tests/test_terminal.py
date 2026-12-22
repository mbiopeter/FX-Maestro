"""Regression coverage for the shared terminal lifecycle and dashboard routes."""

import asyncio
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Event, Thread

import pandas as pd
import pytest
from apscheduler.events import EVENT_JOB_EXECUTED
from streamlit.testing.v1 import AppTest
from streamlit.web import bootstrap

from fx_trading_platform import main as cli
from fx_trading_platform.application import orchestrator, terminal
from fx_trading_platform.application.orchestrator import BotStatus, CycleSummary, TradingOrchestrator
from fx_trading_platform.config import AppSettings, TradingMode
from fx_trading_platform.mt5.client import RealMT5Backend, TIMEFRAME_MAP
from fx_trading_platform.tests.mock_mt5 import MockMT5Backend, MockMT5Config, generate_synthetic_ohlcv


def make_orchestrator(settings, **kwargs):
    settings.notifications.desktop_enabled = False
    return TradingOrchestrator(
        settings=settings,
        mt5_backend=MockMT5Backend(MockMT5Config(trade_mode=2 if settings.trading_mode == TradingMode.LIVE else 0)),
        news_http_getter=lambda url, timeout: "<rss><channel></channel></rss>",
        calendar_http_getter=lambda url, timeout: "[]",
        **kwargs,
    )


@pytest.mark.parametrize("mode", [TradingMode.DEMO, TradingMode.LIVE])
def test_combined_terminal_lifecycle_and_duplicate_engine(tmp_path, monkeypatch, mode):
    settings = AppSettings(base_dir=tmp_path, trading_mode=mode)
    settings.ensure_directories()
    orch = make_orchestrator(settings)
    duplicate = make_orchestrator(settings)
    monkeypatch.setattr(terminal, "TradingOrchestrator", lambda settings: orch)
    monkeypatch.setattr(bootstrap, "load_config_options", lambda **kwargs: None)
    opened = []

    def check_server_start(path, *args):
        assert path.endswith("app.py")
        assert terminal.active_orchestrator is orch
        assert orch.settings.trading_mode == mode
        assert orch.mt5_client.is_connected
        job = orch._scheduler.get_job("trading_cycle")
        assert timedelta(minutes=4, seconds=55) < job.next_run_time - datetime.now(timezone.utc) <= timedelta(minutes=5)
        assert orch.next_scan_at == job.next_run_time
        assert job.max_instances == 1
        assert not duplicate.start()
        assert "already owns" in duplicate.start_error
        orch.stop()
        assert orch.start()
        assert timedelta(minutes=4, seconds=55) < orch.next_scan_at - datetime.now(timezone.utc) <= timedelta(minutes=5)
        opened.append(path)

    monkeypatch.setattr(bootstrap, "run", check_server_start)
    assert terminal.launch_terminal(settings) == 0
    assert opened and terminal.active_orchestrator is None
    assert not orch.mt5_client.is_connected


def test_service_terminal_starts_with_a_fresh_data_directory(tmp_path, monkeypatch):
    settings = AppSettings(base_dir=tmp_path / "installed")
    monkeypatch.setattr(terminal, "TradingOrchestrator", make_orchestrator)
    monkeypatch.setattr(bootstrap, "load_config_options", lambda **kwargs: None)
    options = {}

    def capture_server_options(path, is_hello, args, flag_options):
        options.update(flag_options)
        assert terminal.active_orchestrator.notifier.desktop_toasts_in_dashboard

    monkeypatch.setattr(bootstrap, "run", capture_server_options)
    assert terminal.launch_terminal(settings, service=True) == 0
    assert settings.resolved_db_path.is_file()
    assert options["server_headless"] is True
    assert options["server_address"] == "127.0.0.1"
    assert options["server_port"] == 18753
    assert options["server_baseUrlPath"] == "fx-maestro"


@pytest.mark.parametrize("account_switch", [False, True])
def test_linux_boot_dashboard_preserves_paused_engine_on_shutdown(tmp_path, monkeypatch, account_switch):
    from streamlit.web.server import server

    settings = AppSettings(base_dir=tmp_path)
    orch = make_orchestrator(settings, boot_account=True)
    assert orch.repository.bind_ledger("DEMO", orch.mt5_client.get_account_info())
    orch.repository.set_config("bot_runtime_state", {"status": BotStatus.PAUSED.value})
    backend = orch.mt5_client._backend
    original_account_info = backend.account_info
    stop_file = tmp_path / "stop"
    options = {}
    events = []

    class BootDashboard:
        def __init__(self, path, is_hello):
            assert Path(path).name == "app.py"
            self.stopped = asyncio.get_running_loop().create_future()

        async def start(self):
            assert terminal.active_orchestrator is orch
            assert orch.status == BotStatus.PAUSED
            events.append("start")
            if account_switch:
                switched = original_account_info()
                switched.login += 1
                monkeypatch.setattr(backend, "account_info", lambda: switched)
            else:
                stop_file.touch()

        def stop(self):
            events.append("stop")
            self.stopped.set_result(None)

    monkeypatch.setattr(terminal, "TradingOrchestrator", lambda settings, **kwargs: orch)
    monkeypatch.setattr(bootstrap, "load_config_options", lambda flag_options: options.update(flag_options))
    monkeypatch.setattr(server, "Server", BootDashboard)

    assert terminal.launch_terminal(settings, stop_file=stop_file) == 0
    assert events == ["start", "stop"]
    assert options["server_headless"] is True
    assert options["server_address"] == "127.0.0.1"
    assert options["server_port"] == 8501
    assert orch.repository.get_config("bot_runtime_state")["status"] == BotStatus.PAUSED.value
    assert terminal.active_orchestrator is None
    assert not orch.mt5_client.is_connected


@pytest.mark.parametrize("account_type, expected_mode", [(0, TradingMode.DEMO), (2, TradingMode.LIVE)])
def test_terminal_uses_signed_in_account_and_reconciles_offline_closure(tmp_path, monkeypatch, account_type, expected_mode):
    configured_mode = TradingMode.DEMO if expected_mode == TradingMode.LIVE else TradingMode.LIVE
    settings = AppSettings(base_dir=tmp_path, trading_mode=configured_mode,
                           mt5={"login": 123, "password": "unused", "server": "unused"})
    native = MockMT5Backend(MockMT5Config(trade_mode=account_type))
    backend = RealMT5Backend.__new__(RealMT5Backend)
    backend._mt5 = native
    request = {"action": 1, "symbol": "EURUSDm", "type": 0, "volume": .02,
               "sl": 1.083, "tp": 1.089, "magic": settings.mt5.magic_number}
    opened = native.order_send(request)
    native.simulate_position_close(opened.order, close_price=request["tp"], reason="TP")

    original_initialize = native.initialize

    def attach(**kwargs):
        assert not {"login", "password", "server"}.intersection(kwargs)
        return original_initialize(**kwargs)

    monkeypatch.setattr(native, "initialize", attach)

    def build_orchestrator(settings):
        settings.notifications.desktop_enabled = False
        orch = TradingOrchestrator(settings=settings, mt5_backend=backend,
                                   news_http_getter=lambda *_: "<rss><channel></channel></rss>",
                                   calendar_http_getter=lambda *_: "[]")
        orch.repository.insert_trade({"trade_id": "closed-offline", "ticket": opened.order,
                                      "magic_number": request["magic"], "symbol": "EURUSD", "broker_symbol": "EURUSDm",
                                      "direction": "BUY", "volume": .02, "entry_price": opened.price,
                                      "sl_price": request["sl"], "tp_price": request["tp"],
                                      "mode": expected_mode.value, "strategy_name": "trend_following"})
        return orch

    def run_dashboard(*_):
        orch = terminal.active_orchestrator
        assert orch.settings.trading_mode == expected_mode
        assert orch.position_monitor.mode == expected_mode.value
        trade, = orch.repository.get_trades(mode=expected_mode.value)
        assert trade["status"] == "CLOSED" and trade["profit"] == native._deals[-1].profit > 0
        account = native.account_info()
        account.login += 1
        monkeypatch.setattr(native, "account_info", lambda: account)
        assert "SAFETY BLOCK" in orch.mt5_client.order_send(request).comment
        assert len(native.sent_requests) == 1

    monkeypatch.setattr(terminal, "TradingOrchestrator", build_orchestrator)
    monkeypatch.setattr(bootstrap, "load_config_options", lambda **_: None)
    monkeypatch.setattr(bootstrap, "run", run_dashboard)
    monkeypatch.setattr(cli, "load_settings", lambda: settings)
    monkeypatch.setattr(sys, "argv", ["fx-maestro", "--terminal"])
    assert cli.main() == 0


def test_manual_and_scheduled_scans_do_not_overlap(tmp_path, monkeypatch):
    settings = AppSettings(base_dir=tmp_path)
    orch = make_orchestrator(settings)
    duplicate = make_orchestrator(settings)
    entered, leave = Event(), Event()

    def blocked_cycle(now, instruments_limit, *, scheduled, execution_time=None):
        entered.set()
        leave.wait(timeout=5)
        return CycleSummary(now.isoformat(), True, 1, 0, 0, 0, 0)

    monkeypatch.setattr(orch, "_run_cycle", blocked_cycle)
    worker = Thread(target=orch.run_cycle, kwargs={"scheduled": True})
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


@pytest.mark.parametrize("stop_during_scan", [False, True])
def test_scan_countdown_starts_at_completion(tmp_path, monkeypatch, stop_during_scan):
    orch = make_orchestrator(AppSettings(base_dir=tmp_path))
    clock = datetime.now(timezone.utc)
    entered, leave, finished = Event(), Event(), Event()

    class ScanClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock.astimezone(tz)

    def scan(now, instruments_limit, *, scheduled, execution_time=None):
        assert scheduled
        entered.set()
        assert leave.wait(timeout=5)
        return CycleSummary(now.isoformat(), True, 1, 0, 0, 0, 0)

    monkeypatch.setattr(orchestrator, "datetime", ScanClock)
    monkeypatch.setattr(orch, "_run_cycle", scan)
    assert orch.start()
    scheduler = orch._scheduler
    scheduler.add_listener(lambda event: finished.set() if event.job_id == "trading_cycle" else None, EVENT_JOB_EXECUTED)
    stopping = Event()
    shutdown = scheduler.shutdown

    def mark_shutdown(wait):
        stopping.set()
        shutdown(wait=wait)

    monkeypatch.setattr(scheduler, "shutdown", mark_shutdown)
    stop_worker = Thread(target=orch.stop, kwargs={"wait": True}, daemon=True)
    try:
        assert orch.next_scan_at == clock + timedelta(minutes=5)
        scheduler.get_job("trading_cycle").modify(next_run_time=datetime.now(timezone.utc))
        assert entered.wait(timeout=5)
        clock += timedelta(minutes=8)
        assert orch.scan_in_progress
        assert orch.next_scan_at is None
        assert scheduler.get_job("trading_cycle") is None
        if stop_during_scan:
            stop_worker.start()
            assert stopping.wait(timeout=5)
        leave.set()
        assert finished.wait(timeout=5)
        assert not orch.scan_in_progress
        if stop_during_scan:
            stop_worker.join(timeout=5)
            assert not stop_worker.is_alive()
            assert orch.next_scan_at is None
            assert scheduler.get_job("trading_cycle") is None
        else:
            assert orch.next_scan_at == clock + timedelta(minutes=5)
    finally:
        leave.set()
        if not stop_worker.ident:
            orch.stop(wait=True)


def test_scheduler_retries_only_a_pre_scan_failure(tmp_path, monkeypatch):
    orch = make_orchestrator(AppSettings(base_dir=tmp_path))
    assert orch.start(interval_seconds=240)
    scheduler = orch._scheduler

    def fire_scan():
        job = scheduler.get_job("trading_cycle")
        job.remove()
        job.func(*job.args)

    def disconnected(*, scheduled):
        return CycleSummary("", False, 0, 0, 0, 0, 0, ["MT5 unavailable"])

    try:
        monkeypatch.setattr(orch, "run_cycle", disconnected)
        fire_scan()
        assert timedelta() < orch.next_scan_at - datetime.now(timezone.utc) <= timedelta(seconds=15)
        fire_scan()
        assert orch.next_scan_at - datetime.now(timezone.utc) > timedelta(seconds=15)
        monkeypatch.setattr(orch, "run_cycle", lambda **kwargs: CycleSummary("", True, 2, 1, 1, 1, 0, ["partial error"]))
        fire_scan()
        assert orch.next_scan_at - datetime.now(timezone.utc) > timedelta(seconds=15)
    finally:
        orch.stop(wait=True)


@pytest.mark.parametrize("mode, account_type", [(TradingMode.DEMO, 2), (TradingMode.LIVE, 0)])
def test_account_mode_guard_covers_management_actions(tmp_path, monkeypatch, mode, account_type):
    backend = MockMT5Backend(MockMT5Config(trade_mode=account_type))
    orch = TradingOrchestrator(settings=AppSettings(base_dir=tmp_path, trading_mode=mode), mt5_backend=backend)
    assert orch.mt5_client.connect()

    def unexpected_order(request):
        raise AssertionError("The client forwarded an order to a mismatched account")

    monkeypatch.setattr(backend, "order_send", unexpected_order)
    assert "SAFETY BLOCK" in orch.mt5_client.order_send({"action": 6}).comment
    assert not orch.start()
    assert "matching" in orch.start_error


def test_overview_price_chart_defaults_to_an_open_position(tmp_path, monkeypatch):
    orch = make_orchestrator(AppSettings(base_dir=tmp_path))
    assert orch.initialize()
    monkeypatch.setattr(terminal, "active_orchestrator", orch)
    app = AppTest.from_file(
        Path(__file__).resolve().parents[1] / "dashboard" / "app.py", default_timeout=30,
    ).run()
    assert not app.exception
    assert app.selectbox(key="workspace_symbol").value == "EURUSD"

    backend = orch.mt5_client._backend
    backend.order_send({
        "action": 1, "symbol": "USDJPYm", "type": 0, "volume": .02,
        "magic": orch.settings.mt5.magic_number,
    })
    app.run()
    assert not app.exception
    assert app.selectbox(key="workspace_symbol").value == "USDJPY"

    app.selectbox(key="workspace_symbol").select("XAUUSD").run()
    app.run()
    assert not app.exception
    assert app.selectbox(key="workspace_symbol").value == "XAUUSD"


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

    app = AppTest.from_file(
        Path(__file__).resolve().parents[1] / "dashboard" / "app.py", default_timeout=30,
    ).run()
    assert not app.exception
    assert not app.title
    assert any(heading.value == "Price Chart" for heading in app.subheader)
    assert any("Employment data" in item.value for item in app.markdown)
    assert any("Rates outlook &lt;updated&gt;" in item.value for item in app.markdown)
    assert any("ticker-strength" in item.value and "+2.50" in item.value for item in app.markdown)
    assert any("strength-row" in item.value and "+2.50" in item.value for item in app.markdown)
    assert all(button.label != "Scan now" for button in app.button)
    app.selectbox(key="workspace_symbol").select("XAUUSD").run()
    app.button(key="expand_chart_workspace").click().run()
    assert not app.exception
    assert not any(widget.key == "workspace_symbol" for widget in app.selectbox)
    assert any("terminal-ticker" in item.value for item in app.markdown)
    app.run()
    assert app.session_state["workspace_symbol"] == "XAUUSD"
    assert app.button(key="expand_chart_workspace").label == "Exit full screen"
    app.button(key="expand_chart_workspace").click().run()
    assert app.button(key="expand_chart_workspace").label == "Full screen"
    assert app.selectbox(key="workspace_symbol").value == "XAUUSD"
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
        "Intelligence": None,
        "Positions": "Open Positions (Bot Managed)",
        "Performance": "Performance Analytics",
        "Journal": "Trade Journal",
        "Settings": "System Configuration",
        "Controls": "System Health & Operator Controls",
    }
    for route, heading in headings.items():
        app.segmented_control(key="terminal_navigation").set_value(route).run()
        assert not app.exception, route
        if heading:
            assert app.subheader and app.subheader[0].value == heading, route
        else:
            assert app.button(key="calendar_today").label == "Today"
            assert any(panel.label == "Historical learning and calibration" for panel in app.expander)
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

    def click_setting(label):
        next(button for button in app.button if button.label == label).click().run()
        assert not app.exception

    click_setting("Select all")
    assert app.checkbox(key="strategy_enabled_donchian_turtle").value
    click_setting("Deselect all")
    assert not app.checkbox(key="strategy_enabled_fibonacci_trend").value
    click_setting("Restore defaults")
    assert app.checkbox(key="strategy_enabled_fibonacci_trend").value
    assert app.checkbox(key="strategy_enabled_donchian_turtle").value
    app.checkbox(key="strategy_enabled_donchian_turtle").check()
    click_setting("Save strategy settings")
    assert orch.repository.get_config("signal_settings")["enabled_strategies"]["donchian_turtle"]

    assert not any(widget.label.endswith("(R)") for widget in app.number_input)
    next(widget for widget in app.number_input if widget.label == "Structure buffer (ATR)").set_value(1.2)
    click_setting("Save trade management settings")
    assert orch.position_monitor.management.structure_buffer_atr == 1.2


@pytest.mark.parametrize("archive_timeframe", ["H1", "M15", None])
def test_paginated_signals_and_historical_trade_chart(tmp_path, monkeypatch, archive_timeframe):
    orch = make_orchestrator(AppSettings(base_dir=tmp_path))
    assert orch.initialize()
    monkeypatch.setattr(terminal, "active_orchestrator", orch)
    now = datetime.now(timezone.utc).replace(minute=30, second=0, microsecond=0)
    for index in range(16):
        orch.repository.insert_signal({
            "signal_id": f"sig-{index}", "symbol": "EURUSD", "broker_symbol": "EURUSDm",
            "direction": "SELL", "decision": "SELL", "score": 90, "confidence": .9,
            "entry_price": 1.105, "sl_price": 1.11, "tp1_price": 1.095,
            "strategy_name": "trend_following", "timeframe": archive_timeframe or "M15",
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
    orch.mt5_client._backend.set_rates("EURUSDm", TIMEFRAME_MAP["H1"], bars.to_dict("records"))
    orch.repository.upsert_market_data("EURUSD", "H1", bars)
    assert orch.repository.get_market_data("EURUSD", "H1", through=now)["timestamp"].max() <= now
    intraday = pd.DataFrame(generate_synthetic_ohlcv("EURUSDm", "M15", count=120, end_time=now))
    intraday["timestamp"] = pd.to_datetime(intraday["time"], utc=True, unit="s")
    orch.repository.upsert_market_data("EURUSD", "M15", intraday)
    if archive_timeframe:
        source = bars if archive_timeframe == "H1" else intraday
        interval = timedelta(hours=1) if archive_timeframe == "H1" else timedelta(minutes=15)
        archived = source.loc[source["timestamp"] <= now - interval].tail(90).to_dict("records")
        orch.repository.insert_screenshot({
            "signal_id": "sig-0", "trade_id": "journal-short", "symbol": "EURUSD",
            "stage": "PRE_EXECUTION", "timeframe": archive_timeframe, "file_path": str(tmp_path / "entry.png"),
            "metadata": {"entry_analysis": {
                "timeframe": archive_timeframe, "candles": archived,
                "levels": [{"title": "Resistance", "price": 1.109, "color": "#888888"}],
                "zones": [{"bottom": 1.105, "top": 1.109, "fill": "rgba(255,0,0,.1)"}],
            }},
        })

    app = AppTest.from_file(
        Path(__file__).resolve().parents[1] / "dashboard" / "app.py", default_timeout=30,
    ).run()
    assert not app.exception
    live = json.loads(app.get("bidi_component")[0].proto.json)
    assert live["candles"] and not live["emas"] and not live["zones"]
    app.segmented_control(key="terminal_navigation").set_value("Signals").run()
    assert len(app.dataframe[0].value) == 14
    app.button(key="signals_ALL_next").click().run()
    assert len(app.dataframe[0].value) == 2
    app.button(key="signals_ALL_prev").click().run()
    assert len(app.dataframe[0].value) == 14
    app.segmented_control(key="terminal_navigation").set_value("Journal").run()
    assert not app.exception
    charts = app.get("bidi_component")
    assert len(charts) == 1
    figure = json.loads(charts[0].proto.json)
    assert figure["markers"][0]["text"] == "SHORT / SELL"
    assert any(item["title"] == "Planned stop" for item in figure["levels"])
    assert [candle["time"] for candle in figure["candles"]] == bars.loc[
        bars["timestamp"] <= now - timedelta(hours=1), "time"
    ].tolist()
    if archive_timeframe:
        assert any(item["title"] == "Resistance" for item in figure["levels"])
        assert len(figure["emas"]) == 3 and figure["zones"]
        assert figure["zoneStart"] in {candle["time"] for candle in figure["candles"]}
        if archive_timeframe == "H1":
            assert all(len(ema["points"]) == 90 for ema in figure["emas"])
    else:
        assert not figure["emas"] and not figure["zones"]
    assert figure["showLayers"] and figure["position"]["entry"] == 1.105
    assert any("Recorded short setup" in item.value for item in app.markdown)

    orch.repository.insert_trade({
        "trade_id": "live-short", "signal_id": "sig-1", "ticket": 45, "magic_number": 20261208,
        "symbol": "EURUSD", "broker_symbol": "EURUSDm", "direction": "SELL", "volume": .01,
        "entry_price": 1.105, "sl_price": 1.106, "tp_price": 1.095, "strategy_name": "trend_following",
        "opened_at": now.isoformat(), "status": "OPEN",
    })
    app.segmented_control(key="terminal_navigation").set_value("Positions").run()
    assert not app.exception
    position_chart = json.loads(app.get("bidi_component")[0].proto.json)
    assert position_chart["markers"][0]["text"] == "SHORT / SELL"
    assert not position_chart["emas"] and not position_chart["zones"]
    assert position_chart["position"]["stop"] == 1.106
    assert position_chart["position"]["target"] == 1.095

    app.segmented_control(key="terminal_navigation").set_value("Performance").run()
    assert not app.exception
    assert any(heading.value == "Performance Analytics" for heading in app.subheader)
    assert any("No closed positions" in item.value for item in app.info)

    app.segmented_control(key="terminal_navigation").set_value("Controls").run()
    next(button for button in app.button if button.label == "Start Bot").click().run()
    try:
        assert orch.status == BotStatus.RUNNING
        assert any("NEXT SCAN IN " in item.value for item in app.markdown)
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


@pytest.mark.parametrize("status", [BotStatus.PAUSED, BotStatus.EMERGENCY_STOPPED])
def test_boot_engine_preserves_controls_and_releases_lease(tmp_path, status):
    settings = AppSettings(base_dir=tmp_path, trading_mode=TradingMode.DEMO)
    orch = make_orchestrator(settings)
    orch.repository.set_config("bot_runtime_state", {"status": status.value, "mode": "DEMO"})

    for engine in (orch, make_orchestrator(settings)):
        assert engine.start(interval_seconds=240, restore_controls=True)
        try:
            assert engine.status == status
            assert engine.next_scan_at > datetime.now(timezone.utc)
            assert not make_orchestrator(settings).start(restore_controls=True)
        finally:
            engine.stop(wait=True, preserve_controls=True)
            engine.mt5_client.disconnect()
        assert engine.repository.get_config("bot_runtime_state")["status"] == status.value


def test_boot_engine_reconnects_only_to_its_original_demo_account(tmp_path, monkeypatch):
    settings = AppSettings(base_dir=tmp_path, trading_mode=TradingMode.DEMO)
    orch = make_orchestrator(settings)
    backend = orch.mt5_client._backend
    assert orch.start(interval_seconds=240, restore_controls=True)
    try:
        account = backend.account_info()
        initialize = backend.initialize
        monkeypatch.setattr(backend, "initialize", lambda **_: False)
        orch.mt5_client.disconnect()
        assert orch.run_cycle(scheduled=True).errors == ["MT5 unavailable"]

        monkeypatch.setattr(backend, "initialize", initialize)
        assert orch.mt5_client.ensure_connected()
        for login, account_type in [(account.login + 1, 0), (account.login, 2)]:
            changed = backend.account_info()
            changed.login = login
            changed.trade_mode = account_type
            with monkeypatch.context() as patch:
                patch.setattr(backend, "account_info", lambda: changed)
                assert orch.mt5_client.account_changed()
                with pytest.raises(ConnectionError):
                    orch.mt5_client.get_positions()
                assert "SAFETY BLOCK" in orch.mt5_client.order_send({"action": 6}).comment
        assert backend.sent_requests == []
    finally:
        orch.stop(wait=True, preserve_controls=True)
        orch.mt5_client.disconnect()


def test_boot_account_switch_reuses_each_accounts_ledger_and_controls(tmp_path, monkeypatch):
    settings = AppSettings(base_dir=tmp_path)
    legacy = make_orchestrator(settings)
    assert legacy.mt5_client.connect()
    original_account = legacy.mt5_client.get_account_info()
    assert legacy.repository.bind_ledger("DEMO", original_account)
    legacy.repository.set_config("bot_runtime_state", {"status": BotStatus.PAUSED.value})
    legacy.mt5_client.disconnect()
    backend = legacy.mt5_client._backend
    account_info = backend.account_info
    login = original_account.login

    def signed_in():
        account = account_info()
        if account is not None:
            account.login = login
        return account

    monkeypatch.setattr(backend, "account_info", signed_in)
    other_path = None
    for selected, expected_status in [
        (original_account.login, BotStatus.PAUSED),
        (original_account.login + 1, BotStatus.RUNNING),
        (original_account.login, BotStatus.PAUSED),
        (original_account.login + 1, BotStatus.EMERGENCY_STOPPED),
    ]:
        login = selected
        orch = TradingOrchestrator(
            settings, mt5_backend=backend, boot_account=True, follow_mt5_account=True,
            news_http_getter=lambda *_: "<rss><channel></channel></rss>",
            calendar_http_getter=lambda *_: "[]",
        )
        try:
            assert orch.start(restore_controls=True)
            assert orch.status == expected_status
            if login == original_account.login:
                assert orch.repository.db_path == settings.resolved_db_path
            else:
                assert orch.repository.db_path != settings.resolved_db_path
                if other_path is None:
                    other_path = orch.repository.db_path
                    orch.emergency_stop()
                assert orch.repository.db_path == other_path
        finally:
            orch.stop(wait=True, preserve_controls=True)
            orch.mt5_client.disconnect()
    assert backend.sent_requests == []


@pytest.mark.parametrize("mode", [TradingMode.DEMO, TradingMode.LIVE])
@pytest.mark.parametrize("account_switch", [False, True])
def test_boot_cli_follows_signed_in_account_until_shutdown(tmp_path, monkeypatch, mode, account_switch):
    configured_mode = TradingMode.LIVE if mode == TradingMode.DEMO else TradingMode.DEMO
    terminal_path = tmp_path / "terminal64.exe"
    terminal_path.touch()
    settings = AppSettings(base_dir=tmp_path, trading_mode=configured_mode,
                           mt5={"terminal_path": str(terminal_path),
                                "login": 123, "password": "unused", "server": "unused"})
    orch = make_orchestrator(settings)
    backend = orch.mt5_client._backend
    backend.config.trade_mode = 2 if mode == TradingMode.LIVE else 0
    initialize = backend.initialize

    def attach(**kwargs):
        assert not {"login", "password", "server"}.intersection(kwargs)
        return initialize(**kwargs)

    monkeypatch.setattr(backend, "initialize", attach)
    stop_file = tmp_path / "stop"
    monkeypatch.setenv("FX_MAESTRO_WINE_LINUX", "1")
    monkeypatch.setenv("FX_MAESTRO_STOP_FILE", str(stop_file))
    monkeypatch.setattr(cli, "load_settings", lambda: settings)

    engines = []

    def build_orchestrator(settings, **kwargs):
        engine = TradingOrchestrator(
            settings, mt5_backend=backend, **kwargs,
            news_http_getter=lambda *_: "<rss><channel></channel></rss>",
            calendar_http_getter=lambda *_: "[]",
        )
        engines.append(engine)
        return engine

    def shutdown(_):
        if account_switch:
            changed = backend.account_info()
            changed.login += 1
            monkeypatch.setattr(backend, "account_info", lambda: changed)
        else:
            stop_file.touch()

    monkeypatch.setattr(cli, "TradingOrchestrator", build_orchestrator)
    monkeypatch.setattr(cli.time, "sleep", shutdown)
    monkeypatch.setattr(sys, "argv", ["fx-maestro", "--once"])
    assert cli.main() == 2
    monkeypatch.setattr(sys, "argv", ["fx-maestro", "--run"])
    assert cli.main() == 0
    orch, = engines
    assert orch.scan_interval_seconds == 300
    assert orch.settings.trading_mode == mode
    assert orch.position_monitor.mode == mode.value
    assert stop_file.is_file() != account_switch
    assert orch.next_scan_at is None
    assert not orch.mt5_client.is_connected
    assert orch.mt5_client._backend.sent_requests == []


def test_boot_engine_rejects_live_before_reconciling(tmp_path, monkeypatch):
    backend = MockMT5Backend(MockMT5Config(trade_mode=2))
    settings = AppSettings(base_dir=tmp_path, trading_mode=TradingMode.DEMO)
    orch = TradingOrchestrator(settings=settings, mt5_backend=backend)

    def unexpected_reconciliation(**kwargs):
        pytest.fail("DEMO startup reconciled a real account")

    monkeypatch.setattr(orch.position_monitor, "reconcile", unexpected_reconciliation)
    try:
        assert not orch.start(restore_controls=True)
        assert "matching DEMO mode" in orch.start_error
        assert not orch.initialize(persist_control_state=False, require_account_mode=True)
    finally:
        orch.mt5_client.disconnect()


def test_boot_cli_explicit_demo_attaches_without_switching_saved_login(tmp_path, monkeypatch):
    terminal_path = tmp_path / "terminal64.exe"
    terminal_path.touch()
    settings = AppSettings(base_dir=tmp_path, mt5={"terminal_path": str(terminal_path),
                                                 "login": 123, "password": "unused", "server": "unused"})
    backend = MockMT5Backend(MockMT5Config(trade_mode=2))
    initialize = backend.initialize

    def attach(**kwargs):
        assert not {"login", "password", "server"}.intersection(kwargs)
        return initialize(**kwargs)

    def build(settings, **kwargs):
        return TradingOrchestrator(settings, mt5_backend=backend, **kwargs)

    monkeypatch.setattr(backend, "initialize", attach)
    monkeypatch.setattr(cli, "load_settings", lambda: settings)
    monkeypatch.setattr(cli, "TradingOrchestrator", build)
    monkeypatch.setenv("FX_MAESTRO_WINE_LINUX", "1")
    monkeypatch.setenv("FX_MAESTRO_STOP_FILE", str(tmp_path / "stop"))
    monkeypatch.setattr(sys, "argv", ["fx-maestro", "--run", "--mode", "DEMO"])
    assert cli.main() == 1
    assert backend.sent_requests == []
