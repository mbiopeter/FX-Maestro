"""Offline execution regressions based on the recorded USDJPY breakout/retest."""

from dataclasses import replace
from datetime import datetime, timezone
import json
from types import SimpleNamespace

import pytest

from fx_trading_platform.application.orchestrator import TradingOrchestrator
from fx_trading_platform.config.settings import AppSettings, TradingMode
from fx_trading_platform.execution.order_executor import EntryBlocked
from fx_trading_platform.signals.signal_engine import SignalDecision, UnifiedSignal
from fx_trading_platform.tests.mock_mt5 import MockMT5Backend, MockMT5Config


@pytest.fixture(params=[TradingMode.DEMO, TradingMode.LIVE])
def entry(request, tmp_path, monkeypatch):
    mode = request.param
    monkeypatch.setenv("FX_MAESTRO_LIVE_ACCOUNT", "MockBroker-Demo/999999")
    backend = MockMT5Backend(MockMT5Config(trade_mode=2 if mode == TradingMode.LIVE else 0, balance=1000.))
    backend._now = datetime(2026, 12, 14, 8, 42, 57, tzinfo=timezone.utc)
    settings = AppSettings(base_dir=tmp_path, trading_mode=mode, execution={"retry_delay_seconds": 0})
    orch = TradingOrchestrator(settings, mt5_backend=backend)
    assert orch.mt5_client.connect()
    mapped = orch.symbol_mapper.discover()["USDJPY"]
    tick = backend._ticks[mapped.broker_symbol]
    tick.bid = tick.ask = 161.788
    tick.time = int(backend._now.timestamp())
    signal = UnifiedSignal(
        "sig-USDJPY-a0df5432b7", "USDJPY", mapped.broker_symbol, "BUY", SignalDecision.BUY,
        90.44, .904, "breakout_retest", 161.788, 161.358, 163.297, None, 3.5093, "H1", {},
        {
            "m5_pullback_confirmation_bar": "2026-12-14T08:35:00+00:00",
            "m5_pullback_reclaim_level": 161.719,
            "entry_atr": .03521,
            "position_thesis": {"strategy": "breakout_retest", "level": 161.504},
        },
        "APPROVED BUY", mode.value, "2026-12-14T08:42:41Z",
    )
    orch.repository.insert_signal({
        "signal_id": signal.signal_id, "symbol": signal.canonical_symbol, "broker_symbol": signal.broker_symbol,
        "direction": signal.direction, "decision": signal.decision.value, "score": signal.score,
        "confidence": signal.confidence, "strategy_name": signal.strategy_name,
        "timeframe": signal.timeframe, "reason": signal.reason, "mode": signal.mode,
        "evidence": signal.evidence, "created_at": signal.created_at,
    })
    monkeypatch.setattr(orch.executor, "calendar_allowed", lambda *_: True)
    monkeypatch.setattr(orch.executor, "_on_screenshot", None)
    return orch, backend, mapped, signal


def run_entry(entry, revalidate=lambda *_: 1.5):
    orch, broker, mapped, signal = entry
    return orch.executor.execute_signal(signal, mapped, now_utc=broker._now, revalidate_setup=revalidate)


def attempts(entry):
    orch, _, _, signal = entry
    row = orch.repository.get_signal(signal.signal_id)
    return json.loads(row["evidence_json"])["execution_attempts"]


def test_minor_quote_move_reprices_and_preflights_the_original_setup(entry, monkeypatch):
    orch, broker, mapped, signal = entry
    signal.evidence["entry_atr"] = .05
    tick = broker._ticks[mapped.broker_symbol]
    checks = []
    sized = []
    validated = []
    check = broker.order_check
    risk = orch.risk_manager.validate_trade

    def order_check(request):
        checks.append(request.copy())
        if len(checks) == 1:
            tick.bid = tick.ask = 161.789
        return check(request)

    def size_order(**kwargs):
        sized.append(kwargs["signal"])
        return risk(**kwargs)

    def revalidate(original, snapshot, now):
        validated.append((original, snapshot.tick.ask, now))
        return 1.5

    monkeypatch.setattr(broker, "order_check", order_check)
    monkeypatch.setattr(orch.risk_manager, "validate_trade", size_order)
    result = run_entry(entry, revalidate)
    assert result.executed
    assert validated == [(signal, 161.789, broker._now)]
    assert [request["price"] for request in checks] == [161.788, 161.789]
    assert [item.entry_price for item in sized] == [161.788, 161.789]
    assert sized[1].risk_reward < sized[0].risk_reward
    assert broker.sent_requests == [checks[1]]
    assert (checks[1]["sl"], checks[1]["tp"]) == (signal.sl_price, signal.tp1_price)
    assert [request["deviation"] for request in checks] == [20, 20]
    first, second = attempts(entry)
    assert first["preflight_deviation"]["limit_ticks"] == 40
    assert first["reason"] == "QUOTE_REFRESH_REQUIRED"
    assert first["preflight_deviation"]["ask_ticks"] == pytest.approx(1)
    assert second["setup_revalidated"] and second["status"] == "EXECUTED"
    assert second["order_send"]["order"] == result.ticket
    executions = orch.repository.get_trade_executions(signal.mode)
    assert sum(row["action_type"] == "ENTRY_VALIDATION" for row in executions) == 2


def test_configured_symbol_deviation_blocks_the_original_order(entry, monkeypatch):
    orch, broker, mapped, _ = entry
    orch.settings.execution.instrument_deviation_ticks["USDJPY"] = 2
    check = broker.order_check

    def move_three_ticks(request):
        tick = broker._ticks[mapped.broker_symbol]
        tick.bid = tick.ask = 161.791
        return check(request)

    monkeypatch.setattr(broker, "order_check", move_three_ticks)
    assert not run_entry(entry).executed
    assert not broker.sent_requests
    record, = attempts(entry)
    assert record["reason"] == "QUOTE_DEVIATION"
    assert record["final_reference_deviation"]["bid_ticks"] == pytest.approx(3)
    assert record["final_reference_deviation"]["limit_ticks"] == 2


def test_quote_refresh_cannot_override_structure_invalidation(entry, monkeypatch):
    _, broker, mapped, _ = entry
    check = broker.order_check

    def move(request):
        tick = broker._ticks[mapped.broker_symbol]
        tick.bid = tick.ask = 161.789
        return check(request)

    def invalidate(*_):
        raise EntryBlocked("SETUP_INVALIDATED", "Closed-candle structure no longer supports the trade")

    monkeypatch.setattr(broker, "order_check", move)
    assert not run_entry(entry, invalidate).executed
    assert not broker.sent_requests
    assert [row["reason"] for row in attempts(entry)] == ["QUOTE_REFRESH_REQUIRED", "SETUP_INVALIDATED"]


def test_repriced_bracket_must_still_meet_reward_floor(entry, monkeypatch):
    orch, broker, mapped, _ = entry
    orch.risk_manager.risk.min_risk_reward = 3.50
    check = broker.order_check
    checks = []

    def move(request):
        checks.append(request.copy())
        tick = broker._ticks[mapped.broker_symbol]
        tick.bid = tick.ask = 161.789
        return check(request)

    monkeypatch.setattr(broker, "order_check", move)
    assert not run_entry(entry).executed
    assert len(checks) == 1 and not broker.sent_requests
    first, second = attempts(entry)
    assert first["reward_to_risk"] >= 3.50 > second["reward_to_risk"]
    assert second["reason"] == "INVALID_BRACKET"


def test_transient_check_and_definite_requote_repeat_full_preflight(entry, monkeypatch):
    _, broker, _, _ = entry
    check = broker.order_check
    send = broker.order_send
    checks = []
    sent = []

    def check_with_timeout(request):
        checks.append(request.copy())
        if len(checks) == 1:
            return SimpleNamespace(retcode=10012, comment="Check timeout")
        return check(request)

    def requote(request):
        sent.append(request.copy())
        if len(sent) == 1:
            return SimpleNamespace(retcode=10004, order=0, deal=0, volume=0, comment="Requote")
        return send(request)

    monkeypatch.setattr(broker, "order_check", check_with_timeout)
    monkeypatch.setattr(broker, "order_send", requote)
    assert run_entry(entry).executed
    assert len(checks) == 3 and len(sent) == 2 and len(broker.sent_requests) == 1
    assert checks[1:] == sent
    first, second, third = attempts(entry)
    assert first["order_check"]["retcode"] == 10012
    assert second["order_send"]["retcode"] == 10004
    assert third["status"] == "EXECUTED"


def test_stale_quote_after_order_check_stays_blocked_and_retries_are_bounded(entry, monkeypatch):
    orch, broker, mapped, _ = entry
    check = broker.order_check

    def stale(request):
        broker._ticks[mapped.broker_symbol].time -= 120
        return check(request)

    monkeypatch.setattr(broker, "order_check", stale)
    assert "attempts exhausted" in run_entry(entry).message
    assert not broker.sent_requests
    history = attempts(entry)
    assert len(history) == orch.settings.execution.max_attempts
    assert [row["status"] for row in history] == ["RETRY", "RETRY", "BLOCKED"]
    assert {row["reason"] for row in history} == {"QUOTE_STALE"}


@pytest.mark.parametrize("when", ["after_check", "inside_send"])
def test_account_changes_block_submission(entry, monkeypatch, when):
    orch, broker, _, _ = entry
    check = broker.order_check
    send = orch.mt5_client._send_locked

    def change_after_check(request):
        broker.config.balance += 1
        return check(request)

    def change_before_locked_send(request, **kwargs):
        broker.config.balance += 1
        return send(request, **kwargs)

    if when == "after_check":
        monkeypatch.setattr(broker, "order_check", change_after_check)
    else:
        monkeypatch.setattr(orch.mt5_client, "_send_locked", change_before_locked_send)

    result = run_entry(entry)
    assert not result.executed and "Account state changed" in result.message
    assert not broker.sent_requests
    record, = attempts(entry)
    if when == "after_check":
        assert record["reason"] == "ACCOUNT_CHANGED"
        assert "equity" in record["account_fields_changed"]
    else:
        assert record["order_send"]["retcode"] == 10017


def test_uncertain_send_is_not_retried_and_recovered_fill_is_deduplicated(entry, monkeypatch):
    orch, broker, _, _ = entry
    send = broker.order_send

    def lost_acknowledgement(request):
        send(request)
        raise TimeoutError("lost acknowledgement after send")

    monkeypatch.setattr(broker, "order_send", lost_acknowledgement)
    assert not run_entry(entry).executed
    with monkeypatch.context() as patch:
        # The ledger still prevents sending if the broker has yet to expose the fill.
        patch.setattr(broker, "positions_get", lambda **_: ())
        assert "unresolved entry intent" in run_entry(entry).message
    assert [row["reason"] for row in attempts(entry)] == ["SEND_UNCERTAIN", "INTENT_CONFLICT"]
    orch.executor.reconcile_entry(orch.mt5_client.get_account_info())
    position, = broker._positions
    broker.simulate_position_close(position.ticket, position.tp)
    assert "Duplicate" in run_entry(entry).message
    assert len(broker.sent_requests) == 1


def test_expiration_prevents_any_order_check(entry):
    orch, broker, mapped, signal = entry
    expired = replace(signal, created_at="2026-12-14T08:36:00Z")
    outcome = orch.executor.execute_signal(expired, mapped, now_utc=broker._now)
    assert not outcome.executed and not broker.sent_requests
    record, = attempts(entry)
    assert record["reason"] == "SIGNAL_EXPIRED"
    assert "order_check" not in record


def test_new_strategies_require_explicit_demo_authorization(entry):
    orch, broker, mapped, signal = entry
    signal = replace(signal, strategy_name="compression")
    orch.settings.signals.demo_strategy_orders = signal.mode == "LIVE"
    result = orch.executor.execute_signal(signal, mapped, now_utc=broker._now)
    assert not result.executed and not broker.sent_requests
    assert "authorized DEMO" in result.message


def test_lost_acknowledgement_already_closed(entry, monkeypatch):
    orch, broker, _, _ = entry
    send = broker.order_send

    def lost(request):
        send(request)
        raise TimeoutError("lost acknowledgement")

    monkeypatch.setattr(broker, "order_send", lost)
    assert not run_entry(entry).executed
    position, = broker._positions
    broker.simulate_position_close(position.ticket, position.tp)
    for _ in range(2):
        orch.executor.reconcile_entry(orch.mt5_client.get_account_info())
    with orch.repository.connection() as conn:
        assert conn.execute("SELECT state FROM entry_intents").fetchone()[0] == "RECOVERED"
        assert conn.execute("SELECT count(*) FROM trades").fetchone()[0] == 1
    assert not run_entry(entry).executed and len(broker.sent_requests) == 1


def test_broker_price_representation_does_not_mask_a_missing_or_shifted_stop():
    from types import SimpleNamespace
    from fx_trading_platform.execution.order_executor import bracket_matches

    pos = SimpleNamespace(sl=1.5063900000000001, tp=1.46285)
    assert bracket_matches(pos, 1.50639, 1.46285, .00001)
    for stop in (0, 1.50638, 1.5064, float("nan")):
        pos.sl = stop
        assert not bracket_matches(pos, 1.50639, 1.46285, .00001)


def test_reset_hold_blocks_order_before_reservation(entry):
    from fx_trading_platform.database.learning_reset import HOLD_KEY
    orch, backend, mapped, signal = entry
    orch.repository.set_config(HOLD_KEY, True)
    outcome = run_entry(entry)
    assert not outcome.executed and "reset pending" in outcome.message
    with orch.repository.connection() as conn:
        assert not conn.execute("SELECT 1 FROM entry_intents").fetchone()
