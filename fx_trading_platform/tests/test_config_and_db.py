"""Unit tests for configuration, instruments, notifications, and SQLite repository."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from fx_trading_platform.config import (
    EXOTIC_FOREX_PAIRS,
    MAJOR_FOREX_PAIRS,
    MINOR_FOREX_PAIRS,
    PRECIOUS_METALS,
    AppSettings,
    TradingMode,
    get_default_instruments,
    get_instrument_definition,
)
from fx_trading_platform.config.settings import NotificationSettings
from fx_trading_platform.database import TradingRepository
from fx_trading_platform.notifications import NotificationService


def test_instrument_universe_defaults():
    assert len(MAJOR_FOREX_PAIRS) == 7
    assert len(MINOR_FOREX_PAIRS) == 19
    assert "XAUUSD" in PRECIOUS_METALS
    assert "XAGUSD" in PRECIOUS_METALS
    defaults = {d.canonical for d in get_default_instruments(include_exotics=False)}
    for exotic in EXOTIC_FOREX_PAIRS:
        assert exotic not in defaults
    assert "XAUUSD" in defaults
    gold = get_instrument_definition("XAUUSD")
    assert gold is not None and gold.is_gold and gold.is_metal


def test_demo_default_and_live_guard(tmp_path: Path):
    settings = AppSettings(base_dir=tmp_path)
    assert settings.trading_mode == TradingMode.DEMO
    assert not settings.is_live_explicitly_confirmed()

    live_unconfirmed = AppSettings(base_dir=tmp_path, trading_mode=TradingMode.LIVE, live_trading_confirmation="YES")
    assert not live_unconfirmed.is_live_explicitly_confirmed()

    live_confirmed = AppSettings(
        base_dir=tmp_path,
        trading_mode=TradingMode.LIVE,
        live_trading_confirmation="I_CONFIRM_LIVE_TRADING",
    )
    assert live_confirmed.is_live_explicitly_confirmed()


def test_sqlite_repository_crud_and_health(tmp_path: Path):
    db_path = tmp_path / "test_trading.db"
    repo = TradingRepository(db_path)

    health = repo.health_check()
    assert health["ok"] is True
    assert health["table_count"] >= 15

    # Market data idempotent upsert
    df = pd.DataFrame(
        [
            {
                "timestamp": datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc),
                "open": 1.0500,
                "high": 1.0520,
                "low": 1.0490,
                "close": 1.0515,
                "tick_volume": 120,
                "spread": 6,
                "real_volume": 0,
            }
        ]
    )
    assert repo.upsert_market_data("EURUSD", "H1", df) == 1
    assert repo.upsert_market_data("EURUSD", "H1", df) == 1
    loaded = repo.get_market_data("EURUSD", "H1")
    assert len(loaded) == 1
    assert abs(float(loaded.iloc[0]["close"]) - 1.0515) < 1e-6

    # Signals & Trades
    repo.insert_signal(
        {
            "signal_id": "sig-1",
            "symbol": "XAUUSD",
            "broker_symbol": "XAUUSDm",
            "direction": "BUY",
            "decision": "BUY",
            "score": 84.5,
            "confidence": 0.85,
            "strategy_name": "trend_following",
            "entry_price": 2650.0,
            "sl_price": 2640.0,
            "tp1_price": 2670.0,
            "tp2_price": 2685.0,
            "risk_reward": 2.0,
            "timeframe": "H1",
            "evidence": {"htf": "BULLISH"},
            "reason": "Strong alignment",
        }
    )
    repo.insert_trade(
        {
            "trade_id": "trd-1",
            "signal_id": "sig-1",
            "ticket": 10001,
            "magic_number": 20261208,
            "symbol": "XAUUSD",
            "broker_symbol": "XAUUSDm",
            "direction": "BUY",
            "volume": 0.05,
            "entry_price": 2650.0,
            "sl_price": 2640.0,
            "tp_price": 2670.0,
            "strategy_name": "trend_following",
        }
    )
    assert len(repo.get_open_trades()) == 1
    repo.update_trade_on_close("trd-1", close_price=2670.0, profit=100.0, commission=-1.0, swap=0.0, r_multiple=2.0, close_reason="TP")
    assert len(repo.get_open_trades()) == 0
    assert repo.get_trades()[0]["status"] == "CLOSED"

    # Config persistence
    repo.set_config("bot_status", {"running": True}, updated_by="test")
    assert repo.get_config("bot_status") == {"running": True}


def test_notification_service_optional_telegram():
    sent: list[tuple[str, str, str]] = []
    notifier = NotificationService(
        NotificationSettings(desktop_enabled=False, telegram_enabled=True, telegram_chat_id="123"),
        telegram_sender=lambda tok, cid, txt: sent.append((tok, cid, txt)) or True,
    )
    notifier.notify("Test Signal", "EURUSD BUY", "INFO")
    assert len(notifier.history) == 1
    assert sent == []  # No token configured, so cleanly skipped without crashing
