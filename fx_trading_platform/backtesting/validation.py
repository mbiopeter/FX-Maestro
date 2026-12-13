"""Chronological validation of the single-instrument production decision pipeline."""

from dataclasses import asdict, replace
from hashlib import sha256
import json

import numpy as np
import pandas as pd

from fx_trading_platform.backtesting.backtest_engine import BacktestConfig, BacktestEngine
from fx_trading_platform.backtesting.history import checked_bars, coverage
from fx_trading_platform.financial_engineering.quantitative import session_at
from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS


def monte_carlo(daily_changes, initial_balance, *, seed=7, draws=2000, block_days=5):
    """Moving-block bootstrap of observed daily mark-to-market P&L, at fixed exposure."""
    changes = np.asarray(daily_changes, dtype=float)
    if (min(draws, block_days, initial_balance) <= 0 or changes.ndim != 1
            or not np.isfinite(changes).all()):
        raise ValueError("Invalid bootstrap inputs")
    if len(changes) < 2 * block_days or not changes.any():
        return {"status": "INSUFFICIENT_EVIDENCE", "days": len(changes)}
    rng = np.random.default_rng(seed)
    outcomes = np.empty((draws, 2))
    offsets = np.arange(block_days)
    for i in range(draws):
        starts = rng.integers(len(changes) - block_days + 1, size=(len(changes) + block_days - 1) // block_days)
        sample = changes[(starts[:, None] + offsets).ravel()[:len(changes)]]
        path = initial_balance + np.r_[0., sample.cumsum()]
        peaks = np.maximum.accumulate(path)
        outcomes[i] = path[-1] - initial_balance, (100 * (peaks - path) / peaks).max()
    return {"days": len(changes), "net_profit_p05_p50_p95": np.quantile(outcomes[:, 0], [.05, .5, .95]).tolist(),
            "max_drawdown_pct_p95": float(np.quantile(outcomes[:, 1], .95))}


def performance(result):
    def measures(trades):
        net = [t.net_profit for t in trades]
        gains = sum(n for n in net if n > 0)
        losses = -sum(n for n in net if n < 0)
        capture = [t.r_multiple / t.highest_r for t in trades if t.highest_r > 0]
        return {"trades": len(net), "net_profit": round(sum(net), 2),
                "profit_factor": gains / losses if losses else None,
                "win_rate_pct": 100 * sum(n > 0 for n in net) / len(net) if net else None,
                "expectancy": sum(net) / len(net) if net else None,
                "total_r": sum(t.r_multiple for t in trades),
                "profit_capture_efficiency": sum(capture) / len(capture) if capture else None}

    buckets = {d: {} for d in ("strategy", "instrument", "session", "regime")}
    for trade in result.trades:
        labels = (trade.strategy_name, trade.symbol, session_at(pd.Timestamp(trade.entry_time)),
                  trade.analysis.regime.primary if trade.analysis else "UNKNOWN")
        for groups, label in zip(buckets.values(), labels):
            groups.setdefault(label, []).append(trade)
    return {**asdict(result.metrics), **measures(result.trades),
            "r_multiples": [trade.r_multiple for trade in result.trades],
            "breakdown": {key: {label: measures(rows) for label, rows in groups.items()}
                          for key, groups in buckets.items()}}


def validate_history(frames, definition, spec, settings, *, config=None,
                     forward_folds=2, seed=7, draws=2000, context_at=None, windows=(),
                     stress_config=None, trade_from=None):
    """Train on 60%, validate across the next 20%, then evaluate the reserved final 20%."""
    config = config or BacktestConfig.operational(settings)
    if not spec.is_valid() or spec.canonical_symbol != definition.canonical:
        raise ValueError("Require a valid matching historical contract")
    frames = {tf: checked_bars(frame) for tf, frame in frames.items() if tf in settings.signals.timeframes}
    for tf in ("M1", "M5"):
        if tf in frames and (frames[tf].timestamp.diff() < pd.Timedelta(seconds=TIMEFRAME_SECONDS[tf])).any():
            raise ValueError(f"Overlapping {tf} candles")
    for tf in BacktestEngine.required_timeframes:
        if tf not in frames or len(frames[tf]) < 25:
            raise ValueError(f"Insufficient {tf} history")
    clock = frames["M5"].timestamp.iloc[config.warmup_bars:]
    # Exclude indicator warmup from each percentage denominator.
    for tf in BacktestEngine.required_timeframes:
        first = frames[tf].timestamp.iloc[24] + pd.Timedelta(seconds=TIMEFRAME_SECONDS[tf])
        clock = clock[clock >= first]
    if trade_from is not None:
        clock = clock[clock >= pd.Timestamp(trade_from)]
    train, holdout = len(clock) * 3 // 5, len(clock) * 4 // 5
    if not 1 <= forward_folds <= holdout - train or train == 0 or draws <= 0:
        raise ValueError("Insufficient decision bars for the requested validation folds")
    cuts = np.linspace(train, holdout, forward_folds + 1, dtype=int)
    phases = [("train", 0, train)]
    phases.extend((f"forward_{i}", a, b) for i, (a, b) in enumerate(zip(cuts, cuts[1:]), 1))
    phases.append(("holdout", holdout, len(clock)))
    frozen = settings.model_copy(deep=True)
    engine = BacktestEngine(settings=frozen, load_saved_settings=False)
    windows = tuple(windows or ())
    adaptive = replace(config, static_brackets=False)
    stress = stress_config or replace(adaptive, spread_multiplier=config.spread_multiplier * 2,
                                      commission_per_lot=config.commission_per_lot * 1.5,
                                      slippage_points=config.slippage_points * 2, latency_seconds=300)
    if replace(stress, spread_multiplier=adaptive.spread_multiplier, latency_seconds=adaptive.latency_seconds,
               commission_per_lot=adaptive.commission_per_lot, slippage_points=adaptive.slippage_points,
               swap_per_lot_per_day=adaptive.swap_per_lot_per_day) != adaptive:
        raise ValueError("Stress scenario may only vary execution costs and latency")
    arms = {"static": replace(adaptive, static_brackets=True), "adaptive": adaptive, "execution_stress": stress}
    report = {"seed": seed, "draws": draws, "contract": asdict(spec),
              "calendar_windows": [(a.isoformat(), b.isoformat()) for a, b in windows],
              "context_source": getattr(context_at, "archive_digest", "caller-supplied" if context_at else "unavailable"),
              "versions": {"pandas": pd.__version__, "numpy": np.__version__},
              "settings": frozen.model_dump(mode="json", include={"signals", "sessions", "trade_management",
                                                                   "risk", "trading_mode"}),
              "coverage": {},
              "assumptions": {name: asdict(cfg) for name, cfg in arms.items()}, "phases": {}}
    for tf, frame in frames.items():
        digest = sha256(json.dumps(list(frame.columns)).encode())
        digest.update(pd.util.hash_pandas_object(frame, index=False).values)
        report["coverage"][tf] = {**coverage(frame, tf), "sha256": digest.hexdigest()}
    histories = {arm: [] for arm in arms}
    for phase, a, b in phases:
        times = clock.iloc[a:b]
        begin, end = times.iloc[0], times.iloc[-1] + pd.Timedelta(minutes=5)
        outputs = report["phases"][phase] = {"start": begin.isoformat(), "end_exclusive": end.isoformat()}
        for arm, cfg in arms.items():
            result = engine.run(frames, definition, spec, cfg, windows, context_at, trade_from=begin,
                                trade_until=end, prior_observations=histories[arm], dynamic_policy=True)
            histories[arm].extend(result.quantitative_observations())
            closes = pd.DatetimeIndex(times) + pd.Timedelta(minutes=5)
            daily = pd.Series(result.equity_curve[1:], index=closes).groupby(closes.date).last()
            changes = np.diff(np.r_[cfg.initial_balance, daily.values])
            outputs[arm] = {**performance(result), "monte_carlo": monte_carlo(changes, cfg.initial_balance,
                                                                             seed=seed, draws=draws)}
    return report
