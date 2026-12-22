"""One deterministic assessment and action hierarchy for open positions."""

from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta
from math import isfinite

from fx_trading_platform.config.settings import RiskSettings, TradeManagementSettings
from fx_trading_platform.financial_engineering.setup_thesis import SetupConfirmation
from fx_trading_platform.financial_engineering.thesis import ThesisAssessment, ThesisState
from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS
from fx_trading_platform.mt5.models import SymbolSpec
from fx_trading_platform.strategies.market import momentum_scores
from fx_trading_platform.signals.sl_tp_calculator import round_behind_level, structural_objectives
from fx_trading_platform.technical_analysis.mtf_analyzer import MTFAnalysisResult, TimeframeAnalysis
from fx_trading_platform.trade_monitoring.runner import assess_runner
from fx_trading_platform.trade_monitoring.management import (
    ManagementDecision, ReversalEvidence, ReversalState, decide_management,
)


@dataclass
class IntelligenceState(ReversalState):
    profitable_seconds: float = 0.
    observed_seconds: float = 0.
    last_sample: str = ""
    last_sample_positive: bool = False
    runner_active: bool = False
    runner_bars: int = 0
    impulses: list[float] = field(default_factory=list)
    momentum_condition: str = "Unavailable"
    health: str = ""
    thesis_bar: str = ""
    first_invalidation: dict = field(default_factory=dict)
    adverse_bars: int = 0
    breach_bars: int = 0
    supportive_bars: int = 0
    best_closed_r: float = 0
    progress_at: str = ""
    target_adjustments: int = 0
    policy_key: str = ""
    setup_confirmation: dict = field(default_factory=dict)
    dynamic_setup_confirmation: dict = field(default_factory=dict)
    confirmed_opposition_bars: int = 0
    continuation_bars: int = 0
    highest_r: float = 0.0
    lowest_r: float = 0.0
    target_extensions: int = 0
    stop_advancements: int = 0
    last_extension_bar: str = ""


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
    setup_thesis: dict | None = None
    cost_distance: float = 0.0


@dataclass(frozen=True)
class PositionContext:
    mtf: MTFAnalysisResult | None = None
    fundamental_outlook: str | None = None
    approved_direction: str | None = None
    blackout: bool = False
    macro_summary: str | None = None
    headlines: tuple[str, ...] = ()
    relative_strength: dict = field(default_factory=dict)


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
        if not shadow or not settings.setup_thesis_shadow_enabled or not thesis or thesis.get("native") or baseline.thesis is None:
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
        previous_bar: TimeframeAnalysis | None = None, runner_research: str | None = None,
        missing_timeframes: tuple[str, ...] = (),
    ) -> IntelligenceDecision:
        evidence = evidence or ReversalEvidence()
        side = 1 if position.direction == "BUY" else -1
        distance = side * (position.entry - position.initial_sl)
        current_r = side * (position.quote - position.entry) / distance if distance > 0 else 0.0
        hold = ManagementDecision("HOLD", current_r, evidence, 0, reason="Maintain existing broker protection")
        state.runner_active = False
        if emergency or distance <= 0 or position.initial_sl <= 0 or position.current_sl <= 0:
            reason = "Emergency control owns the position" if emergency else "Original or current protective stop unavailable"
            return IntelligenceDecision(None, replace(hold, reason=reason), bar_key, False, {})

        previous_sample = datetime.fromisoformat(state.last_sample) if state.last_sample else None
        if previous_sample is None or now > previous_sample:
            elapsed = (now-previous_sample).total_seconds() if previous_sample else 0.
            if elapsed <= 2*settings.position_poll_seconds:
                state.observed_seconds += elapsed
                if state.last_sample_positive and current_r > 0:
                    state.profitable_seconds += elapsed
            state.last_sample, state.last_sample_positive = now.isoformat(), current_r > 0
        state.highest_r = max(state.highest_r, current_r)
        state.lowest_r = min(state.lowest_r, current_r)
        if missing_timeframes:
            reason = f'Fresh closed candles unavailable for {", ".join(missing_timeframes)}'
            return IntelligenceDecision(None, replace(hold, reason=reason), bar_key, False, {})
        dynamic = settings.adaptive_management_enabled and settings.dynamic_management_enabled

        policy = settings.model_dump_json(exclude={
            "setup_thesis_shadow_enabled", "review_horizon_hours", "position_poll_seconds", "runner_latency_seconds",
            "runner_room_atr", "runner_start_r", "runner_giveback",
        })
        policy_key = policy
        if state.policy_key and state.policy_key != policy_key:
            state.runner_bars = 0
            state.last_bar, state.activated, state.consecutive, state.previous_evidence = "", False, 0, {}
            state.adverse_bars = state.breach_bars = state.supportive_bars = 0
            state.confirmed_opposition_bars = state.continuation_bars = 0
        state.policy_key = policy_key
        if not bar_key:
            state.consecutive = 0

        mtf = context.mtf
        setup = position.setup_thesis or {}
        native = setup.get("native")
        timeframe = setup["timeframe"] if native else "M5"
        interval = timedelta(seconds=TIMEFRAME_SECONDS[timeframe])
        bullish = side > 0
        aligned, opposite = ("BULLISH", "BEARISH") if bullish else ("BEARISH", "BULLISH")
        structural = position.thesis_level
        level = position.initial_sl
        if structural is not None and (position.entry - structural) * side > 0:
            level = structural if (structural - level) * side > 0 else level
        opposing = {k: v for k, v in evidence.weights.items()}
        reference = bar if native else ((mtf.timeframes.get("H1") or mtf.timeframes.get("M30")) if mtf else None)
        if reference and (reference.structure.choch_bearish if bullish else reference.structure.choch_bullish):
            opposing["opposing_h1_change_of_character"] = 30
        if not native and mtf and mtf.primary_bias == opposite and mtf.entry_bias == opposite:
            opposing["opposing_setup_and_entry_bias"] = 20
        if context.fundamental_outlook == opposite:
            opposing.setdefault("adverse_fundamental_context", 10)
        if not native and context.approved_direction == ("SELL" if bullish else "BUY"):
            opposing.setdefault("opposing_approved_signal", 15)
        directional = {}
        continuation = {}
        meaningful = False
        if dynamic and bar and bar_key:
            directional, continuation, meaningful = _directional_evidence(settings, bar, previous_bar, side, opposing)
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
            support.append(f"Closed {timeframe} continuation break")
        if bar and side * bar.indicators.macd_hist > 0:
            support.append(f"Closed {timeframe} momentum agrees")
        if context.fundamental_outlook == aligned:
            support.append("Strong instrument fundamentals agree")
        strengthening = (current_r > 0 and len(support) >= 3 and not technical and not adverse
                         and "momentum_deterioration" not in opposing)

        new_bar = bool(bar and bar_key and bar_key != state.thesis_bar)
        breached = bar is not None and side * (bar.indicators.close - level) <= 0
        setup_invalidated = False
        setup = position.setup_thesis
        if (dynamic and settings.early_loss_exit_enabled and setup and not setup.get("shadow_only")
                and side * (position.entry - setup["level"]) > 0):
            frame = bar if setup["timeframe"] == "M5" else (mtf.timeframes.get(setup["timeframe"]) if mtf else None)
            confirmation = SetupConfirmation(**state.dynamic_setup_confirmation)
            if frame is not None and confirmation.observe(setup, frame, position.opened_at, now, side):
                state.dynamic_setup_confirmation = asdict(confirmation)
            setup_invalidated = confirmation.invalidated
        strategy_exit = None
        if dynamic and native and bar and bar_key:
            strategy_exit = _strategy_exit(setup, context, position, bar, now, side, interval, current_r)
        consecutive = False
        if new_bar:
            consecutive = not state.thesis_bar or (
                datetime.fromisoformat(bar_key) - datetime.fromisoformat(state.thesis_bar) == interval
            )
            state.thesis_bar = bar_key
            state.breach_bars = (state.breach_bars if consecutive else 0) + 1 if breached else 0
            state.adverse_bars = (state.adverse_bars if consecutive else 0) + 1 if adverse else 0
            state.supportive_bars = (state.supportive_bars if consecutive else 0) + 1 if strengthening else 0
            strong_opposition = adverse and meaningful and spread_ok
            state.confirmed_opposition_bars = (state.confirmed_opposition_bars if consecutive else 0) + 1 if strong_opposition else 0
            state.continuation_bars = (state.continuation_bars if consecutive else 0) + 1 if continuation and not technical else 0
            closed_r = side * (bar.indicators.close - position.entry) / distance
            if closed_r >= state.best_closed_r + .25:
                state.best_closed_r, state.progress_at = closed_r, bar_key
        progress = datetime.fromisoformat(state.progress_at) if state.progress_at else position.opened_at
        stagnating = bool(new_bar and now - progress >= (12 * interval) and current_r < state.best_closed_r + .25)
        invalidated = state.health == ThesisState.INVALIDATED or state.breach_bars >= settings.confirmation_bars or setup_invalidated or bool(strategy_exit)
        if invalidated:
            boundary = setup["level"] if setup_invalidated else level
            explanation = strategy_exit or (f"Entry setup invalidated on closed {setup['timeframe']} candles"
                                            if setup_invalidated else
                                            f"Original level {level:g} breached on confirmed {timeframe} closes")
            if not state.first_invalidation:
                if state.health == ThesisState.INVALIDATED:
                    explanation = "Prior invalidation remains in effect (original trigger unavailable)"
                state.first_invalidation = dict(level=boundary, reason=explanation, bar=bar_key,
                                                observed_at=now.isoformat())
            first = state.first_invalidation
            thesis = ThesisAssessment(ThesisState.INVALIDATED, first["level"], (first["reason"],), 100)
        elif technical or sum(opposing.values()) >= 30 or breached:
            thesis = ThesisAssessment(ThesisState.DETERIORATING, level,
                                      (*opposing, *((f"Closed {timeframe} tested the original thesis boundary",) if breached else ())),
                                      min(100, sum(opposing.values()) + (20 if breached else 0)))
        elif native and state.health in (ThesisState.DETERIORATING, ThesisState.RECOVERING) and (
                not new_bar or state.health == ThesisState.DETERIORATING or len(support) < 2):
            recovering = bool(bar and len(support) >= 2 and not breached)
            thesis = ThesisAssessment(ThesisState.RECOVERING if recovering else ThesisState.DETERIORATING,
                                      level, tuple(support) or ("Awaiting renewed structural support",),
                                      min(100, 20 * len(support)))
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

        atr = bar.indicators.atr_14 if bar and bar_key else 0.0
        atr = atr if isfinite(atr) and atr > 0 else 0.0
        levels = structural_objectives(mtf, side, position.quote)
        buffer = max(settings.structure_buffer_atr * atr, 2 * spec.trade_tick_size)
        swings = [s for s in bar.structure.swings if s.kind == ("LOW" if bullish else "HIGH")
                  and s.label == ("HL" if bullish else "LH") and _after_open(s.timestamp, position.opened_at)] if atr else []
        structural_stop = round_behind_level(swings[-1].price - side * buffer, side, spec) if swings else None
        continuation_break = bar and (bar.structure.bos_bullish if bullish else bar.structure.bos_bearish)
        healthy = thesis and thesis.state in (ThesisState.HEALTHY, ThesisState.STRENGTHENING)
        favourable = side * (position.quote - position.entry)
        near_objective = atr and any(0 < side * (objective - position.quote) <= atr
                                     for objective in [position.target, *levels] if objective > 0)
        legacy = decide_management(
            settings, risk, state, direction=position.direction, entry=position.entry, initial_sl=position.initial_sl,
            current_sl=position.current_sl, target=position.target, quote=position.quote, spec=spec,
            spread_ok=spread_ok, volume=position.volume, partial_taken=position.partial_taken, bar_key=bar_key,
            evidence=evidence, contiguous=contiguous,
            reversal_ready=bool(atr and favourable >= atr),
            breakeven_ready=bool(atr and healthy and (
                (structural_stop is not None and side * (structural_stop - position.entry) >= 0)
                or (continuation_break and side * (bar.indicators.close - position.entry) >= atr)
            )),
            partial_ready=bool(bar_key and not context.blackout
                               and (near_objective or state.adverse_bars >= settings.confirmation_bars)),
        )
        action, references = self._choose(
            settings, state, position, context, spec, side, thesis, legacy,
            opposing, bar_key, new_bar, spread_ok, stagnating, dynamic, continuation,
            atr, buffer, structural_stop, swings[-1].price if swings else None, levels,
        )
        if (strategy_exit and settings.reversal_enabled and settings.early_loss_exit_enabled and spread_ok
                and side * (position.quote - position.current_sl) > 0
                and (not position.target or side * (position.target - position.quote) > 0)):
            action = replace(action, action="THESIS_EXIT", stop=None, target=None, close_volume=0,
                             reason=strategy_exit)
        if not dynamic and bar and bar_key:
            # Attribute pullback stops under the older policy without changing its votes.
            directional, continuation, _ = _directional_evidence(settings, bar, previous_bar, side, {})
        if dynamic or directional:
            age = now - datetime.fromisoformat(bar_key) if bar_key else None
            fresh = age is not None and interval <= age < 2 * interval
            proposal, runner = assess_runner(
                settings, state, position, context, spec, action, side=side, healthy=healthy,
                eligible=bool(dynamic and fresh and spread_ok and bar and bar.indicators.atr_ratio > 0
                              and bar.indicators.atr_ratio <= 2 and not invalidated),
                new_bar=new_bar, consecutive=consecutive, bar_key=bar_key, directional=directional,
                continuation=continuation, atr=atr, structural_stop=structural_stop,
                levels=levels, buffer=buffer, retention=runner_research or "adaptive",
            )
        if dynamic:
            references["runner_shadow"] = {**runner, "proposal": asdict(proposal)}
            if runner_research:
                action = proposal
            confirmations = state.confirmed_opposition_bars if bar_key else 0
            reversal = ("Confirmed reversal" if confirmations >= settings.confirmation_bars else
                        "Developing reversal" if confirmations or technical else
                        "Heikin-Ashi exhaustion" if directional.get("heikin_ashi_strength") == "Exhausting" else
                        "Momentum exhaustion" if directional.get("momentum") in {"Weakening", "Diverging"}
                        else "No confirmed opposition")
            references.update(directional, reversal_assessment=reversal, reversal_confidence=min(100, sum(opposing.values())),
                              reversal_evidence=opposing, reversal_bars=confirmations,
                              highest_r=state.highest_r, lowest_r=state.lowest_r,
                              protected_r=side * (position.current_sl - position.entry) / distance)
        references["thesis_check"] = {
            "timeframe": timeframe, "entry": position.entry, "initial_sl": position.initial_sl,
            "setup_level": setup.get("level") if setup else None, "effective_level": level,
            "closed_price": bar.indicators.close if bar and bar_key else None,
            "breach_bars": state.breach_bars, "required": settings.confirmation_bars,
            "opposition": opposing, "support": support, "strategy_trigger": strategy_exit,
            "spread_ok": spread_ok, "first_invalidation": state.first_invalidation or None,
        }
        return IntelligenceDecision(thesis, action, bar_key, stagnating, references)

    @staticmethod
    def _choose(settings, state, position, context, spec, side, thesis, legacy,
                opposing, bar_key, new_bar, spread_ok, stagnating, dynamic, continuation,
                atr, buffer, structural_stop, swing_price, levels):
        hold = replace(legacy, action="HOLD", stop=None, close_volume=0, reason="Maintain existing broker protection")
        if side * (position.quote - position.current_sl) <= 0 or (
            position.target and side * (position.target - position.quote) <= 0
        ):
            return replace(hold, reason="Broker stop or target is already at the executable quote"), {}
        enhanced_exit = dynamic and (settings.early_loss_exit_enabled if legacy.current_r <= 0 else settings.early_profit_exit_enabled)
        opposing_bars = state.confirmed_opposition_bars if enhanced_exit else state.adverse_bars
        exit_window = bool(bar_key) if enhanced_exit else new_bar
        if (settings.adaptive_management_enabled and settings.reversal_enabled and spread_ok and exit_window
                and opposing_bars >= settings.confirmation_bars
                and thesis and thesis.state == ThesisState.INVALIDATED):
            return ManagementDecision("THESIS_EXIT", legacy.current_r, ReversalEvidence(opposing), opposing_bars,
                                      reason="Confirmed original thesis breach"), {}
        if (dynamic and settings.early_profit_exit_enabled and settings.reversal_enabled and state.activated
                and spread_ok and bar_key and legacy.current_r > 0
                and state.confirmed_opposition_bars >= settings.confirmation_bars):
            return ManagementDecision("REVERSAL", legacy.current_r, ReversalEvidence(opposing),
                                      state.confirmed_opposition_bars, reason="Confirmed setup-timeframe reversal while profit remains"), {}
        if legacy.action == "REVERSAL" and not (dynamic and settings.early_profit_exit_enabled):
            return replace(legacy, reason="Existing reversal policy confirmed opposing evidence"), {}
        if not settings.adaptive_management_enabled:
            return replace(legacy, reason={
                "HOLD": hold.reason, "BREAKEVEN": "Confirmed structure supports break-even",
                "PARTIAL_TP": "Partial profit near a structural objective or under confirmed opposition",
            }[legacy.action]), {}
        if not spread_ok:
            return replace(hold, reason="Spread is outside management limits"), {}
        if settings.reversal_enabled and new_bar and stagnating and opposing_bars >= settings.confirmation_bars:
            return ManagementDecision("TIME_EXIT", legacy.current_r, ReversalEvidence(opposing), state.adverse_bars,
                                      reason="No closed-bar progress and confirmed opposition"), {}
        if legacy.action == "BREAKEVEN":
            return replace(legacy, reason="Confirmed structure supports break-even"), {}
        if not bar_key or not atr or context.blackout or (not new_bar and not dynamic):
            return hold, {}

        distance_min = max(spec.min_stop_distance(), spec.trade_freeze_level * spec.point)
        refs = {"confirmed_trailing_swing": swing_price, "profit_levels": levels, "atr_buffer": buffer}
        healthy = thesis and thesis.state in (ThesisState.HEALTHY, ThesisState.STRENGTHENING)
        stop = None
        step_atr = settings.stop_improvement_atr if dynamic and settings.progressive_stop_enabled else .5
        stop_step = max(step_atr * atr, spec.trade_tick_size)
        if (structural_stop is not None and legacy.current_r > 0 and healthy
                and side * (structural_stop - position.entry) >= 0
                and side * (structural_stop - position.current_sl) >= stop_step - 1e-10
                and side * (position.quote - structural_stop) > distance_min):
            stop = structural_stop

        setup = position.setup_thesis or {}
        native = setup.get("native")
        extension_allowed = not native or (
            setup.get("family") in {"breakout", "trend", "relative"}
            and context.fundamental_outlook == ("BULLISH" if side > 0 else "BEARISH")
            and stop is not None and settings.progressive_stop_enabled
            and side * (stop - position.entry) > position.cost_distance
        )
        if (extension_allowed and dynamic and settings.dynamic_tp_enabled and healthy and position.target and continuation
                and bar_key != state.last_extension_bar
                and state.continuation_bars >= settings.confirmation_bars
                and distance_min < side * (position.target - position.quote) <= settings.expansion_approach_atr * atr
                and side * (position.quote - position.current_sl) > distance_min):
            lock = stop if settings.progressive_stop_enabled else None
            protected = lock if lock is not None else position.current_sl
            if side * (protected - position.entry) > 0:
                for level in levels:
                    target = round_behind_level(level - side * buffer, side, spec)
                    if (side * (target - position.target) >= max(settings.expansion_step_atr * atr, spec.trade_tick_size) - 1e-10
                            and side * (target - position.quote) > max(distance_min, buffer)):
                        return replace(hold, action="EXPAND_TARGET", stop=lock, target=target,
                                       evidence=ReversalEvidence(continuation), confirmations=state.continuation_bars,
                                       reason="Confirmed continuation toward the next structural target"), {
                            **refs, "extension_level": level,
                        }

        if not new_bar:
            return hold, refs
        if stop is not None:
            return replace(hold, action="TRAIL_STOP", stop=stop, reason="Confirmed favorable swing on the management timeframe with ATR buffer"), refs

        nearest = levels[0] if levels else None
        if legacy.action == "PARTIAL_TP":
            return replace(legacy, reason="Partial profit near opposing liquidity or under confirmed opposition"), refs

        if nearest is not None and position.target and state.target_adjustments < 2:
            candidate = round_behind_level(nearest - side * buffer, side, spec)
            shift = side * (candidate - position.target)
            protected = side * (position.current_sl - position.entry) >= -1e-10
            if side * (candidate - position.quote) > max(distance_min, buffer):
                step = max(.5 * atr, spec.trade_tick_size)
                if (not native and not (dynamic and settings.dynamic_tp_enabled) and shift >= step - 1e-10
                        and protected and state.supportive_bars >= settings.confirmation_bars):
                    return replace(hold, action="ADJUST_TARGET", target=candidate,
                                   reason="Confirmed continuation supports the next liquidity objective"), refs
                if shift <= -step + 1e-10 and state.adverse_bars >= settings.confirmation_bars:
                    return replace(hold, action="ADJUST_TARGET", target=candidate,
                                   reason="Confirmed opposition favors the nearer structural objective"), refs
        return hold, refs


def _directional_evidence(settings, bar, previous, side, opposing):
    ind, structure = bar.indicators, bar.structure
    aligned = "BULLISH" if side > 0 else "BEARISH"
    atr = ind.atr_14
    if not isfinite(atr) or atr <= 0:
        return {}, {}, False
    prior = previous.indicators if previous else None
    change = side * (ind.close - prior.close) if prior else 0
    histogram = side * ind.macd_hist
    hist_change = side * (ind.macd_hist - prior.macd_hist) if prior else 0
    rsi_change = side * (ind.rsi_14 - prior.rsi_14) if prior else 0
    di = side * (ind.plus_di_14 - ind.minus_di_14)
    accelerating = prior is not None and hist_change > 0 and rsi_change >= 0
    weakening = prior is not None and (hist_change < 0 and rsi_change < 0)
    opposing_momentum = prior is not None and (weakening or (histogram < 0 and di < 0))
    supportive_momentum = histogram > 0 and di > 0 and ind.adx_14 >= 20 and not weakening
    opposing_structure = structure.bos_bearish or structure.choch_bearish if side > 0 else (
        structure.bos_bullish or structure.choch_bullish
    )
    supportive_structure = structure.trend == aligned or (structure.bos_bullish if side > 0 else structure.bos_bearish)

    ha_direction = "Unavailable"
    ha_follow_through = ha_reversal = ha_exhaustion = False
    ha_body_atr = ha_extension_wick_atr = ha_retracement_wick_atr = None
    if len(bar.ha_candles) >= 2:
        first, last = bar.ha_candles[-2:]
        open_, high, low, close = last
        body = side * (close - open_)
        prior_body = side * (first[3] - first[0])
        extension_wick = high - max(open_, close) if side > 0 else min(open_, close) - low
        retracement_wick = min(open_, close) - low if side > 0 else high - max(open_, close)
        ha_body_atr = body / atr
        ha_extension_wick_atr = extension_wick / atr
        ha_retracement_wick_atr = retracement_wick / atr
        ha_direction = "Bullish" if close > open_ else "Bearish" if close < open_ else "Neutral"
        ha_follow_through = (prior_body > 0 and body >= max(.25 * atr, .65 * prior_body)
                             and retracement_wick <= .5 * body and extension_wick <= body)
        ha_reversal = body <= -.15 * atr
        ha_exhaustion = (prior_body > 0 and 0 <= body < .5 * prior_body
                         and extension_wick >= max(body, .2 * atr))

    if ha_reversal:
        opposing["heikin_ashi_reversal"] = 20
    if opposing_momentum:
        opposing.setdefault("momentum_deterioration", 15)
    if change <= -.35 * atr:
        opposing.setdefault("adverse_atr_move", 15)
    meaningful = ((opposing_structure or change <= -.35 * atr)
                  and (ha_reversal or not settings.require_heikin_ashi)
                  and (opposing_momentum or not settings.require_momentum))
    continuation = {}
    if (supportive_structure and not opposing_structure and ind.atr_ratio <= 2
            and not ha_reversal and not ha_exhaustion and not opposing_momentum
            and (ha_follow_through or not settings.require_heikin_ashi)
            and (supportive_momentum or not settings.require_momentum)):
        continuation = {"directional_structure": 35, "normal_volatility": 10}
        if ha_follow_through:
            continuation["heikin_ashi_follow_through"] = 25
        if supportive_momentum:
            continuation["directional_momentum"] = 30
    momentum = ("Opposing" if histogram < 0 and di < 0 else "Diverging" if weakening and change > 0 else
                "Weakening" if weakening else
                "Accelerating" if accelerating else "Supportive" if supportive_momentum else "Mixed")
    ha_strength = ("Opposing" if ha_reversal else "Exhausting" if ha_exhaustion else
                   "Supportive" if ha_follow_through else "Mixed" if ha_body_atr is not None else "Unavailable")
    return {"heikin_ashi": ha_direction, "heikin_ashi_strength": ha_strength,
            "momentum": momentum, "ha_body_atr": ha_body_atr,
            "ha_extension_wick_atr": ha_extension_wick_atr, "ha_retracement_wick_atr": ha_retracement_wick_atr,
            "m5_move_atr": change / atr, "directional_macd_change": hist_change, "directional_rsi_change": rsi_change,
            "closed_price": ind.close, "atr_ratio": ind.atr_ratio, "adx": ind.adx_14, "directional_di": di}, continuation, meaningful


def _after_open(value: str, opened_at: datetime) -> bool:
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        return False
    return stamp.tzinfo is not None and stamp >= opened_at


def _strategy_exit(setup, context, position, bar, now, side, interval, current_r):
    frame = context.mtf.closed_candles.get(setup["timeframe"]) if context.mtf else None
    if frame is not None and len(frame) >= 22 and now - position.opened_at >= 3*interval:
        closes = frame.close
        if setup.get("strategy") in {"compression", "donchian_turtle", "opening_range"}:
            level = setup.get("technical", {}).get("reclaim")
            if level and all(side*(value-level) < 0 for value in closes.tail(2)) and side*bar.indicators.macd_hist < 0:
                return "Two closes back inside the original breakout with opposing momentum"
        if setup.get("strategy") in {"ma_trend", "time_series_momentum", "fibonacci_trend"}:
            average = closes.ewm(span=20, adjust=False).mean()
            lost_trend = (side*(closes-average).tail(3) < 0).all()
            if lost_trend and side*(closes.iloc[-1]-closes.iloc[-13]) < 0 and side*bar.indicators.macd_hist < 0:
                return "Three closes through EMA20 with reversed momentum on the setup frame"
    if "channel_exit" in setup and frame is not None:
        period = setup["channel_exit"]
        if len(frame) >= period + 1:
            previous = frame.iloc[-period - 1:-1]
            boundary = previous.low.min() if side > 0 else previous.high.max()
            if side * (bar.indicators.close - boundary) <= 0:
                return f"Closed beyond the opposite {period}-bar Donchian channel"
    if "momentum_horizons" in setup and frame is not None:
        scores = momentum_scores(frame.close, setup["momentum_horizons"])
        if scores and (side * sum(scores) / len(scores) < .10 or sum(side * score > 0 for score in scores) <= 2):
            return "Daily momentum has materially deteriorated"
    if "relative_horizon" in setup:
        strength = context.relative_strength.get(setup["relative_horizon"])
        if strength and side * strength["gap"] <= .05:
            return "Original relative currency divergence has dissipated"
    age = now - position.opened_at
    if setup.get("strategy") == "opening_range" and setup.get("technical", {}).get("session"):
        opened = datetime.fromisoformat(setup["technical"]["setup_key"].split("/", 1)[1])
        if now >= opened + timedelta(hours=3) and side * bar.indicators.macd_hist <= 0:
            return "Opening impulse faded after the session opportunity window"
    if setup.get("family") == "reversion" and age >= setup["expected_bars"] * interval:
        if current_r <= 0 and side * bar.indicators.macd_hist <= 0:
            return "Range equilibrium recovery failed within the development window"
    if "timeout_bars" in setup and now - position.opened_at >= setup["timeout_bars"] * interval:
        if current_r < .5 and side * bar.indicators.macd_hist <= 0:
            return "Scalping momentum expired without sufficient price progress"
    return None
