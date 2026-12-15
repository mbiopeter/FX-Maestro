"""Closed-candle measurements shared by the strategy rules."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from math import sqrt

import numpy as np
import pandas as pd

from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS


@dataclass(frozen=True)
class StrategyContext:
    as_of: datetime
    relative_strength: dict = field(default_factory=dict)


def atr(frame: pd.DataFrame, period: int = 14) -> pd.Series:
    previous = frame.close.shift()
    tr = pd.concat((frame.high - frame.low, (frame.high - previous).abs(), (frame.low - previous).abs()), axis=1).max(axis=1)
    return tr.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()


def rsi(close: pd.Series) -> pd.Series:
    delta = close.diff()
    gains = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    losses = (-delta).clip(lower=0).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    return (100 * gains / (gains + losses)).where(gains + losses > 0, 50)


def ema(close, period):
    return close.ewm(span=period, adjust=False, min_periods=period).mean()


def pivots(frame, width):
    """Return positional indices whose entire right confirmation window has closed."""
    high, low = frame.high.to_numpy(), frame.low.to_numpy()
    peaks, troughs = [], []
    for i in range(width, len(frame) - width):
        j, k = i - width, i + width + 1
        if high[i] > max(high[j:i]) and high[i] > max(high[i + 1:k]):
            peaks.append((i, float(high[i])))
        if low[i] < min(low[j:i]) and low[i] < min(low[i + 1:k]):
            troughs.append((i, float(low[i])))
    return peaks, troughs


def closed_frame(mtf, timeframe, now, minimum=25):
    frame = mtf.closed_candles.get(timeframe)
    if frame is None or len(frame) < minimum or "timestamp" not in frame:
        return None
    interval = timedelta(seconds=TIMEFRAME_SECONDS[timeframe])
    timestamps = pd.to_datetime(frame.timestamp, utc=True)
    if not timestamps.is_monotonic_increasing or timestamps.duplicated().any():
        return None
    frame = frame.loc[timestamps + interval <= now]
    if len(frame) < minimum or now - frame.timestamp.iloc[-1] >= interval * 2:
        return None
    if not np.isfinite(frame[["open", "high", "low", "close"]].to_numpy()).all() or frame.low.min() <= 0:
        return None
    return frame


def confirmation(frame, side):
    last, prior = frame.iloc[-1], frame.iloc[-2]
    level = prior.high if side > 0 else prior.low
    return side * (last.close - last.open) > 0 and side * (last.close - level) > 0


def extremes(frame, side):
    return (frame.high, frame.low) if side > 0 else (frame.low, frame.high)


def normalized_return(close, horizon, offset=0):
    stop = len(close) - offset
    values = close.iloc[max(0, stop - horizon - 1):stop].to_numpy(dtype=float)
    if len(values) != horizon + 1 or not np.isfinite(values).all() or (values <= 0).any():
        return None
    changes = np.diff(np.log(values))
    volatility = changes.std(ddof=1)
    if volatility <= 1e-10:
        return None
    return float(np.tanh(changes.sum() / (volatility * sqrt(horizon)) / 2))


def momentum_scores(close, horizons):
    scores = [normalized_return(close, horizon) for horizon in horizons]
    return scores if all(score is not None for score in scores) else None
