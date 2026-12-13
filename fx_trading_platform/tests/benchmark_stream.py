"""Linux synthetic broker reconciliation benchmark. Run once per mode in a fresh process."""
from collections import deque
import json
from pathlib import Path
import resource
import socket
from statistics import median
import sys
from tempfile import TemporaryDirectory
import time

from fx_trading_platform.application.orchestrator import TradingOrchestrator
from fx_trading_platform.config import AppSettings, TradingMode
from fx_trading_platform.tests.mock_mt5 import MockMT5Backend


def benchmark(path, hybrid):
    token = "local_benchmark_mock_mt5_only" if hybrid else None
    cfg = AppSettings(_env_file=None, base_dir=path, trading_mode=TradingMode.DEMO,
                      database_path=path / "mock.db", stream_token=token)
    cfg = cfg.model_copy(update={"stream_port": 0, "stream_dashboard_port": 0})
    cfg.notifications.desktop_enabled = False
    orch = TradingOrchestrator(settings=cfg, mt5_backend=MockMT5Backend(),
                               news_http_getter=lambda *_: "<rss><channel/></rss>",
                               calendar_http_getter=lambda *_: "[]")
    # Isolate delivery and actual broker reconciliation from strategy runtime.
    orch._stream_cycle = lambda: True
    original = orch._scheduled_reconciliation
    pending, latency = deque(), []

    def reconcile():
        start = time.monotonic()
        result = original()
        if result is not False:
            end = time.monotonic()
            while pending and pending[0] <= start:
                latency.append(1000 * (end - pending.popleft()))
        return result

    orch._scheduled_reconciliation = reconcile
    if not orch.start(interval_seconds=240):
        raise RuntimeError(orch.start_error)
    client = None
    try:
        if hybrid:
            stream = orch.stream
            client = socket.create_connection(("127.0.0.1", stream.port))
            client.sendall(f"FX1|{token}|{'|'.join(stream.identity)}|123\n".encode())
        start, cpu = time.monotonic(), time.process_time()
        sequence = 0
        for i in range(410):
            time.sleep(max(0, start + i / 20 - time.monotonic()))
            messages = []
            if i % 40 == 0:
                messages.append("H")
            messages.append(f"Q|EURUSDm|{1000+i}|1.1|1.1001|0")
            if i % 20 == 5 and i < 400:
                pending.append(time.monotonic())
                messages.append(f"T|EURUSDm|6|{i}|{i}")
            if client:
                for message in messages:
                    sequence += 1
                    client.sendall(f"{sequence}|{int(time.time())}|{message}\n".encode())
        if len(latency) != 20 or (hybrid and (stream.transactions != 20 or not stream.healthy)):
            raise RuntimeError("Incomplete delivery")
        return dict(mode="hybrid" if hybrid else "polling", events=len(latency),
                    median_ms=round(median(latency), 2), p95_ms=round(sorted(latency)[18], 2),
                    cpu_pct=round(100 * (time.process_time() - cpu) / (time.monotonic() - start), 2),
                    peak_mib=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2))
    finally:
        if client:
            client.close()
        orch.stop(wait=True)


if __name__ == "__main__":
    if sys.argv[1:] not in (["polling"], ["hybrid"]):
        raise SystemExit("Select polling or hybrid")
    with TemporaryDirectory() as directory:
        print(json.dumps(benchmark(Path(directory), sys.argv[1] == "hybrid")))
