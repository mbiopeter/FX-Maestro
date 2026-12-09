"""Regression coverage for the opt-in strategies and shared position policy."""

from dataclasses import replace
from datetime import timedelta
import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from fx_trading_platform.application.orchestrator import TradingOrchestrator
from fx_trading_platform.backtesting import BacktestConfig, BacktestEngine
from fx_trading_platform.config.instruments import get_instrument_definition
from fx_trading_platform.config.settings import AppSettings, RiskSettings, SignalSettings, TradeManagementSettings
from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS
from fx_trading_platform.mt5.models import SymbolSpec
from fx_trading_platform.signals.signal_engine import SignalDecision, SignalEngine, UnifiedSignal
from fx_trading_platform.signals.sl_tp_calculator import target_price
from fx_trading_platform.strategies import LEGACY_STRATEGIES
from fx_trading_platform.strategies.additional import ADDITIONAL_STRATEGIES
from fx_trading_platform.technical_analysis.mtf_analyzer import MarketCondition, MTFAnalysisResult
from fx_trading_platform.tests.mock_mt5 import MockMT5Backend
from fx_trading_platform.trade_monitoring.management import ReversalEvidence, ReversalState, decide_management


def setup_bars(name):
    rows = [(100, 101, 99, 100)] * 64
    if name == "ict":
        rows[-3:] = [(99, 101, 98, 100), (100, 105, 100, 104), (104, 106, 102, 105)]
    elif name == "trendpull":
        rows = [(c - 0.01, c + 0.04, c - 0.04, c) for c in np.linspace(98, 100, 64)]
        rows[-1] = (99.70, 100.02, 99.50, 100)
    elif name in ("emacross", "squeeze", "donchian", "sessionbreak"):
        rows[-1] = (100, 103, 100, 102)
    elif name in ("setforget", "bbrevert"):
        rows[-1] = (99, 101, 98, 100.5)
    elif name == "failbreak":
        rows[-2:] = [(98, 99.5, 97, 98), (98.5, 101, 98, 100)]
    elif name == "retest":
        rows[-2:] = [(100.5, 103, 100, 102), (101, 103, 100.9, 102)]
    elif name == "nr7":
        rows[-2:] = [(100, 100.2, 99.8, 100), (100, 101, 99.9, 100.6)]
    elif name in ("rsi2", "hastoch"):
        path = [100] * 52 + list(np.linspace(100, 95, 11)) + [98]
        rows = [(c + 0.1, c + 0.2, c - 0.2, c) for c in path]
    if name == "bbrevert":
        rows[-9:-1] = [(c, c + 0.2, c - 0.2, c) for c in (99, 101) * 4]
    frame = pd.DataFrame(rows, columns=["open", "high", "low", "close"])
    frame["timestamp"] = pd.date_range(end="2026-04-08T08:00:00Z", periods=len(frame), freq="15min")
    return frame


def setup_mtf(engine, frame, buy=True):
    regime = MarketCondition(engine.regimes[0])
    bias = "BULLISH" if buy else "BEARISH"
    analysis = SimpleNamespace(condition=regime, indicators=SimpleNamespace(trend_direction=bias))
    return MTFAnalysisResult("EURUSD", {engine.timeframe: analysis, "H1": analysis},
                             bias, bias, bias, 1.0, regime, False, {engine.timeframe: frame})


@pytest.mark.parametrize("strategy_class", ADDITIONAL_STRATEGIES, ids=lambda cls: cls.name)
@pytest.mark.parametrize("buy", [True, False], ids=["buy", "sell"])
def test_additional_strategy_direction_evidence_and_invalidation(strategy_class, buy):
    engine = strategy_class()
    frame = setup_bars(engine.name)
    if not buy:
        frame[["open", "close"]] = 200 - frame[["open", "close"]]
        frame[["high", "low"]] = 200 - frame[["low", "high"]].to_numpy()
    mtf = setup_mtf(engine, frame, buy)
    result = engine.evaluate(mtf, frame.close.iloc[-1])
    assert result.direction == ("BUY" if buy else "SELL"), result.evidence
    assert result.evidence["closed_bar"] and result.evidence["period"] == engine.period
    assert result.invalidation_price == result.proposed_sl
    assert engine.evaluate(mtf, result.invalidation_price).direction == "NONE"
    assert engine.evaluate(replace(mtf, closed_candles={}), frame.close.iloc[-1]).direction == "NONE"
    assert engine.evaluate(replace(mtf, overall_condition=MarketCondition.ABNORMAL_VOLATILITY),
                           frame.close.iloc[-1]).direction == "NONE"


@pytest.fixture
def spec():
    return SymbolSpec("EURUSDm", "EURUSD", 5, 0.00001, 0.00001, 1.0, 100000,
                      0.01, 100, 0.01, 5, 12, 4)


def test_default_preservation_empty_selection_and_persisted_configuration(tmp_path):
    default_names = [cls.name for cls in LEGACY_STRATEGIES]
    assert [s.name for s in SignalEngine(SignalSettings()).strategies] == default_names
    assert SignalEngine(SignalSettings(enabled_strategies={})).strategies == []
    settings = AppSettings(base_dir=tmp_path)
    orch = TradingOrchestrator(settings=settings, mt5_backend=MockMT5Backend())
    selected = SignalSettings(enabled_strategies={"nr7": True}, strategy_periods={"nr7": 9})
    orch.repository.set_config("signal_settings", selected.model_dump())
    orch.reload_analysis_settings()
    restarted = TradingOrchestrator(settings=AppSettings(base_dir=tmp_path), mt5_backend=MockMT5Backend())
    assert restarted.settings.signals == selected
    live = [(s.name, s.period) for s in orch.signal_engine.strategies]
    historical = BacktestEngine(settings=restarted.settings)
    assert live == historical.strategy_selection == [("nr7", 9)]


@pytest.mark.parametrize("direction, stop, result", [("BUY", 1.10010, 1.10278), ("SELL", 1.10210, 1.09977)])
def test_target_uses_actual_fill_and_initial_stop(spec, direction, stop, result):
    assert target_price(direction, 1.10117, stop, TradeManagementSettings().target_rr, spec) == result


STRONG = ReversalEvidence({"opposing_bos_or_choch": 35, "opposing_displacement": 25, "momentum_deterioration": 15})
WEAK = ReversalEvidence({"opposing_displacement": 25, "momentum_deterioration": 15})


def manage(spec, state, *, quote=1.1010, bar="1", evidence=STRONG, **overrides):
    settings = overrides.pop("settings", TradeManagementSettings(breakeven_enabled=False))
    args = dict(direction="BUY", entry=1.1, initial_sl=1.099, current_sl=1.099, target=1.102,
                quote=quote, spec=spec, spread_ok=True, volume=0.2, partial_taken=False,
                bar_key=bar, evidence=evidence)
    return decide_management(settings, RiskSettings(), state, **{**args, **overrides})


def test_activation_and_noise_prevention(spec):
    state = ReversalState()
    assert manage(spec, state, quote=1.10099, bar="before").action == "HOLD"
    assert state.consecutive == 0
    assert manage(spec, state, evidence=WEAK, bar="1R").action == "HOLD"
    assert state.activated
    assert manage(spec, state, bar="next").action == "HOLD"
    assert manage(spec, state, bar="next").confirmations == 1
    assert manage(spec, state, bar="gap", contiguous=False).confirmations == 1
    assert manage(spec, state, bar="weak", evidence=WEAK).confirmations == 0
    assert manage(spec, state, bar="new", quote=1.1008).action == "HOLD"
    decision = manage(spec, state, bar="confirmed", quote=1.1007)
    assert decision.action == "REVERSAL"
    assert decision.current_r == pytest.approx(0.7)
    assert decision.evidence.confidence == 75


def test_custom_activation_toggle_spread_and_broker_freeze(spec):
    state = ReversalState()
    custom = TradeManagementSettings(activation_r=1.3, breakeven_enabled=False, confirmation_bars=3)
    assert manage(spec, state, bar="0", settings=custom).confirmations == 0
    assert manage(spec, state, quote=1.1013, bar="1", settings=custom).confirmations == 1
    assert manage(spec, state, quote=1.1013, bar="2", settings=custom).action == "HOLD"
    assert manage(spec, state, quote=1.1013, bar="3", settings=custom, spread_ok=False).action == "HOLD"
    disabled = custom.model_copy(update={"reversal_enabled": False})
    assert manage(spec, state, quote=1.1013, bar="4", settings=disabled).confirmations == 0
    be = TradeManagementSettings()
    frozen = replace(spec, trade_freeze_level=110)
    assert manage(frozen, ReversalState(), settings=be).action == "HOLD"
    assert manage(spec, ReversalState(), settings=be).stop == 1.1


def test_position_isolation_and_live_reversal_execution(tmp_path, monkeypatch):
    import fx_trading_platform.trade_monitoring.position_monitor as monitoring

    backend = MockMT5Backend()
    orch = TradingOrchestrator(AppSettings(base_dir=tmp_path), mt5_backend=backend)
    assert orch.mt5_client.connect()
    mapped = orch.symbol_mapper.discover()["EURUSD"]
    magic = orch.settings.mt5.magic_number
    now = backend._now
    symbol = mapped.broker_symbol
    tick = backend._ticks[symbol]
    tick.ask, tick.bid = 1.10012, 1.1000
    request = {"action": 1, "symbol": symbol, "type": 0, "volume": 0.10,
               "price": tick.ask, "sl": 1.09912, "tp": 1.10212}
    bot = backend.order_send({**request, "magic": magic})
    manual = backend.order_send({**request, "magic": 0})
    orch.repository.insert_trade({
        "trade_id": "bot-1", "ticket": bot.order, "magic_number": magic, "symbol": "EURUSD",
        "broker_symbol": symbol, "direction": "BUY", "volume": 0.10, "entry_price": 1.10012,
        "sl_price": 1.09912, "tp_price": 1.10212, "strategy_name": "nr7",
    })
    backend._positions[0].time = int((now - timedelta(minutes=20)).timestamp())
    tick.bid, tick.ask = 1.10122, 1.10134
    monkeypatch.setattr(monitoring, "reversal_evidence", lambda *args: STRONG)
    monitor = orch.position_monitor
    monitor.management = TradeManagementSettings()
    stub_history = setup_bars("nr7")
    monkeypatch.setattr(monitor._analyzer, "analyze_timeframe", lambda *args: object())
    for offset in (0, 0, 5):
        evaluation_time = now + timedelta(minutes=offset)
        closed = pd.Timestamp(evaluation_time).floor("5min") - timedelta(minutes=5)
        stub_history["timestamp"] = pd.date_range(end=closed, periods=len(stub_history), freq="5min")
        monkeypatch.setattr(orch.market_data, "sync_ohlcv", lambda *args, **kwargs: stub_history)
        tick.time = int(evaluation_time.timestamp())
        tick.time_msc = tick.time * 1000
        monitor.reconcile(now_utc=evaluation_time)
        if offset == 0:
            assert any(p.ticket == bot.order for p in backend._positions)
    assert {p.ticket for p in backend._positions} == {manual.order}
    with orch.repository.connection() as conn:
        event = conn.execute("SELECT * FROM trade_executions WHERE action_type='REVERSAL'").fetchone()
        breakeven = conn.execute("SELECT * FROM trade_executions WHERE action_type='BREAKEVEN'").fetchone()
    assert breakeven["ticket"] == bot.order and breakeven["status"] == "FILLED"
    assert breakeven["requested_volume"] == breakeven["filled_volume"] == 0.0
    assert breakeven["sl_price"] == 1.10012
    assert breakeven["tp_price"] == 1.10212
    assert event["ticket"] == bot.order and event["status"] == "FILLED"
    audit = json.loads(event["raw_json"])
    assert audit["confidence"] == 75 and audit["confirmation_bars"] == 2
    assert audit["achieved_r"] >= 1


def test_backtest_replays_same_reversal_policy_and_charges_costs(spec, monkeypatch):
    import fx_trading_platform.backtesting.backtest_engine as replay

    now = pd.Timestamp("2026-04-08T10:00:00Z")
    start = now - timedelta(minutes=130)
    frames = {}
    for tf in BacktestEngine.required_timeframes:
        interval = timedelta(seconds=TIMEFRAME_SECONDS[tf])
        end = now + timedelta(minutes=20) if tf == "M5" else start
        timestamps = pd.date_range(end=end, periods=100, freq=interval)
        frames[tf] = pd.DataFrame(dict(timestamp=timestamps, open=1.1000, high=1.1001,
                                        low=1.09995, close=1.10, spread=12))
    m5 = frames["M5"]
    future = m5.timestamp > now
    m5.loc[future, ["open", "high", "low", "close"]] = [1.10122, 1.1014, 1.1010, 1.1011]

    def evaluate(self, definition, snapshot, *args, **kwargs):
        decision = SignalDecision.BUY if snapshot.tick.time == now else SignalDecision.WAIT
        return UnifiedSignal(
            "signal", "EURUSD", spec.broker_symbol, "BUY", decision, 90, 0.9, "nr7",
            1.10012, 1.09912, 1.10212, None, 2.0, "M15", {}, {}, "", "DEMO", now.isoformat(),
            agreeing_strategies=["nr7", "donchian"],
        )

    monkeypatch.setattr(SignalEngine, "evaluate", evaluate)
    monkeypatch.setattr(replay, "reversal_evidence", lambda *args: STRONG)
    settings = AppSettings(trade_management=TradeManagementSettings(breakeven_enabled=False))
    engine = BacktestEngine(settings=settings)
    result = engine.run(frames, get_instrument_definition("EURUSD"), spec, BacktestConfig(slippage_points=0))
    # The synthetic fixture is shorter than the default replay warmup.
    assert result.trades == []
    result = engine.run(frames, get_instrument_definition("EURUSD"), spec,
                        BacktestConfig(warmup_bars=30, slippage_points=1))
    assert len(result.trades) == 1
    trade = result.trades[0]
    assert trade.exit_reason == "REVERSAL"
    assert pd.Timestamp(trade.exit_time) == now + timedelta(minutes=10)
    assert trade.commission < 0 and trade.net_profit < trade.gross_profit
    assert trade.entry_price == 1.10013
    assert trade.tp_price == target_price("BUY", trade.entry_price, trade.sl_price, 3, spec, maximum=3)
    assert trade.exit_evidence["confidence"] == STRONG.confidence
    assert trade.exit_evidence["confirmations"] == 2
    assert trade.agreeing_strategies == ("nr7", "donchian")

    # An opening candle spanning both protective orders is charged the stop first.
    touched_both = m5.timestamp == now
    m5.loc[touched_both, ["high", "low"]] = [1.104, 1.098]
    stopped = engine.run(frames, get_instrument_definition("EURUSD"), spec,
                         BacktestConfig(warmup_bars=30, slippage_points=1)).trades[0]
    assert stopped.exit_reason == "SL"
    assert stopped.exit_price == 1.09911
    assert stopped.net_profit < 0


def test_live_target_reanchors_to_verified_fill(tmp_path, monkeypatch):
    backend = MockMT5Backend()
    settings = AppSettings(base_dir=tmp_path)
    settings.sessions.enforce_sessions = False
    orch = TradingOrchestrator(settings, mt5_backend=backend)
    assert orch.mt5_client.connect()
    mapped = orch.symbol_mapper.discover()["EURUSD"]
    snap = orch.market_data.get_live_snapshot(mapped, now_utc=backend._now)
    entry = snap.tick.ask
    stop = mapped.spec.normalize_price(entry - 0.0020)
    signal = UnifiedSignal(
        "fill-test", "EURUSD", mapped.broker_symbol, "BUY", SignalDecision.BUY, 85, 0.85,
        "trend_following", entry, stop, entry + 0.004, None, 2, "H1", {}, {}, "",
        "DEMO", backend._now.isoformat(), agreeing_strategies=["trend_following"],
    )
    orch.repository.insert_signal({
        "signal_id": signal.signal_id, "symbol": "EURUSD", "broker_symbol": mapped.broker_symbol,
        "direction": "BUY", "decision": "BUY", "score": 85, "confidence": 0.85,
        "strategy_name": signal.strategy_name, "timeframe": "H1", "reason": "Test fill adjustment",
    })
    original_send = backend.order_send

    def send_with_slippage(request):
        result = original_send(request)
        if request["action"] == 1 and "position" not in request:
            filled = mapped.spec.normalize_price(result.price + 0.00005)
            backend._positions[-1].price_open = result.price = filled
        return result

    monkeypatch.setattr(backend, "order_send", send_with_slippage)
    result = orch.executor.execute_signal(signal, mapped, now_utc=backend._now)
    assert result.executed
    assert result.executed_price > entry
    modification = backend.sent_requests[-1]
    assert modification["action"] == 6 and modification["position"] == result.ticket
    assert modification["tp"] == target_price("BUY", result.executed_price, stop, 2.25, mapped.spec, maximum=3)

    # Duplicate protection survives executor restart and rejects an opposite setup in the same hour.
    backend.simulate_position_close(result.ticket, modification["tp"])
    other = replace(signal, signal_id="opposite", direction="SELL", decision=SignalDecision.SELL,
                    sl_price=entry + 0.002)
    orch.executor._recent_signal_keys.clear()
    assert "Duplicate" in orch.executor.execute_signal(other, mapped, now_utc=backend._now).message
