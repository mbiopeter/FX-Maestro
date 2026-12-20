"""Export the first closed confirmation per screened setup. No subsequent path selection."""
import argparse
import json
from pathlib import Path

import pandas as pd

from fx_trading_platform.backtesting import compression_screen, range_screen
from fx_trading_platform.backtesting.walk_forward import load


def candidates(folder, start, end):
    for symbol, spec in json.loads((folder/"coverage.json").read_text())["instruments"].items():
        if not {"M5", "M15", "H1"} <= spec.keys():
            continue
        data = load(folder, symbol)
        rows = []

        def emit(at, result):
            rows.append(dict(symbol=symbol, at=at.isoformat(), side=result.direction,
                             strategy=result.strategy_name, setup=result.evidence["setup_key"],
                             evidence=result.evidence, stop=result.proposed_sl, target=result.proposed_tp1,
                             invalidation=result.invalidation_price, phase="exploratory"))

        for module in (compression_screen, range_screen):
            module.screen(data, start, end, emit)
        yield from sorted(rows, key=lambda row: row["at"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("start")
    parser.add_argument("end")
    args = parser.parse_args()
    for item in candidates(args.folder, pd.Timestamp(args.start, tz="UTC"), pd.Timestamp(args.end, tz="UTC")):
        print(json.dumps(item), flush=True)
