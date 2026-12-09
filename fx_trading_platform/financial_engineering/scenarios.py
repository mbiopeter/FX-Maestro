"""Conditional hypotheses evaluated at each decision timestamp."""

from dataclasses import dataclass

from fx_trading_platform.financial_engineering.macro import MacroAssessment
from fx_trading_platform.financial_engineering.narrative import MarketNarrative
from fx_trading_platform.financial_engineering.regime import Regime, RegimeAssessment


@dataclass(frozen=True)
class Scenario:
    role: str
    bias: str
    state: str
    confidence: str
    activation: str
    trigger: float | None
    objective: float | None
    invalidation: float | None
    evidence: tuple[str, ...]
    range_bounds: tuple[float, float] | None = None


class ScenarioEngine:
    def evaluate(
        self, narrative: MarketNarrative, regime: RegimeAssessment, macro: MacroAssessment,
        htf_bias: str, entry_bias: str, entry_close: float | None,
    ) -> tuple[Scenario, ...]:
        preferred = regime.direction if regime.direction in ("BULLISH", "BEARISH") else htf_bias
        neutral_first = preferred not in ("BULLISH", "BEARISH") or regime.primary in (Regime.RANGING, Regime.COMPRESSION)
        high, low = narrative.upside_level, narrative.downside_level
        has_range = high is not None and low is not None
        neutral_state = "UNAVAILABLE"
        if has_range and entry_close is not None:
            neutral_state = "ACTIVE" if neutral_first and low <= entry_close <= high else "MONITORING"
        neutral = Scenario(
            "PRIMARY" if neutral_first else "NEUTRAL", "NEUTRAL", neutral_state, "CONDITIONAL",
            "Remain in the range while directional evidence is unresolved. A confirmed close outside invalidates the range thesis.",
            None, (low + high) / 2 if has_range else None, None, (narrative.summary,),
            (low, high) if has_range else None,
        )
        directional = []
        for bias, side, trigger, stop, evidence in (
            ("BULLISH", 1, high, low, narrative.bullish), ("BEARISH", -1, low, high, narrative.bearish),
        ):
            has_levels = trigger is not None and stop is not None
            crossed = has_levels and entry_close is not None and (entry_close - trigger) * side > 0
            confirmed = crossed and entry_bias == bias
            agrees = sum(x == bias for x in (htf_bias, regime.direction, macro.outlook, entry_bias))
            opposes = sum(x in ("BULLISH", "BEARISH") and x != bias
                          for x in (htf_bias, regime.direction, macro.outlook, entry_bias))
            confidence = "HIGH" if agrees >= 3 and not opposes else "MODERATE" if agrees > opposes else "LOW"
            state = "UNAVAILABLE" if not has_levels else "ACTIVE" if confirmed and not macro.blackout else "PENDING"
            activation = (
                f"Require a closed entry-timeframe candle {'above' if side > 0 else 'below'} {trigger:g}, "
                f"{bias.lower()} lower-timeframe bias, and clearance of any calendar blackout."
                if has_levels else "Wait for confirmed structural levels on both sides."
            )
            directional.append(Scenario(
                "PRIMARY" if not neutral_first and bias == preferred else "ALTERNATIVE", bias, state,
                confidence, activation, trigger, trigger + (trigger - stop) if has_levels else None, stop, evidence,
            ))
        return tuple(sorted((*directional, neutral), key=lambda item: item.role != "PRIMARY"))
