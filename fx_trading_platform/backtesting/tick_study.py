"""Reprice fixed-rule opportunities on exported broker bid/ask ticks, without trade submission."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from fx_trading_platform.backtesting.walk_forward import closed, load
from fx_trading_platform.config.instruments import get_instrument_definition
from fx_trading_platform.config.strategy_rules import StrategyRules
from fx_trading_platform.currency_strength.relative_momentum import market_strength
from fx_trading_platform.strategies import ALL_STRATEGIES
from fx_trading_platform.strategies.market import StrategyContext
from fx_trading_platform.technical_analysis import MultiTimeframeAnalyzer
from types import SimpleNamespace


def managed_exit(stamp, quotes, start, sign, entry, stop, target, minimum, cost, policy):
    """Counterfactuals on executable quotes. Change protection only after closed five-minute bars."""
    atr_width = {"atr": 2.5, "atr_2": 2., "atr_3": 3.}.get(policy)
    if atr_width is None and policy not in ("fixed", "swing", "momentum"):
        raise ValueError(policy)
    bars = []
    boundaries = np.searchsorted(stamp, start + np.arange(1, 48)*300000)
    first = 0
    extensions = 0
    for end in [*boundaries, len(stamp)]:
        block = quotes[first:end]
        if not len(block):
            continue
        hits = np.flatnonzero((sign*(block-stop) <= 0) | (sign*(block-target) >= 0))
        if len(hits):
            return first+hits[0], target, extensions
        first = end
        if policy == "fixed" or end == len(stamp):
            continue
        bars.append((min(sign*block), max(sign*block), sign*block[-1]))
        if len(bars) < 6:
            continue
        low, high, close = np.array(bars[-15:]).T
        volatility = np.mean(np.maximum(high[1:], close[:-1])-np.minimum(low[1:], close[:-1]))
        if volatility <= 0:
            continue
        swing = min(low[-4:])-.25*volatility
        candidate = max(high)-atr_width*volatility if atr_width else swing
        if not max(sign*stop, sign*entry+cost) < candidate < close[-1]-minimum:
            continue
        stop = sign*candidate
        if (policy == "momentum" and sign*target-close[-1] < 1.5*volatility
                and close[-1] > max(high[-5:-1]) and close[-1]-close[-4] > volatility):
            target += sign*2*volatility
            extensions += 1
    return len(stamp)-1, target, extensions


def price(signal, ticks, at, spec, stress, policy="fixed"):
    stamp, bid, ask = ticks.T
    start = at.timestamp()*1000
    if (not np.isfinite(ticks).all() or (ask < bid).any() or (bid <= 0).any()
            or (np.diff(stamp) < 0).any() or np.diff(stamp).max(initial=0) > 300000
            or not 0 <= stamp[0]-start <= 60000 or not 0 <= start+14400000-stamp[-1] <= 60000):
        return None
    sign = 1 if signal.direction == "BUY" else -1
    mid = (ask+bid)/2
    spread = (ask-bid)*stress
    exit_quotes = mid-sign*spread/2
    point, contract = spec["point"], spec["trade_contract_size"]
    slip = 2*point*stress
    entry = mid[0]+sign*(spread[0]/2+slip)
    stop, target = signal.proposed_sl, signal.proposed_tp1
    cost = 7*stress/contract
    loss = sign*(entry-stop)+cost+slip
    reward = sign*(target-entry)-cost
    minimum = spec["trade_stops_level"]*point
    if (spread[0] > .2*signal.evidence["entry_atr"] or sign*(exit_quotes[0]-stop) <= minimum
            or sign*(exit_quotes[0]-signal.invalidation_price) <= 0 or reward <= minimum or loss <= 0):
        return None
    step = spec["volume_step"]
    lots = min(spec["volume_max"], np.floor(50/(loss*contract*step))*step)
    if lots < spec["volume_min"] or lots*entry*contract/spec["leverage"] > 5000:
        return None
    idx, target, extensions = managed_exit(stamp, exit_quotes, start, sign, entry, stop, target,
                                          minimum, cost+slip, policy)
    quote = exit_quotes[idx]
    fill = target if sign*(quote-target) >= 0 else quote-sign*slip
    pnl = sign*(fill-entry)-cost
    return dict(r=float(pnl/loss), net=float(pnl*lots*contract), exit_ms=int(stamp[idx]),
                extensions=extensions, mfe_r=float((max(sign*(exit_quotes[:idx+1]-entry))-cost)/loss))


def quote_rate(data, currency, at):
    """USD value of a quote unit from the last completed M5 bar at decision time."""
    if currency == "USD":
        return 1.
    for pair in (currency+"USD", "USD"+currency):
        if pair not in data:
            continue
        frame = closed({"M5": data[pair]["M5"]}, at).get("M5")
        if frame is not None and frame.close.iloc[-1] > 0:
            value = float(frame.close.iloc[-1])
            return value if pair.startswith(currency) else 1/value
    return None


def study(folder, signals, ticks):
    manifest = json.loads((folder/"coverage.json").read_text())
    if manifest["currency"] != "USD":
        raise ValueError("Requires USD settlement")
    specs = manifest["instruments"]
    data = {sym: load(folder, sym) for sym in specs if "H1" in specs[sym]}
    mapped = {s: SimpleNamespace(definition=get_instrument_definition(s)) for s in data}
    rules = {rule.name: rule() for rule in ALL_STRATEGIES}
    analyzer = MultiTimeframeAnalyzer()
    for row in map(json.loads, signals.read_text().splitlines()):
        if "at" not in row:
            continue
        sym, at = row["symbol"], pd.Timestamp(row["at"])
        rate = quote_rate(data, sym[3:], at)
        if rate is None:
            yield dict(row, status="missing quote conversion")
            continue
        file = ticks / f"{sym}-{int(at.timestamp())}.npy"
        if not file.exists():
            yield dict(row, status="missing ticks")
            continue
        stacks = {s: closed(bars, at) for s, bars in data.items()}
        strength = market_strength(mapped, stacks, at, StrategyRules())
        frames = stacks[sym]
        signal = rules[row["strategy"]].evaluate(analyzer.analyze_all(sym, frames), frames[row.get("clock", "M5")].close.iloc[-1],
                                                 StrategyContext(at, strength.get(sym, {})))
        if signal.direction != row["side"]:
            raise ValueError("Archived rule decision differs")
        quotes = np.load(file, allow_pickle=False)
        spec = dict(specs[sym], leverage=manifest["leverage"])
        spec["trade_contract_size"] *= rate
        base, stress = [price(signal, quotes, at, spec, scale) for scale in (1., 1.5)]
        policies = {}
        if base and row["strategy"] not in ("rsi_reversion", "mean_reversion"):
            for policy in ("atr", "atr_2", "atr_3", "swing", "momentum"):
                policies[policy] = [price(signal, quotes, at, spec, scale, policy) for scale in (1., 1.5)]
        yield dict(row, policies=policies, frictionless=price(signal, quotes, at, spec, 0.) if base else None,
                   status="priced" if base else "excluded", baseline=base, stress=stress)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("folder", "signals", "ticks"):
        parser.add_argument(name, type=Path)
    for result in study(**vars(parser.parse_args())):
        print(json.dumps(result), flush=True)
