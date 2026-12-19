"""Track advisory thesis health independently of broker protection."""

from dataclasses import dataclass
from enum import StrEnum

from fx_trading_platform.technical_analysis.mtf_analyzer import MTFAnalysisResult


class ThesisState(StrEnum):
    ACTIVE = "ACTIVE"
    RECOVERING = "RECOVERING"
    COMPLETED = "COMPLETED"
    HEALTHY = "HEALTHY"
    STRENGTHENING = "STRENGTHENING"
    DETERIORATING = "DETERIORATING"
    INVALIDATED = "INVALIDATED"


@dataclass(frozen=True)
class ThesisAssessment:
    state: ThesisState
    level: float
    evidence: tuple[str, ...]
    confidence: int = 0


def assess_thesis(
    direction: str, entry: float, initial_stop: float, structural_level: float | None,
    liquidation_quote: float, mtf: MTFAnalysisResult, approved_direction: str | None,
    strong_fundamentals: str | None, previous_state: str | None = None,
) -> ThesisAssessment | None:
    if direction not in ("BUY", "SELL"):
        return None
    side = 1 if direction == "BUY" else -1
    if initial_stop <= 0 or (entry - initial_stop) * side <= 0:
        return None
    level = initial_stop
    if structural_level is not None and (entry - structural_level) * side > 0:
        level = max(level, structural_level) if side == 1 else min(level, structural_level)
    if previous_state == ThesisState.INVALIDATED:
        return ThesisAssessment(ThesisState.INVALIDATED, level, ("Prior thesis invalidation remains in effect",))
    if (liquidation_quote - level) * side <= 0:
        return ThesisAssessment(ThesisState.INVALIDATED, level, ("Liquidation quote crossed the original thesis level",))

    opposite_direction, opposite_bias = ("SELL", "BEARISH") if side == 1 else ("BUY", "BULLISH")
    ref = mtf.timeframes.get("H1") or mtf.timeframes.get("M30")
    if ref is None:
        return None
    structure = ref.structure
    opposing_choch = structure.choch_bearish if side == 1 else structure.choch_bullish
    evidence = tuple(label for active, label in (
        (opposing_choch, f"{ref.timeframe} opposing change of character"),
        (mtf.primary_bias == opposite_bias and mtf.entry_bias == opposite_bias, "Setup and entry timeframes oppose the position"),
        (approved_direction == opposite_direction, "Authoritative signal points against the position"),
        (strong_fundamentals == opposite_bias, "Strong fundamental context opposes the position"),
    ) if active)
    return ThesisAssessment(
        ThesisState.DETERIORATING if evidence else ThesisState.HEALTHY,
        level, evidence or ("Original thesis level holds and no tracked deterioration condition is active",),
    )
