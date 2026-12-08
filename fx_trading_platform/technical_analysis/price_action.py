"""Rule-based candlestick and price-action pattern detection."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class PriceActionSignals:
    bullish_engulfing: bool
    bearish_engulfing: bool
    bullish_pin_bar: bool
    bearish_pin_bar: bool
    bullish_rejection: bool
    bearish_rejection: bool
    inside_bar: bool
    bullish_breakout: bool
    bearish_breakout: bool
    bullish_momentum: bool
    bearish_momentum: bool
    failed_bull_breakout: bool
    failed_bear_breakout: bool
    bias: str  # BULLISH, BEARISH, NEUTRAL


def detect_price_action(df: pd.DataFrame, atr: float | None = None) -> PriceActionSignals:
    """Detect explicit candlestick and breakout price-action patterns on the latest closed bars."""
    if len(df) < 5:
        return PriceActionSignals(
            False, False, False, False, False, False, False, False, False, False, False, False, False, "NEUTRAL"
        )

    c = df.iloc[-1]
    p = df.iloc[-2]
    pp = df.iloc[-3]

    c_open, c_high, c_low, c_close = float(c["open"]), float(c["high"]), float(c["low"]), float(c["close"])
    p_open, p_high, p_low, p_close = float(p["open"]), float(p["high"]), float(p["low"]), float(p["close"])

    c_range = max(c_high - c_low, 1e-9)
    c_body = abs(c_close - c_open)
    p_body = abs(p_close - p_open)
    upper_wick = c_high - max(c_open, c_close)
    lower_wick = min(c_open, c_close) - c_low

    eff_atr = atr if (atr and atr > 0) else float((df["high"] - df["low"]).tail(14).mean() or c_range)

    # Engulfing
    bullish_engulfing = (
        p_close < p_open
        and c_close > c_open
        and c_open <= p_close + eff_atr * 0.05
        and c_close >= p_open
        and c_body > p_body * 1.05
    )
    bearish_engulfing = (
        p_close > p_open
        and c_close < c_open
        and c_open >= p_close - eff_atr * 0.05
        and c_close <= p_open
        and c_body > p_body * 1.05
    )

    # Pin bars (wick >= 2x body and >= 55% of total candle range)
    bullish_pin_bar = lower_wick >= max(c_body * 2.0, c_range * 0.55) and upper_wick <= c_range * 0.25
    bearish_pin_bar = upper_wick >= max(c_body * 2.0, c_range * 0.55) and lower_wick <= c_range * 0.25

    # Rejection candles (close in upper/lower 35% after probing opposite extreme)
    bullish_rejection = bullish_pin_bar or (lower_wick >= c_range * 0.45 and c_close > c_open and (c_close - c_low) / c_range >= 0.65)
    bearish_rejection = bearish_pin_bar or (upper_wick >= c_range * 0.45 and c_close < c_open and (c_high - c_close) / c_range >= 0.65)

    # Inside bar
    inside_bar = c_high <= p_high and c_low >= p_low

    # Breakout & Momentum candles against prior 20-bar range
    lookback = df.iloc[max(0, len(df) - 21) : -1]
    range_high = float(lookback["high"].max())
    range_low = float(lookback["low"].min())

    bullish_breakout = c_close > range_high and c_body >= eff_atr * 0.6
    bearish_breakout = c_close < range_low and c_body >= eff_atr * 0.6

    bullish_momentum = c_close > c_open and c_body >= eff_atr * 1.1 and (c_body / c_range) >= 0.65
    bearish_momentum = c_close < c_open and c_body >= eff_atr * 1.1 and (c_body / c_range) >= 0.65

    # Failed breakout (previous or current bar wicked beyond range extreme, then closed back inside)
    prior_window = df.iloc[max(0, len(df) - 22) : -2]
    if not prior_window.empty:
        prev_high = float(prior_window["high"].max())
        prev_low = float(prior_window["low"].min())
        failed_bull_breakout = (p_close > prev_high or c_high > prev_high) and c_close < prev_high and c_close < c_open
        failed_bear_breakout = (p_close < prev_low or c_low < prev_low) and c_close > prev_low and c_close > c_open
    else:
        failed_bull_breakout = False
        failed_bear_breakout = False

    bull_score = sum([bullish_engulfing, bullish_pin_bar, bullish_rejection, bullish_breakout, bullish_momentum, failed_bear_breakout])
    bear_score = sum([bearish_engulfing, bearish_pin_bar, bearish_rejection, bearish_breakout, bearish_momentum, failed_bull_breakout])

    if bull_score > bear_score:
        bias = "BULLISH"
    elif bear_score > bull_score:
        bias = "BEARISH"
    else:
        bias = "NEUTRAL"

    return PriceActionSignals(
        bullish_engulfing=bullish_engulfing,
        bearish_engulfing=bearish_engulfing,
        bullish_pin_bar=bullish_pin_bar,
        bearish_pin_bar=bearish_pin_bar,
        bullish_rejection=bullish_rejection,
        bearish_rejection=bearish_rejection,
        inside_bar=inside_bar,
        bullish_breakout=bullish_breakout,
        bearish_breakout=bearish_breakout,
        bullish_momentum=bullish_momentum,
        bearish_momentum=bearish_momentum,
        failed_bull_breakout=failed_bull_breakout,
        failed_bear_breakout=failed_bear_breakout,
        bias=bias,
    )
