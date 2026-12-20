"""Check UTC millisecond paired tick exports against cached M5 sides."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from fx_trading_platform.backtesting.ablation_events import load
from fx_trading_platform.backtesting.paired_cache import digest


def parity(file, cache, symbol, exceptions=None):
    bid, ask, valid = load(cache, symbol, json.loads((cache/"inventory.json").read_text())[symbol])
    ticks = pd.read_csv(file, usecols=["timestamp", "bidPrice", "askPrice"])
    stamp = ticks.pop("timestamp")
    if ticks.empty or not pd.api.types.is_integer_dtype(stamp) or not stamp.is_monotonic_increasing:
        raise ValueError("Expected sorted millisecond timestamps")
    ticks.index = pd.to_datetime(stamp, utc=True, unit="ms")
    bad = (~np.isfinite(ticks.to_numpy()).all(axis=1) |
           (ticks.bidPrice <= 0) | (ticks.askPrice <= ticks.bidPrice))
    grouped = ticks.resample("5min")
    intervals = grouped.size()
    present = intervals.index[intervals > 0]
    matched = present.intersection(bid.index[valid])
    if matched.empty:
        raise ValueError("No synchronized active intervals")
    same = np.ones(len(matched), bool)
    carried = same.copy()
    for side, frame in (("bidPrice", bid), ("askPrice", ask)):
        actual = grouped[side].ohlc().loc[matched].to_numpy()
        reference = frame.loc[matched].to_numpy()
        matches = np.isclose(actual, reference, rtol=0, atol=1e-10).all(axis=1)
        same &= matches
        previous = frame.close.shift().loc[matched].to_numpy()
        augmented = np.column_stack([previous, np.maximum(previous, actual[:, 1]),
                                     np.minimum(previous, actual[:, 2]), actual[:, 3]])
        carried &= matches | np.isclose(augmented, reference, rtol=0, atol=1e-10).all(axis=1)
    clean = ~bad.resample("5min").max().loc[matched].astype(bool).to_numpy()
    if exceptions:
        pd.DataFrame(dict(at=matched, previous_close_explains=carried, valid_ticks=clean))[
            ~same | ~clean].to_csv(exceptions, index=False)
    return dict(carry_explained=int((~same & carried & clean).sum()), source=digest(file), symbol=symbol, ticks=len(ticks), invalid=int(bad.sum()),
                first=str(ticks.index[0]), last=str(ticks.index[-1]), populated=len(present),
                aligned=len(matched), clean=int(clean.sum()), exact_clean=int((same & clean).sum()),
                active_archive=int(valid[(bid.index >= present.min()) & (bid.index <= present.max())].sum()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("cache", type=Path)
    parser.add_argument("symbol")
    parser.add_argument("--exceptions", type=Path)
    args = parser.parse_args()
    print(json.dumps(parity(args.file, args.cache, args.symbol, args.exceptions)))
