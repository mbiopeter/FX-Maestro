"""Unit tests for MT5 client, broker symbol discovery, specifications, and market data."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from fx_trading_platform.config.settings import MT5Settings
from fx_trading_platform.database import TradingRepository
from fx_trading_platform.market_data import MarketDataService
from fx_trading_platform.mt5 import MT5Client, SymbolMapper
from fx_trading_platform.mt5 import client as mt5_module
from fx_trading_platform.tests.mock_mt5 import MockMT5Backend, MockMT5Config


def test_mt5_connect_and_account_info():
    backend = MockMT5Backend(MockMT5Config(trade_mode=0, balance=15000.0))
    client = MT5Client(MT5Settings(), backend=backend)
    assert client.connect() is True
    assert client.is_connected is True
    acct = client.get_account_info()
    assert acct is not None
    assert acct.is_demo is True
    assert acct.balance == 15000.0


def test_order_check_uses_projected_margin_for_new_entries(monkeypatch):
    backend = MockMT5Backend()
    client = MT5Client(MT5Settings(), backend=backend)
    projection = SimpleNamespace(retcode=0, comment="Done", margin=9.45, margin_level=103.7, margin_free=.35)
    monkeypatch.setattr(backend, "order_check", lambda request: projection)
    ok, _, reason = client.order_check({}, min_projected_margin_level=200.0)
    assert not ok and "103.7%" in reason
    assert client.order_check({})[0]
    projection.margin_level = 365.4
    assert client.order_check({}, min_projected_margin_level=200.0)[0]


def test_symbol_discovery_handles_suffixes_and_gold_priority():
    backend = MockMT5Backend()
    client = MT5Client(MT5Settings(), backend=backend)
    client.connect()

    mapper = SymbolMapper(client)
    mapped = mapper.discover()
    assert "EURUSD" in mapped
    assert mapped["EURUSD"].broker_symbol == "EURUSDm"
    assert "XAUUSD" in mapped
    # Prefer the less expensive executable gold alias
    assert mapped["XAUUSD"].broker_symbol == "XAUUSDm"
    assert mapped["XAUUSD"].spec.trade_tick_size == 0.001
    assert mapped["XAUUSD"].spec.trade_tick_value == 0.1
    assert mapped["XAUUSD"].spec.trade_contract_size == 100.0
    assert mapped["EURUSD"].spec.trade_contract_size == 100_000.0


def test_market_data_sync_closed_candles_and_stale_detection(tmp_path: Path):
    backend = MockMT5Backend()
    client = MT5Client(MT5Settings(), backend=backend)
    client.connect()
    mapper = SymbolMapper(client)
    mapped = mapper.discover()

    repo = TradingRepository(tmp_path / "md.db")
    md = MarketDataService(client, repo, max_tick_age_seconds=60)

    # Mock backend _now is 2026-12-08 10:05 UTC; H1 bar opened at 10:00 UTC is still forming!
    df_closed = md.sync_ohlcv(mapped["XAUUSD"], "H1", bars=100, closed_only=True, now_utc=backend._now)
    df_all = md.sync_ohlcv(mapped["XAUUSD"], "H1", bars=100, closed_only=False, now_utc=backend._now)
    assert len(df_closed) < len(df_all) or df_closed.iloc[-1]["timestamp"] < df_all.iloc[-1]["timestamp"]

    # Live snapshot freshness
    snap_fresh = md.get_live_snapshot(mapped["XAUUSD"], now_utc=backend._now)
    assert snap_fresh is not None
    assert snap_fresh.is_stale is False
    assert snap_fresh.market_open is True
    assert abs(snap_fresh.spread_pips_or_points - 0.2) < 1e-6

    snap_stale = md.get_live_snapshot(mapped["XAUUSD"], now_utc=backend._now + timedelta(minutes=5))
    assert snap_stale is not None
    assert snap_stale.is_stale is True
    assert snap_stale.market_open is False


def test_wine_uses_configured_mt5_executable_and_rejects_missing_override(tmp_path, monkeypatch):
    executable = tmp_path / "Broker MT5" / "terminal64.exe"
    executable.parent.mkdir()
    executable.touch()
    backend = MockMT5Backend()
    initialize = backend.initialize
    calls = []

    def attach(path=None, **kwargs):
        calls.append(path)
        return initialize(path, **kwargs)

    monkeypatch.setattr(backend, "initialize", attach)
    client = MT5Client(MT5Settings(terminal_path=str(executable)), backend=backend, require_terminal_path=True)
    assert client.connect()
    client.disconnect()
    assert calls == [str(executable)]

    client.settings.terminal_path = str(tmp_path / "missing.exe")
    assert not client.connect()
    assert calls == [str(executable)]
    assert "MT5_TERMINAL_PATH" in client.last_error_msg


def test_boot_connection_allows_terminal_time_to_sign_in(monkeypatch):
    backend = MockMT5Backend()
    client = MT5Client(MT5Settings(), backend=backend)
    account_info = backend.account_info
    waits = []

    monkeypatch.setattr(mt5_module, "sleep", waits.append)
    monkeypatch.setattr(backend, "account_info", lambda: account_info() if waits else None)

    assert client.connect(broker_wait_seconds=20)
    assert waits == [1]
    assert client.is_connected


def test_live_mutations_require_specific_account(monkeypatch):
    backend = MockMT5Backend(MockMT5Config(trade_mode=2))
    client = MT5Client(MT5Settings(), backend=backend)
    assert client.connect()
    monkeypatch.setenv("FX_MAESTRO_LIVE_ACCOUNT", "OtherServer/999999")
    assert client.order_send({"action": 6}).retcode == 10017
    assert not backend.sent_requests


def test_immediate_fill_flags_are_not_order_enums():
    from dataclasses import replace

    client = MT5Client(MT5Settings(), backend=MockMT5Backend())
    assert client.connect()
    spec = client.get_symbol_spec("EURUSDm")
    assert [replace(spec, filling_mode=flags).immediate_fill for flags in (0, 1, 2, 3)] == [None, 0, 1, 1]


def test_discovery_retries_contract_that_is_still_loading():
    backend = MockMT5Backend()
    spec = backend._specs["EURUSDm"]
    tick_value = spec.trade_tick_value
    spec.trade_tick_value = 0
    client = MT5Client(MT5Settings(), backend=backend)
    assert client.connect()
    mapper = SymbolMapper(client)
    assert "EURUSD" not in mapper.discover(now=backend._now)
    assert mapper.last_discovery["excluded"]["contract specification unavailable or invalid"] == 1
    spec.trade_tick_value = tick_value
    mapper.refresh(client.get_account_info(), backend._now + timedelta(seconds=30), interval_seconds=900)
    assert "EURUSD" in mapper.mapped_symbols


def test_daily_restart_cache_reuse_requires_current_complete_closed_history(tmp_path, monkeypatch):
    backend = MockMT5Backend()
    client = MT5Client(MT5Settings(), backend=backend)
    assert client.connect()
    mapped = SymbolMapper(client).discover()["EURUSD"]
    repo = TradingRepository(tmp_path / "daily.db")
    data = MarketDataService(client, repo)
    initial = data.sync_ohlcv(mapped, "D1", bars=30, now_utc=backend._now)
    assert len(initial) == 30
    calls = []
    read = client.get_rates

    def count(*args, **kwargs):
        calls.append(args[1])
        return read(*args, **kwargs)

    monkeypatch.setattr(client, "get_rates", count)
    warm = data.sync_ohlcv(mapped, "D1", bars=30, now_utc=backend._now, reuse_closed_cache=True)
    assert warm.equals(initial)
    assert calls == []
    data.sync_ohlcv(mapped, "D1", bars=31, now_utc=backend._now, reuse_closed_cache=True)
    data.sync_ohlcv(mapped, "D1", bars=30, now_utc=backend._now + timedelta(days=2), reuse_closed_cache=True)
    assert calls == ["D1", "D1"]


def test_wine_boot_handshake_allows_cold_start_without_changing_normal_timeout(tmp_path, monkeypatch):
    backend = MockMT5Backend()
    path = tmp_path / "terminal64.exe"
    path.touch()
    client = MT5Client(MT5Settings(terminal_path=str(path)), backend=backend, require_terminal_path=True)
    initialize = backend.initialize
    calls = []

    def record(**kwargs):
        calls.append(kwargs["timeout"])
        return initialize(**kwargs)

    monkeypatch.setattr(backend, "initialize", record)
    assert client.connect(broker_wait_seconds=20)
    client.disconnect()
    assert client.connect()
    assert calls == [60000, 10000]
