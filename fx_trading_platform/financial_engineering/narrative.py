"""Translate existing technical evidence into a two-sided market narrative."""

from dataclasses import dataclass

from fx_trading_platform.financial_engineering.regime import RegimeAssessment
from fx_trading_platform.technical_analysis.mtf_analyzer import MTFAnalysisResult


@dataclass(frozen=True)
class MarketNarrative:
    summary: str
    bullish: tuple[str, ...]
    bearish: tuple[str, ...]
    continuation: str
    reversal: str
    timeframe: str | None
    close: float | None
    last_bar_time: str | None
    upside_level: float | None
    downside_level: float | None


class MarketNarrativeEngine:
    def evaluate(self, mtf: MTFAnalysisResult, regime: RegimeAssessment) -> MarketNarrative:
        ref = mtf.timeframes.get(regime.timeframe)
        if ref is None:
            return MarketNarrative("Structural analysis unavailable", (), (), "Pending data", "Pending data",
                                   None, None, None, None, None)
        structure, liquidity, zones, smc, action = ref.structure, ref.liquidity, ref.supply_demand, ref.smc, ref.price_action
        close = ref.indicators.close
        summary = (
            f"D1/H4 bias is {mtf.htf_bias.lower()}, with {mtf.primary_bias.lower()} setup bias. "
            f"{ref.timeframe} structure is {structure.trend.lower()} in a {regime.primary.value.lower()} regime. "
            f"M5/M1 bias is {mtf.entry_bias.lower()}."
        )
        directional = {}
        for side, bias in (("bullish", "BULLISH"), ("bearish", "BEARISH")):
            evidence = []
            if mtf.htf_bias == bias:
                evidence.append("D1/H4 bias agrees")
            if getattr(structure, f"bos_{side}"):
                evidence.append(f"{ref.timeframe} {side} break of structure")
            if getattr(structure, f"choch_{side}"):
                evidence.append(f"{ref.timeframe} {side} change of character")
            if liquidity.recent_sweep and liquidity.recent_sweep.direction == f"{bias}_SWEEP":
                evidence.append(f"{ref.timeframe} {side} liquidity sweep at {liquidity.recent_sweep.swept_level:g}")
            zone = zones.nearest_demand if side == "bullish" else zones.nearest_supply
            if zone is not None:
                kind = zone.kind.lower()
                evidence.append(f"Nearest {kind} zone {zone.bottom:g}–{zone.top:g}, origin displacement {zone.displacement_atr:.2f} ATR")
            if getattr(smc, f"in_{side}_fvg"):
                evidence.append(f"Price inside a {side} fair value gap")
            if getattr(smc, f"in_{side}_ob"):
                evidence.append(f"Price inside a {side} order block")
            if getattr(action, f"{side}_momentum"):
                evidence.append(f"{ref.timeframe} {side} momentum candle")
            for tf in ("M5", "M1"):
                lower = mtf.timeframes.get(tf)
                if lower and (getattr(lower.structure, f"bos_{side}") or getattr(lower.structure, f"choch_{side}")
                              or lower.price_action.bias == bias):
                    evidence.append(f"{tf} {side} structure or price action")
            directional[side] = tuple(evidence)

        high = [p for p in (structure.last_swing_high, liquidity.nearest_bsl_target) if p is not None and p > close]
        low = [p for p in (structure.last_swing_low, liquidity.nearest_ssl_target) if p is not None and p < close]
        return MarketNarrative(
            summary, directional["bullish"], directional["bearish"],
            f"Watch for a break with {mtf.htf_bias.lower()} higher-timeframe direction and M5/M1 confirmation."
            if mtf.htf_bias != "NEUTRAL" else "Watch for a directional break of the range.",
            "Watch for a liquidity sweep followed by opposing CHoCH and lower-timeframe confirmation.",
            ref.timeframe, close, ref.last_bar_time or None, min(high, default=None), max(low, default=None),
        )
