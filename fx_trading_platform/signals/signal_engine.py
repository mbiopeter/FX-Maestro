"""Unified 100-point explainable signal generation engine."""

from __future__ import annotations

import uuid
from collections import deque
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Literal

import pandas as pd

from fx_trading_platform.config.instruments import InstrumentDefinition
from fx_trading_platform.config.settings import SignalSettings, TradingMode
from fx_trading_platform.financial_engineering.setup_thesis import entry_thesis
from fx_trading_platform.fundamental_analysis.fundamental_engine import InstrumentFundamentalContext
from fx_trading_platform.gold_analysis.gold_engine import GoldIntelligenceReport
from fx_trading_platform.market_data.data_service import MarketSnapshot
from fx_trading_platform.signals.intraday import choose_direction
from fx_trading_platform.signals.entry_confirmation import (
    EntryConfirmationResult, EntryConfirmer, PullbackConfirmation, confirmed_m5_pullback,
    confirmed_m5_retest, fresh_m5_sequence, pullback_still_confirmed,
)
from fx_trading_platform.signals.sl_tp_calculator import (
    SLTPCalculator, SLTPPlan, objective_sources, reprice_structural_bracket,
)
from fx_trading_platform.strategies import BaseStrategy, StrategyResult, enabled_strategies
from fx_trading_platform.strategies.additional import CandleStrategy
from fx_trading_platform.technical_analysis.mtf_analyzer import MarketCondition, MTFAnalysisResult


ReplayEntryPolicy = Literal["current", "m5_retest", "setup_stop", "cleared_objective"]


def _confirmed_objective_clearance(
    mtf: MTFAnalysisResult, prior_mtf: MTFAnalysisResult, direction: str, now: datetime, bid: float,
    plan: SLTPPlan,
) -> PullbackConfirmation | None:
    target = plan.diagnostics.get("tp1")
    if not target or not any(source["timeframe"] in ("H4", "D1") for source in target["sources"]):
        return None
    candles = fresh_m5_sequence(mtf, now)
    if candles is None:
        return None
    prior, breakout, hold = candles.itertuples(index=False)
    side = 1 if direction == "BUY" else -1
    levels = objective_sources(prior_mtf, side, prior.close)
    if not levels:
        return None
    obstacle = (min if side > 0 else max)(levels)
    if all(side * (price - obstacle) > 0 for price in (breakout.close, hold.close, bid)):
        return PullbackConfirmation(pd.to_datetime(hold.timestamp, utc=True).isoformat(), obstacle)
    return None


@dataclass(frozen=True)
class ReclaimBracket:
    setup: tuple[str, str, str]
    bar_open: str
    entry: float
    plan: SLTPPlan


class SignalDecision(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    WAIT = "WAIT"
    REJECT = "REJECT"


@dataclass(frozen=True)
class UnifiedSignal:
    signal_id: str
    canonical_symbol: str
    broker_symbol: str
    direction: str          # BUY, SELL, NONE
    decision: SignalDecision
    score: float            # 0..100
    confidence: float       # 0..1
    strategy_name: str
    entry_price: float | None
    sl_price: float | None
    tp1_price: float | None
    tp2_price: float | None
    risk_reward: float | None
    timeframe: str
    score_breakdown: dict[str, float]
    evidence: dict[str, Any]
    reason: str
    mode: str
    created_at: str
    agreeing_strategies: list[str] = field(default_factory=list)

    @property
    def opportunity_key(self) -> str:
        return f"{self.canonical_symbol}:{self.created_at[:13]}"


class SignalEngine:
    """Scores enabled strategy candidates with shared market context."""

    _selection = None  # Installed only by historical simulation.

    def __init__(
        self,
        settings: SignalSettings,
        strategies: list[BaseStrategy] | None = None,
        entry_confirmer: EntryConfirmer | None = None,
        sl_tp_calculator: SLTPCalculator | None = None,
        *,
        replay_entry_policy: ReplayEntryPolicy = "current",
        replay_baseline: bool = False,
    ) -> None:
        self.settings = settings
        self._overrides = strategies
        self.entry_confirmer = entry_confirmer or EntryConfirmer()
        self.replay_entry_policy = replay_entry_policy
        self.replay_baseline = replay_baseline
        self._reclaim_bracket: ReclaimBracket | None = None
        self._clearance_history: deque[tuple[str, datetime, MTFAnalysisResult]] = deque(maxlen=2)
        self.sl_tp_calculator = sl_tp_calculator or SLTPCalculator(setup_stop=replay_entry_policy == "setup_stop")

    @property
    def strategies(self) -> list[BaseStrategy]:
        return enabled_strategies(self.settings, self._overrides)

    def evaluate(
        self,
        defn: InstrumentDefinition,
        snapshot: MarketSnapshot,
        mtf: MTFAnalysisResult,
        fundamental_ctx: InstrumentFundamentalContext,
        currency_strength_diff: float,
        gold_report: GoldIntelligenceReport | None = None,
        news_blackout: tuple[bool, str | None] = (False, None),
        min_risk_reward: float = 2.0,
        mode: TradingMode = TradingMode.DEMO,
        now_utc: datetime | None = None,
    ) -> UnifiedSignal:
        research = self._selection
        if (research or self.replay_baseline) and mode.value != "BACKTEST":
            raise ValueError("Historical selection is replay-only")
        now = now_utc or datetime.now(timezone.utc)
        now_iso = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        sig_id = f"sig-{defn.canonical}-{uuid.uuid4().hex[:10]}"
        w = self.settings.weights

        clearance_reference = None
        if self.replay_entry_policy == "cleared_objective":
            clearance_reference = next(
                (history for symbol, timestamp, history in self._clearance_history
                 if symbol == defn.canonical and timestamp == now - timedelta(minutes=10)),
                None,
            )
            self._clearance_history.append((defn.canonical, now, mtf))

        daily_bias = mtf.daily_bias
        daily_direction = {"BULLISH": "BUY", "BEARISH": "SELL"}.get(daily_bias)

        # Only historical comparisons can request the legacy D1 gate.
        intraday = not self.replay_baseline and research is None
        context = {"daily_bias": daily_bias, "htf_bias": mtf.htf_bias, "primary_bias": mtf.primary_bias}
        active_results: list[StrategyResult] = []
        daily_blocked = False
        active_engines = self.strategies
        new_engine_names = {strat.name for strat in active_engines if isinstance(strat, CandleStrategy)}
        strategy_view = replace(mtf, intraday_selection=intraday)
        for strat in active_engines:
            res = strat.evaluate(strategy_view, snapshot.tick.mid)
            if res.direction not in ("BUY", "SELL"):
                continue
            side = 1 if res.direction == "BUY" else -1
            if res.invalidation_price is not None and side * (snapshot.tick.mid - res.invalidation_price) <= 0:
                continue
            active_results.append(res)

        if research:
            quality, active_results = research.choose(
                active_results, mtf, daily_direction, snapshot, fundamental_ctx, now
            )
        elif self.replay_baseline and active_results:
            active_results = [r for r in active_results if r.direction == daily_direction]
            daily_blocked = not active_results
        elif active_results:
            active_results, evidence, margin = choose_direction(active_results, mtf, daily_direction)
            context["intraday"] = evidence
            context["direction_margin"] = margin
        if not active_results:
            reason = "No strategy produced an active directional setup."
            if research:
                reason = "WAIT: No unambiguous eligible research setup."
            if "intraday" in context:
                reason = "WAIT: Insufficient or conflicting intraday evidence for available setups."
            if daily_blocked:
                reason = (
                    f"WAIT: Closed D1 bias permits {daily_direction} setups only."
                    if daily_direction else "WAIT: A directional closed D1 bias is required."
                )
            return UnifiedSignal(
                signal_id=sig_id,
                canonical_symbol=defn.canonical,
                broker_symbol=snapshot.broker_symbol,
                direction="NONE",
                decision=SignalDecision.WAIT,
                score=0.0,
                confidence=0.0,
                strategy_name="none",
                entry_price=None,
                sl_price=None,
                tp1_price=None,
                tp2_price=None,
                risk_reward=None,
                timeframe="H1",
                score_breakdown={},
                evidence=context,
                reason=reason,
                mode=mode.value,
                created_at=now_iso,
            )

        chosen_group = active_results
        lead = chosen_group[0] if research else max(chosen_group, key=lambda r: r.confidence)
        direction = lead.direction
        agreeing_names = [r.strategy_name for r in chosen_group]

        # Mandatory safety checks before/alongside scoring
        safety_failures: list[str] = []
        if snapshot.is_stale or not snapshot.market_open:
            safety_failures.append("Stale market data or market closed")
        if news_blackout[0]:
            safety_failures.append(news_blackout[1] or "Economic news blackout active")
        if mtf.overall_condition == MarketCondition.ABNORMAL_VOLATILITY:
            safety_failures.append("Abnormal volatility condition detected")

        if defn.is_gold and gold_report is not None:
            if not gold_report.session_tradable:
                safety_failures.append(f"Gold session {gold_report.session_name} is restricted")
            if not gold_report.spread_acceptable:
                safety_failures.append(f"Gold spread ${gold_report.spread_dollars:.3f} exceeds limit")
            if gold_report.atr_regime == "ABNORMAL_SPIKE":
                safety_failures.append("Gold ATR volatility spike")

        # Entry confirmation on M5/M1
        entry_conf: EntryConfirmationResult = self.entry_confirmer.confirm(direction, defn, mtf, snapshot)
        pullback = confirmed_m5_pullback(mtf, direction, now)
        candle_setup_agrees = any(result.strategy_name in new_engine_names for result in chosen_group)
        if not entry_conf.spread_ok:
            safety_failures.append("; ".join(entry_conf.reasons))

        # SL/TP calculation
        instrument_floor = max(min_risk_reward, gold_report.min_rr_required if gold_report else min_risk_reward)
        plan_inputs = dict(
            direction=direction,
            entry_price=entry_conf.entry_price,
            strategy=lead,
            mtf=mtf,
            spec=snapshot.spec,
            respect_invalidation=lead.strategy_name in new_engine_names,
            gold_sl_buffer=gold_report.sl_buffer_dollars if gold_report else None,
            fundamentals=fundamental_ctx,
            discovery_bid=snapshot.tick.bid,
        )
        sl_tp: SLTPPlan = self.sl_tp_calculator.calculate(
            **plan_inputs, min_risk_reward=instrument_floor,
        )

        confirmation_pending = "WAIT: Closed M5 pullback and reclaim pending."
        if self.replay_entry_policy == "m5_retest":
            setup = (defn.canonical, direction, lead.strategy_name)
            original = self._reclaim_bracket
            self._reclaim_bracket = None
            if (
                pullback and sl_tp.tp1_price and not safety_failures
                and pullback_still_confirmed(direction, snapshot.tick.bid, pullback.level)
            ):
                self._reclaim_bracket = ReclaimBracket(setup, pullback.bar_open, entry_conf.entry_price, sl_tp)

            pullback = confirmed_m5_retest(mtf, direction, now, snapshot.tick.bid)
            confirmation_pending = "WAIT: Fresh M5 retest with a better entry pending."
            side = 1 if direction == "BUY" else -1
            if (
                original and pullback and original.setup == setup and original.bar_open == pullback.reclaim_bar
                and side * (original.entry - entry_conf.entry_price) > 0
                and (lead.invalidation_price is None
                     or side * (lead.invalidation_price - original.plan.sl_price) >= 0)
            ):
                quote = snapshot.tick.bid if side > 0 else snapshot.tick.ask
                sl_tp = reprice_structural_bracket(original.plan, side, entry_conf.entry_price, quote,
                                                   snapshot.spec, instrument_floor)
            else:
                pullback = None
        elif self.replay_entry_policy == "cleared_objective":
            pullback = (
                _confirmed_objective_clearance(mtf, clearance_reference, direction, now, snapshot.tick.bid, sl_tp)
                if clearance_reference is not None else None
            )
            confirmation_pending = "WAIT: Closed M5 clearance and hold of the prior objective pending."

        if intraday:
            support = evidence[direction]
            is_countertrend = support["counter"]
        else:
            opposite = "BEARISH" if direction == "BUY" else "BULLISH"
            is_countertrend = (
                mtf.htf_bias == opposite
                or (candle_setup_agrees and mtf.primary_bias == opposite)
                or (research is not None and direction != daily_direction)
            )
        if is_countertrend and not self.settings.allow_countertrend:
            safety_failures.append(f"Countertrend {direction} disabled by settings")

        h1 = mtf.timeframes.get("H1") or next(iter(mtf.timeframes.values()))
        if is_countertrend and not intraday:
            has_rev_confirm = (
                (direction == "BUY" and (h1.structure.choch_bullish or (h1.liquidity.recent_sweep and h1.liquidity.recent_sweep.direction == "BULLISH_SWEEP")))
                or (direction == "SELL" and (h1.structure.choch_bearish or (h1.liquidity.recent_sweep and h1.liquidity.recent_sweep.direction == "BEARISH_SWEEP")))
            )
            if not has_rev_confirm:
                safety_failures.append("Countertrend setup lacks structural CHoCH or liquidity sweep reversal confirmation")

        # Fundamental conflict check
        expected_fund = "BULLISH" if direction == "BUY" else "BEARISH"
        fund_conflicts = fundamental_ctx.has_data and fundamental_ctx.outlook in ("BULLISH", "BEARISH") and fundamental_ctx.outlook != expected_fund

        # --- Explainable 100-Point Scoring ---
        # 1. Higher-timeframe alignment (15)
        if intraday:
            s_htf = w.higher_timeframe_alignment * min(1., .5 + margin / 24)
        elif not is_countertrend and mtf.htf_bias == expected_fund:
            s_htf = w.higher_timeframe_alignment * (0.6 + 0.4 * mtf.htf_alignment_score)
        elif mtf.htf_bias == "NEUTRAL":
            s_htf = w.higher_timeframe_alignment * 0.55
        else:
            s_htf = w.higher_timeframe_alignment * 0.15

        # 2. Market structure (15)
        if intraday:
            struct_pts = .35 + .1 * len(support["structure"]) + .25 * bool(support["shifts"])
        else:
            struct_pts = 0.35
            if (direction == "BUY" and h1.structure.trend == "BULLISH") or (direction == "SELL" and h1.structure.trend == "BEARISH"):
                struct_pts += 0.40
            if (direction == "BUY" and (h1.structure.bos_bullish or h1.structure.choch_bullish)) or (direction == "SELL" and (h1.structure.bos_bearish or h1.structure.choch_bearish)):
                struct_pts += 0.25
        s_struct = w.market_structure * min(1.0, struct_pts)

        # 3. Strategy confirmation (15) - capped diminishing bonus so multiple strategies don't double-count excessively
        strat_factor = min(1.0, lead.confidence * 0.75 + min(2, len(chosen_group) - 1) * 0.12)
        s_strat = w.strategy_confirmation * max(0.0, strat_factor)

        # 4. Entry confirmation (15)
        s_entry = w.entry_confirmation * entry_conf.score_ratio

        # 5. Momentum and volatility (10)
        if intraday:
            mom_ok = len(support["momentum"]) >= 2
        else:
            mom_ok = (direction == "BUY" and h1.indicators.macd_hist > 0 and h1.indicators.adx_14 >= 16) or (
                direction == "SELL" and h1.indicators.macd_hist < 0 and h1.indicators.adx_14 >= 16
            )
        vol_ok = 0.6 <= h1.indicators.atr_ratio <= 2.0
        s_mom = w.momentum_volatility * ((0.6 if mom_ok else 0.2) + (0.4 if vol_ok else 0.1))

        # 6. Fundamental alignment (10)
        if not fundamental_ctx.has_data:
            s_fund = w.fundamental_alignment * 0.3  # Unavailable is NOT neutral-full-credit
        elif fundamental_ctx.outlook == expected_fund:
            s_fund = w.fundamental_alignment * (0.7 + 0.3 * abs(fundamental_ctx.bias_score))
        elif fundamental_ctx.outlook == "NEUTRAL":
            s_fund = w.fundamental_alignment * 0.55
        else:
            s_fund = w.fundamental_alignment * 0.1

        # 7. News quality and impact (10)
        if not fundamental_ctx.has_data:
            s_news = w.news_quality_impact * 0.25
        elif fund_conflicts:
            s_news = w.news_quality_impact * 0.20
        else:
            s_news = w.news_quality_impact * max(0.4, fundamental_ctx.news_quality_score)

        # 8. Currency strength / Gold macro context (5)
        if defn.is_gold and gold_report is not None:
            cs_align = 0.85 if gold_report.macro_bias == expected_fund else (0.5 if gold_report.macro_bias == "NEUTRAL" else 0.2)
            s_cs = w.currency_strength * cs_align
        else:
            cs_aligned = (direction == "BUY" and currency_strength_diff > 0.1) or (direction == "SELL" and currency_strength_diff < -0.1)
            s_cs = w.currency_strength * (0.9 if cs_aligned else (0.5 if abs(currency_strength_diff) <= 0.1 else 0.15))

        # 9. Risk/Reward quality (5)
        if sl_tp.valid:
            rr_factor = min(1.0, 0.6 + max(0.0, sl_tp.risk_reward - min_risk_reward) * 0.25)
        else:
            rr_factor = 0.0
        s_rr = w.risk_reward_quality * rr_factor

        breakdown = {
            "higher_timeframe_alignment": round(s_htf, 2),
            "market_structure": round(s_struct, 2),
            "strategy_confirmation": round(s_strat, 2),
            "entry_confirmation": round(s_entry, 2),
            "momentum_volatility": round(s_mom, 2),
            "fundamental_alignment": round(s_fund, 2),
            "news_quality_impact": round(s_news, 2),
            "currency_strength": round(s_cs, 2),
            "risk_reward_quality": round(s_rr, 2),
        }
        if research:
            breakdown = research.score(quality, entry_conf.score_ratio, rr_factor, fundamental_ctx, direction)
        total_score = round(min(100.0, sum(breakdown.values())), 2)
        threshold = self.settings.countertrend_min_score if (is_countertrend or fund_conflicts) else self.settings.min_signal_score
        if not sl_tp.valid:
            safety_failures.append(sl_tp.reason)

        # Decision classification
        if safety_failures:
            decision = SignalDecision.REJECT
            reason = "REJECTED: " + "; ".join(safety_failures)
        elif pullback is None:
            decision = SignalDecision.WAIT
            reason = confirmation_pending
        elif not pullback_still_confirmed(direction, snapshot.tick.bid, pullback.level):
            decision = SignalDecision.WAIT
            reason = "WAIT: Current bid has lost the M5 reclaim level."
        elif not entry_conf.confirmed:
            decision = SignalDecision.WAIT
            reason = "WAIT: " + "; ".join(entry_conf.reasons)
        elif defn.is_gold and gold_report is not None and not gold_report.price_action_confirmed:
            decision = SignalDecision.WAIT
            reason = "WAIT: Gold price-action confirmation pending."
        elif research and not research.entry_features(
            mtf, snapshot, direction, pullback.level, sl_tp.sl_price, research.efficiency
        ):
            decision = SignalDecision.WAIT
            reason = "WAIT: Research entry quality insufficient."
        elif total_score < threshold:
            decision = SignalDecision.WAIT
            reason = f"WAIT: Score {total_score:.1f}/100 below threshold {threshold:.1f} ({'countertrend/fundamental-conflict' if (is_countertrend or fund_conflicts) else 'standard'})."
        else:
            decision = SignalDecision.BUY if direction == "BUY" else SignalDecision.SELL
            reason = (
                f"APPROVED {decision.value} ({total_score:.1f}/100 >= {threshold:.1f}) via {lead.strategy_name} "
                f"[strategies={','.join(agreeing_names)}; HTF={mtf.htf_bias}; Fund={fundamental_ctx.outlook}; R:R={sl_tp.risk_reward:.2f}]"
            )

        evidence = {
            "agreeing_strategies": agreeing_names,
            "opposing_strategies": [],
            "lead_evidence": lead.evidence,
            "original_entry_zone": lead.entry_zone,
            "entry_atr": mtf.timeframes["M5"].indicators.atr_14 if "M5" in mtf.timeframes else None,
            "position_thesis": entry_thesis(lead, mtf),
            "approval_threshold": threshold,
            "candidate_evidence": {r.strategy_name: r.evidence for r in chosen_group},
            **context,
            "entry_bias": mtf.entry_bias,
            "market_condition": mtf.overall_condition.value,
            "fundamental_summary": fundamental_ctx.summary,
            "fundamental_conflict": fund_conflicts,
            "currency_strength_diff": currency_strength_diff,
            "entry_reasons": entry_conf.reasons,
            "m5_pullback_confirmation_bar": pullback.bar_open if pullback else None,
            "m5_pullback_reclaim_level": pullback.level if pullback else None,
            "gold_report": gold_report.__dict__ if gold_report else None,
            "score_breakdown": breakdown,
            "safety_failures": safety_failures,
            "structural_target_basis": sl_tp.target_basis,
            "structural_bracket": sl_tp.diagnostics,
            "minimum_target_rr": instrument_floor,
        }

        if research and decision in (SignalDecision.BUY, SignalDecision.SELL):
            evidence["research_cohort"] = research.key(lead, mtf, snapshot, fundamental_ctx, now)
        return UnifiedSignal(
            signal_id=sig_id,
            canonical_symbol=defn.canonical,
            broker_symbol=snapshot.broker_symbol,
            direction=direction,
            decision=decision,
            score=total_score,
            confidence=round(total_score / 100.0, 3),
            strategy_name=lead.strategy_name,
            entry_price=entry_conf.entry_price,
            sl_price=sl_tp.sl_price if sl_tp.valid else None,
            tp1_price=sl_tp.tp1_price if sl_tp.valid else None,
            tp2_price=sl_tp.tp2_price if sl_tp.valid else None,
            risk_reward=sl_tp.risk_reward if sl_tp.valid else None,
            timeframe=lead.timeframe,
            score_breakdown=breakdown,
            evidence=evidence,
            reason=reason,
            mode=mode.value,
            created_at=now_iso,
            agreeing_strategies=agreeing_names,
        )
