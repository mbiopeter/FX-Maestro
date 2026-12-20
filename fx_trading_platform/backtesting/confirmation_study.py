"""Exploratory same-setup reconfirmation and regime attribution on archived decisions."""
import argparse
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from fx_trading_platform.backtesting.tick_study import price, quote_rate
from fx_trading_platform.backtesting.walk_forward import closed, load
from fx_trading_platform.config.instruments import get_instrument_definition
from fx_trading_platform.config.strategy_rules import StrategyRules
from fx_trading_platform.currency_strength.relative_momentum import market_strength
from fx_trading_platform.financial_engineering.regime import MarketRegimeEngine, Regime
from fx_trading_platform.strategies import ALL_STRATEGIES
from fx_trading_platform.strategies.market import StrategyContext
from fx_trading_platform.technical_analysis import MultiTimeframeAnalyzer


def phase(mtf):
    """Subdivide the existing regime for research without changing live selection."""
    assessment = MarketRegimeEngine().evaluate(mtf)
    ref = mtf.timeframes.get("H1")
    if not ref:
        return assessment.primary.value
    structure = ref.structure
    bias = ref.indicators.trend_direction
    if assessment.primary == Regime.TRENDING:
        direction = 1 if assessment.direction == "BULLISH" else -1
        level = structure.last_swing_low if direction == 1 else structure.last_swing_high
        m = mtf.closed_candles.get("M15")
        if m is not None and len(m) >= 5 and level is not None:
            recent = m.tail(4)
            edge = recent.low.min() if direction == 1 else recent.high.max()
            if direction*(recent.close.iloc[-1]-m.close.iloc[-5]) < 0 and direction*(edge-level) > 0:
                return "PULLBACK_CANDIDATE"
        return "ESTABLISHED"
    if (assessment.primary == Regime.RANGING and bias in ("BULLISH", "BEARISH")
            and structure.trend == bias and mtf.primary_bias == bias):
        return "EMERGING_CANDIDATE"
    return assessment.primary.value


def compare(folder, source, ticks):
    manifest = json.loads((folder/"coverage.json").read_text())
    if manifest["currency"] != "USD":
        raise ValueError("USD settlement required")
    specs = manifest["instruments"]
    data = {s: load(folder, s) for s in specs if {"H1", "M15", "M5"} <= specs[s].keys()}
    mapped = {s: SimpleNamespace(definition=get_instrument_definition(s)) for s in data}
    rules = {cls.name: cls() for cls in ALL_STRATEGIES}
    analyzer = MultiTimeframeAnalyzer()
    for row in map(json.loads, source.read_text().splitlines()):
        if not row.get("baseline") or row.get("phase", "exploratory") not in ("exploratory", "development"):
            continue
        symbol = row["symbol"]
        at = pd.Timestamp(row["at"])
        later = at + pd.Timedelta(minutes=5)
        original = analyzer.analyze_all(symbol, closed(data[symbol], at))
        result = dict(at=row["at"], symbol=symbol, strategy=row["strategy"], phase=phase(original),
                      r=row["baseline"]["r"], end_r=row["baseline"]["end_r"])
        stacks = {s: closed(frames, later) for s, frames in data.items()}
        strength = market_strength(mapped, stacks, later, StrategyRules())
        frames = stacks[symbol]
        if "M5" not in frames:
            yield dict(result, state="missing")
            continue
        candidate = rules[row["strategy"]].evaluate(
            analyzer.analyze_all(symbol, frames), frames["M5"].close.iloc[-1],
            StrategyContext(later, strength.get(symbol, {})))
        quotes = np.load(ticks/f"{symbol}-{int(at.timestamp())}.npy", allow_pickle=False)
        before = quotes[:, 0] < later.timestamp()*1000
        side = 1 if row["side"] == "BUY" else -1
        executable = quotes[before, 1 if side == 1 else 2]
        if (side*(executable-row["invalidation"]) <= 0).any() or (side*(executable-row["target"]) >= 0).any():
            yield dict(result, state="invalidated_or_spent")
        elif (candidate.direction != row["side"] or candidate.evidence["setup_key"] != row["setup"]
              or pd.Timestamp(candidate.evidence["confirmed_at"]) <= at):
            yield dict(result, state="no_fresh_confirmation")
        else:
            rate = quote_rate(data, symbol[3:], later)
            spec = dict(specs[symbol], leverage=manifest["leverage"])
            if rate is None:
                yield dict(result, state="missing")
                continue
            spec["trade_contract_size"] *= rate
            outcome = price(candidate, quotes[~before], later, spec, 1., horizon_minutes=235)
            yield dict(result, state="confirmed" if outcome else "unpriced",
                       delayed_r=outcome["r"] if outcome else None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("folder", "source", "ticks"):
        parser.add_argument(name, type=Path)
    for item in compare(**vars(parser.parse_args())):
        print(json.dumps(item), flush=True)
