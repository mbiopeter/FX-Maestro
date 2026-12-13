"""Read-only MT5 history ingestion with atomic, source-specific replay archives."""

import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
import pandas as pd

from fx_trading_platform.database.repository import TradingRepository
from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS


def checked_bars(frame):
    """Validate source order before replay. Never repair or fill a missing bar."""
    frame = frame.copy()
    required = {"timestamp", "open", "high", "low", "close"}
    if missing := required.difference(frame):
        raise ValueError(f"Missing candle columns: {sorted(missing)}")
    frame["timestamp"] = pd.to_datetime(frame.timestamp, utc=True, errors="raise").astype("datetime64[ns, UTC]")
    times = frame.timestamp
    if times.isna().any() or not times.is_monotonic_increasing or times.duplicated().any():
        raise ValueError("Candle timestamps must be unique and strictly chronological")
    prices = ["open", "high", "low", "close"]
    for key in prices + [k for k in ("spread", "tick_volume", "real_volume") if k in frame]:
        frame[key] = pd.to_numeric(frame[key], errors="raise").astype(float)
        if not np.isfinite(frame[key]).all() or (frame[key] < 0).any():
            raise ValueError(f"Invalid {key}")
    if ((frame[prices] <= 0).any().any() or (frame.low > frame[prices].min(axis=1)).any()
            or (frame.high < frame[prices].max(axis=1)).any()):
        raise ValueError("Invalid OHLC envelope")
    return frame.reset_index(drop=True)


def load_mt5_history(cache_dir, source, symbol, timeframes, start, end, *, reader=None):
    """Load [start, end) in calendar-month chunks. reader is MT5Client.get_rates_range.

    source identifies the broker server/data vintage. Omit reader for offline-only replay.
    """
    start, end = pd.Timestamp(start).tz_convert("UTC"), pd.Timestamp(end).tz_convert("UTC")
    if start >= end or end > pd.Timestamp.now(tz="UTC") or not source or not symbol:
        raise ValueError("Require a past UTC range, source and broker symbol")
    root = Path(cache_dir) / sha256(f"{source}\0{symbol}".encode()).hexdigest()
    result = {}
    for tf in timeframes:
        duration = pd.Timedelta(seconds=TIMEFRAME_SECONDS[tf])
        directory = root / tf
        directory.mkdir(parents=True, exist_ok=True)
        chunks = []
        left = start
        while left < end:
            right = min(end, (left.normalize().replace(day=1) + pd.offsets.MonthBegin()))
            path = directory / f"{left.value}-{right.value}.zip"
            if path.exists():
                with ZipFile(path) as archive, archive.open("bars.csv") as stream:
                    bars = checked_bars(pd.read_csv(stream, converters={key: float for key in ("open", "high", "low", "close")}))
            else:
                if reader is None:
                    raise FileNotFoundError(path)
                raw = reader(symbol, tf, left.to_pydatetime(), right.to_pydatetime())
                bars = checked_bars(raw)
                bars = bars.loc[(bars.timestamp >= left) & (bars.timestamp < right)]
                week = pd.Timedelta(days=7)
                if right - left >= week and (
                    bars.empty or bars.timestamp.iloc[0] - left >= week or right - bars.timestamp.iloc[-1] >= week
                ):
                    raise ValueError(f"Truncated {tf} history in {left} to {right}")
                with NamedTemporaryFile(dir=directory, delete=False) as tmp:
                    temporary = Path(tmp.name)
                try:
                    with ZipFile(temporary, "w", ZIP_DEFLATED) as archive, archive.open("bars.csv", "w") as stream:
                        bars.to_csv(stream, index=False)
                    temporary.replace(path)
                finally:
                    temporary.unlink(missing_ok=True)
            if not bars.timestamp.between(left, right, inclusive="left").all():
                raise ValueError(f"History outside cached range in {path}")
            chunks.append(bars)
            left = right
        frame = pd.concat(chunks, ignore_index=True)
        result[tf] = frame.loc[frame.timestamp + duration <= end].reset_index(drop=True)
    return result


def coverage(frame, timeframe):
    """Report observed gaps, including scheduled market closures."""
    step = pd.Timedelta(seconds=TIMEFRAME_SECONDS[timeframe])
    gaps = frame.timestamp.diff()
    return {"bars": len(frame), "first": str(frame.timestamp.min()), "last": str(frame.timestamp.max()),
            "gaps": int((gaps > step).sum()), "longest_interval": str(gaps.max())}


class ReplayArchive:
    # Use the repository's existing decoder without initializing or migrating a ledger.
    get_config = TradingRepository.get_config

    get_market_data = TradingRepository.get_market_data
    get_financial_archive = TradingRepository.get_financial_archive
    get_economic_events = TradingRepository.get_economic_events

    def __init__(self, path):
        self.uri = path.resolve().as_uri() + "?mode=ro"

    def connection(self):
        conn = sqlite3.connect(self.uri, uri=True)
        conn.row_factory = sqlite3.Row
        return closing(conn)
