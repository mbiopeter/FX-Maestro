"""Fixed-rule, intraday research on exported MT5 bars. No operational persistence."""
import argparse
from collections import Counter
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from fx_trading_platform.config.instruments import get_instrument_definition
from fx_trading_platform.config.strategy_rules import StrategyRules
from fx_trading_platform.currency_strength.relative_momentum import market_strength
from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS
from fx_trading_platform.strategies import ALL_STRATEGIES
from fx_trading_platform.strategies.market import StrategyContext
from fx_trading_platform.technical_analysis import MultiTimeframeAnalyzer


def load(folder, symbol):
    data = {}
    for tf in ("M1", "M5", "M15", "H1"):
        file = folder / f"{symbol}-{tf}.npy"
        if not file.exists():
            continue
        frame = pd.DataFrame(np.load(file, allow_pickle=False))
        frame["timestamp"] = pd.to_datetime(frame.time, unit="s", utc=True)
        if not frame.timestamp.is_monotonic_increasing or frame.timestamp.duplicated().any():
            raise ValueError("Bar chronology failed")
        data[tf] = frame.set_index("timestamp", drop=False)
    for tf, base, period, count in (("M30", "M15", "30min", 2), ("H4", "H1", "4h", 4)):
        grouped = data[base].resample(period)
        frame = grouped.agg(dict(open="first", high="max", low="min", close="last", tick_volume="sum"))
        frame = frame.loc[grouped.size() == count].copy()
        frame["timestamp"] = frame.index
        data[tf] = frame
    return data


def closed(data, at):
    frames = {}
    for tf, bars in data.items():
        interval = pd.Timedelta(seconds=TIMEFRAME_SECONDS[tf])
        stop = bars.index.searchsorted(at - interval, side="right")
        if stop >= 30 and at-bars.index[stop-1] < 2*interval:
            frames[tf] = bars.iloc[max(0, stop-220):stop].reset_index(drop=True)
    return frames


def outcome(signal, path, spec, stress):
    """Bid bars with ask reconstructed from broker spread. Stop wins ambiguous bars."""
    sign = 1 if signal.direction == "BUY" else -1
    point = spec["point"]
    multiplier = spec["trade_contract_size"]
    slip = 2 * point * stress
    spread = path.spread.iloc[0]*point*stress
    if not np.isfinite(path.spread).all() or (path.spread <= 0).any() or spread <= 0 or spread > .2*signal.evidence["entry_atr"]:
        return None
    entry = path.open.iloc[0] + (spread if sign > 0 else 0) + sign*slip
    stop, target = signal.proposed_sl, signal.proposed_tp1
    distance = sign*(entry-stop)
    cost = 7*stress/multiplier
    if min(distance-spread-slip, sign*(target-entry)) <= spec["trade_stops_level"]*point:
        return None
    risk = distance+cost+slip
    step = spec["volume_step"]
    lots = min(spec["volume_max"], np.floor(50/(risk*multiplier*step))*step)
    if lots < spec["volume_min"] or lots*multiplier*entry/spec["leverage"] > 5000:
        return None
    for bar in path.itertuples():
        offset = 0 if sign > 0 else bar.spread*point*stress
        adverse, favorable = (bar.low, bar.high) if sign > 0 else (bar.high, bar.low)
        if sign*(adverse+offset-stop) <= 0:
            exit_price = sign*min(sign*stop, sign*(bar.open+offset))-sign*slip
            break
        if sign*(favorable+offset-target) >= 0:
            exit_price = target
            break
        exit_price = bar.close+offset-sign*slip
    return float((sign*(exit_price-entry)-cost)/risk)


def replay(folder, start, end):
    manifest = json.loads((folder/"coverage.json").read_text())
    if manifest["currency"] != "USD":
        raise ValueError("Replay requires USD settlement")
    specs = manifest["instruments"]
    data = {symbol: load(folder, symbol) for symbol in specs if "H1" in specs[symbol]}
    mapped = {s: SimpleNamespace(definition=get_instrument_definition(s)) for s in data}
    analyzer = MultiTimeframeAnalyzer()
    rules = [rule() for rule in ALL_STRATEGIES]
    days = pd.bdate_range(start, end, inclusive="left", tz="UTC")
    counts = Counter()
    for i, day in enumerate(days):
        phase = ("development", "development", "forward1", "forward2", "holdout")[5*i//len(days)]
        for hour, session in ((9, "London"), (14, "New York")):
            at = day+pd.Timedelta(hours=hour)
            stacks = {s: closed(bars, at) for s, bars in data.items()}
            strength = market_strength(mapped, stacks, at, StrategyRules())
            for sym, frames in stacks.items():
                if not sym.endswith("USD") or not {"H1","M5","M15"} <= frames.keys():
                    continue
                future = data[sym]["M5"].loc[at:at+pd.Timedelta(minutes=235)]
                if len(future) != 48 or future.index[0] != at:
                    continue
                mtf = analyzer.analyze_all(sym, frames)
                ctx = StrategyContext(at, strength.get(sym, {}))
                spec = dict(specs[sym], leverage=manifest["leverage"])
                counts[phase] += 1
                for rule in rules:
                    signal = rule.evaluate(mtf, frames["M5"].close.iloc[-1], ctx)
                    if signal.direction == "NONE":
                        continue
                    print(json.dumps(dict(at=at.isoformat(), phase=phase, session=session, symbol=sym,
                                          strategy=rule.name, regime=mtf.overall_condition.value,
                                          side=signal.direction, r=outcome(signal, future, spec, 1),
                                          stressed=outcome(signal, future, spec, 1.5))), flush=True)
    print(json.dumps(dict(observations=counts, strategies=[r.name for r in rules])))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("start")
    parser.add_argument("end")
    args = parser.parse_args()
    replay(args.folder, args.start, args.end)
