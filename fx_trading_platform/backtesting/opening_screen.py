"""Consecutive session scan with a cheap range test before the full closed-bar rule."""
import argparse
import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from fx_trading_platform.backtesting.walk_forward import closed, load
from fx_trading_platform.strategies.market import StrategyContext, atr
from fx_trading_platform.strategies.production import OpeningRange


def scan(data, start, end):
    rule = OpeningRange()
    bars = data["M5"]
    volatility = atr(bars).shift()
    opening_bars = data["M15"]
    for day in pd.date_range(start.normalize(), end, freq="D"):
        for session, opening in rule.openings(day + pd.Timedelta(hours=12)):
            if opening not in opening_bars.index or opening not in bars.index:
                continue
            first = opening_bars.loc[opening]
            span = first.high-first.low
            vol = volatility.loc[opening]
            if not 0 < span <= rule.rules.opening_max_atr*vol:
                continue
            window = bars.loc[opening+pd.Timedelta(minutes=15):
                              opening+pd.Timedelta(minutes=rule.rules.opening_window_minutes-5)]
            shortlist = set()
            for side, boundary in ((1, first.high), (-1, first.low)):
                distances = side*(window.close-boundary)
                crossed = window[distances > .05*vol]
                if crossed.empty:
                    continue
                first_cross = crossed.iloc[0]
                if (side*(first_cross.close-first_cross.open) < rule.rules.displacement_atr*vol
                        or first_cross.high-first_cross.low < rule.rules.opening_min_expansion*vol):
                    continue
                for stamp in window.index[(distances > 0) & (distances <= .85*span)]:
                    if stamp >= crossed.index[0]+pd.Timedelta(minutes=10):
                        shortlist.add(stamp+pd.Timedelta(minutes=5))
            for at in sorted(shortlist):
                if not start <= at < end:
                    continue
                frames = closed(data, at)
                signal = rule.evaluate(SimpleNamespace(closed_candles=frames), frames["M5"].close.iloc[-1],
                                       StrategyContext(at))
                if signal.direction != "NONE":
                    yield dict(at=at.isoformat(), session=session, side=signal.direction, strategy=rule.name,
                               stop=signal.proposed_sl, target=signal.proposed_tp1, evidence=signal.evidence,
                               invalidation=signal.invalidation_price, phase="exploratory")
                    break


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("start")
    parser.add_argument("end")
    args = parser.parse_args()
    for symbol, spec in json.loads((args.folder/"coverage.json").read_text())["instruments"].items():
        if {"H1", "M15", "M5"} <= spec.keys():
            for row in scan(load(args.folder, symbol), pd.Timestamp(args.start, tz="UTC"),
                            pd.Timestamp(args.end, tz="UTC")):
                print(json.dumps(dict(row, symbol=symbol)), flush=True)
