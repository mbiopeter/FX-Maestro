"""Stop Loss and Take Profit calculation with broker tick normalization and R:R validation."""

from __future__ import annotations

import math
from dataclasses import dataclass

from fx_trading_platform.mt5.models import SymbolSpec
from fx_trading_platform.strategies.base import StrategyResult
from fx_trading_platform.technical_analysis.mtf_analyzer import MTFAnalysisResult


@dataclass(frozen=True)
class SLTPPlan:
    valid: bool
    sl_price: float
    tp1_price: float
    tp2_price: float
    risk_distance: float
    reward_distance: float
    risk_reward: float
    reason: str = ""


def graded_target(score: float, minimum: float, maximum: float) -> tuple[str, float]:
    if score < 80.0:
        return "WEAK", minimum
    if score < 90.0:
        return "MEDIUM", (minimum + maximum) / 2.0
    return "STRONG", maximum


def target_price(
    direction: str, entry: float, stop: float, ratio: float, spec: SymbolSpec, *, maximum: float | None = None,
) -> float:
    side = 1 if direction == "BUY" else -1
    risk = abs(entry - stop)
    raw = entry + side * risk * ratio
    ticks = math.ceil(side * raw / spec.trade_tick_size - 1e-8)
    if maximum is not None:
        max_ticks = math.floor((side * entry + risk * maximum) / spec.trade_tick_size + 1e-8)
        ticks = min(ticks, max_ticks)
    return round(side * ticks * spec.trade_tick_size, spec.digits)


class SLTPCalculator:
    """Calculates structure/zone/ATR-based SL & TP normalized to broker tick_size and digits."""

    def calculate(
        self,
        direction: str,
        entry_price: float,
        strategy: StrategyResult,
        mtf: MTFAnalysisResult,
        spec: SymbolSpec,
        min_risk_reward: float = 2.0,
        gold_sl_buffer: float | None = None,
        target_rr: float = 2.0,
        respect_invalidation: bool = False,
        max_target_rr: float | None = None,
    ) -> SLTPPlan:
        ref = mtf.timeframes.get("H1") or next(iter(mtf.timeframes.values()))
        atr = max(ref.indicators.atr_14, spec.trade_tick_size * 10)
        buffer = gold_sl_buffer if (gold_sl_buffer is not None and gold_sl_buffer > 0) else atr * 0.25

        if direction == "BUY":
            candidates = [
                p
                for p in (
                    strategy.proposed_sl,
                    (ref.structure.last_swing_low - buffer) if ref.structure.last_swing_low else None,
                    (ref.supply_demand.nearest_demand.bottom - buffer) if ref.supply_demand.nearest_demand else None,
                )
                if p is not None and p < entry_price
            ]
            if not candidates:
                raw_sl = entry_price - max(atr * 1.4, buffer * 2)
            else:
                # Choose tightest structural invalidation that isn't tighter than 0.6 ATR
                valid_cands = [c for c in candidates if (entry_price - c) >= atr * 0.6]
                raw_sl = max(valid_cands) if valid_cands else min(candidates)

            if respect_invalidation and strategy.invalidation_price is not None:
                raw_sl = min(raw_sl, strategy.invalidation_price)
                raw_sl = math.floor(raw_sl / spec.trade_tick_size + 1e-8) * spec.trade_tick_size
            sl_price = spec.normalize_price(raw_sl)
            risk_dist = entry_price - sl_price
            if risk_dist <= spec.min_stop_distance():
                return SLTPPlan(False, sl_price, 0.0, 0.0, risk_dist, 0.0, 0.0, "SL violates broker stops_level (not arbitrarily widened)")

            raw_tp1 = target_price(direction, entry_price, sl_price, max(target_rr, min_risk_reward),
                                   spec, maximum=max_target_rr)
            raw_tp2 = max(
                strategy.proposed_tp2 or (entry_price + risk_dist * (min_risk_reward + 1.0)),
                raw_tp1 + risk_dist * 0.8,
            )
            tp1 = spec.normalize_price(raw_tp1)
            tp2 = spec.normalize_price(raw_tp2)
            reward_dist = tp1 - entry_price
        else:
            candidates = [
                p
                for p in (
                    strategy.proposed_sl,
                    (ref.structure.last_swing_high + buffer) if ref.structure.last_swing_high else None,
                    (ref.supply_demand.nearest_supply.top + buffer) if ref.supply_demand.nearest_supply else None,
                )
                if p is not None and p > entry_price
            ]
            if not candidates:
                raw_sl = entry_price + max(atr * 1.4, buffer * 2)
            else:
                valid_cands = [c for c in candidates if (c - entry_price) >= atr * 0.6]
                raw_sl = min(valid_cands) if valid_cands else max(candidates)

            if respect_invalidation and strategy.invalidation_price is not None:
                raw_sl = max(raw_sl, strategy.invalidation_price)
                raw_sl = math.ceil(raw_sl / spec.trade_tick_size - 1e-8) * spec.trade_tick_size
            sl_price = spec.normalize_price(raw_sl)
            risk_dist = sl_price - entry_price
            if risk_dist <= spec.min_stop_distance():
                return SLTPPlan(False, sl_price, 0.0, 0.0, risk_dist, 0.0, 0.0, "SL violates broker stops_level (not arbitrarily widened)")

            raw_tp1 = target_price(direction, entry_price, sl_price, max(target_rr, min_risk_reward),
                                   spec, maximum=max_target_rr)
            raw_tp2 = min(
                strategy.proposed_tp2 or (entry_price - risk_dist * (min_risk_reward + 1.0)),
                raw_tp1 - risk_dist * 0.8,
            )
            tp1 = spec.normalize_price(raw_tp1)
            tp2 = spec.normalize_price(raw_tp2)
            reward_dist = entry_price - tp1

        rr = reward_dist / risk_dist if risk_dist > 0 else 0.0
        if rr + 1e-6 < min_risk_reward:
            return SLTPPlan(False, sl_price, tp1, tp2, risk_dist, reward_dist, round(rr, 2), f"R:R {rr:.2f} below minimum {min_risk_reward:.2f}")

        if reward_dist <= spec.min_stop_distance():
            return SLTPPlan(False, sl_price, tp1, tp2, risk_dist, reward_dist, round(rr, 2), "TP violates broker stops_level")

        return SLTPPlan(
            valid=True,
            sl_price=sl_price,
            tp1_price=tp1,
            tp2_price=tp2,
            risk_distance=risk_dist,
            reward_distance=reward_dist,
            risk_reward=round(rr, 2),
            reason="Valid SL/TP plan",
        )
