"""Unit tests for charting screenshots, backtesting, performance analytics, and dashboard helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from fx_trading_platform.application.orchestrator import BotStatus, TradingOrchestrator
from fx_trading_platform.backtesting import BacktestConfig, BacktestEngine
from fx_trading_platform.charting import ChartScreenshotGenerator
from fx_trading_platform.config.settings import AppSettings, TradingMode
from fx_trading_platform.dashboard.pages_impl import build_market_monitor_rows, build_overview_metrics
from fx_trading_platform.database import TradingRepository
from fx_trading_platform.reporting import PerformanceAnalytics
from fx_trading_platform.signals import SignalDecision, UnifiedSignal
from fx_trading_platform.technical_analysis import MultiTimeframeAnalyzer
from fx_trading_platform.tests.mock_mt5 import MockMT5Backend, MockMT5Config, generate_synthetic_ohlcv


def test_chart_screenshot_generation_and_sqlite_link(tmp_path: Path):
    repo = TradingRepository(tmp_path / "charts.db")
    bars = generate_synthetic_ohlcv("XAUUSDm", "H1", count=140, start_price=2620.0, drift=0.3, volatility=1.5, seed=5)
    df = pd.DataFrame(bars)
    df["timestamp"] = pd.to_datetime(df["time"], unit="s", utc=True)

    tf_res = MultiTimeframeAnalyzer().analyze_timeframe("H1", df)
    sig = UnifiedSignal(
        signal_id="sig-chart-1",
        canonical_symbol="XAUUSD",
        broker_symbol="XAUUSDm",
        direction="BUY",
        decision=SignalDecision.BUY,
        score=82.5,
        confidence=0.825,
        strategy_name="trend_following",
        entry_price=float(df.iloc[-1]["close"]),
        sl_price=float(df.iloc[-1]["close"]) - 8.0,
        tp1_price=float(df.iloc[-1]["close"]) + 16.0,
        tp2_price=float(df.iloc[-1]["close"]) + 24.0,
        risk_reward=2.0,
        timeframe="H1",
        score_breakdown={},
        evidence={},
        reason="Test chart",
        mode="DEMO",
        created_at="2026-12-08T10:00:00Z",
        agreeing_strategies=["trend_following", "smc"],
    )
    repo.insert_signal(
        {
            "signal_id": sig.signal_id,
            "symbol": "XAUUSD",
            "broker_symbol": "XAUUSDm",
            "direction": "BUY",
            "decision": "BUY",
            "score": 82.5,
            "confidence": 0.825,
            "strategy_name": "trend_following",
            "timeframe": "H1",
            "reason": "Test chart",
        }
    )

    gen = ChartScreenshotGenerator(tmp_path / "screenshots", repo)
    now = datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)
    png_path = gen.generate(
        df=df,
        tf_analysis=tf_res,
        signal=sig,
        stage="SIGNAL_DETECTION",
        fundamental_summary="Gold macro supportive on dovish rate outlook.",
        news_headlines=["Fed signals patience on policy tightening"],
        now_utc=now,
    )
    assert png_path.exists()
    assert png_path.stat().st_size > 10_000
    assert "XAUUSD" in str(png_path)
    assert "2026" in str(png_path)
    assert "12" in str(png_path)

    links = repo.get_screenshots(signal_id="sig-chart-1")
    assert len(links) == 1
    assert links[0]["file_path"] == str(png_path)


def test_causal_backtester_and_walk_forward(tmp_path: Path):
    backend = MockMT5Backend()
    from fx_trading_platform.mt5 import MT5Client, SymbolMapper

    client = MT5Client(AppSettings(base_dir=tmp_path).mt5, backend=backend)
    client.connect()
    mapped = SymbolMapper(client).discover()

    bars = generate_synthetic_ohlcv("EURUSDm", "H1", count=650, start_price=1.0600, drift=0.00018, volatility=0.0009, seed=31)
    df = pd.DataFrame(bars)
    df["timestamp"] = pd.to_datetime(df["time"], unit="s", utc=True)

    engine = BacktestEngine()
    wf = engine.walk_forward(df, mapped["EURUSD"].definition, mapped["EURUSD"].spec, BacktestConfig(warmup_bars=80))
    assert wf.train_metrics.mode == "BACKTEST"
    assert wf.validation_metrics.mode == "BACKTEST"
    assert wf.test_metrics.mode == "BACKTEST"
    assert wf.train_metrics.final_balance > 0


def test_orchestrator_dashboard_helpers_and_emergency_controls(tmp_path: Path):
    settings = AppSettings(base_dir=tmp_path, trading_mode=TradingMode.DEMO)
    settings.sessions.enforce_sessions = False
    backend = MockMT5Backend(MockMT5Config(trade_mode=0, balance=10_000.0))

    orch = TradingOrchestrator(
        settings=settings,
        mt5_backend=backend,
        news_http_getter=lambda url, t: "<rss><channel></channel></rss>",
        calendar_http_getter=lambda url, t: "[]",
    )
    assert orch.initialize() is True
    cycle = orch.run_cycle(now_utc=backend._now, instruments_limit=["EURUSD", "XAUUSD"])
    assert cycle.mt5_connected is True
    assert cycle.instruments_scanned == 2

    # Emergency stop blocks new entries without closing existing positions
    orch.emergency_stop()
    assert orch.status == BotStatus.EMERGENCY_STOPPED

    ov = build_overview_metrics(orch)
    assert ov["trading_mode"] == "DEMO"
    assert ov["bot_status"] == "EMERGENCY_STOPPED"

    fx_df, metal_df = build_market_monitor_rows(orch)
    assert not fx_df.empty
    assert not metal_df.empty
    assert "XAUUSD" in metal_df["Instrument"].tolist()

    # Analytics strictly separates DEMO vs LIVE
    metrics_live = PerformanceAnalytics(orch.repository).compute(mode="LIVE")
    assert metrics_live.total_trades == 0

    health = orch.get_health_status()
    assert health["db_ok"] is True
    assert health["mt5_connected"] is True
