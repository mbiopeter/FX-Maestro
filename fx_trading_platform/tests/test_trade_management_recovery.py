import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from fx_trading_platform.application.orchestrator import TradingOrchestrator
from fx_trading_platform.config.settings import AppSettings, TradingMode
from fx_trading_platform.tests.mock_mt5 import MockMT5Backend, MockMT5Config
from fx_trading_platform.trade_monitoring.management import ManagementDecision, ReversalEvidence


@pytest.fixture
def broker_trade(tmp_path, request, monkeypatch):
    monkeypatch.setenv("FX_MAESTRO_LIVE_ACCOUNT", "MockBroker-Demo/999999")
    mode = getattr(request, "param", TradingMode.DEMO)
    backend = MockMT5Backend(MockMT5Config(trade_mode=2 if mode == TradingMode.LIVE else 0))
    settings = AppSettings(base_dir=tmp_path, trading_mode=mode)
    orch = TradingOrchestrator(settings, mt5_backend=backend)
    assert orch.mt5_client.connect()
    mapped = orch.symbol_mapper.discover()["EURUSD"]
    symbol = mapped.broker_symbol
    tick = backend._ticks[symbol]
    tick.ask, tick.bid = 1.10012, 1.1
    order = backend.order_send({
        "action": 1, "symbol": symbol, "type": 0, "volume": .04, "sl": 1.09912, "tp": 1.10312,
        "magic": settings.mt5.magic_number,
    })
    orch.repository.insert_trade({
        "trade_id": "managed", "ticket": order.order, "magic_number": settings.mt5.magic_number, "symbol": "EURUSD",
        "broker_symbol": symbol, "direction": "BUY", "volume": .04, "entry_price": 1.10012,
        "sl_price": 1.09912, "tp_price": 1.10312, "strategy_name": "smc",
        "opened_at": backend._now.isoformat(), "mode": mode.value,
    })
    tick.ask, tick.bid = 1.10192, 1.1018
    return orch, backend, mapped


def submit(orch, mapped, now, decision):
    trade = orch.repository.get_open_trades(orch.settings.trading_mode.value)[0]
    position = orch.mt5_client.get_positions(magic=orch.settings.mt5.magic_number)[0]
    return orch.position_monitor._executor.submit(
        trade, position, decision, (now - timedelta(minutes=5)).isoformat(), now,
        lambda: orch.market_data.get_live_snapshot(mapped, now_utc=now),
        mapped.definition.max_spread_pips_or_points,
    )


def action(name, **kwargs):
    return ManagementDecision(name, 1.7, ReversalEvidence(), 0, **kwargs)


@pytest.mark.parametrize("broker_trade", [TradingMode.DEMO, TradingMode.LIVE], indirect=True)
def test_combined_expansion_blocks_further_requests_until_both_prices_are_verified(broker_trade, monkeypatch):
    orch, backend, mapped = broker_trade
    now = backend._now
    trade = orch.repository.get_open_trades(orch.settings.trading_mode.value)[0]
    orch.position_monitor.record_entry(trade["trade_id"], now, None, None, None)
    original_send = backend.order_send

    def stop_only(request):
        original_send({**request, "tp": backend._positions[0].tp})
        return SimpleNamespace(retcode=10009, deal=0, order=request["position"], comment="Accepted")

    monkeypatch.setattr(backend, "order_send", stop_only)
    expansion = action("EXPAND_TARGET", stop=1.10075, target=1.10362)
    assert submit(orch, mapped, now, expansion) is None
    assert orch.repository.pending_management_intent(trade["trade_id"])["status"] == "UNCERTAIN"
    assert submit(orch, mapped, now + timedelta(minutes=5), action("EXPAND_TARGET", target=1.10412)) is None
    assert submit(orch, mapped, now + timedelta(minutes=5), action("REVERSAL")) is None
    assert len(backend.sent_requests) == 2

    backend._positions[0].tp = expansion.target
    orch.position_monitor.reconcile(now_utc=now, manage=False)
    snapshot = orch.repository.get_position_intelligence(trade["trade_id"])
    assert snapshot["target_extensions"] == snapshot["stop_advancements"] == 1
    assert snapshot["last_extension_bar"] == (now - timedelta(minutes=5)).isoformat()
    assert orch.repository.pending_management_intent(trade["trade_id"]) is None
    assert len(backend.sent_requests) == 2


def test_rejected_mutation_is_audited_and_deduplicated(broker_trade, monkeypatch):
    orch, backend, mapped = broker_trade
    monkeypatch.setattr(backend, "order_check", lambda request: SimpleNamespace(retcode=10016, comment="Invalid stops"))
    now = backend._now
    planned = action("TRAIL_STOP", stop=1.10075)
    assert submit(orch, mapped, now, planned) is None
    assert submit(orch, mapped, now, planned) is None
    assert len(backend.sent_requests) == 1
    record, = orch.repository.get_trade_executions("DEMO", trade_id="managed")
    assert record["status"] == "REJECTED"
    assert backend._positions[0].sl == 1.09912


def test_timeout_after_close_recovers_without_resending(broker_trade, monkeypatch):
    orch, backend, mapped = broker_trade
    original_send = backend.order_send

    def timeout_after_send(request):
        original_send(request)
        raise ConnectionError("simulated lost acknowledgement")

    now = backend._now
    monkeypatch.setattr(backend, "order_send", timeout_after_send)
    assert submit(orch, mapped, now, action("PARTIAL_TP", close_volume=.02)) is None
    assert orch.repository.pending_management_intent("managed")["status"] == "UNCERTAIN"
    assert not orch.repository.get_trade_executions("DEMO", trade_id="managed")

    restarted = TradingOrchestrator(orch.settings, mt5_backend=backend)
    assert restarted.mt5_client.connect()
    restarted.position_monitor.reconcile(now_utc=now + timedelta(minutes=15), manage=False)
    assert len(backend.sent_requests) == 2
    assert not restarted.repository.pending_management_intent("managed")
    record, = restarted.repository.get_trade_executions("DEMO", trade_id="managed")
    assert record["filled_volume"] == .02 and record["status"] == "FILLED"
    assert '"partial_taken":1' in restarted.repository.get_open_trades("DEMO")[0]["metadata_json"]


def test_partial_broker_fill_and_emergency_between_check_and_send(broker_trade, monkeypatch):
    orch, backend, mapped = broker_trade
    original_send, original_check = backend.order_send, backend.order_check

    def partial(request):
        result = original_send({**request, "volume": .01})
        result.retcode = 10010
        return result

    now = backend._now
    monkeypatch.setattr(backend, "order_send", partial)
    assert submit(orch, mapped, now, action("PARTIAL_TP", close_volume=.02)) == "PARTIAL_TP"
    record, = orch.repository.get_trade_executions("DEMO", trade_id="managed")
    assert record["status"] == "PARTIAL" and record["filled_volume"] == .01
    assert backend._positions[0].volume == .03

    def trip_emergency(request):
        orch.emergency_stop()
        return original_check(request)

    monkeypatch.setattr(backend, "order_check", trip_emergency)
    assert submit(orch, mapped, now, action("TRAIL_STOP", stop=1.10075)) is None
    assert len(backend.sent_requests) == 2
    assert backend._positions[0].sl == 1.09912


def test_broker_acknowledgement_without_state_change_is_not_a_fill(broker_trade, monkeypatch):
    orch, backend, mapped = broker_trade
    ticket = backend._positions[0].ticket
    monkeypatch.setattr(backend, "order_send", lambda request: SimpleNamespace(
        retcode=10009, deal=0, order=ticket, volume=.04, price=0, comment="Accepted",
    ))
    now = backend._now
    assert submit(orch, mapped, now, action("ADJUST_TARGET", target=1.1029)) is None
    assert not orch.repository.get_trade_executions("DEMO", trade_id="managed")
    assert orch.repository.pending_management_intent("managed")["status"] == "UNCERTAIN"
    backend._positions[0].tp = 1.1029
    orch.position_monitor.reconcile(now_utc=now, manage=False)
    record, = orch.repository.get_trade_executions("DEMO", trade_id="managed")
    assert record["status"] == "FILLED" and record["tp_price"] == 1.1029


def test_between_scan_reconciliation_observes_closure_without_resending(broker_trade):
    from fx_trading_platform.application.orchestrator import BotStatus

    orch, backend, _ = broker_trade
    orch.status = BotStatus.PAUSED
    backend.simulate_position_close(backend._positions[0].ticket, 1.10312)
    with orch._cycle_lock:
        orch._scheduled_reconciliation()
    assert orch.repository.get_open_trades("DEMO")
    count = len(backend.sent_requests)
    orch._scheduled_reconciliation()
    assert not orch.repository.get_open_trades("DEMO")
    assert len(backend.sent_requests) == count


def test_poll_reuses_closed_frames_and_rechecks_calendar(broker_trade, monkeypatch):
    import pandas as pd
    from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS
    orch, backend, mapped = broker_trade
    monitor = orch.position_monitor
    now = backend._now
    reads = []

    def history(mapped, tf, **kwargs):
        reads.append(tf)
        duration = timedelta(seconds=TIMEFRAME_SECONDS[tf])
        times = pd.date_range(end=now - duration, freq=duration, periods=40)
        return pd.DataFrame(dict(timestamp=times, open=1.1, close=1.1, high=1.101, low=1.099))

    monkeypatch.setattr(monitor._market_data, "sync_ohlcv", history)
    initial = monitor._poll_context((1, "a", "EURUSD"), mapped, now, lambda _: False)
    repeated = monitor._poll_context((1, "a", "EURUSD"), mapped, now + timedelta(seconds=10), lambda _: True)
    assert repeated.mtf is initial.mtf and repeated.blackout and not initial.blackout
    assert len(reads) == 6
    partial = monitor._poll_context((1, "a", "EURUSD"), mapped, now + timedelta(minutes=5), lambda _: False)
    assert "M5" not in partial.mtf.timeframes and "H1" in partial.mtf.timeframes
    assert reads[-1] == "M5"
    monitor._poll_context((2, "b", "EURUSD"), mapped, now, lambda _: False)
    assert len(reads) == 13


def test_paused_poll_records_fresh_quotes_when_candle_history_is_incomplete(broker_trade, monkeypatch):
    import pandas as pd
    from fx_trading_platform.application.orchestrator import BotStatus

    orch, backend, mapped = broker_trade
    orch.status = BotStatus.PAUSED
    backend._ticks[mapped.broker_symbol].time = int(datetime.now(timezone.utc).timestamp())
    reads = []

    def history(mapped, tf, **kwargs):
        reads.append(tf)
        return pd.DataFrame()

    monkeypatch.setattr(orch.market_data, "sync_ohlcv", history)
    previous_orders = len(backend.sent_requests)
    orch._scheduled_reconciliation()
    first = orch.repository.get_position_intelligence("managed")
    assert first["assessment"]["quote"] == 1.1018
    assert first["assessment"]["thesis"] is None
    assert "Fresh closed candles unavailable" in first["assessment"]["management"]["reason"]
    backend._ticks[mapped.broker_symbol].bid = 1.1019
    orch._scheduled_reconciliation()
    second = orch.repository.get_position_intelligence("managed")
    assert second["assessment"]["quote"] == 1.1019
    assert second["observed_at"] > first["observed_at"]
    assert not second["state"]["thesis_bar"] and len(reads) == 6
    assert len(backend.sent_requests) == previous_orders


def test_held_symbol_tick_updates_thesis_between_scans(broker_trade, monkeypatch):
    import pandas as pd
    from fx_trading_platform.application.events import MarketStream
    from fx_trading_platform.application.orchestrator import BotStatus
    from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS

    orch, backend, mapped = broker_trade
    orch.status = BotStatus.RUNNING
    symbol = mapped.broker_symbol
    tick = backend._ticks[symbol]
    tick.time = int(datetime.now(timezone.utc).timestamp())

    def history(mapped, tf, *, now_utc, **kwargs):
        duration = timedelta(seconds=TIMEFRAME_SECONDS[tf])
        times = pd.date_range(end=now_utc - duration, freq=duration, periods=40)
        return pd.DataFrame(dict(timestamp=times, open=1.1, close=1.1, high=1.101, low=1.099))

    monkeypatch.setattr(orch.market_data, "sync_ohlcv", history)
    account = orch.mt5_client.get_account_info()
    stream = orch.stream = MarketStream(orch.settings, account, [symbol], orch._scheduled_reconciliation)
    orch._scheduled_reconciliation()
    before = orch.repository.get_position_intelligence("managed")
    assert stream.held == {symbol}
    assert before["assessment"]["thesis"] and before["assessment"]["bar"]

    async def publish_tick():
        tick.bid, tick.ask = 1.1019, 1.10202
        stream.accept(f"1|{tick.time}|Q|{symbol}|{tick.time * 1000}|{tick.bid}|{tick.ask}|0")
        worker = asyncio.create_task(stream._dispatch())
        try:
            async with asyncio.timeout(4):
                while not stream.checks:
                    await asyncio.sleep(.01)
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)

    asyncio.run(publish_tick())
    after = orch.repository.get_position_intelligence("managed")
    assert after["assessment"]["quote"] == tick.bid
    assert after["observed_at"] > before["observed_at"]
    assert after["assessment"]["bar"] == before["assessment"]["bar"]
    assert after["state"]["supportive_bars"] == before["state"]["supportive_bars"]
    assert orch._last_cycle is None


def test_poll_disconnected_does_not_infer_close_or_submit(broker_trade, monkeypatch):
    orch, backend, _ = broker_trade
    count = len(backend.sent_requests)
    monkeypatch.setattr(orch.mt5_client, "ensure_connected", lambda: False)
    result = orch.position_monitor.reconcile(now_utc=backend._now, poll_blackout=lambda _: False)
    assert result.open_bot_positions is None and not result.closed_detected
    assert len(backend.sent_requests) == count and orch.repository.get_open_trades("DEMO")


def test_zero_spread_allows_thesis_exit_through_both_broker_checks(broker_trade):
    orch, backend, mapped = broker_trade
    tick = backend._ticks[mapped.broker_symbol]
    tick.ask = tick.bid
    submit(orch, mapped, backend._now, action("THESIS_EXIT"))
    assert not backend._positions
    assert len(backend.sent_requests) == 2


@pytest.mark.parametrize("bid,ask,spread", [
    (0, 0, 0), (1.2, 1.1, 0), (1.1, float("inf"), 0),
    (1.1, 1.1001, 0), (1.1, 1.1005, 5), (1.1, 1.1001, -1),
])
def test_invalid_management_spread_is_blocked(bid, ask, spread):
    from fx_trading_platform.trade_monitoring.management_execution import management_spread_ok

    snapshot = SimpleNamespace(tick=SimpleNamespace(bid=bid, ask=ask), spread_pips_or_points=spread)
    assert not management_spread_ok(snapshot, 4)
