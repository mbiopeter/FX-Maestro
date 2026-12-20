"""Coordinate advisory analysts around the authoritative signal decision."""

from dataclasses import dataclass
from datetime import datetime
from typing import Mapping

from fx_trading_platform.pipeline import timed
from fx_trading_platform.config.instruments import InstrumentDefinition
from fx_trading_platform.financial_engineering.macro import MacroAnalyst, MacroAssessment, MacroObservation
from fx_trading_platform.financial_engineering.narrative import MarketNarrative, MarketNarrativeEngine
from fx_trading_platform.financial_engineering.quantitative import EdgeMetrics, QuantitativeAnalyst
from fx_trading_platform.financial_engineering.regime import MarketRegimeEngine, RegimeAssessment, research_selection
from fx_trading_platform.financial_engineering.scenarios import Scenario, ScenarioEngine
from fx_trading_platform.fundamental_analysis.fundamental_engine import InstrumentFundamentalContext
from fx_trading_platform.gold_analysis.gold_engine import GoldIntelligenceReport
from fx_trading_platform.market_data.data_service import MarketSnapshot
from fx_trading_platform.signals.signal_engine import SignalDecision, UnifiedSignal
from fx_trading_platform.strategies import ALL_STRATEGIES
from fx_trading_platform.technical_analysis.mtf_analyzer import MTFAnalysisResult


@dataclass(frozen=True)
class ExecutionAssessment:
    spread: float
    spread_limit: float
    spread_as_stop_fraction: float | None
    quote_age_seconds: float
    broker_stop_distance: float
    entry_evidence: tuple[str, ...]


@dataclass(frozen=True)
class FinancialAnalysis:
    signal_id: str
    symbol: str
    mode: str
    as_of: datetime
    authoritative_decision: str
    recommendation: str
    reason: str
    score: float
    strategy: str
    regime: RegimeAssessment
    narrative: MarketNarrative
    macro: MacroAssessment
    scenarios: tuple[Scenario, ...]
    supporting: tuple[str, ...]
    contradictory: tuple[str, ...]
    signal_safety_failures: tuple[str, ...]
    execution: ExecutionAssessment
    strategy_edges: dict[str, EdgeMetrics]
    enabled_strategies: tuple[str, ...]
    execution_outcome: str | None = None
    version: str = "director-v1"
    experience: dict | None = None
    research_strategy: str = "WAIT"


class TechnicalAnalyst:
    @staticmethod
    def entry_close(mtf: MTFAnalysisResult) -> float | None:
        ref = mtf.timeframes.get("M5") or mtf.timeframes.get("M1")
        return ref.indicators.close if ref else None


class MarketStructureAnalyst:
    def __init__(self) -> None:
        self.regimes = MarketRegimeEngine()
        self.narratives = MarketNarrativeEngine()

    def evaluate(self, mtf: MTFAnalysisResult) -> tuple[RegimeAssessment, MarketNarrative]:
        regime = self.regimes.evaluate(mtf)
        return regime, self.narratives.evaluate(mtf, regime)


class PortfolioRiskAnalyst:
    @staticmethod
    def signal_failures(signal: UnifiedSignal) -> tuple[str, ...]:
        return tuple(signal.evidence.get("safety_failures", ()))


class ExecutionAnalyst:
    @staticmethod
    def evaluate(defn: InstrumentDefinition, snapshot: MarketSnapshot, signal: UnifiedSignal) -> ExecutionAssessment:
        stop_distance = abs(signal.entry_price - signal.sl_price) if signal.entry_price is not None and signal.sl_price is not None else 0
        return ExecutionAssessment(
            snapshot.spread_pips_or_points, defn.max_spread_pips_or_points,
            round(snapshot.spread_price / stop_distance, 4) if stop_distance > 0 else None,
            snapshot.tick_age_seconds, snapshot.spec.min_stop_distance(), tuple(signal.evidence.get("entry_reasons", ())),
        )


class FinancialEngineerIntelligenceDirector:
    def __init__(self) -> None:
        self.technical = TechnicalAnalyst()
        self.structure = MarketStructureAnalyst()
        self.macro = MacroAnalyst()
        self.scenarios = ScenarioEngine()
        self.risk = PortfolioRiskAnalyst()
        self.execution = ExecutionAnalyst()
        self.quantitative = QuantitativeAnalyst()

    @timed("advisory")
    def evaluate(
        self, defn: InstrumentDefinition, snapshot: MarketSnapshot, mtf: MTFAnalysisResult,
        signal: UnifiedSignal, fundamentals: InstrumentFundamentalContext, strength: float,
        gold: GoldIntelligenceReport | None, blackout: tuple[bool, str | None],
        as_of: datetime, observations: tuple[MacroObservation, ...] = (),
        *, cohorts: Mapping[tuple[str, str], EdgeMetrics] | None = None,
        enabled_strategies: tuple[str, ...] = (),
        analysis_mode: str | None = None,
    ) -> FinancialAnalysis:
        regime, narrative = self.structure.evaluate(mtf)
        macro = self.macro.evaluate(defn, fundamentals, as_of, observations, strength, gold, blackout)
        scenarios = self.scenarios.evaluate(narrative, regime, macro, mtf.htf_bias, mtf.entry_bias,
                                            self.technical.entry_close(mtf))
        direction = {"BUY": "BULLISH", "SELL": "BEARISH"}.get(signal.direction)
        supporting = []
        contradictory = []
        for label, bias in (("Regime", regime.direction), ("Higher timeframe", mtf.htf_bias),
                            ("Entry timeframe", mtf.entry_bias), ("Fundamental outlook", macro.outlook)):
            if direction and bias in ("BULLISH", "BEARISH"):
                (supporting if bias == direction else contradictory).append(f"{label}: {bias.lower()}")
        failures = self.risk.signal_failures(signal)
        edges = {}
        for strategy_class in ALL_STRATEGIES:
            strategy = strategy_class.name
            edge = (cohorts or {}).get(("strategy by symbol and regime", f"{strategy} · {defn.canonical} · {regime.primary}"))
            if edge is not None:
                edges[strategy] = edge
        lead_edge = edges.get(signal.strategy_name)
        if lead_edge and lead_edge.trades >= 30:
            label = f"Historical expectancy {lead_edge.expectancy:+.2f} per trade across {lead_edge.trades} closed trades"
            (supporting if lead_edge.expectancy > 0 else contradictory).append(label)
        elif signal.strategy_name != "none":
            contradictory.append("Historical edge is unverified for this strategy, instrument, and regime.")
        recommendation, reason = signal.decision.value, signal.reason
        if signal.decision in (SignalDecision.BUY, SignalDecision.SELL) and any(
            item.startswith(("Regime:", "Higher timeframe:", "Entry timeframe:", "Fundamental outlook:"))
            for item in contradictory
        ) and not supporting:
            recommendation = SignalDecision.WAIT.value
            reason = "Advisory WAIT because directional context conflicts with the approved signal."
        return FinancialAnalysis(
            signal.signal_id, defn.canonical, analysis_mode or signal.mode, as_of, signal.decision.value, recommendation,
            reason, signal.score, signal.strategy_name, regime, narrative, macro, scenarios, tuple(supporting),
            (*contradictory, *failures), failures, self.execution.evaluate(defn, snapshot, signal), edges, enabled_strategies,
            research_strategy=research_selection(regime, signal, edges, ALL_STRATEGIES),
        )
