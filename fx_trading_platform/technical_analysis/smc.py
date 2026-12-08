"""Smart Money Concepts (SMC): Fair Value Gaps, Order Blocks, and Premium/Discount zones."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from fx_trading_platform.technical_analysis.market_structure import MarketStructureAnalysis


@dataclass(frozen=True)
class FairValueGap:
    kind: str  # "BULLISH_FVG" or "BEARISH_FVG"
    top: float
    bottom: float
    index: int
    filled: bool


@dataclass(frozen=True)
class OrderBlock:
    kind: str  # "BULLISH_OB" or "BEARISH_OB"
    top: float
    bottom: float
    index: int
    mitigated: bool


@dataclass(frozen=True)
class SMCAnalysis:
    bullish_fvgs: list[FairValueGap]
    bearish_fvgs: list[FairValueGap]
    bullish_obs: list[OrderBlock]
    bearish_obs: list[OrderBlock]
    equilibrium_price: float | None
    price_zone: str  # "DISCOUNT", "PREMIUM", "EQUILIBRIUM"
    in_bullish_fvg: bool
    in_bearish_fvg: bool
    in_bullish_ob: bool
    in_bearish_ob: bool


def analyze_smc(
    df: pd.DataFrame,
    structure: MarketStructureAnalysis,
    atr: float,
    lookback: int = 80,
) -> SMCAnalysis:
    """Detect unfilled Fair Value Gaps, unmitigated Order Blocks, and Premium/Discount positioning."""
    if len(df) < 10 or atr <= 0:
        return SMCAnalysis([], [], [], [], None, "EQUILIBRIUM", False, False, False, False)

    win = df.tail(lookback).reset_index(drop=True)
    opens = win["open"].astype(float).to_numpy()
    highs = win["high"].astype(float).to_numpy()
    lows = win["low"].astype(float).to_numpy()
    closes = win["close"].astype(float).to_numpy()

    bull_fvgs: list[FairValueGap] = []
    bear_fvgs: list[FairValueGap] = []
    bull_obs: list[OrderBlock] = []
    bear_obs: list[OrderBlock] = []

    min_gap = atr * 0.15
    for i in range(1, len(win) - 1):
        # Bullish FVG: candle[i-1].high < candle[i+1].low
        if lows[i + 1] - highs[i - 1] >= min_gap:
            bottom = float(highs[i - 1])
            top = float(lows[i + 1])
            filled = any(closes[j] <= bottom for j in range(i + 2, len(win)))
            if not filled:
                bull_fvgs.append(FairValueGap("BULLISH_FVG", top, bottom, i, filled=False))

        # Bearish FVG: candle[i-1].low > candle[i+1].high
        if lows[i - 1] - highs[i + 1] >= min_gap:
            top = float(lows[i - 1])
            bottom = float(highs[i + 1])
            filled = any(closes[j] >= top for j in range(i + 2, len(win)))
            if not filled:
                bear_fvgs.append(FairValueGap("BEARISH_FVG", top, bottom, i, filled=False))

        # Bullish Order Block: last bearish candle before strong bullish impulse breaking previous high
        if closes[i] < opens[i] and closes[i + 1] > highs[i] and (closes[i + 1] - opens[i + 1]) > atr * 0.9:
            mitigated = any(closes[j] < lows[i] for j in range(i + 2, len(win)))
            if not mitigated:
                bull_obs.append(OrderBlock("BULLISH_OB", float(highs[i]), float(lows[i]), i, mitigated=False))

        # Bearish Order Block: last bullish candle before strong bearish impulse
        if closes[i] > opens[i] and closes[i + 1] < lows[i] and (opens[i + 1] - closes[i + 1]) > atr * 0.9:
            mitigated = any(closes[j] > highs[i] for j in range(i + 2, len(win)))
            if not mitigated:
                bear_obs.append(OrderBlock("BEARISH_OB", float(highs[i]), float(lows[i]), i, mitigated=False))

    current_close = float(closes[-1])
    eq = None
    zone_label = "EQUILIBRIUM"
    if structure.dealing_range_high is not None and structure.dealing_range_low is not None:
        dr_high = structure.dealing_range_high
        dr_low = structure.dealing_range_low
        if dr_high > dr_low:
            eq = (dr_high + dr_low) / 2.0
            pos = (current_close - dr_low) / (dr_high - dr_low)
            if pos < 0.45:
                zone_label = "DISCOUNT"
            elif pos > 0.55:
                zone_label = "PREMIUM"

    in_bull_fvg = any(g.bottom <= current_close <= g.top for g in bull_fvgs[-5:])
    in_bear_fvg = any(g.bottom <= current_close <= g.top for g in bear_fvgs[-5:])
    in_bull_ob = any(ob.bottom <= current_close <= ob.top for ob in bull_obs[-5:])
    in_bear_ob = any(ob.bottom <= current_close <= ob.top for ob in bear_obs[-5:])

    return SMCAnalysis(
        bullish_fvgs=bull_fvgs[-5:],
        bearish_fvgs=bear_fvgs[-5:],
        bullish_obs=bull_obs[-5:],
        bearish_obs=bear_obs[-5:],
        equilibrium_price=eq,
        price_zone=zone_label,
        in_bullish_fvg=in_bull_fvg,
        in_bearish_fvg=in_bear_fvg,
        in_bullish_ob=in_bull_ob,
        in_bearish_ob=in_bear_ob,
    )
