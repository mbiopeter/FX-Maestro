"""Vectorized technical indicators: EMA, SMA, ADX, RSI, MACD, ATR, Bollinger Bands, and trend metrics."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


def heikin_ashi(df: pd.DataFrame) -> pd.DataFrame:
    close = (df.open + df.high + df.low + df.close) / 4
    current_open = float((df.open.iloc[0] + df.close.iloc[0]) / 2)
    opens = []
    for price in close:
        opens.append(current_open)
        current_open = (current_open + price) / 2
    candles = pd.DataFrame({"open": opens, "close": close}, index=df.index)
    candles["high"] = pd.concat([df.high, candles.open, close], axis=1).max(axis=1)
    candles["low"] = pd.concat([df.low, candles.open, close], axis=1).min(axis=1)
    return candles[["open", "high", "low", "close"]]


@dataclass(frozen=True)
class IndicatorSnapshot:
    close: float
    ema_20: float
    ema_50: float
    ema_100: float
    ema_200: float
    sma_20: float
    sma_50: float
    rsi_14: float
    adx_14: float
    plus_di_14: float
    minus_di_14: float
    macd: float
    macd_signal: float
    macd_hist: float
    atr_14: float
    atr_baseline: float
    atr_ratio: float
    bb_upper: float
    bb_middle: float
    bb_lower: float
    bb_width_pct: float
    ema_20_slope: float
    ema_50_slope: float
    trend_direction: str   # BULLISH, BEARISH, NEUTRAL
    trend_strength: float  # 0.0 to 1.0


def compute_indicator_series(df: pd.DataFrame) -> pd.DataFrame:
    """Attach full indicator columns to an OHLCV DataFrame without mutating input."""
    out = df.copy()
    close = out["close"].astype(float)
    high = out["high"].astype(float)
    low = out["low"].astype(float)

    for period in (20, 50, 100, 200):
        out[f"ema_{period}"] = close.ewm(span=period, adjust=False).mean()

    out["sma_20"] = close.rolling(window=20, min_periods=1).mean()
    out["sma_50"] = close.rolling(window=50, min_periods=1).mean()

    # RSI (Wilder's EMA smoothing)
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    out["rsi_14"] = (100.0 - (100.0 / (1.0 + rs))).fillna(50.0)

    # MACD (12, 26, 9)
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    out["macd"] = ema12 - ema26
    out["macd_signal"] = out["macd"].ewm(span=9, adjust=False).mean()
    out["macd_hist"] = out["macd"] - out["macd_signal"]

    # True Range & ATR(14)
    prev_close = close.shift(1)
    tr = pd.concat(
        [
            (high - low).abs(),
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    out["atr_14"] = tr.ewm(alpha=1.0 / 14.0, min_periods=1, adjust=False).mean()
    out["atr_baseline"] = out["atr_14"].rolling(window=50, min_periods=1).mean()

    # ADX(14), +DI, -DI
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
    atr_safe = out["atr_14"].replace(0.0, np.nan)
    plus_di = 100.0 * pd.Series(plus_dm, index=out.index).ewm(alpha=1.0 / 14.0, adjust=False).mean() / atr_safe
    minus_di = 100.0 * pd.Series(minus_dm, index=out.index).ewm(alpha=1.0 / 14.0, adjust=False).mean() / atr_safe
    dx = (100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0.0, np.nan)).fillna(0.0)
    out["plus_di_14"] = plus_di.fillna(0.0)
    out["minus_di_14"] = minus_di.fillna(0.0)
    out["adx_14"] = dx.ewm(alpha=1.0 / 14.0, adjust=False).mean().fillna(0.0)

    # Bollinger Bands (20, 2)
    std20 = close.rolling(window=20, min_periods=1).std().fillna(0.0)
    out["bb_middle"] = out["sma_20"]
    out["bb_upper"] = out["bb_middle"] + 2.0 * std20
    out["bb_lower"] = out["bb_middle"] - 2.0 * std20
    out["bb_width_pct"] = ((out["bb_upper"] - out["bb_lower"]) / out["bb_middle"].replace(0.0, np.nan) * 100.0).fillna(0.0)

    return out


def compute_indicators(df: pd.DataFrame) -> IndicatorSnapshot:
    """Compute latest indicator snapshot from an OHLCV DataFrame."""
    if df.empty:
        raise ValueError("Cannot compute indicators on empty DataFrame.")

    series_df = compute_indicator_series(df)
    last = series_df.iloc[-1]
    atr = float(last["atr_14"]) or 1e-9
    atr_base = float(last["atr_baseline"]) or atr
    atr_ratio = atr / atr_base if atr_base > 0 else 1.0

    # Normalized 5-bar MA slope in ATR units
    lookback = min(5, len(series_df) - 1)
    ema20_slope = (
        float(series_df["ema_20"].iloc[-1] - series_df["ema_20"].iloc[-1 - lookback]) / (atr * max(1, lookback))
        if lookback > 0
        else 0.0
    )
    ema50_slope = (
        float(series_df["ema_50"].iloc[-1] - series_df["ema_50"].iloc[-1 - lookback]) / (atr * max(1, lookback))
        if lookback > 0
        else 0.0
    )

    close = float(last["close"])
    e20 = float(last["ema_20"])
    e50 = float(last["ema_50"])
    e100 = float(last["ema_100"])
    e200 = float(last["ema_200"])
    adx = float(last["adx_14"])
    plus_di = float(last["plus_di_14"])
    minus_di = float(last["minus_di_14"])
    macd_hist = float(last["macd_hist"])

    bull_points = (
        (1 if close > e20 else 0)
        + (1 if e20 > e50 else 0)
        + (1 if e50 > e100 else 0)
        + (1 if e100 > e200 else 0)
        + (1 if ema20_slope > 0.02 else 0)
        + (1 if plus_di > minus_di else 0)
        + (1 if macd_hist > 0 else 0)
    )
    bear_points = (
        (1 if close < e20 else 0)
        + (1 if e20 < e50 else 0)
        + (1 if e50 < e100 else 0)
        + (1 if e100 < e200 else 0)
        + (1 if ema20_slope < -0.02 else 0)
        + (1 if minus_di > plus_di else 0)
        + (1 if macd_hist < 0 else 0)
    )

    if bull_points >= 5 and ema20_slope >= -0.02:
        direction = "BULLISH"
        strength = min(1.0, (bull_points / 7.0) * (0.6 + min(adx, 40.0) / 100.0))
    elif bear_points >= 5 and ema20_slope <= 0.02:
        direction = "BEARISH"
        strength = min(1.0, (bear_points / 7.0) * (0.6 + min(adx, 40.0) / 100.0))
    elif bull_points > bear_points + 1 and adx >= 18.0:
        direction = "BULLISH"
        strength = min(0.75, bull_points / 9.0)
    elif bear_points > bull_points + 1 and adx >= 18.0:
        direction = "BEARISH"
        strength = min(0.75, bear_points / 9.0)
    else:
        direction = "NEUTRAL"
        strength = max(0.1, min(0.45, adx / 60.0))

    return IndicatorSnapshot(
        close=close,
        ema_20=e20,
        ema_50=e50,
        ema_100=e100,
        ema_200=e200,
        sma_20=float(last["sma_20"]),
        sma_50=float(last["sma_50"]),
        rsi_14=float(last["rsi_14"]),
        adx_14=adx,
        plus_di_14=plus_di,
        minus_di_14=minus_di,
        macd=float(last["macd"]),
        macd_signal=float(last["macd_signal"]),
        macd_hist=macd_hist,
        atr_14=atr,
        atr_baseline=atr_base,
        atr_ratio=atr_ratio,
        bb_upper=float(last["bb_upper"]),
        bb_middle=float(last["bb_middle"]),
        bb_lower=float(last["bb_lower"]),
        bb_width_pct=float(last["bb_width_pct"]),
        ema_20_slope=ema20_slope,
        ema_50_slope=ema50_slope,
        trend_direction=direction,
        trend_strength=round(strength, 3),
    )
