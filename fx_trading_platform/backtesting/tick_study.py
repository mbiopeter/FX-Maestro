"""Reprice fixed-rule opportunities on exported broker bid/ask ticks, without trade submission."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from fx_trading_platform.backtesting.eligibility import entry_check, tick_problem
from fx_trading_platform.backtesting.walk_forward import closed, load
from fx_trading_platform.gold_analysis.gold_engine import GoldAnalysisEngine
from fx_trading_platform.config.instruments import get_instrument_definition
from fx_trading_platform.config.strategy_rules import StrategyRules
from fx_trading_platform.currency_strength.relative_momentum import market_strength
from fx_trading_platform.strategies import ALL_STRATEGIES
from fx_trading_platform.strategies.market import StrategyContext
from fx_trading_platform.technical_analysis import MultiTimeframeAnalyzer
from types import SimpleNamespace


def managed_exit(stamp, quotes, start, sign, entry, stop, target, minimum, cost, policy):
    """Counterfactuals on executable quotes. Change protection only after closed five-minute bars."""
    atr_width = {"atr": 2.5, "atr_2": 2., "atr_3": 3., "delayed_2": 2., "slow_2": 2.}.get(policy)
    if atr_width is None and policy not in ("fixed", "swing", "momentum", "momentum_trail"):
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
        if policy == "slow_2" and len(bars) % 3:
            continue
        if len(bars) < (12 if policy == "delayed_2" else 6):
            continue
        low, high, close = np.array(bars[-15:]).T
        volatility = np.mean(np.maximum(high[1:], close[:-1])-np.minimum(low[1:], close[:-1]))
        if volatility <= 0:
            continue
        swing = min(low[-4:])-.25*volatility
        if policy == "momentum_trail":
            # Compare two existing widths, tightening only on a loss of momentum.
            atr_width = 3. if close[-1]-close[-4] > volatility else 2.
        candidate = max(high)-atr_width*volatility if atr_width else swing
        if not max(sign*stop, sign*entry+cost) < candidate < close[-1]-minimum:
            continue
        stop = sign*candidate
        if (policy == "momentum" and sign*target-close[-1] < 1.5*volatility
                and close[-1] > max(high[-5:-1]) and close[-1]-close[-4] > volatility):
            target += sign*2*volatility
            extensions += 1
    return len(stamp)-1, target, extensions


def price(signal, ticks, at, spec, stress, policy="fixed", *, horizon_minutes=240):
    if tick_problem(ticks, at, horizon_minutes):
        return None
    if not np.isfinite(stress) or stress < 0:
        raise ValueError("Nonnegative finite stress required")
    # A cheaper scenario can never rescue an ineligible opening quote.
    stop, target, _, reason = entry_check(signal, ticks[0], spec, max(1., stress))
    if reason:
        return None
    stamp, bid, ask = ticks.T
    start = at.timestamp()*1000
    sign = 1 if signal.direction == "BUY" else -1
    mid = (ask+bid)/2
    spread = (ask-bid)*stress
    exit_quotes = mid-sign*spread/2
    point, contract = spec["point"], spec["trade_contract_size"]
    slip = 2*point*stress
    entry = mid[0]+sign*(spread[0]/2+slip)
    cost = 7*stress/contract
    loss = sign*(entry-stop)+cost+slip
    reward = sign*(target-entry)-cost
    minimum = max(spec["trade_stops_level"], spec.get("trade_freeze_level", 0))*point
    if (spread[0] > .2*signal.evidence["entry_atr"] or sign*(exit_quotes[0]-stop) <= minimum
            or sign*(exit_quotes[0]-signal.invalidation_price) <= 0 or reward <= minimum or loss <= 0):
        return None
    step = spec["volume_step"]
    lots = min(spec["volume_max"], np.floor(50/(loss*contract*step))*step)
    if lots < spec["volume_min"] or lots*entry*contract/spec["leverage"] > 5000:
        return None
    initial_target = target
    idx, target, extensions = managed_exit(stamp, exit_quotes, start, sign, entry, stop, target,
                                          minimum, cost+slip, policy)
    quote = exit_quotes[idx]
    fill = target if sign*(quote-target) >= 0 else quote-sign*slip
    pnl = sign*(fill-entry)-cost
    # Keep the original denominator even after a stop change or target extension.
    path = (sign*(exit_quotes-entry)-cost)/loss
    peak = float(path[:idx+1].max())
    return dict(lots=float(lots), risk_usd=float(lots*loss*contract), entry=float(entry), risk_price=float(loss), initial_rr=float(reward/loss),
                spread_atr=float(spread[0]/signal.evidence["entry_atr"]),
                mae_r=float(min(0., path[:idx+1].min())), giveback_r=float(peak-pnl/loss),
                end_r=float(path[-1]), window_peak_r=float(path.max()),
                later_target=bool((sign*(exit_quotes[idx+1:]-initial_target) >= 0).any()),
                exit_kind="target" if fill == target else "protective" if idx < len(path)-1 else "horizon_or_final_stop",
                r=float(pnl/loss), net=float(pnl*lots*contract), exit_ms=int(stamp[idx]),
                extensions=extensions, mfe_r=peak)


def barrier_path(bars, at, side, base, stop, spec):
    """Seven calendar days, stopping before the first ambiguous or stopped bar.

    A diagnostic of price travel only. M5 spread is a proxy, no swap or fill inference.
    """
    end = at + pd.Timedelta(days=7)
    path = bars.loc[(bars.index >= at) & (bars.index < end)]
    if path.empty or path.index[0] != at or (path.spread < 0).any():
        return None
    spread = path.spread.to_numpy()*spec["point"] if side < 0 else 0.
    high, low = path.high.to_numpy()+spread, path.low.to_numpy()+spread
    best, worst = (high, low) if side > 0 else (low, high)
    stops = np.flatnonzero(side*(worst-stop) <= 0)
    n = int(stops[0]) if len(stops) else len(path)
    travel = side*(best[:n]-base["entry"])-7/spec["trade_contract_size"]
    peak = float(travel.max(initial=0.)/base["risk_price"])
    observed = path.index[:n+1]
    return dict(peak_r=peak, stopped=bool(len(stops)), gap=bool(
        (observed[1:]-observed[:-1] > pd.Timedelta(minutes=5)).any()),
        truncated=bool(not len(stops) and bars.index[-1]+pd.Timedelta(minutes=5) < end))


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
        mtf = analyzer.analyze_all(sym, frames)
        signal = rules[row["strategy"]].evaluate(
            mtf, frames[row.get("clock", "M5")].close.iloc[-1], StrategyContext(at, strength.get(sym, {})))
        row["bias"] = mtf.htf_bias if signal.timeframe in ("H4", "D1", "W1") else mtf.primary_bias
        row["regime"] = mtf.overall_condition.value
        if signal.direction != row["side"]:
            raise ValueError("Archived rule decision differs")
        quotes = np.load(file, allow_pickle=False)
        spec = dict(specs[sym], leverage=manifest["leverage"])
        spec["trade_contract_size"] *= rate
        issue = tick_problem(quotes, at)
        if not issue:
            now = pd.Timestamp(int(quotes[0, 0]), unit="ms", tz="UTC")
            live = rules[row["strategy"]].evaluate(
                mtf, float(quotes[0, 1:].mean()), StrategyContext(now, strength.get(sym, {})))
            if (live.direction != signal.direction
                    or live.evidence.get("setup_key") != signal.evidence["setup_key"]):
                issue = "decision_mismatch"
            else:
                signal = live
                _, _, rr, issue = entry_check(signal, quotes[0], spec)
                if "ABNORMAL_VOLATILITY" in (row["regime"], mtf.timeframes[signal.timeframe].condition.value):
                    issue = "abnormal_volatility"
                if sym == "XAUUSD" and not issue:
                    gold = GoldAnalysisEngine().analyze(mtf, quotes[0, 2]-quotes[0, 1], now_utc=now)
                    spec["minimum_rr"] = gold.min_rr_required
                    if (not gold.session_tradable or not gold.spread_acceptable or rr < gold.min_rr_required
                            or gold.atr_regime == "ABNORMAL_SPIKE" or (not gold.price_action_confirmed
                            and signal.timeframe not in ("H4", "D1", "W1"))):
                        issue = "gold_filter"
        row.update(quote_or_bracket_issue=issue or None, validation="technical_only")
        base = None if issue else price(signal, quotes, at, spec, 1.)
        stress = price(signal, quotes, at, spec, 1.5) if base else None
        policies = {}
        if base and row["strategy"] not in ("rsi_reversion", "mean_reversion"):
            for policy in ("atr", "atr_2", "atr_3", "swing", "momentum", "momentum_trail"):
                policies[policy] = [price(signal, quotes, at, spec, scale, policy) for scale in (1., 1.5)]
        active = [name for name, opening in rules["opening_range"].openings(at)
                  if opening <= at < opening + pd.Timedelta(hours=8)]
        row.update(session="+".join(active) or "Other", evidence=signal.evidence,
                   setup=signal.evidence["setup_key"], invalidation=signal.invalidation_price,
                   conviction=signal.confidence, stop=signal.proposed_sl, target=signal.proposed_tp1)
        if base:
            side = 1 if signal.direction == "BUY" else -1
            level = signal.evidence.get("reclaim")
            if level is not None:
                base["displacement"] = float(side*(quotes[0, 1]-level)/signal.evidence["entry_atr"])
                base["lost_level"] = bool((side*(quotes[:np.searchsorted(quotes[:, 0], base["exit_ms"],
                                                                         side="right"), 1]-level) <= 0).any())
            base["long_path"] = barrier_path(data[sym]["M5"], at, side, base, row["stop"], spec)
        yield dict(row, policies=policies, frictionless=price(signal, quotes, at, spec, 0.) if base else None,
                   status="priced" if base else "excluded", baseline=base, stress=stress)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("folder", "signals", "ticks"):
        parser.add_argument(name, type=Path)
    for result in study(**vars(parser.parse_args())):
        print(json.dumps(result), flush=True)
