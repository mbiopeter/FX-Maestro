"""Loopback MT5 event bridge. Events invalidate state, never authorize orders."""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from contextlib import AsyncExitStack
import json
import logging
import math
import re
import secrets
import threading
import time

log = logging.getLogger(__name__)


class EventBus:
    """Single-loop, two-slot mailbox. All work reads the latest broker state."""

    def __init__(self):
        self.ready = asyncio.Event()
        self.pending = set()
        self.coalesced = 0

    def publish(self, topic):
        if topic not in ("risk", "analysis"):
            raise ValueError(topic)
        if topic in self.pending:
            self.coalesced += 1
        self.pending.add(topic)
        self.ready.set()

    async def take(self):
        await self.ready.wait()
        topic = "risk" if "risk" in self.pending else "analysis"
        self.pending.remove(topic)
        if not self.pending:
            self.ready.clear()
        return topic


class MarketStream:
    """One authenticated Expert per account. Keep MT5 calls off the socket loop."""

    def __init__(self, settings, account, symbols, reconcile, scan):
        self.config = settings
        self.identity = (str(account.login), account.server)
        self.symbols = frozenset(symbols)
        self.reconcile, self.scan = reconcile, scan
        self.bus = EventBus()
        self.urgent = threading.Event()
        self.stopping = threading.Event()
        self.started = threading.Event()
        self.thread = threading.Thread(target=self._run, name="fx-stream", daemon=True)
        self.viewer_key = secrets.token_urlsafe(24)
        self.port = self.ws_port = None
        self.writer = None
        self.connected_at = -math.inf
        self.sessions = OrderedDict()
        self.quotes = {}
        self.held = frozenset()
        self.last_tick = self.heartbeat = -math.inf
        self.last_management = -math.inf
        self.last_bar = -1
        self.last_event = "Waiting for MT5"
        self.gaps = self.duplicates = self.stale = self.transactions = 0
        self.sequence = self.recoveries = self.scans = self.checks = 0
        self.clients = self.connections = 0
        self.retry = None
        self.positions = None

    @property
    def healthy(self):
        return (self.writer is not None and not self.stopping.is_set()
                and time.monotonic() - min(self.heartbeat, self.last_tick) < self.config.stream_timeout_seconds)

    def snapshot(self):
        return dict(connected=self.writer is not None, healthy=self.healthy, sequence=self.sequence,
                    gaps=self.gaps, duplicates=self.duplicates, stale=self.stale,
                    transactions=self.transactions, recoveries=self.recoveries,
                    coalesced=self.bus.coalesced, scans=self.scans, checks=self.checks,
                    positions=self.positions, event=self.last_event, fallback=self.config.stream_fallback)

    def start(self):
        self.thread.start()
        self.started.wait(3)

    def stop(self):
        self.stopping.set()
        self.thread.join()

    def _run(self):
        try:
            asyncio.run(self._serve())
        except Exception:
            log.exception("MT5 event listener unavailable")
        finally:
            self.writer = None
            self.started.set()

    async def _serve(self):
        async with AsyncExitStack() as stack:
            delay = 1
            while not self.stopping.is_set():
                try:
                    server = await asyncio.start_server(
                        self._receive, "127.0.0.1", self.config.stream_port, limit=1024, backlog=8,
                    )
                    break
                except OSError as exc:
                    log.warning("Stream unavailable (%s), retry in %ds", exc, delay)
                    self.started.set()
                    await asyncio.to_thread(self.stopping.wait, delay)
                    delay = min(30, delay * 2)
            else:
                return
            await stack.enter_async_context(server)
            self.port = server.sockets[0].getsockname()[1]
            try:
                from websockets.asyncio.server import serve
                ws = await stack.enter_async_context(serve(
                    self._dashboard, "127.0.0.1", self.config.stream_dashboard_port,
                    origins=[re.compile(r"http://(?:localhost|127\.0\.0\.1)(?::\d+)?")],
                    max_size=256, max_queue=2, close_timeout=1, compression=None,
                ))
                self.ws_port = ws.sockets[0].getsockname()[1]
            except (ImportError, OSError):
                log.exception("Dashboard push unavailable")
            self.started.set()
            worker = asyncio.create_task(self._dispatch())
            was_healthy = False
            try:
                while not self.stopping.is_set():
                    if worker.done():
                        worker.result()
                        break
                    silence = time.monotonic() - max(self.heartbeat, self.connected_at)
                    if self.writer and silence >= self.config.stream_timeout_seconds:
                        self.writer.close()
                    healthy = self.healthy
                    if was_healthy and not healthy:
                        self.recover()
                    was_healthy = healthy
                    await asyncio.sleep(.1)
            finally:
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)
                if self.writer:
                    self.writer.close()

    async def _dashboard(self, ws):
        if self.clients >= 8 or not secrets.compare_digest(ws.request.path.encode(), ("/" + self.viewer_key).encode()):
            await ws.close(1008)
            return
        self.clients += 1
        try:
            previous = None
            while not self.stopping.is_set():
                data = json.dumps(self.snapshot())
                if data != previous:
                    await asyncio.wait_for(ws.send(data), 1)
                    previous = data
                try:
                    await asyncio.wait_for(ws.wait_closed(), .25)
                    return
                except TimeoutError:
                    pass
        finally:
            self.clients -= 1

    async def _receive(self, reader, writer):
        if self.connections >= 8:
            writer.close()
            return
        self.connections += 1
        try:
            hello = await asyncio.wait_for(reader.readline(), 3)
            version, token, login, server, session = hello.decode().strip().split("|")
            if (self.writer or version != "FX1" or (login, server) != self.identity
                    or not secrets.compare_digest(token.encode(), self.config.stream_token.get_secret_value().encode())
                    or not re.fullmatch(r"[0-9-]{1,48}", session)):
                return
            self.writer = writer
            self.sequence = self.sessions.get(session, 0)
            self.heartbeat = self.last_tick = -math.inf
            self.connected_at = time.monotonic()
            self.quotes.clear()
            self.recover()
            while not self.stopping.is_set():
                raw = await asyncio.wait_for(reader.readline(), self.config.stream_timeout_seconds)
                if not raw or not raw.endswith(b"\n"):
                    break
                self.accept(raw.decode().rstrip("\r\n"))
                self.sessions[session] = self.sequence
                self.sessions.move_to_end(session)
                if len(self.sessions) > 16:
                    self.sessions.popitem(last=False)
        except (ValueError, TimeoutError, ConnectionError):
            pass
        finally:
            self.connections -= 1
            if self.writer is writer:
                self.writer = None
                self.recover()
            writer.close()

    def request_risk(self):
        self.urgent.set()
        self.bus.publish("risk")

    def recover(self):
        self.recoveries += 1
        self.request_risk()

    def accept(self, line):
        seq, timestamp, kind, *fields = line.split("|")
        seq, timestamp = int(seq), int(timestamp)
        if seq <= self.sequence:
            self.duplicates += 1
            return
        if seq != self.sequence + 1:
            self.gaps += seq - self.sequence - 1
            self.recover()
        self.sequence = seq
        now, wall = time.monotonic(), time.time()
        if not -2 <= wall - timestamp < self.config.stream_timeout_seconds:
            self.stale += 1
            if kind == "T":
                self.recover()
            return
        if kind == "H" and not fields:
            self.heartbeat = now
        elif kind == "T":
            symbol, transaction, order, deal = fields
            self.transactions += 1
            self.last_event = f"{symbol} · transaction {transaction}"
            self.request_risk()
        elif kind == "Q":
            symbol, millis, bid, ask, age = fields
            if symbol not in self.symbols:
                return
            quote = int(millis), float(bid), float(ask)
            if not (quote[0] > 0 and 0 < quote[1] <= quote[2] < math.inf):
                raise ValueError("Invalid tick")
            if not -2 <= int(age) < self.config.stream_timeout_seconds:
                self.stale += 1
                return
            old = self.quotes.get(symbol)
            if old and (quote == old or quote[0] < old[0]):
                self.duplicates += 1
                return
            self.quotes[symbol] = quote
            self.last_tick = now
            self.last_event = f"{symbol} · {bid} / {ask}"
            if symbol in self.held and now - self.last_management >= self.config.stream_management_ms / 1000:
                self.last_management = now
                self.request_risk()
            # A post-close tick wakes one portfolio scan. Only MT5 closed bars supply evidence.
            bar = int(wall) // 300
            if self.healthy and bar > self.last_bar and min(timestamp, wall) >= bar * 300 + 2:
                self.last_bar = bar
                self.bus.publish("analysis")
        else:
            raise ValueError("Unknown message")

    async def _dispatch(self):
        while not self.stopping.is_set():
            topic = await self.bus.take()
            try:
                if topic == "risk":
                    self.urgent.clear()
                    result = await asyncio.to_thread(self.reconcile)
                    if result is False:
                        await asyncio.sleep(.2)
                        self.request_risk()
                    else:
                        self.checks += 1
                elif self.healthy:
                    if self.retry:
                        self.retry.cancel()
                        self.retry = None
                    if await asyncio.to_thread(self.scan) is False:
                        # A busy lease must not delay incoming trade transactions.
                        self.retry = asyncio.get_running_loop().call_later(2, self.bus.publish, "analysis")
                    else:
                        self.scans += 1
                else:
                    self.last_bar = -1
            except Exception:
                log.exception("Stream work failed: %s", topic)
                await asyncio.sleep(.5)
                if topic == "analysis":
                    self.last_bar = -1
