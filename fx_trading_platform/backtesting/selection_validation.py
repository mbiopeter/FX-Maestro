"""Paired, expanding-window research. No repository, promotion or broker writes."""
from collections import Counter, defaultdict
from dataclasses import replace
from functools import cache
from statistics import mean

import pandas as pd

from fx_trading_platform.backtesting.backtest_engine import BacktestConfig, BacktestEngine
from fx_trading_platform.backtesting.selection import FAMILY
from fx_trading_platform.financial_engineering.quantitative import paired_daily_interval
from fx_trading_platform.financial_engineering.setup_history import Scope, adjustments
from fx_trading_platform.signals.signal_engine import SignalDecision


def summary(result, signals, bars):
    trades = result.trades
    metrics = result.metrics
    daily = defaultdict(float)
    filled = {pd.Timestamp(t.entry_time) for t in trades}
    shadow = Counter()
    follow_through = defaultdict(list)
    breaks = []
    capture = []
    indexed = bars.set_index("timestamp")
    for t in trades:
        daily[pd.Timestamp(t.exit_time).date()] += t.r_multiple
        if t.highest_r > 0:
            capture.append(t.r_multiple / t.highest_r)
    for at, sig in signals.items():
        if at not in filled:
            outcome = "missed" if sig.decision in (SignalDecision.BUY, SignalDecision.SELL) else sig.decision.value
            shadow[outcome] += 1
            # Post-fold diagnostics only. A quote movement is not an executable return.
            if sig.direction in ("BUY", "SELL") and sig.entry_price and sig.evidence.get("entry_atr", 0):
                horizon = indexed.loc[at:].head(3)
                if len(horizon) == 3 and horizon.index[-1] - at == pd.Timedelta(minutes=10):
                    side = 1 if sig.direction == "BUY" else -1
                    move = side * (horizon.close.iloc[-1] - horizon.open.iloc[0])
                    if sig.evidence["entry_atr"] > 0:
                        follow_through[outcome].append(move / sig.evidence["entry_atr"])
        if FAMILY.get(sig.strategy_name) != "break" or at not in filled:
            continue
        evidence = sig.evidence["lead_evidence"]
        level = next((evidence[k] for k in ("broken_high", "broken_low", "broken_support",
                      "broken_resistance", "reclaimed_high", "reclaimed_low") if k in evidence), None)
        following = indexed.loc[at:].head(3)
        if level is not None and len(following) == 3 and following.index[-1] - at == pd.Timedelta(minutes=10):
            side = 1 if sig.direction == "BUY" else -1
            breaks.append(bool(((following.close - level) * side <= 0).any()))
    return {
        "trades": len(trades), "bars": len(bars), "decisions": len(signals), "shadow": dict(shadow),
        "shadow_15m_bid_move_atr": {k: {"n": len(v), "mean": mean(v)} for k, v in follow_through.items()},
        "trades_per_1000_bars": 1000 * len(trades) / len(bars),
        "net_r": sum(daily.values()), "expectancy_r": mean(t.r_multiple for t in trades) if trades else None,
        "win_rate": metrics.win_rate if trades else None,
        "profit_factor": metrics.profit_factor if metrics.losing_trades else None,
        "drawdown_pct": metrics.max_drawdown_pct if trades else None,
        "mfe_r": mean(t.highest_r for t in trades) if trades else None,
        "mae_r": mean(t.lowest_r for t in trades) if trades else None,
        "capture": mean(capture) if capture else None,
        "false_breakout_rate": mean(breaks) if breaks else None,
        "entry_efficiency": mean(t.highest_r / (t.highest_r + abs(t.lowest_r))
                                 for t in trades if t.highest_r + abs(t.lowest_r) > 0)
                            if any(t.highest_r + abs(t.lowest_r) > 0 for t in trades) else None,
    }, daily


def compare(frames, definition, spec, settings, config=BacktestConfig(), context_at=None, windows=()):
    """Fixed variants. Validation and holdout receive only completed prior observations."""
    context_at = cache(context_at) if context_at is not None else None
    windows = tuple(windows or ())
    bars = frames["M5"].copy()
    bars["timestamp"] = pd.to_datetime(bars.timestamp, utc=True)
    bars = bars.sort_values("timestamp").drop_duplicates("timestamp").reset_index(drop=True)
    if len(bars) - config.warmup_bars < 10:
        raise ValueError("Insufficient M5 history after warmup")
    bars = bars.iloc[config.warmup_bars:]
    variants = {
        "baseline": replace(config, selection="baseline", entry_policy="current"),
        "operational": replace(config, selection="operational", entry_policy="current"),
        "aligned": replace(config, selection="aligned", entry_policy="current"),
        "intraday": replace(config, selection="intraday", entry_policy="current"),
        "retest": replace(config, selection="aligned", entry_policy="m5_retest"),
        "eff40": replace(config, selection="aligned", entry_policy="current", min_efficiency=.40),
        "eff60": replace(config, selection="aligned", entry_policy="current", min_efficiency=.60),
    }
    histories = defaultdict(list)
    output = {}
    for phase, start, stop in (("train", 0, 60), ("forward1", 60, 70),
                               ("forward2", 70, 80), ("holdout", 80, 100)):
        fold = bars.iloc[len(bars)*start//100:len(bars)*stop//100]
        begin = fold.timestamp.iloc[0]
        end = bars.timestamp.iloc[len(bars)*stop//100] if stop < 100 else None
        reports = output[phase] = {}
        for name, cfg in variants.items():
            if phase == "holdout" and name in ("eff40", "eff60"):
                continue
            signals = {}
            scope = Scope(name, "BACKTEST", cfg.selection, "fixed-run")
            records = histories[name]
            engine = BacktestEngine(settings=settings, load_saved_settings=False)
            result = engine.run(
                frames, definition, spec, cfg, windows, context_at, trade_from=begin, trade_until=end,
                signal_observer=signals.__setitem__, training=(scope, records) if name not in ("baseline", "operational") else None,
            )
            if result.missing_timeframes:
                raise ValueError(f"Insufficient history: {result.missing_timeframes}")
            report, daily = summary(result, signals, fold)
            reports[name] = report
            if name == "baseline":
                benchmark = daily
                continue
            report["paired_daily_r"] = paired_daily_interval(benchmark, daily)
            if name == "operational":
                continue
            report["weighted_cohorts"] = len(adjustments(records, scope, begin))
            for row in result.quantitative_observations():
                signal = signals[row.decision_at]
                key = signal.evidence["research_cohort"]
                records.append((scope.account, replace(
                    row, trade_id=row.decision_at.isoformat(), policy_version=scope.policy,
                    management_policy=scope.management, confirmation=key[6], fundamentals=key[7],
                    entry_cost=key[8],
                )))
    return output
