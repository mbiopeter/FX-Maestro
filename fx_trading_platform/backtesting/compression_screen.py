"""Exploratory M5 screen. Recheck shortlisted dates with the production rule."""
import argparse
import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from fx_trading_platform.backtesting.walk_forward import closed, load
from fx_trading_platform.strategies.market import StrategyContext, atr, ema
from fx_trading_platform.strategies.production import CompressionBreakout


def screen(data, start, end, emit=None):
    m, lower = data["M15"], data["M5"]
    # Untruncated EMA history for the inexpensive prefilter. Exclude forming bars.
    vol = atr(m)
    width = m.close.rolling(20).std(ddof=0)*2
    inside = (m.close.rolling(20).mean()-ema(m.close, 20)).abs()+width < 1.5*vol
    gates = pd.DataFrame({
        "squeeze": inside.shift().rolling(4).sum() == 4,
        "contract": vol.shift() < .85*vol.shift(16).rolling(25).median(),
        "expand": vol > vol.shift(),
        "displace": (m.close-m.open).abs() > vol.shift(),
    }, index=m.index)
    gates.index += pd.Timedelta(minutes=15)
    index = lower.index[29:] + pd.Timedelta(minutes=5)
    index = index[(index >= start) & (index < end) & (index >= gates.index[59])]
    grid = gates.reindex(index, method="ffill", tolerance=pd.Timedelta(minutes=10)).dropna()
    counts = {"eligible": len(grid)}
    for gate in gates:
        grid = grid.loc[grid[gate].astype(bool)]
        counts[gate] = len(grid)
    rule = CompressionBreakout()
    keys = set()
    for at in grid.index:
        frames = closed({"M5": lower, "M15": m}, at)
        result = rule.evaluate(SimpleNamespace(closed_candles=frames), frames["M5"].close.iloc[-1],
                               StrategyContext(at))
        if result.direction != "NONE":
            key = (result.direction, result.evidence["setup_key"])
            if key not in keys and emit is not None:
                emit(at, result)
            keys.add(key)
    return dict(counts, confirmed=len(keys))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("start")
    parser.add_argument("end")
    args = parser.parse_args()
    for symbol, spec in json.loads((args.folder/"coverage.json").read_text())["instruments"].items():
        if {"M5", "M15", "H1"} <= spec.keys():
            print(symbol, screen(load(args.folder, symbol), pd.Timestamp(args.start, tz="UTC"),
                                 pd.Timestamp(args.end, tz="UTC")), flush=True)
