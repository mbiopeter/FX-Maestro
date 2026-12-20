"""Low overhead, per-task timings. Nested spans overlap and must not be summed."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
import json
import logging
from time import perf_counter, thread_time

_current = ContextVar("pipeline", default=None)
_log = logging.getLogger("fx_trading_platform.pipeline")


def record(key, elapsed):
    stats = _current.get()
    if stats is not None:
        row = stats.setdefault(key, [0, 0., 0.])
        row[0] += 1
        row[1] += elapsed*1000
        row[2] = max(row[2], elapsed*1000)


@contextmanager
def span(key):
    start = perf_counter()
    try:
        yield
    finally:
        record(key, perf_counter()-start)


def timed(key):
    def decorate(method):
        @wraps(method)
        def run(*args, **kwargs):
            if _current.get() is None:
                return method(*args, **kwargs)
            with span(key):
                return method(*args, **kwargs)
        return run
    return decorate


def profile(kind):
    def decorate(method):
        @wraps(method)
        def run(self, *args, **kwargs):
            start, cpu = perf_counter(), thread_time()
            samples = {}
            token = _current.set(samples)
            attr = "_previous_"+kind
            previous = getattr(self, attr, None)
            setattr(self, attr, start)
            ok = False
            try:
                result = method(self, *args, **kwargs)
                ok = True
                return result
            finally:
                _current.reset(token)
                elapsed = perf_counter()-start
                record(kind, elapsed)
                report = dict(task=kind, completed=ok, ms=round(elapsed*1000,3),
                              cpu_ms=round((thread_time()-cpu)*1000,3),
                              interval_s=round(start-previous,3) if previous is not None else None,
                              calls={k:[n,round(total,3),round(worst,3)] for k,(n,total,worst) in samples.items()})
                _log.info("Pipeline %s", json.dumps(report, separators=(",",":")))
        return run
    return decorate
