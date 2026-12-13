"""History-only entry point for the existing --backtest command."""

from datetime import datetime, timezone

import pandas as pd

from fx_trading_platform.backtesting.backtest_engine import BacktestConfig, BacktestEngine
from fx_trading_platform.backtesting.history import ReplayArchive, load_mt5_history
from fx_trading_platform.backtesting.inputs import recent_frames, recorded_context
from fx_trading_platform.backtesting.validation import validate_history
from fx_trading_platform.mt5 import MT5Client, SymbolMapper
from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS


def run_cli(settings, symbol, start=None, end=None, cache_dir=None):
    if bool(start) != bool(end):
        raise ValueError("Specify both --history-start and --history-end")
    archive = ReplayArchive(settings.resolved_db_path) if settings.resolved_db_path.is_file() else None
    engine = BacktestEngine(settings=settings, repository=archive, load_saved_settings=False)
    frozen = engine._settings_snapshot()
    client = MT5Client(settings.mt5)
    try:
        if not client.connect():
            raise ValueError("Cannot connect to MT5 history")
        mapper = SymbolMapper(client)
        mapper.discover(include_exotics=settings.enable_exotic_pairs, select_symbols=False)
        mapped = mapper.get(symbol)
        if mapped is None:
            raise ValueError(f"Symbol {symbol} unavailable on connected broker")
        if start:
            begin = pd.to_datetime(start, utc=True)
            until = pd.to_datetime(end, utc=True)
            if begin >= until:
                raise ValueError("History end must follow the start")
            account = client.get_account_info()
            if account is None or not account.server:
                raise ValueError("Cannot identify the history source")
            frames = {}
            for tf in frozen.signals.timeframes:
                # Extend each series just enough to initialize its production indicators.
                warmup = pd.Timedelta(seconds=TIMEFRAME_SECONDS[tf] * 400)
                frames.update(load_mt5_history(cache_dir or settings.resolved_backtests_dir / "history",
                                               account.server, mapped.broker_symbol, [tf], begin - warmup,
                                               until, reader=client.get_rates_range))
        else:
            frames = recent_frames(mapped, frozen, client, archive, datetime.now(timezone.utc))
    finally:
        client.disconnect()
    windows, context = recorded_context(mapped, frozen, archive, frames)
    if start:
        report = validate_history(frames, mapped.definition, mapped.spec, frozen, context_at=context,
                                  windows=windows, trade_from=begin)
        report["source"] = {"provider": "MT5", "server": account.server, "symbol": mapped.broker_symbol}
        return report
    report = BacktestEngine(settings=frozen, load_saved_settings=False).walk_forward(
        frames, mapped.definition, mapped.spec, BacktestConfig.operational(frozen), windows, context)
    return {"symbol": symbol, "missing_timeframes": report.missing_timeframes,
            "historical_context": "Archived calendar windows, price and spread data",
            "train": vars(report.train_metrics), "validation": vars(report.validation_metrics),
            "test": vars(report.test_metrics)}
