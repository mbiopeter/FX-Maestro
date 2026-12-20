"""Single-owner broker polling. Only HTTP refresh work leaves the cycle lease."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import logging
import os
from time import perf_counter

from fx_trading_platform.pipeline import record

log = logging.getLogger("fx_trading_platform.pipeline")


def bound(key, default, low, high):
    try:
        return max(low, min(high, int(os.environ.get(key, default))))
    except ValueError:
        return default


def cadence(current, mode):
    if mode != "DEMO" or "FX_MAESTRO_DEMO_SCAN_CAP" not in os.environ:
        return current
    return min(current, bound("FX_MAESTRO_DEMO_SCAN_CAP", 30, 15, 300))


class Refresh:
    """One in-flight feed refresh. Never use pending or failed coverage to approve an entry."""
    def __init__(self):
        self.pool = None
        self.future = None

    def start(self, owner, now):
        if self.future is not None and not self.future.done():
            return
        if self.pool is None:
            self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fx-intelligence")
        owner.news_service.last_fetch_summary = None
        owner.calendar_service.last_refresh_ok = False
        submitted = perf_counter()

        def refresh():
            try:
                owner.refresh_intelligence(now)
            except Exception:
                owner.calendar_service.last_refresh_ok = False
                owner.news_service.last_fetch_summary = None
                log.exception("Intelligence unavailable")

        self.future = self.pool.submit(refresh)
        record("http_enqueue", perf_counter()-submitted)

    def close(self, wait):
        pool, self.pool = self.pool, None
        if pool:
            pool.shutdown(wait=wait, cancel_futures=True)


class Sampler:
    """Observe quotes only after the due position poll, inside the same broker lease."""
    def __init__(self):
        self.active = {}
        self.previous = {}
        self.cursor = 0
        self.budget = bound("FX_MAESTRO_PATH_BUDGET_MS", 30, 0, 100)/1000
        self.batch = bound("FX_MAESTRO_PATH_BATCH", 80, 1, 128)

    def note(self, snapshot):
        if snapshot is not None and not snapshot.is_stale and snapshot.market_open:
            self.active[snapshot.canonical_symbol] = (snapshot.broker_symbol, perf_counter())

    def sample(self, owner):
        from fx_trading_platform.signals.forward_feed import channel, publish_path
        if (not self.active or not self.budget or owner.settings.trading_mode.value != "DEMO"
                or not channel()):
            return
        start = perf_counter()
        self.active = {k:v for k,v in self.active.items() if start-v[1] < 14400}
        symbols = sorted(self.active)
        if not symbols:
            return
        client = owner.mt5_client
        account = client.get_account_info()
        if account is None or not account.is_demo:
            return
        generation = client.connection_generation
        rows = []
        for _ in range(min(len(symbols), self.batch)):
            if perf_counter()-start >= self.budget or (owner.stream and owner.stream.urgent.is_set()):
                break
            name = symbols[self.cursor % len(symbols)]
            self.cursor += 1
            broker = self.active[name][0]
            mapped = owner.symbol_mapper.get(name)
            if not mapped or mapped.broker_symbol != broker:
                self.active.pop(name, None)
                continue
            tick = client.get_tick(broker)
            wall = datetime.now(timezone.utc).timestamp()
            if not tick:
                rows.append([name,wall,None,None,None,"unavailable"])
                continue
            at = tick.time.timestamp()
            old = self.previous.get(name)
            identity = (generation,broker)
            status = ("invalid" if not 0 < tick.bid < tick.ask else
                      "future" if at > wall else "stale" if wall-at > owner.settings.mt5.max_tick_age_seconds else
                      "out_of_order" if old and old[:2] == identity and old[2] > at else
                      "duplicate" if old == (*identity,at,tick.bid,tick.ask) else "sample")
            if status == "sample":
                self.previous[name] = (*identity,at,tick.bid,tick.ask)
            rows.append([name,wall,at,tick.bid,tick.ask,status])
        if rows and generation == client.connection_generation:
            publish_path(rows)
        record("quote_batch", perf_counter()-start)
