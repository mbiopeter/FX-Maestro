"""Controlled read-only replay of screening and MTF analysis on unchanged bars."""
from collections import Counter
from datetime import timedelta
import json
from pathlib import Path
from statistics import median
import tempfile
import time

from fx_trading_platform.application.orchestrator import TradingOrchestrator
from fx_trading_platform.config import AppSettings, TradingMode
from fx_trading_platform.market_data.eligibility import activity
from fx_trading_platform.tests.mock_mt5 import MockMT5Backend


def run(folder, repeats=12, probe=None):
    backend = MockMT5Backend()
    settings = AppSettings(_env_file=None, base_dir=folder, trading_mode=TradingMode.DEMO,
                           database_path=folder/"test.db")
    app = TradingOrchestrator(settings=settings, mt5_backend=backend,
        news_http_getter=lambda *_: "<rss><channel/></rss>", calendar_http_getter=lambda *_:"[]")
    assert app.initialize()
    now = backend._now + timedelta(seconds=1)
    symbols = list(app.symbol_mapper.mapped_symbols.values())
    counts = Counter()
    def count(fn, key):
        def call(*a,**kw):
            counts[key] += 1
            return fn(*a,**kw)
        return call
    for key in ("symbol_info_tick","symbol_info","copy_rates_from_pos"):
        setattr(backend,key,count(getattr(backend,key),key))
    repo = app.repository
    repo.connection = count(repo.connection, "connections")
    app.mtf_analyzer.analyze_timeframe = count(app.mtf_analyzer.analyze_timeframe,"analyses")
    samples = []
    for i in range(repeats+1):
        if i == 1:
            counts.clear()
            cpu = time.process_time()
        start = time.perf_counter()
        decisions = []
        for mapped in symbols:
            name = mapped.definition.canonical
            quote = app.market_data.get_live_snapshot(mapped,now)
            frame = app.market_data.sync_ohlcv(mapped,"M15",120,True,now,reuse_closed_cache=True)
            screen = getattr(app.market_data,"screen",None)
            result = screen(name,frame,quote.spread_price,.2) if screen else activity(frame,quote.spread_price,.2)
            app._latest_dfs.setdefault(name,{})["M15"] = frame
            frames = app._entry_frames(mapped,now)
            app._latest_dfs[name] = frames
            mtf = app.mtf_analyzer.analyze_all(name,frames)
            decisions.append((name,result,mtf.overall_condition.value))
        if probe:
            probe(i, app)
        samples.append(time.perf_counter()-start)
        if i:
            assert decisions == initial
        else:
            initial = decisions
    return dict(symbols=len(symbols), cold_ms=1000*samples[0], warm_median_ms=1000*median(samples[1:]),
                warm_total_cpu_ms=1000*(time.process_time()-cpu), warm_repeats=repeats, calls=counts,
                results=initial)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as root:
        print(json.dumps(run(Path(root))))
