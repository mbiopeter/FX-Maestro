"""Exploratory range shortlist with exact closed-frame rechecks on consecutive M5 data."""
import argparse
from collections import Counter
import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from fx_trading_platform.backtesting.walk_forward import closed, load
from fx_trading_platform.config.strategy_rules import StrategyRules
from fx_trading_platform.strategies.market import StrategyContext, atr, pivots, rsi
from fx_trading_platform.strategies.production import MeanReversion, RSIReversion
from fx_trading_platform.technical_analysis.indicators import compute_indicators, compute_indicator_series


def last_closed(series, minutes, index):
    step = pd.Timedelta(minutes=minutes)
    return series.shift(freq=step).reindex(index, method="ffill", tolerance=step-pd.Timedelta(seconds=1))


def screen(data, start, end, emit=None):
    h, m, f = (data[k] for k in ("H1", "M15", "M5"))
    settings = StrategyRules()
    index = f.index + pd.Timedelta(minutes=5)
    adx = last_closed(compute_indicator_series(h).adx_14.iloc[29:], 60, index)
    prior = last_closed(rsi(m.close).shift().iloc[29:], 15, index)
    body = last_closed(m.close-m.open, 15, index)
    valid = (index >= start) & (index < end) & (index >= index[29]) & adx.notna() & prior.notna()
    shortlist = valid & (adx < settings.range_adx)
    confirmed = pd.Series(False, index=index)
    for side in (1, -1):
        level = f.high if side > 0 else f.low
        trigger = (side*(f.close-f.open) > 0) & (side*(f.close-level.shift()) > 0)
        confirmed |= (trigger.to_numpy() & (side*body > 0)
                      & (side*(prior-50) <= settings.range_rsi-50))
    counts = Counter(eligible=int(valid.sum()), range_adx=int(shortlist.sum()),
                     shortlisted=int((shortlist & confirmed).sum()))
    rules = [cls() for cls in (MeanReversion, RSIReversion)]
    keys = set()
    for at in index[shortlist & confirmed]:
        frames = closed({k: data[k] for k in ("H1", "M15", "M5")}, at)
        # Shared prerequisite. Avoid two full rule evaluations on unstable boundaries.
        hourly = frames["H1"]
        peaks, troughs = pivots(hourly.tail(settings.swing_lookback).iloc[:-1], settings.pivot_width)
        if min(len(peaks), len(troughs)) < 2:
            continue
        if max(abs(x[-1][1]-x[-2][1]) for x in (peaks, troughs)) > .6*atr(hourly).iloc[-2]:
            continue
        ref = SimpleNamespace(indicators=compute_indicators(hourly))
        mtf = SimpleNamespace(closed_candles=frames, timeframes={"H1": ref})
        for rule in rules:
            result = rule.evaluate(mtf, frames["M5"].close.iloc[-1], StrategyContext(at))
            if result.direction != "NONE":
                key = (rule.name, result.direction, result.evidence["setup_key"])
                if key not in keys and emit is not None:
                    emit(at, result)
                keys.add(key)
    counts.update(name for name, _, _ in keys)
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("start")
    parser.add_argument("end")
    args = parser.parse_args()
    total = Counter()
    for symbol, spec in json.loads((args.folder/"coverage.json").read_text())["instruments"].items():
        if {"M5", "M15", "H1"} <= spec.keys():
            counts = screen(load(args.folder, symbol), pd.Timestamp(args.start, tz="UTC"),
                            pd.Timestamp(args.end, tz="UTC"))
            print(symbol, counts, flush=True)
            total.update(counts)
    print("Total", total)
