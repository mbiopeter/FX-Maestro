"""Describe the regime of the existing closed-candle technical analysis."""

from dataclasses import dataclass
from enum import StrEnum

from fx_trading_platform.technical_analysis.mtf_analyzer import MTFAnalysisResult


class Regime(StrEnum):
    TRENDING = "TRENDING"
    RANGING = "RANGING"
    BREAKOUT = "BREAKOUT"
    REVERSAL = "REVERSAL"
    ACCUMULATION = "ACCUMULATION"
    DISTRIBUTION = "DISTRIBUTION"
    COMPRESSION = "COMPRESSION"
    EXPANSION = "EXPANSION"
    UNAVAILABLE = "UNAVAILABLE"


@dataclass(frozen=True)
class RegimeAssessment:
    primary: Regime
    direction: str
    volatility: str
    timeframe: str | None
    evidence: tuple[str, ...]
    version: str = "regime-v1"


class MarketRegimeEngine:
    """Rules and thresholds are fixed for reproducible chronological research."""

    def evaluate(self, mtf: MTFAnalysisResult) -> RegimeAssessment:
        ref = next((mtf.timeframes[tf] for tf in ("H1", "M30", "H4", "M15") if tf in mtf.timeframes), None)
        if ref is None:
            return RegimeAssessment(Regime.UNAVAILABLE, "NEUTRAL", "UNAVAILABLE", None, ("Missing structural timeframe",))

        ind, structure, action = ref.indicators, ref.structure, ref.price_action
        sweep = ref.liquidity.recent_sweep
        bull_sweep = sweep is not None and sweep.direction == "BULLISH_SWEEP"
        bear_sweep = sweep is not None and sweep.direction == "BEARISH_SWEEP"
        compressed = ind.atr_ratio <= 0.75 and ind.adx_14 < 22
        expanded = ind.atr_ratio >= 1.40
        volatility = "EXPANSION" if expanded else "COMPRESSION" if compressed else "NORMAL"
        evidence = (
            f"{ref.timeframe} ADX {ind.adx_14:.1f}, ATR/baseline {ind.atr_ratio:.2f}",
            f"{ref.timeframe} structure {structure.structure_event}, higher timeframes {mtf.htf_bias}",
        )

        def result(regime: Regime, direction: str, reason: str) -> RegimeAssessment:
            return RegimeAssessment(regime, direction, volatility, ref.timeframe, (*evidence, reason))

        if structure.choch_bullish != structure.choch_bearish:
            direction = "BULLISH" if structure.choch_bullish else "BEARISH"
            return result(Regime.REVERSAL, direction, "Directional change of character on closed bars")
        if action.bullish_breakout != action.bearish_breakout:
            direction = "BULLISH" if action.bullish_breakout else "BEARISH"
            return result(Regime.BREAKOUT, direction, "Directional breakout on the latest closed bar")
        if expanded:
            return result(Regime.EXPANSION, ind.trend_direction, "ATR is at least 1.40 times its baseline")
        if structure.trend == "RANGING" and ind.adx_14 < 25:
            if bull_sweep and (action.bullish_rejection or ref.supply_demand.in_demand_zone):
                return result(Regime.ACCUMULATION, "BULLISH", "Range with sell-side sweep and demand or bullish rejection")
            if bear_sweep and (action.bearish_rejection or ref.supply_demand.in_supply_zone):
                return result(Regime.DISTRIBUTION, "BEARISH", "Range with buy-side sweep and supply or bearish rejection")
        if compressed:
            return result(Regime.COMPRESSION, "NEUTRAL", "Reduced ATR with weak directional strength")
        if ind.adx_14 >= 22 and ind.trend_direction == structure.trend and structure.trend in ("BULLISH", "BEARISH"):
            return result(Regime.TRENDING, structure.trend, "EMA direction and swing structure agree with ADX at least 22")
        return result(Regime.RANGING, "NEUTRAL", "No directional regime met its evidence requirements")
