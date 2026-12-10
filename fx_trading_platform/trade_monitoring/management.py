"""Shared position decisions from executable quotes and completed M5 candles."""

from __future__ import annotations

from dataclasses import dataclass, field
from math import floor

from fx_trading_platform.config.settings import RiskSettings, TradeManagementSettings
from fx_trading_platform.mt5.models import SymbolSpec
from fx_trading_platform.technical_analysis.mtf_analyzer import TimeframeAnalysis


@dataclass(frozen=True)
class ReversalEvidence:
    weights: dict[str, int] = field(default_factory=dict)

    @property
    def confidence(self) -> int:
        return min(100, sum(self.weights.values()))


def reversal_evidence(direction: str, bar: TimeframeAnalysis, previous: TimeframeAnalysis,
                      opposing_signal: bool = False, adverse_fundamentals: bool = False) -> ReversalEvidence:
    buy = direction == "BUY"
    opposite = "BEARISH" if buy else "BULLISH"
    structure, action, ind = bar.structure, bar.price_action, bar.indicators
    evidence = {}
    structure_break = (
        structure.choch_bearish or structure.bos_bearish if buy
        else structure.choch_bullish or structure.bos_bullish
    )
    if structure_break:
        evidence["opposing_bos_or_choch"] = 35
    opposing_candle = (
        action.bearish_engulfing or action.bearish_pin_bar if buy
        else action.bullish_engulfing or action.bullish_pin_bar
    )
    if opposing_candle:
        evidence["opposing_price_action"] = 20
    displacement = action.bearish_momentum if buy else action.bullish_momentum
    if displacement:
        # An engulfing candle may also be displacement, but it is still one confirmation.
        evidence.pop("opposing_price_action", None)
        evidence["opposing_displacement"] = 25
    sweep = bar.liquidity.recent_sweep
    if sweep and sweep.bar_index == bar.bars_count - 1 and sweep.direction == f"{opposite}_SWEEP":
        evidence["opposing_liquidity_sweep"] = 25
    sign = 1 if buy else -1
    if sign * (ind.macd_hist - previous.indicators.macd_hist) < 0 and sign * (
        ind.rsi_14 - previous.indicators.rsi_14
    ) < 0:
        evidence["momentum_deterioration"] = 15
    if ind.atr_ratio >= 1.3 and sign * (ind.close - previous.indicators.close) < 0:
        evidence["adverse_volatility_expansion"] = 10
    if opposing_signal:
        evidence["opposing_approved_signal"] = 15
    if adverse_fundamentals:
        evidence["adverse_fundamental_context"] = 10
    return ReversalEvidence(evidence)


@dataclass
class ReversalState:
    last_bar: str = ""
    activated: bool = False
    consecutive: int = 0
    previous_evidence: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class ManagementDecision:
    action: str
    current_r: float
    evidence: ReversalEvidence
    confirmations: int
    stop: float | None = None
    close_volume: float = 0.0
    target: float | None = None
    reason: str = ""


def decide_management(
    settings: TradeManagementSettings, risk: RiskSettings, state: ReversalState,
    *, direction: str, entry: float, initial_sl: float, current_sl: float, target: float,
    quote: float, spec: SymbolSpec, spread_ok: bool, volume: float,
    partial_taken: bool, bar_key: str = "", evidence: ReversalEvidence | None = None,
    contiguous: bool = True, reversal_ready: bool = False, breakeven_ready: bool = False, partial_ready: bool = False,
) -> ManagementDecision:
    evidence = evidence or ReversalEvidence()
    side = 1 if direction == "BUY" else -1
    distance = side * (entry - initial_sl)
    current_r = side * (quote - entry) / distance if distance > 0 else 0.0
    if settings.reversal_enabled and distance > 0 and spread_ok and current_r > 0 and reversal_ready:
        state.activated = True
    active = state.activated and current_r > 0
    technical = {"opposing_bos_or_choch", "opposing_price_action",
                 "opposing_displacement", "opposing_liquidity_sweep"}
    if not active or not settings.reversal_enabled or not spread_ok:
        if not settings.reversal_enabled:
            state.activated = False
        state.consecutive = 0
        state.previous_evidence = {}
    elif bar_key and bar_key != state.last_bar:
        strong = (
            evidence.confidence >= settings.reversal_confidence
            and len(evidence.weights) >= settings.minimum_evidence
            and bool(technical.intersection(evidence.weights))
        )
        state.consecutive = (state.consecutive if contiguous else 0) + 1 if strong else 0
        state.previous_evidence = dict(evidence.weights)
    if bar_key:
        state.last_bar = bar_key

    if distance > 0 and spread_ok:
        if active and settings.reversal_enabled and state.consecutive >= settings.confirmation_bars:
            return ManagementDecision("REVERSAL", current_r, ReversalEvidence(state.previous_evidence), state.consecutive)
        be = spec.normalize_price(entry)
        minimum = max(spec.min_stop_distance(), spec.trade_freeze_level * spec.point)
        if (
            settings.breakeven_enabled and current_r > 0 and breakeven_ready
            and (current_sl == 0 or side * (be - current_sl) > 0)
            and side * (quote - be) > minimum
            and (not target or side * (target - quote) > minimum)
            and (current_sl == 0 or side * (quote - current_sl) > minimum)
        ):
            return ManagementDecision("BREAKEVEN", current_r, evidence, state.consecutive, stop=be)
        if risk.partial_tp_enabled and not partial_taken and current_r > 0 and partial_ready:
            steps = floor(volume * risk.partial_tp_close_ratio / spec.volume_step + 1e-9)
            size = round(steps * spec.volume_step, 8)
            if size >= spec.volume_min and round(volume - size, 8) >= spec.volume_min:
                return ManagementDecision("PARTIAL_TP", current_r, evidence, state.consecutive, close_volume=size)
    return ManagementDecision("HOLD", current_r, evidence, state.consecutive)
