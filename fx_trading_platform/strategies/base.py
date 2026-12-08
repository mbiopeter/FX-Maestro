"""Base contract and standardized result model for all trading strategies."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from fx_trading_platform.technical_analysis.mtf_analyzer import MTFAnalysisResult


@dataclass(frozen=True)
class StrategyResult:
    strategy_name: str
    direction: str  # "BUY", "SELL", or "NONE"
    entry_zone: tuple[float, float] | None
    invalidation_price: float | None
    proposed_sl: float | None
    proposed_tp1: float | None
    proposed_tp2: float | None
    timeframe: str
    confidence: float  # 0.0 to 1.0
    is_countertrend: bool = False
    evidence: dict[str, Any] = field(default_factory=dict)


class BaseStrategy(ABC):
    """Interface implemented by every independent analytical strategy."""

    name: str = "base"

    @abstractmethod
    def evaluate(self, mtf: MTFAnalysisResult, current_price: float) -> StrategyResult:
        """Analyze MTF technical state and return a standardized StrategyResult."""
        raise NotImplementedError

    @staticmethod
    def no_signal(strategy_name: str, timeframe: str = "H1", reason: str = "") -> StrategyResult:
        return StrategyResult(
            strategy_name=strategy_name,
            direction="NONE",
            entry_zone=None,
            invalidation_price=None,
            proposed_sl=None,
            proposed_tp1=None,
            proposed_tp2=None,
            timeframe=timeframe,
            confidence=0.0,
            evidence={"reason": reason} if reason else {},
        )
