"""Place entry protection and objectives at observed market structure."""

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
    tp2_price: float | None
    risk_distance: float
    reward_distance: float
    risk_reward: float
    reason: str = ""
    target_basis: str = ""


def round_behind_level(price: float, side: int, spec: SymbolSpec) -> float:
    ticks = math.floor(side * price / spec.trade_tick_size + 1e-8)
    return round(side * ticks * spec.trade_tick_size, spec.digits)


def structural_objectives(mtf: MTFAnalysisResult | None, side: int, quote: float,
                          frames=("H1", "H4", "D1")) -> list[float]:
    levels = set()
    for timeframe in frames:
        frame = mtf.timeframes.get(timeframe) if mtf else None
        if frame is None:
            continue
        structure = frame.structure
        if side > 0:
            zone = frame.supply_demand.nearest_supply
            front = (structure.last_swing_high, frame.liquidity.nearest_bsl_target, zone.bottom if zone else None)
        else:
            zone = frame.supply_demand.nearest_demand
            front = (structure.last_swing_low, frame.liquidity.nearest_ssl_target, zone.top if zone else None)
        swings = (item.price for item in structure.swings if item.kind == ("HIGH" if side > 0 else "LOW"))
        for price in (*front, *swings):
            if price is not None and math.isfinite(price) and side * (price - quote) > 0:
                levels.add(price)
    return sorted(levels, reverse=side < 0)


def entry_reward_to_risk(side: int, entry: float, quote: float, stop: float,
                         target: float | None, spec: SymbolSpec) -> float:
    """Validate the absolute bracket at the executable prices without moving either level."""
    if not target or stop <= 0 or not all(math.isfinite(price) for price in (entry, quote, stop, target)):
        return 0.0
    risk, reward = side * (entry - stop), side * (target - entry)
    minimum = spec.min_stop_distance()
    if min(risk, reward, side * (quote - stop), side * (target - quote)) <= minimum:
        return 0.0
    return reward / risk


class SLTPCalculator:
    """Use setup invalidation, opposing structure, and measured swing ranges."""

    def calculate(
        self,
        direction: str,
        entry_price: float,
        strategy: StrategyResult,
        mtf: MTFAnalysisResult,
        spec: SymbolSpec,
        min_risk_reward: float = 2.0,
        gold_sl_buffer: float | None = None,
        respect_invalidation: bool = False,
    ) -> SLTPPlan:
        side = 1 if direction == "BUY" else -1
        ref = mtf.timeframes.get("H1") or next(iter(mtf.timeframes.values()))
        atr = max(spec.trade_tick_size * 10, ref.indicators.atr_14)
        buffer = gold_sl_buffer if gold_sl_buffer is not None and gold_sl_buffer > 0 else atr * .25
        structure = ref.structure
        swing = structure.last_swing_low if side > 0 else structure.last_swing_high
        zone = ref.supply_demand.nearest_demand if side > 0 else ref.supply_demand.nearest_supply
        candidates = [strategy.proposed_sl, swing - side * buffer if swing else None,
                      (zone.bottom if side > 0 else zone.top) - side * buffer if zone else None]
        stops = [price for price in candidates if price is not None and math.isfinite(price) and price > 0
                 and side * (entry_price - price) > spec.min_stop_distance()]
        if not stops:
            return SLTPPlan(False, 0, 0, None, 0, 0, 0, "No broker-valid structural stop")
        spaced = [price for price in stops if side * (entry_price - price) >= .6 * atr]
        stop = (max if side > 0 else min)(spaced or stops)
        if respect_invalidation and strategy.invalidation_price is not None:
            stop = (min if side > 0 else max)(stop, strategy.invalidation_price)
        stop = round_behind_level(stop, side, spec)
        risk = side * (entry_price - stop)

        levels = structural_objectives(mtf, side, entry_price, frames=("H1", "H4", "D1", ref.timeframe))
        basis = "Opposing swing, liquidity, or supply/demand"
        if not levels:
            # In price discovery project one closed swing range beyond the breached swing.
            high, low = structure.last_swing_high, structure.last_swing_low
            if high is not None and low is not None and high > low:
                broken = high if side > 0 else low
                if side * (entry_price - broken) >= 0:
                    levels = [broken + side * (high - low)]
                    basis = f"{ref.timeframe} measured swing range"
        target_buffer = max(.1 * atr, spec.trade_tick_size)
        targets = sorted({round_behind_level(level - side * target_buffer, side, spec) for level in levels},
                         reverse=side < 0)
        ratios = [(target, entry_reward_to_risk(side, entry_price, entry_price, stop, target, spec)) for target in targets]
        executable = [(target, rr) for target, rr in ratios if rr > 0]
        if not executable:
            return SLTPPlan(False, stop, 0, None, risk, 0, 0, "No broker-valid structural objective")
        target, rr = executable[0]
        reward = side * (target - entry_price)
        second = executable[1][0] if len(executable) > 1 else None
        if rr + 1e-6 < min_risk_reward:
            return SLTPPlan(False, stop, target, second, risk, reward, rr,
                            f"Nearest structural objective offers {rr:.2f}R below minimum {min_risk_reward:.2f}", basis)
        return SLTPPlan(True, stop, target, second, risk, reward, rr, "Valid structural bracket", basis)
