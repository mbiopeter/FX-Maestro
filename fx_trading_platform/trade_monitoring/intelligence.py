"""One deterministic assessment and action hierarchy for live positions and replay."""

from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta
from math import ceil, floor

from fx_trading_platform.config.settings import RiskSettings, TradeManagementSettings
from fx_trading_platform.financial_engineering.setup_thesis import SetupConfirmation
from fx_trading_platform.financial_engineering.thesis import ThesisAssessment, ThesisState
from fx_trading_platform.mt5.models import SymbolSpec
from fx_trading_platform.technical_analysis.mtf_analyzer import MTFAnalysisResult, TimeframeAnalysis
from fx_trading_platform.trade_monitoring.management import (
    ManagementDecision, ReversalEvidence, ReversalState, decide_management,
)


@dataclass
class IntelligenceState(ReversalState):
    health: str = ""
    thesis_bar: str = ""
    adverse_bars: int = 0
    breach_bars: int = 0
    supportive_bars: int = 0
    best_closed_r: float = 0
    progress_at: str = ""
    target_adjustments: int = 0
    policy_key: str = ""
    setup_confirmation: dict = field(default_factory=dict)


@dataclass(frozen=True)
class ManagedTrade:
    direction: str
    entry: float
    initial_sl: float
    current_sl: float
    target: float
    quote: float
    volume: float
    opened_at: datetime
    partial_taken: bool = False
    thesis_level: float | None = None
    minimum_target_r: float = 0.0
    setup_thesis: dict | None = None


@dataclass(frozen=True)
class PositionContext:
    mtf: MTFAnalysisResult | None = None
    fundamental_outlook: str | None = None
    approved_direction: str | None = None
    blackout: bool = False
    macro_summary: str | None = None
    headlines: tuple[str, ...] = ()


@dataclass(frozen=True)
class IntelligenceDecision:
    thesis: ThesisAssessment | None
    management: ManagementDecision
    bar: str
    stagnating: bool
    references: dict


def describe_market(context: PositionContext) -> dict:
    mtf = context.mtf
    frames = {}
    for tf, item in (mtf.timeframes.items() if mtf else ()):
        sweep = item.liquidity.recent_sweep
        frames[tf] = {
            "closed_bar": item.last_bar_time, "bias": item.indicators.trend_direction,
            "structure": item.structure.structure_event, "price_action": item.price_action.bias,
            "macd_histogram": item.indicators.macd_hist, "rsi": item.indicators.rsi_14,
            "atr": item.indicators.atr_14, "atr_ratio": item.indicators.atr_ratio,
            "swing_high": item.structure.last_swing_high, "swing_low": item.structure.last_swing_low,
            "buy_side_liquidity": item.liquidity.nearest_bsl_target,
            "sell_side_liquidity": item.liquidity.nearest_ssl_target,
            "sweep": {"direction": sweep.direction, "level": sweep.swept_level} if sweep else None,
            "demand": _zone_limits(item.supply_demand.nearest_demand),
            "supply": _zone_limits(item.supply_demand.nearest_supply),
        }
    return {"timeframes": frames, "higher_timeframe_bias": mtf.htf_bias if mtf else None,
            "setup_bias": mtf.primary_bias if mtf else None, "entry_bias": mtf.entry_bias if mtf else None,
            "fundamentals": context.fundamental_outlook, "macro_summary": context.macro_summary,
            "headlines": context.headlines, "calendar_blackout": context.blackout,
            "opposing_or_supporting_signal": context.approved_direction}


def _zone_limits(zone):
    return (zone.bottom, zone.top) if zone else None


class TradeManagementIntelligenceEngine:
    def compare(
        self, settings: TradeManagementSettings, risk: RiskSettings, state: IntelligenceState,
        position: ManagedTrade, context: PositionContext, spec: SymbolSpec, now: datetime,
        *, shadow: bool, **inputs,
    ) -> IntelligenceDecision:
        candidate_state = replace(state)
        baseline = self.evaluate(settings, risk, state, position, context, spec, now, **inputs)
        thesis = position.setup_thesis
        if not shadow or not settings.setup_thesis_shadow_enabled or not thesis or baseline.thesis is None:
            return baseline
        side = 1 if position.direction == "BUY" else -1
        if side * (position.entry - thesis["level"]) <= 0:
            return baseline
        timeframe = thesis["timeframe"]
        frame = context.mtf.timeframes.get(timeframe) if context.mtf else None
        if timeframe == "M5":
            frame = inputs.get("bar")
        confirmation = SetupConfirmation(**state.setup_confirmation)
        fresh = frame is not None and confirmation.observe(thesis, frame, position.opened_at, now, side)
        state.setup_confirmation = asdict(confirmation)
        decision = baseline.management
        if decision.action in {"REVERSAL", "THESIS_EXIT", "TIME_EXIT"}:
            decision = self.evaluate(
                settings.model_copy(update={"reversal_enabled": False}), risk, candidate_state,
                position, context, spec, now, **inputs,
            ).management
            if decision.action == "HOLD":
                decision = replace(decision, reason="Entry setup has no newly confirmed invalidation")
        at_exit = side * (position.quote - position.current_sl) <= 0 or (
            position.target and side * (position.target - position.quote) <= 0
        )
        if fresh and confirmation.invalidated and settings.reversal_enabled and inputs["spread_ok"] and not at_exit:
            decision = replace(decision, action="THESIS_EXIT", stop=None, target=None, close_volume=0,
                               reason="Entry setup invalidated on closed candles")
        observation = {**thesis, "closed_bar": confirmation.bar, "adverse_close": confirmation.adverse_close,
                       "invalidated": confirmation.invalidated, "baseline": asdict(baseline.management),
                       "candidate": asdict(decision)}
        return replace(baseline, references={**baseline.references, "setup_thesis_shadow": observation})

    def evaluate(
        self, settings: TradeManagementSettings, risk: RiskSettings, state: IntelligenceState,
        position: ManagedTrade, context: PositionContext, spec: SymbolSpec, now: datetime,
        *, spread_ok: bool, bar: TimeframeAnalysis | None = None, bar_key: str = "",
        evidence: ReversalEvidence | None = None, contiguous: bool = True, emergency: bool = False,
    ) -> IntelligenceDecision:
        evidence = evidence or ReversalEvidence()
        side = 1 if position.direction == "BUY" else -1
        distance = side * (position.entry - position.initial_sl)
        current_r = side * (position.quote - position.entry) / distance if distance > 0 else 0.0
        hold = ManagementDecision("HOLD", current_r, evidence, 0, reason="Maintain existing broker protection")
        if emergency or distance <= 0 or position.initial_sl <= 0 or position.current_sl <= 0:
            reason = "Emergency control owns the position" if emergency else "Original or current protective stop unavailable"
            return IntelligenceDecision(None, replace(hold, reason=reason), bar_key, False, {})

        policy = settings.model_dump_json(exclude={"setup_thesis_shadow_enabled"})
        policy_key = f"{policy}|{risk.breakeven_trigger_r:g}"
        if state.policy_key and state.policy_key != policy_key:
            state.last_bar, state.activated, state.consecutive, state.previous_evidence = "", False, 0, {}
            state.adverse_bars = state.breach_bars = state.supportive_bars = 0
        state.policy_key = policy_key
        if not bar_key:
            state.consecutive = 0

        mtf = context.mtf
        bullish = side > 0
        aligned, opposite = ("BULLISH", "BEARISH") if bullish else ("BEARISH", "BULLISH")
        structural = position.thesis_level
        level = position.initial_sl
        if structural is not None and (position.entry - structural) * side > 0:
            level = structural if (structural - level) * side > 0 else level
        opposing = {k: v for k, v in evidence.weights.items()}
        reference = (mtf.timeframes.get("H1") or mtf.timeframes.get("M30")) if mtf else None
        if reference and (reference.structure.choch_bearish if bullish else reference.structure.choch_bullish):
            opposing["opposing_h1_change_of_character"] = 30
        if mtf and mtf.primary_bias == opposite and mtf.entry_bias == opposite:
            opposing["opposing_setup_and_entry_bias"] = 20
        if context.fundamental_outlook == opposite:
            opposing.setdefault("adverse_fundamental_context", 10)
        if context.approved_direction == ("SELL" if bullish else "BUY"):
            opposing.setdefault("opposing_approved_signal", 15)
        technical = any(k in opposing for k in (
            "opposing_bos_or_choch", "opposing_displacement", "opposing_liquidity_sweep",
            "opposing_price_action", "opposing_h1_change_of_character",
        ))
        adverse = technical and len(opposing) >= settings.minimum_evidence and sum(opposing.values()) >= settings.reversal_confidence
        support = []
        if mtf and mtf.htf_bias == aligned:
            support.append("D1/H4 directional bias agrees")
        if reference and reference.structure.trend == aligned:
            support.append(f"{reference.timeframe} swing structure agrees")
        if bar and (bar.structure.bos_bullish if bullish else bar.structure.bos_bearish):
            support.append("Closed M5 continuation break")
        if bar and side * bar.indicators.macd_hist > 0:
            support.append("Closed M5 momentum agrees")
        if context.fundamental_outlook == aligned:
            support.append("Strong instrument fundamentals agree")
        strengthening = current_r >= 1 and len(support) >= 3 and not technical and not adverse

        new_bar = bool(bar and bar_key and bar_key != state.thesis_bar)
        breached = bar is not None and side * (bar.indicators.close - level) <= 0
        if new_bar:
            consecutive = not state.thesis_bar or (
                datetime.fromisoformat(bar_key) - datetime.fromisoformat(state.thesis_bar) == timedelta(minutes=5)
            )
            state.thesis_bar = bar_key
            state.breach_bars = (state.breach_bars if consecutive else 0) + 1 if breached else 0
            state.adverse_bars = (state.adverse_bars if consecutive else 0) + 1 if adverse else 0
            state.supportive_bars = (state.supportive_bars if consecutive else 0) + 1 if strengthening else 0
            closed_r = side * (bar.indicators.close - position.entry) / distance
            if closed_r >= state.best_closed_r + .25:
                state.best_closed_r, state.progress_at = closed_r, bar_key
        progress = datetime.fromisoformat(state.progress_at) if state.progress_at else position.opened_at
        stagnating = bool(new_bar and now - progress >= timedelta(minutes=60) and current_r < state.best_closed_r + .25)
        invalidated = state.health == ThesisState.INVALIDATED or state.breach_bars >= settings.confirmation_bars
        if invalidated:
            thesis = ThesisAssessment(ThesisState.INVALIDATED, level,
                                      (f"Original level {level:g} breached on confirmed M5 closes",), 100)
        elif technical or sum(opposing.values()) >= 30 or breached:
            thesis = ThesisAssessment(ThesisState.DETERIORATING, level,
                                      (*opposing, *(("Closed M5 tested the original thesis boundary",) if breached else ())),
                                      min(100, sum(opposing.values()) + (20 if breached else 0)))
        elif strengthening:
            thesis = ThesisAssessment(ThesisState.STRENGTHENING, level, tuple(support), min(100, 20 * len(support)))
        elif mtf or bar:
            thesis = ThesisAssessment(ThesisState.HEALTHY, level,
                                      tuple(support) or ("Original protection holds on available evidence",),
                                      min(100, 40 + 15 * len(support)))
        else:
            thesis = None
        if thesis is not None:
            state.health = thesis.state

        legacy = decide_management(
            settings, risk, state, direction=position.direction, entry=position.entry, initial_sl=position.initial_sl,
            current_sl=position.current_sl, target=position.target, quote=position.quote, spec=spec,
            spread_ok=spread_ok, volume=position.volume, partial_taken=position.partial_taken, bar_key=bar_key,
            evidence=evidence, contiguous=contiguous,
        )
        action, references = self._choose(
            settings, risk, state, position, context, spec, side, distance, thesis, legacy,
            opposing, bar, new_bar, spread_ok, stagnating,
        )
        return IntelligenceDecision(thesis, action, bar_key, stagnating, references)

    @staticmethod
    def _choose(settings, risk, state, position, context, spec, side, distance, thesis, legacy,
                opposing, bar, new_bar, spread_ok, stagnating):
        hold = replace(legacy, action="HOLD", stop=None, close_volume=0, reason="Maintain existing broker protection")
        if side * (position.quote - position.current_sl) <= 0 or (
            position.target and side * (position.target - position.quote) <= 0
        ):
            return replace(hold, reason="Broker stop or target is already at the executable quote"), {}
        if (settings.adaptive_management_enabled and settings.reversal_enabled and spread_ok and new_bar
                and state.adverse_bars >= settings.confirmation_bars
                and thesis and thesis.state == ThesisState.INVALIDATED):
            return ManagementDecision("THESIS_EXIT", legacy.current_r, ReversalEvidence(opposing), state.adverse_bars,
                                      reason="Confirmed original thesis breach"), {}
        if legacy.action == "REVERSAL":
            return replace(legacy, reason="Existing reversal policy confirmed opposing evidence"), {}
        if not settings.adaptive_management_enabled:
            return replace(legacy, reason={
                "HOLD": hold.reason, "BREAKEVEN": "Configured break-even trigger reached",
                "PARTIAL_TP": "Configured fraction at the existing 1.5R trigger",
            }[legacy.action]), {}
        if not spread_ok:
            return replace(hold, reason="Spread is outside management limits"), {}
        if settings.reversal_enabled and new_bar and stagnating and state.adverse_bars >= settings.confirmation_bars:
            return ManagementDecision("TIME_EXIT", legacy.current_r, ReversalEvidence(opposing), state.adverse_bars,
                                      reason="No closed-bar progress for 60 minutes and confirmed opposition"), {}
        if legacy.action == "BREAKEVEN":
            return replace(legacy, reason="Configured break-even trigger reached"), {}
        if not new_bar or bar is None or context.blackout:
            return hold, {}

        distance_min = max(spec.min_stop_distance(), spec.trade_freeze_level * spec.point)
        atr = bar.indicators.atr_14
        buffer = max(.5 * atr, 2 * spec.trade_tick_size)
        favorable = "LOW" if side > 0 else "HIGH"
        swings = [s for s in bar.structure.swings if s.kind == favorable and s.label == ("HL" if side > 0 else "LH")
                  and _after_open(s.timestamp, position.opened_at)]
        levels = _profit_levels(context.mtf, side, position.quote)
        refs = {"confirmed_trailing_swing": swings[-1].price if swings else None, "profit_levels": levels, "atr_buffer": buffer}
        if (swings and legacy.current_r >= max(1.5, risk.breakeven_trigger_r) and thesis
                and thesis.state in (ThesisState.HEALTHY, ThesisState.STRENGTHENING)):
            price = swings[-1].price - side * buffer
            stop = _round_back(price, side, spec)
            if (side * (stop - position.entry) >= 0 and side * (stop - position.current_sl) >= .25 * distance - 1e-10
                    and side * (position.quote - stop) > distance_min):
                return replace(hold, action="TRAIL_STOP", stop=stop, reason="Confirmed favorable M5 swing with ATR buffer"), refs

        nearest = levels[0] if levels else None
        close_to_level = nearest is not None and side * (nearest - position.quote) <= max(atr, buffer)
        if legacy.action == "PARTIAL_TP" and (close_to_level or state.adverse_bars >= settings.confirmation_bars):
            return replace(legacy, reason="Partial profit near opposing liquidity or under confirmed opposition"), refs

        floor_r = max(settings.target_rr, risk.min_risk_reward, position.minimum_target_r)
        maximum = settings.max_target_rr
        if nearest is not None and position.target and floor_r <= maximum and state.target_adjustments < 2:
            candidate = _round_back(nearest - side * buffer, side, spec)
            target_r = side * (candidate - position.entry) / distance
            shift = side * (candidate - position.target)
            protected = side * (position.current_sl - position.entry) >= -1e-10
            if (floor_r - 1e-9 <= target_r <= maximum + 1e-9
                    and side * (candidate - position.quote) > max(distance_min, buffer)):
                if shift >= .25 * distance and protected and state.supportive_bars >= settings.confirmation_bars:
                    return replace(hold, action="ADJUST_TARGET", target=candidate,
                                   reason="Confirmed continuation supports the next liquidity objective"), refs
                if shift <= -.25 * distance and state.adverse_bars >= settings.confirmation_bars:
                    return replace(hold, action="ADJUST_TARGET", target=candidate,
                                   reason="Confirmed opposition favors the nearer structural objective"), refs
        return hold, refs


def _after_open(value: str, opened_at: datetime) -> bool:
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        return False
    return stamp.tzinfo is not None and stamp >= opened_at


def _round_back(price: float, side: int, spec: SymbolSpec) -> float:
    units = price / spec.trade_tick_size
    return round((floor(units + 1e-8) if side > 0 else ceil(units - 1e-8)) * spec.trade_tick_size, spec.digits)


def _profit_levels(mtf: MTFAnalysisResult | None, side: int, quote: float) -> list[float]:
    levels = set()
    for tf in ("H1", "H4", "D1"):
        ref = mtf.timeframes.get(tf) if mtf else None
        if ref is None:
            continue
        candidates = (
            (ref.structure.last_swing_high, ref.liquidity.nearest_bsl_target, ref.supply_demand.nearest_supply)
            if side > 0 else
            (ref.structure.last_swing_low, ref.liquidity.nearest_ssl_target, ref.supply_demand.nearest_demand)
        )
        swing, liquidity, zone = candidates
        for price in (swing, liquidity, (zone.bottom if side > 0 else zone.top) if zone else None):
            if price is not None and side * (price - quote) > 0:
                levels.add(price)
    return sorted(levels, reverse=side < 0)
