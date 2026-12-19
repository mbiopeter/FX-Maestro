"""Read-only coverage and point-in-time technical rule replay. No orders or simulated returns."""
import argparse
from collections import Counter
from contextlib import closing
from datetime import timedelta
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import pandas as pd

from fx_trading_platform.config.instruments import get_instrument_definition
from fx_trading_platform.config.strategy_rules import StrategyRules
from fx_trading_platform.currency_strength.relative_momentum import market_strength
from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS
from fx_trading_platform.strategies import ALL_STRATEGIES
from fx_trading_platform.strategies.market import StrategyContext
from fx_trading_platform.technical_analysis import MultiTimeframeAnalyzer


def audit(path, at):
    if at.tzinfo is None:
        raise ValueError("Supply a timezone-aware replay timestamp")
    frames, mapped = {}, {}
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("BEGIN")
        coverage = conn.execute("""SELECT timeframe,count(distinct symbol),count(*),min(timestamp),max(timestamp)
                                   FROM market_data GROUP BY timeframe""").fetchall()
        for (symbol,) in conn.execute("SELECT DISTINCT symbol FROM market_data"):
            definition = get_instrument_definition(symbol)
            if not definition:
                continue
            stack = {}
            for tf, *_ in coverage:
                if tf not in TIMEFRAME_SECONDS:
                    continue
                interval = timedelta(seconds=TIMEFRAME_SECONDS[tf])
                cutoff = (at - interval).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
                df = pd.read_sql_query("""SELECT timestamp,open,high,low,close,tick_volume,spread,real_volume
                    FROM market_data WHERE symbol=? AND timeframe=? AND timestamp<=?
                    ORDER BY timestamp DESC LIMIT 300""", conn, params=(symbol, tf, cutoff))
                if len(df) < 30:
                    continue
                df["timestamp"] = pd.to_datetime(df.timestamp, utc=True)
                if interval <= at - df.timestamp.iloc[0] < interval * 2:
                    stack[tf] = df.iloc[::-1].reset_index(drop=True)
            if {"H1", "M15", "M5"} <= stack.keys():
                frames[symbol] = stack
                mapped[symbol] = SimpleNamespace(definition=definition)
    relative = market_strength(mapped, frames, at, StrategyRules())
    analyzer = MultiTimeframeAnalyzer()
    results = {rule.name: Counter() for rule in ALL_STRATEGIES}
    for symbol, data in frames.items():
        mtf = analyzer.analyze_all(symbol, data)
        context = StrategyContext(at, relative.get(symbol, {}))
        for rule in ALL_STRATEGIES:
            signal = rule().evaluate(mtf, data["M5"].close.iloc[-1], context)
            results[rule.name][signal.direction] += 1
    return dict(coverage=coverage, as_of=at.isoformat(), synchronized_symbols=len(frames),
                technical_only=results, validated_for_live=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("at", type=pd.Timestamp)
    args = parser.parse_args()
    print(json.dumps(audit(args.ledger, args.at), indent=2))
