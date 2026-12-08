"""Regression coverage for the shared terminal lifecycle and dashboard routes."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Event, Thread

from streamlit.testing.v1 import AppTest
from streamlit.web import bootstrap

from fx_trading_platform.application import terminal
from fx_trading_platform.application.orchestrator import CycleSummary, TradingOrchestrator
from fx_trading_platform.config import AppSettings, TradingMode
from fx_trading_platform.tests.mock_mt5 import MockMT5Backend, MockMT5Config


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

    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "dashboard" / "app.py")).run()
    assert not app.exception
    assert app.title[0].value == "Market Overview"
    assert any("Employment data" in item.value for item in app.markdown)
    assert any("Rates outlook &lt;updated&gt;" in item.value for item in app.markdown)
    assert any("strength-row" in item.value and "+2.50" in item.value for item in app.markdown)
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
        "Strategies": "Strategy Management",
        "Settings": "System Configuration",
        "Controls": "System Health & Operator Controls",
    }
    for route, heading in headings.items():
        app.segmented_control(key="terminal_navigation").set_value(route).run()
        assert not app.exception, route
        assert app.subheader[0].value == heading
