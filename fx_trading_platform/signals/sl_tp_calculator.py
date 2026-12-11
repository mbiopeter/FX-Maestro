"""Place entry protection and objectives at observed market structure."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

from fx_trading_platform.fundamental_analysis.fundamental_engine import InstrumentFundamentalContext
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
    diagnostics: dict = field(default_factory=dict)


def round_behind_level(price: float, side: int, spec: SymbolSpec) -> float:
    ticks = math.floor(side * price / spec.trade_tick_size + 1e-8)
    return round(side * ticks * spec.trade_tick_size, spec.digits)


def structural_objectives(mtf: MTFAnalysisResult | None, side: int, quote: float,
                          frames=("H1", "H4", "D1")) -> list[float]:
    return sorted(objective_sources(mtf, side, quote, frames), reverse=side < 0)


def objective_sources(mtf: MTFAnalysisResult | None, side: int, quote: float,
                      frames=("H1", "H4", "D1")) -> dict[float, list[dict[str, str]]]:
    levels: dict[float, list[dict[str, str]]] = {}
    for timeframe in dict.fromkeys(frames):
        frame = mtf.timeframes.get(timeframe) if mtf else None
        if frame is None:
            continue
        structure = frame.structure
        if side > 0:
            zone = frame.supply_demand.nearest_supply
            front = ((structure.last_swing_high, "swing high"),
                     (frame.liquidity.nearest_bsl_target, "buy-side liquidity"),
                     (zone.bottom if zone else None, "supply edge"))
            swing_kind, swing_label = "HIGH", "swing high"
        else:
            zone = frame.supply_demand.nearest_demand
            front = ((structure.last_swing_low, "swing low"),
                     (frame.liquidity.nearest_ssl_target, "sell-side liquidity"),
                     (zone.top if zone else None, "demand edge"))
            swing_kind, swing_label = "LOW", "swing low"
        swings = ((item.price, swing_label) for item in structure.swings if item.kind == swing_kind)
        for price, kind in (*front, *swings):
            if price is not None and math.isfinite(price) and side * (price - quote) > 0:
                sources = levels.setdefault(float(price), [])
                source = {"timeframe": timeframe, "type": kind}
                if source not in sources:
                    sources.append(source)
    return levels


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


def reprice_structural_bracket(
    plan: SLTPPlan, side: int, entry: float, quote: float, spec: SymbolSpec, minimum_rr: float,
) -> SLTPPlan:
    """Re-evaluate a saved bracket at a later quote while keeping its structural prices."""
    risk = side * (entry - plan.sl_price)
    reward = side * (plan.tp1_price - entry)
    ratio = entry_reward_to_risk(side, entry, quote, plan.sl_price, plan.tp1_price, spec)
    valid = ratio > 0 and ratio + 1e-6 >= minimum_rr
    reason = "Valid structural bracket"
    if ratio <= 0:
        reason = "Saved structural bracket is outside broker distance at the retest"
    elif not valid:
        label = "Price-discovery target" if "price_discovery" in plan.diagnostics else "Nearest structural objective"
        reason = f"{label} offers {ratio:.2f}R below minimum {minimum_rr:.2f}"
    diagnostics = {**plan.diagnostics, "entry": float(entry), "minimum_rr": float(minimum_rr)}
    if diagnostics.get("stop"):
        diagnostics["stop"] = {**diagnostics["stop"], "distance": float(risk)}
    for label in ("tp1", "tp2"):
        target = diagnostics.get(label)
        if target:
            price = target["price"]
            diagnostics[label] = {
                **target, "distance": float(side * (price - entry)),
                "rr": float(entry_reward_to_risk(side, entry, quote, plan.sl_price, price, spec)),
            }
    return replace(plan, valid=valid, risk_distance=risk, reward_distance=reward, risk_reward=ratio,
                   reason=reason, diagnostics=diagnostics)


def _bounded(value: float, low: float, high: float) -> float:
    return min(high, max(low, value)) if math.isfinite(value) else 0.0


def _discovery_extreme(mtf: MTFAnalysisResult, side: int) -> float | None:
    """Find the record in the available closed higher-timeframe history."""
    extremes = {}
    for timeframe in ("H1", "H4", "D1"):
        candles = mtf.closed_candles.get(timeframe)
        if candles is None or candles.empty:
            continue
        extreme = candles["high"].max() if side > 0 else candles["low"].min()
        if math.isfinite(extreme) and extreme > 0:
            extremes[timeframe] = float(extreme)
    if "D1" not in extremes:
        return None
    return (max if side > 0 else min)(extremes.values())


def _discovery_strength(
    mtf: MTFAnalysisResult, side: int, fundamentals: InstrumentFundamentalContext | None,
) -> dict:
    # ADX scales the signed H1 trend. MACD/ATR makes momentum comparable across instruments.
    biases = {"BULLISH": 1, "BEARISH": -1}
    h1 = mtf.timeframes["H1"].indicators
    trend = side * biases.get(h1.trend_direction, 0)
    adx = _bounded((h1.adx_14 - 15) / 20, 0, 1)
    momentum = _bounded(side * h1.macd_hist / (0.15 * h1.atr_14), -1, 1)
    technical = (0.30 * side * biases.get(mtf.daily_bias, 0)
                 + 0.25 * side * biases.get(mtf.htf_bias, 0)
                 + 0.30 * trend * adx + 0.15 * momentum)
    has_fundamentals = bool(fundamentals and fundamentals.has_data and fundamentals.outlook != "UNAVAILABLE"
                            and math.isfinite(fundamentals.bias_score)
                            and 0 < fundamentals.news_quality_score <= 1)
    fundamental = 0.0
    if has_fundamentals:
        fundamental = _bounded(side * fundamentals.bias_score, -1, 1) * fundamentals.news_quality_score
    projected_rr = 1.6 + 0.65 * technical + 0.55 * fundamental
    if not has_fundamentals:
        projected_rr = min(projected_rr, 1.8)
    return {"technical_strength": float(technical), "fundamental_strength": float(fundamental),
            "fundamentals_available": has_fundamentals, "projected_rr": float(projected_rr)}


class SLTPCalculator:
    """Use setup invalidation, opposing structure, and price-discovery projections."""

    def __init__(self, *, setup_stop: bool = False) -> None:
        self.setup_stop = setup_stop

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
        fundamentals: InstrumentFundamentalContext | None = None,
        discovery_bid: float | None = None,
    ) -> SLTPPlan:
        side = 1 if direction == "BUY" else -1
        ref = mtf.timeframes.get("H1") or next(iter(mtf.timeframes.values()))
        atr = max(spec.trade_tick_size * 10, ref.indicators.atr_14)
        buffer = gold_sl_buffer if gold_sl_buffer is not None and gold_sl_buffer > 0 else atr * .25
        structure = ref.structure
        swing = structure.last_swing_low if side > 0 else structure.last_swing_high
        zone = ref.supply_demand.nearest_demand if side > 0 else ref.supply_demand.nearest_supply
        candidates = [
            (strategy.proposed_sl, strategy.timeframe, "strategy stop"),
            (swing - side * buffer if swing else None, ref.timeframe, "swing stop"),
            ((zone.bottom if side > 0 else zone.top) - side * buffer if zone else None,
             ref.timeframe, "zone stop"),
        ]
        if self.setup_stop and strategy.timeframe in ("M15", "M30"):
            level = strategy.invalidation_price
            setup_frame = mtf.timeframes.get(strategy.timeframe)
            if level is None or setup_frame is None:
                return SLTPPlan(False, 0, 0, None, 0, 0, 0, "Missing M15/M30 setup invalidation")
            setup_buffer = max(spec.trade_tick_size, 0.25 * setup_frame.indicators.atr_14)
            candidates = [(level - side * setup_buffer, strategy.timeframe, "setup invalidation with ATR buffer")]
        stops = [(float(price), timeframe, kind) for price, timeframe, kind in candidates
                 if price is not None and math.isfinite(price) and price > 0
                 and side * (entry_price - price) > spec.min_stop_distance()]
        if not stops:
            return SLTPPlan(False, 0, 0, None, 0, 0, 0, "No broker-valid structural stop",
                            diagnostics={"reference_timeframe": ref.timeframe, "entry": float(entry_price),
                                         "minimum_rr": float(min_risk_reward)})
        spaced = [item for item in stops if side * (entry_price - item[0]) >= .6 * atr]
        stop, stop_tf, stop_kind = (max if side > 0 else min)(spaced or stops, key=lambda item: item[0])
        if respect_invalidation and strategy.invalidation_price is not None:
            if side * (stop - strategy.invalidation_price) > 0:
                stop, stop_tf, stop_kind = strategy.invalidation_price, strategy.timeframe, "setup invalidation"
        stop = round_behind_level(stop, side, spec)
        risk = side * (entry_price - stop)
        diagnostics = {
            "reference_timeframe": ref.timeframe,
            "entry": float(entry_price),
            "minimum_rr": float(min_risk_reward),
            "stop": {"price": stop, "timeframe": stop_tf, "type": stop_kind, "distance": float(risk)},
            "tp1": None,
            "tp2": None,
        }

        levels = objective_sources(mtf, side, entry_price, frames=("H1", "H4", "D1", ref.timeframe))
        basis = "Opposing swing, liquidity, or supply/demand"
        targets: dict[float, list[dict]] = {}
        target_buffer = max(.1 * atr, spec.trade_tick_size)
        for level, sources in levels.items():
            price = round_behind_level(level - side * target_buffer, side, spec)
            targets.setdefault(price, []).extend({"level": level, **source} for source in sources)
        if not levels and discovery_bid is not None and "H1" in mtf.timeframes and risk > 0:
            extreme = _discovery_extreme(mtf, side)
            h1_atr = float(mtf.timeframes["H1"].indicators.atr_14)
            if (extreme is not None and math.isfinite(discovery_bid) and side * (discovery_bid - extreme) > 0
                    and math.isfinite(h1_atr) and h1_atr > 0):
                strength = _discovery_strength(mtf, side, fundamentals)
                max_distance = 4 * h1_atr
                distance = min(risk * strength["projected_rr"], max_distance)
                raw_target = entry_price + side * distance
                basis = "Price-discovery market strength"
                diagnostics["price_discovery"] = {
                    **strength, "observed_extreme": extreme, "bid": float(discovery_bid),
                    "h1_atr": h1_atr, "max_target_distance": max_distance,
                }
                if raw_target > 0:
                    price = round_behind_level(raw_target, side, spec)
                    targets[price] = [{"level": float(raw_target), "timeframe": "H1/H4/D1",
                                       "type": "market-strength projection"}]
        executable = []
        for target in sorted(targets, reverse=side < 0):
            rr = entry_reward_to_risk(side, entry_price, entry_price, stop, target, spec)
            if rr > 0:
                executable.append({
                    "price": target, "rr": float(rr), "distance": float(side * (target - entry_price)),
                    "sources": targets[target],
                })
                if len(executable) == 2:
                    break
        if not executable:
            return SLTPPlan(False, stop, 0, None, risk, 0, 0, "No broker-valid structural objective",
                            basis, diagnostics)
        first = executable[0]
        second = executable[1] if len(executable) > 1 else None
        diagnostics.update(tp1=first, tp2=second)
        target, rr, reward = first["price"], first["rr"], first["distance"]
        second_price = second["price"] if second else None
        if rr + 1e-6 < min_risk_reward:
            return SLTPPlan(False, stop, target, second_price, risk, reward, rr,
                            f"{'Price-discovery target' if not levels else 'Nearest structural objective'} "
                            f"offers {rr:.2f}R below minimum {min_risk_reward:.2f}",
                            basis, diagnostics)
        return SLTPPlan(True, stop, target, second_price, risk, reward, rr, "Valid structural bracket",
                        basis, diagnostics)
