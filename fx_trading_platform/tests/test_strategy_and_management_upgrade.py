"""Regression coverage for the opt-in strategies and shared position policy."""

from dataclasses import replace
from datetime import timedelta
import json

import numpy as np
import pandas as pd
import pytest

from fx_trading_platform.application.orchestrator import TradingOrchestrator
from fx_trading_platform.config.instruments import get_instrument_definition
from fx_trading_platform.config.settings import AppSettings, RiskSettings, SignalSettings, TradeManagementSettings, TradingMode
from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS
from fx_trading_platform.mt5.models import SymbolSpec, TickData
from fx_trading_platform.signals.signal_engine import SignalDecision, SignalEngine, UnifiedSignal
from fx_trading_platform.signals.sl_tp_calculator import entry_reward_to_risk
from fx_trading_platform.technical_analysis.market_structure import SwingPoint
from fx_trading_platform.strategies import ALL_STRATEGIES
from fx_trading_platform.tests.mock_mt5 import MockMT5Backend
from fx_trading_platform.trade_monitoring.management import ReversalEvidence, ReversalState, decide_management


@pytest.fixture
def spec():
    return SymbolSpec("EURUSDm", "EURUSD", 5, 0.00001, 0.00001, 1.0, 100000,
                      0.01, 100, 0.01, 5, 12, 4)


def test_default_registry_and_persisted_configuration(tmp_path):
    assert len(ALL_STRATEGIES) == 8
    assert [s.name for s in SignalEngine(SignalSettings()).strategies] == [cls.name for cls in ALL_STRATEGIES]
    selected = SignalSettings(enabled_strategies={cls.name: cls.name == "donchian_turtle" for cls in ALL_STRATEGIES},
                              strategy_rules={"donchian_entries": (22, 60)})
    orch = TradingOrchestrator(settings=AppSettings(base_dir=tmp_path), mt5_backend=MockMT5Backend())
    orch.repository.set_config("signal_settings", selected.model_dump())
    orch.reload_analysis_settings()
    restarted = TradingOrchestrator(settings=AppSettings(base_dir=tmp_path), mt5_backend=MockMT5Backend())
    assert restarted.settings.signals == selected
    assert [(item.name, item.rules.donchian_entries) for item in restarted.signal_engine.strategies] == [
        ("donchian_turtle", (22, 60)),
    ]


@pytest.mark.parametrize("side, stop, target", [(1, 1.10010, 1.10278), (-1, 1.10210, 1.09977)])
def test_revalidated_structural_bracket_uses_actual_quote(spec, side, stop, target):
    assert entry_reward_to_risk(side, 1.10117, 1.10117, stop, target, spec) > 0
    assert entry_reward_to_risk(side, 1.10117, target, stop, target, spec) == 0


STRONG = ReversalEvidence({"opposing_bos_or_choch": 35, "opposing_displacement": 25, "momentum_deterioration": 15})
WEAK = ReversalEvidence({"opposing_displacement": 25, "momentum_deterioration": 15})


def manage(spec, state, *, quote=1.1010, bar="1", evidence=STRONG, **overrides):
    settings = overrides.pop("settings", TradeManagementSettings(breakeven_enabled=False))
    args = dict(direction="BUY", entry=1.1, initial_sl=1.099, current_sl=1.099, target=1.102,
                quote=quote, spec=spec, spread_ok=True, volume=0.2, partial_taken=False,
                bar_key=bar, evidence=evidence, reversal_ready=True)
    return decide_management(settings, RiskSettings(), state, **{**args, **overrides})


def test_activation_and_noise_prevention(spec):
    state = ReversalState()
    assert manage(spec, state, quote=1.10099, bar="before", reversal_ready=False).action == "HOLD"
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
    custom = TradeManagementSettings(breakeven_enabled=False, confirmation_bars=3)
    assert manage(spec, state, bar="0", settings=custom, reversal_ready=False).confirmations == 0
    assert manage(spec, state, quote=1.1013, bar="1", settings=custom).confirmations == 1
    assert manage(spec, state, quote=1.1013, bar="2", settings=custom).action == "HOLD"
    assert manage(spec, state, quote=1.1013, bar="3", settings=custom, spread_ok=False).action == "HOLD"
    disabled = custom.model_copy(update={"reversal_enabled": False})
    assert manage(spec, state, quote=1.1013, bar="4", settings=disabled).confirmations == 0
    be = TradeManagementSettings()
    frozen = replace(spec, trade_freeze_level=110)
    assert manage(frozen, ReversalState(), settings=be, breakeven_ready=True).action == "HOLD"
    assert manage(spec, ReversalState(), settings=be, breakeven_ready=True).stop == 1.1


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
    monkeypatch.setattr(monitoring, "reversal_evidence", lambda *args: STRONG if tick.time > now.timestamp() else ReversalEvidence())
    monitor = orch.position_monitor
    monitor.management = TradeManagementSettings(dynamic_management_enabled=False)
    closes = np.linspace(1.10012, 1.10127, 64)
    stub_history = pd.DataFrame({"open": closes - .00005, "high": closes + .0001,
                                 "low": closes - .0001, "close": closes})
    analyze = monitor._analyzer.analyze_timeframe

    def closed_structure(timeframe, frame):
        report = analyze(timeframe, frame)
        swing = SwingPoint(len(frame) - 4, (now - timedelta(minutes=10)).isoformat(), 1.1005, "LOW", "HL")
        return replace(report, indicators=replace(report.indicators, atr_14=.0002),
                       structure=replace(report.structure, swings=[swing]))

    monkeypatch.setattr(monitor._analyzer, "analyze_timeframe", closed_structure)
    for offset in (0, 0, 5, 10):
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


def test_live_structural_target_survives_fill_slippage(tmp_path, monkeypatch):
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
    assert not orch.executor.execute_signal(signal, mapped, now_utc=backend._now).executed
    assert not backend.sent_requests
    monkeypatch.setattr(orch.executor, "calendar_allowed", lambda *_: True)
    result = orch.executor.execute_signal(signal, mapped, now_utc=backend._now)
    assert result.executed
    assert result.executed_price > entry
    entry_request, = backend.sent_requests
    assert entry_request["tp"] == backend._positions[-1].tp == mapped.spec.normalize_price(signal.tp1_price)

    # Duplicate protection survives executor restart and rejects an opposite setup in the same hour.
    backend.simulate_position_close(result.ticket, entry_request["tp"])
    other = replace(signal, signal_id="opposite", direction="SELL", decision=SignalDecision.SELL,
                    sl_price=entry + 0.002, tp1_price=entry - 0.004)
    orch = TradingOrchestrator(orch.settings, mt5_backend=backend)
    assert orch.mt5_client.connect()
    assert "Duplicate" in orch.executor.execute_signal(other, mapped, now_utc=backend._now).message
