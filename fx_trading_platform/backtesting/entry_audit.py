"""Replay closed technical decisions against original MT5 bid/ask, without account writes."""
import argparse
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from fx_trading_platform.backtesting.eligibility import entry_check, tick_problem
from fx_trading_platform.backtesting.tick_study import price, quote_rate
from fx_trading_platform.backtesting.walk_forward import closed, load
from fx_trading_platform.config.instruments import get_instrument_definition
from fx_trading_platform.config.strategy_rules import StrategyRules
from fx_trading_platform.currency_strength.relative_momentum import market_strength
from fx_trading_platform.financial_engineering.quantitative import session_at
from fx_trading_platform.gold_analysis.gold_engine import GoldAnalysisEngine
from fx_trading_platform.strategies import ALL_STRATEGIES
from fx_trading_platform.strategies.market import StrategyContext
from fx_trading_platform.technical_analysis import MultiTimeframeAnalyzer


def prepare(folder, source, ticks_folder=None):
    manifest = json.loads((folder/"coverage.json").read_text())
    if manifest["currency"] != "USD":
        raise ValueError("Requires USD account model")
    data = {sym: load(folder, sym) for sym, spec in manifest["instruments"].items()
            if {"H1", "M15", "M5"} <= spec.keys()}
    mapped = {s: SimpleNamespace(definition=get_instrument_definition(s)) for s in data}
    rules = {cls.name: cls() for cls in ALL_STRATEGIES}
    analyzer = MultiTimeframeAnalyzer()
    for row in source:
        symbol, at = row["symbol"], pd.Timestamp(row["at"])
        frames = closed(data[symbol], at)
        strength = {}
        if row["strategy"] == "currency_momentum":
            stacks = {s: closed(bars, at) for s, bars in data.items()}
            strength = market_strength(mapped, stacks, at, StrategyRules()).get(symbol, {})
        mtf = analyzer.analyze_all(symbol, frames)
        result = rules[row["strategy"]].evaluate(mtf, frames["M5"].close.iloc[-1], StrategyContext(at, strength))
        match = (result.direction == row["side"]
                 and result.evidence.get("setup_key") == row["evidence"]["setup_key"])
        bars = data[symbol]["M5"]
        ticks = read_ticks(ticks_folder, row) if ticks_folder else None
        gold_failures = []
        floor = 1.5
        checked = match and tick_problem(ticks, at) is None
        if checked:
            now = pd.Timestamp(int(ticks[0, 0]), unit="ms", tz="UTC")
            live = rules[row["strategy"]].evaluate(mtf, float(ticks[0, 1:].mean()), StrategyContext(now, strength))
            match = (live.direction == result.direction and
                     live.evidence.get("setup_key") == result.evidence["setup_key"])
            if match:
                result = live
            if symbol == "XAUUSD":
                gold = GoldAnalysisEngine().analyze(mtf, ticks[0, 2]-ticks[0, 1], now_utc=now)
                floor = gold.min_rr_required
                if not gold.session_tradable:
                    gold_failures.append("gold_session")
                if not gold.spread_acceptable:
                    gold_failures.append("gold_spread")
                if gold.atr_regime == "ABNORMAL_SPIKE":
                    gold_failures.append("gold_spike")
                if not gold.price_action_confirmed and result.timeframe not in ("H4", "D1", "W1"):
                    gold_failures.append("gold_price_action")
        bar = bars.loc[at] if at in bars.index else None
        prior = float(frames["M5"].close.iloc[-1])
        gross = (abs(row["target"]-prior)/abs(row["stop"]-prior) if prior != row["stop"] else None)
        yield dict(quote_rechecked=checked, source=row.get("source", "screen"),
                   floor=floor, gold_failures=gold_failures,
                   gross_rr=gross, bar_spread=int(bar.spread) if bar is not None else None,
                   at=row["at"], symbol=symbol, strategy=row["strategy"], side=row["side"],
                   evidence=result.evidence, timeframe=result.timeframe, invalidation=result.invalidation_price,
                   stop=result.proposed_sl, target=result.proposed_tp1, session=session_at(at),
                   regime=mtf.overall_condition.value, reference=mtf.timeframes[result.timeframe].condition.value,
                   bias=mtf.primary_bias, rate=quote_rate(data, symbol[3:], at), match=match,
                   bar_open=float(bars.loc[at].open) if at in bars.index else None)


def read_ticks(folder, row):
    stem = f'{row["symbol"]}-{int(pd.Timestamp(row["at"]).timestamp())}'
    path = folder/(stem+".npz")
    if path.exists():
        with np.load(path, allow_pickle=False) as raw:
            return np.column_stack([raw[k] for k in ("stamp", "bid", "ask")])
    path = folder/(stem+".npy")
    return np.load(path, allow_pickle=False) if path.exists() else None


def assess(row, ticks, spec):
    """Separate the technical floor from the unavailable decision-time production inputs."""
    at = pd.Timestamp(row["at"])
    output = dict(row, phase="exploratory", baseline=None, stress=None, policies={},
                  production="unverified_fundamentals_calendar_and_account")
    issue = tick_problem(ticks, at)
    output["quote_status"] = issue or "positive"
    if not issue and not row.get("quote_rechecked"):
        return dict(output, status="quote_recheck_required")
    if not row["match"]:
        return dict(output, status="decision_mismatch")
    signal = SimpleNamespace(direction=row["side"], evidence=row["evidence"], timeframe=row["timeframe"],
                             proposed_sl=row["stop"], proposed_tp1=row["target"],
                             invalidation_price=row["invalidation"])
    reasons = []
    if issue:
        reasons.append(issue)
    if "ABNORMAL_VOLATILITY" in (row["regime"], row["reference"]):
        reasons.append("abnormal_volatility")
    if not row["rate"]:
        reasons.append("missing_conversion")
    if issue in (None, "zero_opening_spread", "zero_path_spread", "incomplete_path"):
        stamp, bid, ask = ticks[0]
        output.update(spread_points=float((ask-bid)/spec["point"]), delay_ms=int(stamp-at.timestamp()*1000))
        if row["bar_open"] is None or abs(row["bar_open"]-bid) > spec["point"]/2:
            reasons.append("bar_open_mismatch")
    if not row["rate"] or issue:
        return dict(output, status=reasons[0], blockers=reasons)
    contract = dict(spec, trade_contract_size=spec["trade_contract_size"]*row["rate"],
                    minimum_rr=row["floor"])
    _, _, rr, failure = entry_check(signal, ticks[0], contract)
    output["rr"] = rr
    if failure:
        reasons.append("rr_below_floor" if failure.startswith("Expected net") else failure)
    if failure.startswith("Expected net") and rr >= 1.5 and row["floor"] > 1.5:
        reasons[-1] = "gold_rr"
    reasons.extend(row["gold_failures"])
    if reasons:
        return dict(output, status=reasons[0], blockers=reasons)
    base = price(signal, ticks, at, contract, 1.)
    if not base:
        return dict(output, status="size_margin_or_fill_constraint")
    output.update(status="technical_only", baseline=base, stress=price(signal, ticks, at, contract, 1.5))
    for policy in ("atr_2", "atr", "atr_3", "swing", "momentum", "momentum_trail", "delayed_2", "slow_2"):
        output["policies"][policy] = [price(signal, ticks, at, contract, scale, policy) for scale in (1., 1.5)]
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("signals", type=Path)
    parser.add_argument("ticks", type=Path)
    args = parser.parse_args()
    manifest = json.loads((args.folder/"coverage.json").read_text())
    specs = json.loads((args.ticks/"spec.json").read_text())
    with args.signals.open() as source:
        for row in prepare(args.folder, map(json.loads, source), args.ticks):
            spec = dict(specs[row["symbol"]], leverage=manifest["leverage"])
            print(json.dumps(assess(row, read_ticks(args.ticks, row), spec), allow_nan=False), flush=True)
