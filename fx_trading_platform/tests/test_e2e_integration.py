"""End-to-end acceptance, restart-recovery, and live read-only MT5 integration tests."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from fx_trading_platform.application.orchestrator import TradingOrchestrator
from fx_trading_platform.config.settings import AppSettings, TradingMode
from fx_trading_platform.dashboard.pages_impl import build_market_monitor_rows, build_overview_metrics
from fx_trading_platform.financial_engineering.experience import SetupExperience
from fx_trading_platform.financial_engineering.regime import Regime
from fx_trading_platform.mt5.client import TIMEFRAME_MAP
from fx_trading_platform.reporting import PerformanceAnalytics
from fx_trading_platform.tests.mock_mt5 import MockMT5Backend, MockMT5Config, generate_synthetic_ohlcv

E2E_RSS = """<?xml version="1.0" encoding="UTF-8" ?>
<rss version="2.0"><channel>
  <item>
    <title>Federal Reserve signals rate cut path as Treasury yields fall supporting Gold</title>
    <link>https://www.federalreserve.gov/newsevents/pressreleases/20261208.htm</link>
    <pubDate>Tue, 08 Dec 2026 12:00:00 GMT</pubDate>
    <description>Dovish remarks lower yields and boost safe-haven bullion demand.</description>
  </item>
</channel></rss>"""

E2E_CALENDAR = json.dumps(
    [
        {
            "title": "US Initial Jobless Claims",
            "country": "USD",
            "date": "2026-12-08T08:30:00Z",
            "impact": "Medium",
            "actual": "235K",
            "forecast": "215K",
            "previous": "212K",
        }
    ]
)


def _seed_bullish_gold_setup(backend: MockMT5Backend, now: datetime) -> None:
    """Create an M15 Donchian setup, with H1 directional confirmation near the quote."""
    generated = {}
    for idx, (tf_name, tf_code) in enumerate(TIMEFRAME_MAP.items()):
        generated[tf_name] = generate_synthetic_ohlcv(
            "XAUUSDm", tf_name, count=275, start_price=2610.0, drift=0.30,
            volatility=.65, seed=200 + idx, end_time=now,
        )
    hourly = generated["H1"]
    peak = max(row["high"] for row in hourly[-22:-2])
    hourly[-2].update(open=peak-.8, low=peak-.9, high=peak+.9, close=peak+.85)
    channel = generated["M15"]
    upper = max(item["high"] for item in channel[-22:-2])
    previous = channel[-3]
    previous["close"] = (previous["high"] + previous["low"]) / 2 - .35
    previous["low"] = min(previous["low"], previous["close"] - .05)
    previous["close"] = min(previous["close"], max(item["high"] for item in channel[-23:-3]) - .01)
    previous["low"] = min(previous["low"], previous["close"] - .05)
    bar = channel[-2]
    price = round(upper + .4, 3)
    bar.update(open=upper - .9, close=price, low=upper - 1.1, high=price + .15)
    for timeframe, rows in generated.items():
        if timeframe != "M15":
            shift = price - rows[-2]["close"]
            for candle in rows:
                for field in ("open", "high", "low", "close"):
                    candle[field] += shift
        backend.set_rates("XAUUSDm", TIMEFRAME_MAP[timeframe], rows)
    for tick in backend._ticks.values():
        tick.time = int(now.timestamp())
    backend._ticks["XAUUSDm"].bid = price
    backend._ticks["XAUUSDm"].ask = round(price + .20, 3)


@pytest.mark.parametrize("mode", [TradingMode.DEMO, TradingMode.LIVE])
def test_full_end_to_end_acceptance_and_restart_recovery(tmp_path: Path, monkeypatch, mode):
    """Run the same acceptance flow on simulated demo and real accounts."""
    now = datetime(2026, 12, 8, 14, 5, tzinfo=timezone.utc)
    backend = MockMT5Backend(MockMT5Config(trade_mode=2 if mode == TradingMode.LIVE else 0, balance=10_000.0))
    monkeypatch.setenv("FX_MAESTRO_LIVE_ACCOUNT", "MockBroker-Demo/999999")
    backend._now = now
    _seed_bullish_gold_setup(backend, now)

    settings = AppSettings(base_dir=tmp_path, trading_mode=mode)
    settings.signals.demo_strategy_orders = True
    settings.signals.min_signal_score = 70.0
    settings.sessions.enforce_sessions = True

    orch = TradingOrchestrator(
        settings=settings,
        mt5_backend=backend,
        news_http_getter=lambda url, t: E2E_RSS,
        calendar_http_getter=lambda url, t: E2E_CALENDAR,
    )

    # 1-5: Launch, connect, discover Forex & Gold, sync data & news
    assert orch.initialize() is True
    assert "EURUSD" in orch.symbol_mapper.mapped_symbols
    assert "GBPUSD" in orch.symbol_mapper.mapped_symbols
    assert "XAUUSD" in orch.symbol_mapper.mapped_symbols

    evaluate = orch.signal_engine.evaluate

    def marginal_signal(*args, **kwargs):
        signal = evaluate(*args, **kwargs)
        if signal.decision.value in ("BUY", "SELL"):
            return replace(signal, score=signal.evidence["approval_threshold"])
        return signal

    cautious = SetupExperience(30, 30, -.5, (-.5, -.5, -.5), "CAUTION")
    with monkeypatch.context() as patch:
        patch.setattr(orch.signal_engine, "evaluate", marginal_signal)
        patch.setattr("fx_trading_platform.application.orchestrator.learn_setups", lambda *_: {
            (strategy.name, "XAUUSD", regime): cautious for strategy in orch.signal_engine.strategies for regime in Regime
        })
        deferred = orch.run_cycle(now_utc=now, instruments_limit=["XAUUSD"])
        report = orch.latest_financial_analyses["XAUUSD"]
        assert report.experience["defer"] and deferred.trades_executed == 0
        assert report.execution_outcome == "Entry deferred by recent setup experience."
        signal = orch.repository.get_signal(report.signal_id)
        assert json.loads(signal["evidence_json"])["historical_learning"]["defer"]

    # 6-14: Analyze D1..M1, combine intelligence, generate BUY signal, screenshots, risk pass, DEMO execute, persist
    check = backend.order_check
    gold_checks = []

    def move_gold_quote(request):
        if request["symbol"] == "XAUUSDm":
            gold_checks.append(request["price"])
            if len(gold_checks) == 1:
                tick = backend._ticks["XAUUSDm"]
                tick.ask = round(tick.ask + .001, 3)
                tick.bid = round(tick.bid + .001, 3)
        return check(request)

    monkeypatch.setattr(backend, "order_check", move_gold_quote)
    cycle1 = orch.run_cycle(now_utc=now, instruments_limit=["EURUSD", "GBPUSD", "XAUUSD"])
    assert cycle1.mt5_connected is True
    assert cycle1.instruments_scanned == 3
    by_strategy = cycle1.diagnostics["strategies"]
    assert len(by_strategy) == 9
    assert all(sum(dispositions.values()) == cycle1.signals_generated for dispositions in by_strategy.values())
    assert cycle1.actionable_signals >= 1
    if mode == TradingMode.LIVE:
        assert not cycle1.trades_executed and not backend.sent_requests
        assert any("authorized DEMO" in reason for reason in cycle1.diagnostics["entries"])
        return
    assert cycle1.trades_executed >= 1

    open_trades = orch.repository.get_open_trades(mode=mode.value)
    assert len(open_trades) >= 1
    gold_trade = next(t for t in open_trades if t["symbol"] == "XAUUSD")
    assert gold_trade["direction"] == "BUY"
    assert gold_trade["volume"] >= 0.01
    analysis = orch.repository.get_financial_analysis(gold_trade["signal_id"])
    assert analysis["authoritative_decision"] == "BUY"
    assert len(analysis["scenarios"]) == 3
    assert analysis["score"] > 0
    assert analysis["execution_outcome"].startswith("Executed ticket")
    assert len(gold_checks) == 2 and gold_checks[1] - gold_checks[0] == pytest.approx(.001)
    evidence = json.loads(orch.repository.get_signal(gold_trade["signal_id"])["evidence_json"])
    first, second = evidence["execution_attempts"]
    assert first["reason"] == "QUOTE_REFRESH_REQUIRED"
    assert second["setup_revalidated"] and second["status"] == "EXECUTED"
    from fx_trading_platform.financial_engineering.experience import policy_version
    assert analysis["experience"] == {
        "assessment": "COLLECTING", "trades": 0, "decision_days": 0, "defer": False,
        "policy_version": policy_version(orch.settings),
        "similar": {"status": "COLLECTING", "trades": 0, "days": 0},
    }
    executions = orch.repository.get_trade_executions(mode.value, trade_id=gold_trade["trade_id"])
    execution = next(row for row in executions if row["action_type"] == "OPEN_DEAL")
    quality = json.loads(execution["raw_json"])["execution_quality"]
    assert quality["spread_points"] > 0 and quality["send_ms"] >= 0 and quality["fill_verified"]

    # Verify screenshots captured (SIGNAL_DETECTION, PRE_EXECUTION, POST_EXECUTION)
    shots = orch.repository.get_screenshots(signal_id=gold_trade["signal_id"])
    stages = {s["stage"] for s in shots}
    assert "SIGNAL_DETECTION" in stages
    assert "POST_EXECUTION" in stages
    for s in shots:
        assert Path(s["file_path"]).exists()

    # Verify Restart & Recovery: new Orchestrator instance against same SQLite & broker state
    ticket = int(gold_trade["ticket"])
    entry_commission = sum(d.commission for d in backend._deals if d.position_id == ticket and d.entry == 0)
    backend.simulate_position_close(ticket, close_price=float(gold_trade["tp_price"]), reason="TP")
    closing_deal = backend._deals.pop()
    partial = SimpleNamespace(**{**vars(closing_deal), "ticket": closing_deal.ticket - 1,
                                "volume": closing_deal.volume / 2, "profit": 5.0,
                                "commission": -0.5, "swap": -0.25})
    closing_deal.volume -= partial.volume
    backend._deals.append(partial)
    backend._deals.append(SimpleNamespace(**{**vars(closing_deal), "type": 2, "profit": 25_000.0}))
    orch_restarted = TradingOrchestrator(
        settings=settings,
        mt5_backend=backend,
        news_http_getter=lambda url, t: E2E_RSS,
        calendar_http_getter=lambda url, t: E2E_CALENDAR,
    )
    assert orch_restarted.initialize() is True
    assert len(orch_restarted.repository.get_open_trades(mode=mode.value)) == len(open_trades)

    # Reconcile again when the broker makes the actual exit deal available.
    backend._deals.append(closing_deal)
    assert orch_restarted.initialize() is True
    assert orch_restarted.position_monitor.reconcile(now_utc=now).closed_detected == 0

    closed_trades = orch_restarted.repository.get_trades(mode=mode.value)
    assert closed_trades[0]["status"] == "CLOSED"
    assert closed_trades[0]["profit"] == round(closing_deal.profit + partial.profit, 2)
    assert closed_trades[0]["commission"] == round(entry_commission + closing_deal.commission + partial.commission, 2)
    assert closed_trades[0]["swap"] == partial.swap
    reviews = orch_restarted.repository.get_trade_reviews(mode.value)
    assert len(reviews) == 1
    assert reviews[0]["trade_id"] == gold_trade["trade_id"]
    assert reviews[0]["entry_thesis"] and reviews[0]["execution_quality"]["fill_verified"]

    memory = reviews[0]["experience"]
    assert len([d for d in memory["broker_deals"] if d["entry"] == 1]) == 2
    assert memory["initial_tp"] == gold_trade["tp_price"] and memory["policy"] == policy_version(orch.settings)
    read = orch_restarted.repository.get_quantitative_observations
    later = max(now, datetime.now(timezone.utc)) + timedelta(days=1)
    scope = dict(policy=memory["policy"], account=memory["decision"]["account"])
    observation, = read(mode.value, later, **scope)
    assert observation.trade_id == gold_trade["trade_id"] and observation.policy_version == scope["policy"]
    assert not read(mode.value, observation.outcome_at, **scope)
    assert not read(mode.value, later, policy="different")
    assert not read(mode.value, later, account=(17, "other"))

    perf = PerformanceAnalytics(orch_restarted.repository).compute(mode=mode.value)
    assert perf.total_trades == 1
    assert perf.win_rate == 100.0
    assert perf.net_profit > 0
    assert perf.forex_vs_gold["GOLD"]["trades"] == 1

    ov = build_overview_metrics(orch_restarted)
    assert ov["active_positions"] == 0
    fx_df, metal_df = build_market_monitor_rows(orch_restarted)
    assert not metal_df.empty


def test_real_mt5_terminal_readonly_integration(tmp_path: Path):
    """
    Non-destructive integration test against the locally running MT5 terminal if connected.
    Strictly read-only: verifies discovery, market data, MTF + Gold analysis, and REAL-account safety block.
    """
    pytest.importorskip("MetaTrader5", reason="Optional terminal binding unavailable")
    settings = AppSettings(base_dir=tmp_path, trading_mode=TradingMode.DEMO)
    orch = TradingOrchestrator(
        settings=settings,
        news_http_getter=lambda url, t: "<rss><channel></channel></rss>",
        calendar_http_getter=lambda url, t: "[]",
    )
    if not orch.mt5_client.connect():
        # Skip gracefully if MT5 terminal is closed in CI/offline environments
        return

    acct = orch.mt5_client.get_account_info()
    assert acct is not None
    mapped = orch.symbol_mapper.discover()
    assert "EURUSD" in mapped
    assert "XAUUSD" in mapped

    # Pull real closed H1/M5 data for EURUSD and XAUUSD without placing any orders
    for sym in ("EURUSD", "XAUUSD"):
        m = mapped[sym]
        snap = orch.market_data.get_live_snapshot(m)
        assert snap is not None
        df_h1 = orch.market_data.sync_ohlcv(m, "H1", bars=120, closed_only=True)
        assert len(df_h1) >= 60
        mtf = orch.mtf_analyzer.analyze_all(sym, {"H1": df_h1})
        assert mtf.overall_condition is not None

    # Confirm safety block on REAL account in DEMO mode
    if acct.is_real:
        from fx_trading_platform.signals import SignalDecision, UnifiedSignal

        probe = UnifiedSignal(
            signal_id="sig-safety-probe",
            canonical_symbol="EURUSD",
            broker_symbol=mapped["EURUSD"].broker_symbol,
            direction="BUY",
            decision=SignalDecision.BUY,
            score=90.0,
            confidence=0.90,
            strategy_name="trend_following",
            entry_price=1.08,
            sl_price=1.07,
            tp1_price=1.10,
            tp2_price=1.11,
            risk_reward=2.0,
            timeframe="H1",
            score_breakdown={},
            evidence={},
            reason="Safety probe",
            mode="DEMO",
            created_at="2026-12-08T10:00:00Z",
        )
        outcome = orch.executor.execute_signal(probe, mapped["EURUSD"])
        assert outcome.executed is False
        assert "SAFETY BLOCK" in outcome.message
