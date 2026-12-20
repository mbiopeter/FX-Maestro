"""Linux mock replay. Report logical frame payload separately from process RSS."""
import gc
import json
from pathlib import Path
import tempfile

from fx_trading_platform.tests.benchmark_sampling import run


def payload(obj):
    if hasattr(obj, "memory_usage"):
        size = obj.memory_usage(deep=True)
        return int(size.sum() if hasattr(size, "sum") else size)
    if isinstance(obj, dict):
        return sum(map(payload, obj.values()))
    if isinstance(obj, (tuple, list)):
        return sum(map(payload, obj))
    return 0


def measure(i, app):
    if i in (0, 100, 250, 500, 750, 1000):
        gc.collect()
        rss = Path("/proc/self/status").read_text().split("VmRSS:")[1].split()[0]
        print(json.dumps(dict(pass_number=i, rss_KiB=int(rss),
                              closed=payload(app.market_data._closed),
                              screening=payload(app.market_data._screening),
                              latest=payload(app._latest_dfs),
                              mtf=payload(app.mtf_analyzer._completed))))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as root:
        run(Path(root), repeats=1000, probe=measure)
