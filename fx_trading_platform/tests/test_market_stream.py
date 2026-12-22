import asyncio
import json
import socket
import time
from types import SimpleNamespace as NS

import pytest
from websockets.sync.client import connect
from websockets.exceptions import ConnectionClosed

from fx_trading_platform.application import events
from fx_trading_platform.application.events import MarketStream
from fx_trading_platform.application.orchestrator import TradingOrchestrator, CycleSummary
from fx_trading_platform.config import AppSettings, TradingMode
from fx_trading_platform.tests.mock_mt5 import MockMT5Backend, MockMT5Config

TOKEN = "test_market_stream_token_1234"


def settings(tmp_path, mode=TradingMode.DEMO):
    cfg = AppSettings(base_dir=tmp_path, stream_token=TOKEN, trading_mode=mode)
    cfg.notifications.desktop_enabled = False
    return cfg.model_copy(update=dict(stream_port=0, stream_dashboard_port=0))


def wait_until(predicate):
    end = time.monotonic() + 4
    while not predicate():
        assert time.monotonic() < end, "event deadline exceeded"
        time.sleep(.01)


def test_stream_coalesces_risk_requests(tmp_path):
    bridge = MarketStream(settings(tmp_path), NS(login=1, server="test"), ["EURUSD"], None)
    for _ in range(10000):
        bridge.request_risk()
    assert bridge.coalesced == 9999
    assert bridge.risk_pending.is_set()


def test_stream_clock_and_held_ticks(tmp_path, monkeypatch):
    clock = NS(time=lambda: 3003, monotonic=lambda: 10)
    monkeypatch.setattr(events, "time", clock)
    bridge = MarketStream(settings(tmp_path), NS(login=1, server="test"), ["EURUSD"], None)
    bridge.writer = object()
    bridge.accept("1|3003|H")
    bridge.accept("2|3003|Q|EURUSD|100|1|2|0")
    assert bridge.healthy and not bridge.risk_pending.is_set()
    bridge.held = {"EURUSD"}
    bridge.accept("3|3003|Q|EURUSD|101|1|2|0")
    assert bridge.risk_pending.is_set()
    bridge.risk_pending.clear()
    bridge.accept("4|3003|Q|EURUSD|102|1|2|0")
    bridge.accept("5|3003|Q|EURUSD|101|1|2|0")
    bridge.accept("6|3003|Q|EURUSD|104|1|2|30")
    bridge.accept("7|2950|H")
    assert not bridge.risk_pending.is_set() and bridge.duplicates == 1 and bridge.stale == 2
    clock.monotonic = lambda: 25
    assert not bridge.healthy
    bridge.held = set()
    clock.time = lambda: 3302
    bridge.accept("8|3302|H")
    bridge.accept("9|3302|Q|EURUSD|105|1|2|0")
    assert bridge.healthy and not bridge.risk_pending.is_set()


@pytest.mark.parametrize("mode", list(TradingMode))
def test_socket_lifecycle_recovery_and_parity(tmp_path, monkeypatch, mode):
    cfg = settings(tmp_path, mode)
    backend = MockMT5Backend(MockMT5Config(trade_mode=2 if mode == TradingMode.LIVE else 0))
    orch = TradingOrchestrator(
        settings=cfg, mt5_backend=backend, news_http_getter=lambda *_: "<rss><channel/></rss>",
        calendar_http_getter=lambda *_: "[]",
    )
    checks, scans = [], []
    monkeypatch.setattr(orch, "_scheduled_reconciliation", lambda: checks.append(1))

    def scan(*, scheduled):
        scans.append(scheduled)
        return CycleSummary("", True, 1, 0, 0, 0, 0)

    monkeypatch.setattr(orch, "run_cycle", scan)
    monkeypatch.setattr(events, "time", NS(time=lambda: 3003, monotonic=time.monotonic))
    assert orch.start()

    def fire_scan():
        job = orch._scheduler.get_job("trading_cycle")
        job.remove()
        job.func(*job.args)

    try:
        wait_until(lambda: bool(checks))
        startup_checks = len(checks)
        stream = orch.stream
        login, server = stream.identity
        symbol = next(iter(stream.symbols))
        addr = ("127.0.0.1", stream.port)
        hello = f"FX1|{TOKEN}|{login}|{server}|123\n"
        for bad in [hello.replace(TOKEN, "wrong"), hello.replace(server, "wrong")]:
            with socket.create_connection(addr, timeout=3) as client:
                client.sendall(bad.encode())
                assert client.recv(1) == b""
        assert len(checks) == startup_checks and not stream.healthy
        fire_scan()
        assert scans == [True]
        scans.clear()
        scheduled_at = orch.next_scan_at
        with socket.create_connection(addr) as client:
            client.sendall((hello + f"1|3003|H\n2|3003|Q|{symbol}|123|1|2|0\n").encode())
            wait_until(lambda: stream.healthy)
            assert not scans and orch.next_scan_at == scheduled_at
            fire_scan()
            assert scans == [True]
            before = len(checks)
            client.sendall(b"4|3003|T|EURUSD|2|12|13\n4|3003|T|EURUSD|2|12|13\n")
            wait_until(lambda: stream.duplicates == 1 and len(checks) > before)
            url = f"ws://127.0.0.1:{stream.ws_port}/"
            with connect(url + "wrong", origin="http://localhost:8501", proxy=None) as viewer:
                with pytest.raises(ConnectionClosed):
                    viewer.recv(timeout=2)
            with connect(url + stream.viewer_key, origin="http://localhost:8501", proxy=None) as viewer:
                snapshot = json.loads(viewer.recv(timeout=2))
                assert snapshot["gaps"] == snapshot["transactions"] == 1
                assert TOKEN not in str(snapshot)
                client.sendall(b"5|3003|T|EURUSD|3|12|14\n")
                assert json.loads(viewer.recv(timeout=2))["transactions"] == 2
        wait_until(lambda: stream.writer is None)
        with socket.create_connection(addr) as client:
            client.sendall((hello + "5|3003|T|EURUSD|3|12|14\n6|3003|H\n").encode())
            wait_until(lambda: stream.sequence == 6)
            assert stream.duplicates == 2 and stream.transactions == 2
            assert not stream.healthy
            cfg.stream_fallback = False
            fire_scan()
            assert scans == [True]
            cfg.stream_fallback = True
            fire_scan()
            assert scans == [True, True]
            assert not backend.sent_requests
    finally:
        orch.stop(wait=True)
    assert not stream.thread.is_alive()


def test_transaction_recovers_held_symbol_without_strategy_or_order(tmp_path):
    cfg = settings(tmp_path)
    backend = MockMT5Backend()
    orch = TradingOrchestrator(settings=cfg, mt5_backend=backend)
    assert orch.mt5_client.connect()
    mapped = orch.symbol_mapper.discover()["EURUSD"]
    account = orch.mt5_client.get_account_info()
    orch.mt5_client.bind_account(account)
    assert orch.repository.bind_ledger("DEMO", account)
    from fx_trading_platform.application.orchestrator import BotStatus
    orch.status = BotStatus.PAUSED
    orch.stream = MarketStream(cfg, account, [mapped.broker_symbol], orch._scheduled_reconciliation)
    backend.order_send(dict(action=1, symbol=mapped.broker_symbol, type=0, volume=.04,
                            sl=1.08, tp=1.10, magic=cfg.mt5.magic_number))
    assert not orch.repository.get_open_trades(mode="DEMO")
    before = len(backend.sent_requests)

    async def recover():
        stream = orch.stream
        stream.accept(f"3|{int(time.time())}|T|EURUSDm|6|100|101")
        task = asyncio.create_task(stream._dispatch())
        try:
            async with asyncio.timeout(4):
                while not stream.checks:
                    await asyncio.sleep(.01)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        assert stream.gaps == 2 and stream.positions == 1
        assert stream.held == {mapped.broker_symbol}

    asyncio.run(recover())
    assert len(orch.repository.get_open_trades(mode="DEMO")) == 1
    assert len(backend.sent_requests) == before
    assert orch._last_cycle is None
