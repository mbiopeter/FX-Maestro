"""Unit tests for strategies, unified signal engine, risk sizing, execution guards, and position monitor."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from fx_trading_platform.config.instruments import get_instrument_definition
from fx_trading_platform.config.settings import AppSettings, RiskSettings, SessionSettings, SignalSettings, TradingMode
from fx_trading_platform.database import TradingRepository
from fx_trading_platform.execution import OrderExecutor
from fx_trading_platform.fundamental_analysis import InstrumentFundamentalContext
from fx_trading_platform.gold_analysis import GoldAnalysisEngine
from fx_trading_platform.market_data import MarketDataService
from fx_trading_platform.mt5 import MT5Client, SymbolMapper
from fx_trading_platform.risk_management import PortfolioRiskManager
from fx_trading_platform.signals import SignalDecision, SignalEngine
from fx_trading_platform.strategies import ALL_STRATEGIES
from fx_trading_platform.technical_analysis import MultiTimeframeAnalyzer
from fx_trading_platform.tests.mock_mt5 import MockMT5Backend, MockMT5Config, generate_synthetic_ohlcv
from fx_trading_platform.trade_monitoring import PositionMonitor


def _build_bullish_mtf(symbol: str, start_price: float, drift: float, vol: float) -> tuple[dict[str, pd.DataFrame], list[dict]]:
    now = datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc)
    data = {}
    last_bars = []
    for idx, tf in enumerate(("D1", "H4", "H1", "M30", "M15", "M5", "M1")):
        bars = generate_synthetic_ohlcv(symbol, tf, count=220, start_price=start_price, drift=drift, volatility=vol, seed=100 + idx, end_time=now)
        # Ensure latest closed candle is bullish momentum so M5/M1 confirm cleanly
        b = bars[-2]
        b["close"] = round(b["open"] + vol * 1.4, 5)
        b["high"] = round(max(b["high"], b["close"]) + vol * 0.1, 5)
        df = pd.DataFrame(bars[:-1])
        df["timestamp"] = pd.to_datetime(df["time"], unit="s", utc=True)
        data[tf] = df
        if tf == "H1":
            last_bars = bars
    return data, last_bars


def test_all_nineteen_strategies_and_signal_engine(tmp_path: Path):
    backend = MockMT5Backend()
    client = MT5Client(AppSettings(base_dir=tmp_path).mt5, backend=backend)
    client.connect()
    mapper = SymbolMapper(client)
    mapped = mapper.discover()

    repo = TradingRepository(tmp_path / "sig.db")
    md = MarketDataService(client, repo)
    data_by_tf, _ = _build_bullish_mtf("XAUUSDm", start_price=2610.0, drift=0.35, vol=1.2)
    mtf = MultiTimeframeAnalyzer().analyze_all("XAUUSD", data_by_tf)

    # All registered strategies adhere to the standardized contract.
    for cls in ALL_STRATEGIES:
        res = cls().evaluate(mtf, 2650.0)
        assert res.strategy_name == cls.name
        assert res.direction in ("BUY", "SELL", "NONE")

    snap = md.get_live_snapshot(mapped["XAUUSD"], now_utc=backend._now)
    assert snap is not None
    # Match the quote to the synthetic history so the setup has not already failed.
    close = mtf.timeframes["H1"].indicators.close
    half_spread = (snap.tick.ask - snap.tick.bid) / 2
    snap = replace(snap, tick=replace(snap.tick, bid=close - half_spread, ask=close + half_spread, last=close))
    gold_report = GoldAnalysisEngine().analyze(
        mtf,
        spread_dollars=snap.spread_pips_or_points,
        usd_strength_score=-0.35,
        news_items=[{"title": "Fed signals rate cut as Treasury yields fall", "sentiment": "BULLISH"}],
        fundamental_gold_bias=0.5,
        has_news_coverage=True,
        now_utc=datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc),
    )

    sig_engine = SignalEngine(SignalSettings(min_signal_score=65.0))
    fund_ctx = InstrumentFundamentalContext("XAUUSD", "BULLISH", 0.5, True, "Bullish gold macro", 0.85)

    def compare_modes(blackout, fundamentals=fund_ctx):
        inputs = dict(
            defn=mapped["XAUUSD"].definition, snapshot=snap, mtf=mtf,
            fundamental_ctx=fundamentals, currency_strength_diff=0.4,
            gold_report=gold_report, news_blackout=blackout, now_utc=backend._now,
        )
        demo = sig_engine.evaluate(**inputs, mode=TradingMode.DEMO)
        live = sig_engine.evaluate(**inputs, mode=TradingMode.LIVE)
        assert (demo.mode, live.mode) == ("DEMO", "LIVE")
        assert replace(live, signal_id=demo.signal_id, mode=demo.mode) == demo
        return demo

    sig = compare_modes((False, None))
    assert 0 < sig.score <= 100
    assert "higher_timeframe_alignment" in sig.score_breakdown
    opposing = "BEARISH" if sig.direction == "BUY" else "BULLISH"
    conflict = compare_modes((False, None), replace(fund_ctx, outlook=opposing))
    assert conflict.evidence["fundamental_conflict"]
    assert conflict.evidence["approval_threshold"] == sig_engine.settings.countertrend_min_score

    rejected = compare_modes((True, "US CPI blackout"))
    assert rejected.decision == SignalDecision.REJECT
    assert "US CPI blackout" in rejected.reason


def test_distinct_forex_and_gold_lot_sizing(tmp_path: Path):
    backend = MockMT5Backend()
    client = MT5Client(AppSettings(base_dir=tmp_path).mt5, backend=backend)
    client.connect()
    mapper = SymbolMapper(client)
    mapped = mapper.discover()

    repo = TradingRepository(tmp_path / "risk.db")
    rm = PortfolioRiskManager(RiskSettings(risk_per_trade_pct=1.0), SessionSettings(), repo, magic_number=20261208)

    # $10,000 equity, 1% risk = $100
    # EURUSD: 20 pips = 0.0020 => 200 ticks * $1/tick = $200/lot => 0.50 lots
    fx_lots, fx_risk, msg = rm.calculate_position_size(
        equity=10_000.0,
        entry_price=1.08500,
        sl_price=1.08300,
        spec=mapped["EURUSD"].spec,
        defn=mapped["EURUSD"].definition,
    )
    assert msg == "OK"
    assert abs(fx_lots - 0.50) < 1e-6
    assert abs(fx_risk - 100.0) < 1e-6

    # XAUUSD: $10 stop = 10,000 ticks * $0.10/tick = $1,000/lot => 0.10 lots
    gold_lots, gold_risk, msg_g = rm.calculate_position_size(
        equity=10_000.0,
        entry_price=2650.000,
        sl_price=2640.000,
        spec=mapped["XAUUSD"].spec,
        defn=mapped["XAUUSD"].definition,
    )
    assert msg_g == "OK"
    assert abs(gold_lots - 0.10) < 1e-6
    assert abs(gold_risk - 100.0) < 1e-6

    fx = mapped["EURUSD"]
    rm.risk.risk_per_trade_pct = 5.0
    assert rm.calculate_position_size(10.0, 1.085, 1.0846, fx.spec, fx.definition)[:2] == (0.01, 0.40)
    assert rm.calculate_position_size(10.0, 1.085, 1.0844, fx.spec, fx.definition)[:2] == (0.0, 0.0)
    rm.risk.risk_per_trade_pct = 1.0
    for fixed_lots, expected in [(0.15, (0.15, 30.0)), (0.155, (0.0, 0.0)), (0.51, (0.0, 0.0))]:
        rm.risk.fixed_lot_size = fixed_lots
        assert rm.calculate_position_size(10_000.0, 1.085, 1.083, fx.spec, fx.definition)[:2] == expected


def test_live_account_safety_block_and_demo_execution_lifecycle(tmp_path: Path, monkeypatch):
    # 1. Safety Block: REAL account (trade_mode=2) MUST be blocked in DEMO mode
    real_backend = MockMT5Backend(MockMT5Config(trade_mode=2, balance=5000.0))
    settings_demo = AppSettings(base_dir=tmp_path, trading_mode=TradingMode.DEMO)
    real_client = MT5Client(settings_demo.mt5, backend=real_backend)
    real_client.connect()
    mapper_real = SymbolMapper(real_client)
    mapped_real = mapper_real.discover()
    repo = TradingRepository(tmp_path / "exec.db")
    md_real = MarketDataService(real_client, repo)
    rm = PortfolioRiskManager(settings_demo.risk, SessionSettings(enforce_sessions=False), repo, settings_demo.mt5.magic_number)
    exec_real = OrderExecutor(settings_demo, real_client, md_real, rm, repo)

    from fx_trading_platform.signals.signal_engine import UnifiedSignal

    dummy_signal = UnifiedSignal(
        signal_id="sig-test-1",
        canonical_symbol="EURUSD",
        broker_symbol="EURUSDm",
        direction="BUY",
        decision=SignalDecision.BUY,
        score=86.0,
        confidence=0.86,
        strategy_name="trend_following",
        entry_price=1.08506,
        sl_price=1.08306,
        tp1_price=1.08906,
        tp2_price=1.09106,
        risk_reward=2.0,
        timeframe="H1",
        score_breakdown={},
        evidence={},
        reason="Test approved",
        mode="DEMO",
        created_at="2026-12-08T10:00:00Z",
    )
    repo.insert_signal(
        {
            "signal_id": dummy_signal.signal_id,
            "symbol": "EURUSD",
            "broker_symbol": "EURUSDm",
            "direction": "BUY",
            "decision": "BUY",
            "score": 86.0,
            "confidence": 0.86,
            "strategy_name": "trend_following",
            "entry_price": 1.08506,
            "sl_price": 1.08306,
            "tp1_price": 1.08906,
            "tp2_price": 1.09106,
            "risk_reward": 2.0,
            "timeframe": "H1",
            "evidence": {},
            "reason": "Test",
        }
    )

    blocked_outcome = exec_real.execute_signal(dummy_signal, mapped_real["EURUSD"], now_utc=real_backend._now)
    assert blocked_outcome.executed is False
    assert "SAFETY BLOCK" in blocked_outcome.message
    assert len(real_backend.sent_requests) == 0

    # A mode-matched LIVE signal still needs explicit broker account authorization.
    monkeypatch.delenv("FX_MAESTRO_LIVE_ACCOUNT", raising=False)
    live_settings = settings_demo.model_copy(update={"trading_mode": TradingMode.LIVE})
    live_executor = OrderExecutor(live_settings, real_client, md_real, rm, repo)
    unauthorized = live_executor.execute_signal(
        replace(dummy_signal, mode="LIVE"), mapped_real["EURUSD"], now_utc=real_backend._now,
    )
    assert not unauthorized.executed
    assert "LIVE account authorization required" in unauthorized.message
    assert not real_backend.sent_requests

    # 2. Full DEMO execution, duplicate prevention, manual trade isolation, and closure detection
    demo_backend = MockMT5Backend(MockMT5Config(trade_mode=0, balance=10_000.0))
    # Add an unrelated manual trade (magic=0) that must never be touched
    demo_backend._positions.append(
        SimpleNamespace(
            ticket=777,
            symbol="EURUSDm",
            type=0,
            volume=0.1,
            price_open=1.0800,
            price_current=1.0850,
            sl=0.0,
            tp=0.0,
            profit=50.0,
            swap=0.0,
            magic=0,
            time=int(demo_backend._now.timestamp()),
            comment="Manual trade",
        )
    )
    demo_client = MT5Client(settings_demo.mt5, backend=demo_backend)
    demo_client.connect()
    mapper_demo = SymbolMapper(demo_client)
    mapped_demo = mapper_demo.discover()
    md_demo = MarketDataService(demo_client, repo)
    exec_demo = OrderExecutor(settings_demo, demo_client, md_demo, rm, repo)

    friday = datetime(2026, 12, 11, 20, 30, tzinfo=timezone.utc)
    fx = mapped_demo["EURUSD"]
    weekday_risk = PortfolioRiskManager(settings_demo.risk, SessionSettings(), TradingRepository(tmp_path / "friday.db"), settings_demo.mt5.magic_number)
    friday_risk = weekday_risk.validate_trade(dummy_signal, fx.definition, fx.spec,
                                             demo_client.get_account_info(), [], now_utc=friday)
    assert friday_risk.approved, friday_risk.reasons

    live_bid = md_demo.get_live_snapshot(fx, now_utc=demo_backend._now).tick.bid
    for age, level in [(5, live_bid), (10, live_bid - fx.spec.point)]:
        pending = replace(dummy_signal, evidence={
            "m5_pullback_confirmation_bar": (demo_backend._now - timedelta(minutes=age)).isoformat(),
            "m5_pullback_reclaim_level": level,
        })
        rejected = exec_demo.execute_signal(pending, fx, now_utc=demo_backend._now)
        assert "M5 reclaim expired or failed" in rejected.message
    assert not demo_backend.sent_requests

    unsafe = exec_demo.execute_signal(dummy_signal, mapped_demo["EURUSD"], now_utc=demo_backend._now)
    assert not unsafe.executed and "Unverified protection" in unsafe.message
    demo_backend._positions[0].sl = 1.084
    out1 = exec_demo.execute_signal(dummy_signal, mapped_demo["EURUSD"], now_utc=demo_backend._now)
    assert out1.executed is True
    assert out1.ticket is not None

    # Duplicate execution prevented
    out_dup = exec_demo.execute_signal(dummy_signal, mapped_demo["EURUSD"], now_utc=demo_backend._now)
    assert out_dup.executed is False

    # Position monitor reconciles open bot position without touching manual ticket 777
    monitor = PositionMonitor(demo_client, mapper_demo, repo, settings_demo.risk, settings_demo.mt5.magic_number, mode="DEMO")
    rec1 = monitor.reconcile(now_utc=demo_backend._now)
    assert rec1.open_bot_positions == 1
    assert any(p.ticket == 777 for p in demo_backend.positions_get())

    # The broker hits the stop while the bot is offline. A fresh monitor reconciles it on startup.
    demo_backend.simulate_position_close(out1.ticket, close_price=1.08306, reason="SL")
    restarted = PositionMonitor(demo_client, mapper_demo, repo, settings_demo.risk, settings_demo.mt5.magic_number, mode="DEMO")
    rec2 = restarted.reconcile(now_utc=demo_backend._now, manage=False)
    assert rec2.closed_detected == 1
    assert len(repo.get_open_trades(mode="DEMO")) == 0
    closed = repo.get_trades(mode="DEMO")[0]
    assert closed["status"] == "CLOSED"
    assert closed["profit"] == demo_backend._deals[-1].profit < 0
    assert closed["r_multiple"] < 0
    assert closed["close_reason"] == "SL"
