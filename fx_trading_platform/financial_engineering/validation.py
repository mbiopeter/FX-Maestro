"""Read-only benchmark for the cached broker history and advisory director."""

import argparse
import json
import sqlite3
from dataclasses import asdict
from pathlib import Path
from statistics import median
from time import perf_counter
from typing import Any

import pandas as pd

from fx_trading_platform.backtesting import BacktestEngine
from fx_trading_platform.config import AppSettings
from fx_trading_platform.financial_engineering.director import FinancialEngineerIntelligenceDirector
from fx_trading_platform.mt5 import MT5Client, SymbolMapper
from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS


def validate_cache(database: Path, symbols: list[str], settings: AppSettings) -> list[dict[str, Any]]:
    """Read candles and live contract specifications without sending orders or changing the ledger."""
    client = MT5Client(settings.mt5)
    if not client.connect():
        raise RuntimeError("Connect a local MT5 terminal to obtain current broker contract specifications.")
    try:
        mapper = SymbolMapper(client)
        mapper.discover(include_exotics=settings.enable_exotic_pairs, select_symbols=False)
        specs = {symbol: mapper.get(symbol) for symbol in symbols}
    finally:
        client.disconnect()

    reports = []
    with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as conn:
        for symbol in symbols:
            mapping = specs[symbol]
            if mapping is None:
                raise ValueError(f"Broker specification unavailable for {symbol}")
            frame = pd.read_sql_query(
                """SELECT timeframe, timestamp, open, high, low, close, tick_volume, spread, real_volume
                   FROM market_data WHERE symbol = ? ORDER BY timestamp""", conn, params=(symbol,),
            )
            now = pd.Timestamp.now(tz="UTC")
            frames = {}
            for tf, group in frame.groupby("timeframe"):
                if tf in TIMEFRAME_SECONDS:
                    timestamps = pd.to_datetime(group.timestamp, utc=True)
                    frames[tf] = group.loc[timestamps + pd.Timedelta(seconds=TIMEFRAME_SECONDS[tf]) <= now].drop(columns=["timeframe"])
            start = perf_counter()
            plain = BacktestEngine(settings=settings, load_saved_settings=False).run(frames, mapping.definition, mapping.spec)
            plain_seconds = perf_counter() - start
            timing: list[float] = []
            original = FinancialEngineerIntelligenceDirector.evaluate

            class TimedDirector(FinancialEngineerIntelligenceDirector):
                def evaluate(self, *args, **kwargs):
                    started = perf_counter()
                    result = original(self, *args, **kwargs)
                    timing.append((perf_counter() - started) * 1000)
                    return result

            # Time inference separately on the same inputs the replay path passes to its director.
            from unittest.mock import patch

            start = perf_counter()
            with patch("fx_trading_platform.backtesting.backtest_engine.FinancialEngineerIntelligenceDirector", TimedDirector):
                observed = BacktestEngine(settings=settings, load_saved_settings=False).run(
                    frames, mapping.definition, mapping.spec, analysis_observer=lambda report: None,
                )
            instrument_seconds = perf_counter() - start
            if plain.metrics != observed.metrics or plain.trades != observed.trades:
                raise RuntimeError(f"Advisory observation changed replay outcomes for {symbol}")

            walk = BacktestEngine(settings=settings, load_saved_settings=False).walk_forward(frames, mapping.definition, mapping.spec)
            rows = observed.quantitative_observations()
            calibration = FinancialEngineerIntelligenceDirector().quantitative.calibrate(rows, now.to_pydatetime(), "BACKTEST")
            m5 = frames.get("M5")
            windows = {name: getattr(walk, f"{name}_metrics") for name in ("train", "validation", "test")}
            reports.append({
                "symbol": symbol, "closed_m5_bars": len(m5) if m5 is not None else 0,
                "as_of": now.isoformat(),
                "m5_start": m5.timestamp.min() if m5 is not None else None,
                "m5_end": m5.timestamp.max() if m5 is not None else None,
                "missing_timeframes": list(walk.missing_timeframes),
                "decisions_observed": len(timing),
                "director_median_ms": median(timing) if timing else None,
                "director_p95_ms": sorted(timing)[int((len(timing) - 1) * 0.95)] if timing else None,
                "replay_seconds": plain_seconds, "instrumented_replay_seconds": instrument_seconds,
                "unchanged_replay_outcomes": True,
                "research_rows": len(rows),
                "calibration": asdict(calibration) if calibration else None,
                "walk_forward": {
                    name: {"trades": result.total_trades, "net_profit": result.net_profit,
                           "expectancy": result.expectancy, "max_drawdown_pct": result.max_drawdown_pct}
                    for name, result in windows.items()
                },
            })
    return reports


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="SQLite market-data cache")
    parser.add_argument("symbols", nargs="+", help="Canonical instruments, such as EURUSD XAUUSD")
    args = parser.parse_args()
    print(json.dumps(validate_cache(args.database, args.symbols, AppSettings()), default=str, indent=2))


if __name__ == "__main__":
    main()
