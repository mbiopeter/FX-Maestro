"""Supply and demand zone detection with displacement, freshness, and invalidation tracking."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class Zone:
    kind: str  # "DEMAND" or "SUPPLY"
    top: float
    bottom: float
    origin_index: int
    displacement_atr: float
    touches: int
    fresh: bool
    invalidated: bool
    strength: float  # 0.0 to 1.0


@dataclass(frozen=True)
class SupplyDemandAnalysis:
    demand_zones: list[Zone]
    supply_zones: list[Zone]
    nearest_demand: Zone | None
    nearest_supply: Zone | None
    in_demand_zone: bool
    in_supply_zone: bool


def analyze_supply_demand(df: pd.DataFrame, atr: float, lookback: int = 120) -> SupplyDemandAnalysis:
    """Detect valid supply/demand zones created by strong displacement moves."""
    if len(df) < 10 or atr <= 0:
        return SupplyDemandAnalysis([], [], None, None, False, False)

    window = df.tail(lookback).reset_index(drop=True)
    opens = window["open"].astype(float).to_numpy()
    highs = window["high"].astype(float).to_numpy()
    lows = window["low"].astype(float).to_numpy()
    closes = window["close"].astype(float).to_numpy()

    demand_zones: list[Zone] = []
    supply_zones: list[Zone] = []

    for i in range(1, len(window) - 2):
        base_body = abs(closes[i] - opens[i])
        disp_1 = closes[i + 1] - opens[i + 1]
        disp_2 = closes[i + 2] - opens[i + 2]

        # Demand zone: small base candle followed by strong bullish displacement (>= 1.5 ATR)
        if disp_1 > atr * 1.2 or (disp_1 + disp_2) > atr * 1.8:
            if closes[i + 1] > highs[i]:
                bottom = float(lows[i])
                top = float(max(opens[i], closes[i]) if base_body < atr * 0.8 else highs[i])
                if top > bottom:
                    zone = _evaluate_zone("DEMAND", top, bottom, i, (disp_1 + max(0.0, disp_2)) / atr, highs, lows, closes)
                    if not zone.invalidated:
                        demand_zones.append(zone)

        # Supply zone: small base candle followed by strong bearish displacement
        if (-disp_1) > atr * 1.2 or (-(disp_1 + disp_2)) > atr * 1.8:
            if closes[i + 1] < lows[i]:
                top = float(highs[i])
                bottom = float(min(opens[i], closes[i]) if base_body < atr * 0.8 else lows[i])
                if top > bottom:
                    zone = _evaluate_zone("SUPPLY", top, bottom, i, (abs(disp_1) + max(0.0, -disp_2)) / atr, highs, lows, closes)
                    if not zone.invalidated:
                        supply_zones.append(zone)

    current_close = float(closes[-1])
    valid_demand = sorted([z for z in demand_zones if z.top <= current_close + atr * 0.5], key=lambda z: abs(current_close - z.top))
    valid_supply = sorted([z for z in supply_zones if z.bottom >= current_close - atr * 0.5], key=lambda z: abs(z.bottom - current_close))

    nearest_d = valid_demand[0] if valid_demand else None
    nearest_s = valid_supply[0] if valid_supply else None
    in_d = nearest_d is not None and nearest_d.bottom <= current_close <= nearest_d.top
    in_s = nearest_s is not None and nearest_s.bottom <= current_close <= nearest_s.top

    return SupplyDemandAnalysis(
        demand_zones=valid_demand[:5],
        supply_zones=valid_supply[:5],
        nearest_demand=nearest_d,
        nearest_supply=nearest_s,
        in_demand_zone=in_d,
        in_supply_zone=in_s,
    )


def _evaluate_zone(
    kind: str,
    top: float,
    bottom: float,
    origin_idx: int,
    disp_atr: float,
    highs,
    lows,
    closes,
) -> Zone:
    touches = 0
    invalidated = False
    for j in range(origin_idx + 2, len(closes)):
        if kind == "DEMAND":
            if closes[j] < bottom:
                invalidated = True
                break
            if lows[j] <= top and highs[j] >= bottom:
                touches += 1
        else:
            if closes[j] > top:
                invalidated = True
                break
            if highs[j] >= bottom and lows[j] <= top:
                touches += 1

    fresh = touches == 0
    strength = min(1.0, (0.45 if fresh else max(0.15, 0.35 - 0.1 * touches)) + min(0.55, disp_atr * 0.2))
    return Zone(
        kind=kind,
        top=top,
        bottom=bottom,
        origin_index=origin_idx,
        displacement_atr=round(disp_atr, 2),
        touches=touches,
        fresh=fresh,
        invalidated=invalidated,
        strength=round(strength, 3),
    )
