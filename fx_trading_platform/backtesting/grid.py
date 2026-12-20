"""Chronological technical opportunity census. No account access or future-bar eligibility."""
import argparse
from collections import Counter
import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from fx_trading_platform.backtesting.walk_forward import closed, load
from fx_trading_platform.config.instruments import get_instrument_definition
from fx_trading_platform.config.strategy_rules import StrategyRules
from fx_trading_platform.currency_strength.relative_momentum import market_strength
from fx_trading_platform.strategies import ALL_STRATEGIES
from fx_trading_platform.strategies.market import StrategyContext
from fx_trading_platform.technical_analysis import MultiTimeframeAnalyzer


def decisions(data, start, end, clock):
    step = pd.Timedelta(minutes=1 if clock == "M1" else 5)
    index = pd.DatetimeIndex([], tz="UTC")
    for bars in data.values():
        if clock in bars:
            index = index.union(bars[clock].index + step)
    return index[(index >= start) & (index < end)]


def phase_at(at, splits):
    if not splits:
        return "exploratory"
    if len(splits) != 3 or not splits[0] < splits[1] < splits[2]:
        raise ValueError("Expected increasing forward1, forward2 and holdout boundaries")
    return ("development", "forward1", "forward2", "holdout")[sum(at >= point for point in splits)]


def census(folder, start, end, clock="M5", splits=()):
    specs = json.loads((folder/"coverage.json").read_text())["instruments"]
    data = {s: load(folder, s) for s in specs if {"H1", "M15", "M5"} <= specs[s].keys()}
    mapped = {s: SimpleNamespace(definition=get_instrument_definition(s)) for s in data}
    analyzer = MultiTimeframeAnalyzer()
    rejections = Counter()
    rules = [rule(rejection_counts=rejections) for rule in ALL_STRATEGIES]
    counts = Counter()
    seen = set()
    for at in decisions(data, start, end, clock):
        phase = phase_at(at, splits)
        stacks = {s: closed(bars, at) for s, bars in data.items()}
        strength = market_strength(mapped, stacks, at, StrategyRules())
        sessions = [name for name, opening in next(r for r in rules if r.name == "opening_range").openings(at)
                    if opening <= at < opening + pd.Timedelta(hours=8)]
        for symbol, frames in stacks.items():
            if not {"H1", "M15", "M5", clock} <= frames.keys():
                counts["missing"] += 1
                continue
            counts["evaluated"] += 1
            mtf = analyzer.analyze_all(symbol, frames)
            context = StrategyContext(at, strength.get(symbol, {}))
            for rule in rules:
                signal = rule.evaluate(mtf, frames[clock].close.iloc[-1], context)
                if signal.direction == "NONE":
                    continue
                key = (symbol, rule.name, signal.evidence["setup_key"],
                       "" if rule.name == "opening_range" else signal.direction)
                if key in seen:
                    counts["repeats"] += 1
                    continue
                seen.add(key)
                yield dict(at=at.isoformat(), phase=phase, session="+".join(sessions) or "Other", symbol=symbol,
                           strategy=rule.name, regime=mtf.overall_condition.value, side=signal.direction,
                           clock=clock, setup=key[2], stop=signal.proposed_sl, target=signal.proposed_tp1,
                           invalidation=signal.invalidation_price, atr=signal.evidence["entry_atr"])
    yield dict(observations=counts, setups=len(seen), first_rejections=rejections)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("start")
    parser.add_argument("end")
    parser.add_argument("--clock", choices=["M1", "M5"], default="M5")
    parser.add_argument("--splits", nargs=3, metavar=("FORWARD1", "FORWARD2", "HOLDOUT"))
    args = parser.parse_args()
    splits = tuple(pd.Timestamp(point, tz="UTC") for point in args.splits or ())
    for row in census(args.folder, pd.Timestamp(args.start, tz="UTC"), pd.Timestamp(args.end, tz="UTC"), args.clock, splits):
        print(json.dumps(row), flush=True)
