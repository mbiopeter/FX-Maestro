"""Liquidity analysis: equal highs/lows, BSL/SSL pools, sweeps, and targets."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from fx_trading_platform.technical_analysis.market_structure import SwingPoint


@dataclass(frozen=True)
class LiquidityLevel:
    price: float
    kind: str  # "BSL" (buy-side above highs) or "SSL" (sell-side below lows)
    touches: int
    is_equal_pool: bool


@dataclass(frozen=True)
class LiquiditySweep:
    direction: str  # "BULLISH_SWEEP" (swept SSL and reclaimed) or "BEARISH_SWEEP" (swept BSL and rejected)
    swept_level: float
    extreme_price: float
    bar_index: int


@dataclass(frozen=True)
class LiquidityAnalysis:
    bsl_levels: list[LiquidityLevel]
    ssl_levels: list[LiquidityLevel]
    recent_sweep: LiquiditySweep | None
    nearest_bsl_target: float | None
    nearest_ssl_target: float | None


def analyze_liquidity(
    df: pd.DataFrame,
    swings: list[SwingPoint],
    atr: float,
) -> LiquidityAnalysis:
    """Identify equal-high/low pools, recent liquidity sweeps, and target pools."""
    if df.empty or atr <= 0:
        return LiquidityAnalysis([], [], None, None, None)

    tol = atr * 0.25
    highs = [s.price for s in swings if s.kind == "HIGH"]
    lows = [s.price for s in swings if s.kind == "LOW"]

    bsl_levels = _cluster_levels(highs, tol, "BSL")
    ssl_levels = _cluster_levels(lows, tol, "SSL")

    current_price = float(df["close"].iloc[-1])
    recent_sweep: LiquiditySweep | None = None

    # Check last 3 closed candles for sweep-and-reclaim patterns
    recent = df.tail(3)
    for offset in range(len(recent) - 1, -1, -1):
        bar = recent.iloc[offset]
        b_high = float(bar["high"])
        b_low = float(bar["low"])
        b_close = float(bar["close"])
        bar_idx = len(df) - len(recent) + offset

        for lvl in reversed(ssl_levels):
            if b_low < lvl.price and b_close > lvl.price:
                recent_sweep = LiquiditySweep(
                    direction="BULLISH_SWEEP",
                    swept_level=lvl.price,
                    extreme_price=b_low,
                    bar_index=bar_idx,
                )
                break
        if recent_sweep:
            break

        for lvl in reversed(bsl_levels):
            if b_high > lvl.price and b_close < lvl.price:
                recent_sweep = LiquiditySweep(
                    direction="BEARISH_SWEEP",
                    swept_level=lvl.price,
                    extreme_price=b_high,
                    bar_index=bar_idx,
                )
                break
        if recent_sweep:
            break

    above = sorted([lvl.price for lvl in bsl_levels if lvl.price > current_price])
    below = sorted([lvl.price for lvl in ssl_levels if lvl.price < current_price], reverse=True)

    return LiquidityAnalysis(
        bsl_levels=bsl_levels[-5:],
        ssl_levels=ssl_levels[-5:],
        recent_sweep=recent_sweep,
        nearest_bsl_target=above[0] if above else None,
        nearest_ssl_target=below[0] if below else None,
    )


def _cluster_levels(prices: list[float], tolerance: float, kind: str) -> list[LiquidityLevel]:
    levels: list[LiquidityLevel] = []
    for price in prices:
        matched = False
        for idx, existing in enumerate(levels):
            if abs(existing.price - price) <= tolerance:
                avg_p = (existing.price * existing.touches + price) / (existing.touches + 1)
                levels[idx] = LiquidityLevel(
                    price=avg_p,
                    kind=kind,
                    touches=existing.touches + 1,
                    is_equal_pool=True,
                )
                matched = True
                break
        if not matched:
            levels.append(LiquidityLevel(price=price, kind=kind, touches=1, is_equal_pool=False))
    return levels
