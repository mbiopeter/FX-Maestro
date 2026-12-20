"""Forensic quote paths, including historical rejected quotes. Never produce trades."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from fx_trading_platform.backtesting.entry_audit import read_ticks
from fx_trading_platform.backtesting.eligibility import tick_problem


def trace(row, ticks):
    at = pd.Timestamp(row["at"])
    issue = tick_problem(ticks, at)
    if issue not in (None, "zero_opening_spread", "zero_path_spread"):
        raise ValueError(issue)
    stamp, bid, ask = ticks.T
    start = at.timestamp()*1000
    if stamp[-1] < start+14340000 or np.diff(stamp).max(initial=0) > 300000:
        raise ValueError("Incomplete path")
    side = 1 if row["side"] == "BUY" else -1
    quotes = bid if side == 1 else ask
    entry = row["baseline"]["entry"]
    risk = row["baseline"]["risk_price"]
    stop = row["stop"]
    target = row["target"]
    stopped = np.flatnonzero(side*(quotes-stop) <= 0)
    if not len(stopped) or stamp[stopped[0]] != row["baseline"]["exit_ms"]:
        raise ValueError("Historical stop not reproduced")
    hit = int(stopped[0])
    hits = np.flatnonzero(side*(quotes-target) >= 0)
    if len(hits) and hits[0] <= hit:
        raise ValueError("Target before historical stop")
    target_index = int(hits[0]) if len(hits) else None
    minutes = (stamp-start)/60000
    moves = side*(quotes-entry)/risk
    atr = row["evidence"]["entry_atr"]
    level = row["evidence"].get("reclaim")
    result = dict(at=row["at"], symbol=row["symbol"], strategy=row["strategy"], side=row["side"],
                  quote=issue or "positive", minutes_stop=float(minutes[hit]),
                  minutes_target=float(minutes[target_index]) if target_index is not None else None,
                  depth_atr=abs(entry-stop)/atr, pre_mfe=float(moves[:hit+1].max()),
                  mae=float(moves.min()), mfe=float(moves.max()), end=float(moves[-1]),
                  mae_to_target=float(moves[:target_index+1].min()) if target_index is not None else None)
    if level is None:
        return result
    blocks = pd.Series(bid).groupby((minutes//5).astype(int)).ohlc()
    blocks = blocks.loc[blocks.index < 48]
    close = side*(blocks.close-level)
    low, high = (blocks.low, blocks.high) if side == 1 else (blocks.high, blocks.low)
    adverse = side*(low-level)
    favorable = side*(high-level)
    previous_high = favorable.rolling(3).max().shift()
    previous_low = adverse.rolling(3).min().shift()
    # Events are timestamped at bar close. No event can retroactively justify the entry.
    ends = (blocks.index+1)*5
    after = ends > minutes[hit]

    def first(mask):
        indices = ends[after & mask]
        return int(indices[0]) if len(indices) else None

    result.update(
        atr=atr, median_range_atr=float((blocks.high-blocks.low).median()/atr),
        inside_closes=int((close <= 0).sum()),
        wick_reclaims=int(((adverse < 0) & (close > 0)).sum()),
        reclaim_min=first(close > 0), break_min=first(close > previous_high),
        adverse_break_min=first(close < previous_low),
        stop_bar_reclaimed=bool(close.iloc[min(int(minutes[hit]//5), len(close)-1)] > 0))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("ticks", type=Path)
    args = parser.parse_args()
    for row in map(json.loads, args.archive.read_text().splitlines()):
        if (row.get("baseline") or {}).get("exit_kind") == "protective":
            print(json.dumps(trace(row, read_ticks(args.ticks, row))))
