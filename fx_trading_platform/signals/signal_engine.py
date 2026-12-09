"""Unified 100-point explainable signal generation engine."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from fx_trading_platform.config.instruments import InstrumentDefinition
from fx_trading_platform.config.settings import SignalSettings, TradingMode
from fx_trading_platform.financial_engineering.setup_thesis import entry_thesis
from fx_trading_platform.fundamental_analysis.fundamental_engine import InstrumentFundamentalContext
from fx_trading_platform.gold_analysis.gold_engine import GoldIntelligenceReport
from fx_trading_platform.market_data.data_service import MarketSnapshot
from fx_trading_platform.signals.entry_confirmation import EntryConfirmationResult, EntryConfirmer
from fx_trading_platform.signals.sl_tp_calculator import SLTPCalculator, SLTPPlan, graded_target
from fx_trading_platform.strategies import BaseStrategy, StrategyResult, enabled_strategies
from fx_trading_platform.strategies.additional import CandleStrategy
from fx_trading_platform.technical_analysis.mtf_analyzer import MarketCondition, MTFAnalysisResult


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

    def __init__(
        self,
        settings: SignalSettings,
        strategies: list[BaseStrategy] | None = None,
        entry_confirmer: EntryConfirmer | None = None,
        sl_tp_calculator: SLTPCalculator | None = None,
    ) -> None:
        self.settings = settings
        self._overrides = strategies
        self.entry_confirmer = entry_confirmer or EntryConfirmer()
        self.sl_tp_calculator = sl_tp_calculator or SLTPCalculator()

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
        target_rr: float = 2.0,
        now_utc: datetime | None = None,
        max_target_rr: float | None = None,
    ) -> UnifiedSignal:
        now_iso = (now_utc or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
        sig_id = f"sig-{defn.canonical}-{uuid.uuid4().hex[:10]}"
        w = self.settings.weights

        # Evaluate enabled independent strategies
        active_results: list[StrategyResult] = []
        active_engines = self.strategies
        new_engine_names = {strat.name for strat in active_engines if isinstance(strat, CandleStrategy)}
        required_context = {"D1", "H4", "H1", "M30", "M15", "M5"}
        for strat in active_engines:
            if strat.name in new_engine_names and (
                not required_context <= mtf.timeframes.keys()
                or mtf.htf_bias == "NEUTRAL"
            ):
                continue
            res = strat.evaluate(mtf, snapshot.tick.mid)
            if res.direction in ("BUY", "SELL"):
                active_results.append(res)

        if not active_results:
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
                evidence={"htf_bias": mtf.htf_bias, "primary_bias": mtf.primary_bias},
                reason="No strategy produced an active directional setup.",
                mode=mode.value,
                created_at=now_iso,
            )

        # Resolve directional consensus (avoid double-counting correlated indicators)
        buy_strats = [r for r in active_results if r.direction == "BUY"]
        sell_strats = [r for r in active_results if r.direction == "SELL"]
        chosen_group = buy_strats if len(buy_strats) >= len(sell_strats) else sell_strats
        if len(buy_strats) == len(sell_strats) and buy_strats and sell_strats:
            buy_max = max(r.confidence for r in buy_strats)
            sell_max = max(r.confidence for r in sell_strats)
            chosen_group = buy_strats if buy_max >= sell_max else sell_strats

        lead = max(chosen_group, key=lambda r: r.confidence)
        direction = lead.direction
        opposing_group = sell_strats if direction == "BUY" else buy_strats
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
        if any(result.strategy_name in new_engine_names for result in chosen_group):
            m5_score, _ = EntryConfirmer._score_ltf(direction, mtf.timeframes["M5"])
        else:
            m5_score = None
        if not entry_conf.spread_ok:
            safety_failures.append("; ".join(entry_conf.reasons))

        # SL/TP calculation
        instrument_floor = max(min_risk_reward, gold_report.min_rr_required if gold_report else min_risk_reward)
        minimum_target = max(target_rr, instrument_floor)
        plan_inputs = dict(
            direction=direction,
            entry_price=entry_conf.entry_price,
            strategy=lead,
            mtf=mtf,
            spec=snapshot.spec,
            respect_invalidation=lead.strategy_name in new_engine_names,
            gold_sl_buffer=gold_report.sl_buffer_dollars if gold_report else None,
        )
        # Score against a fixed reference to keep target length from boosting its own grade.
        reference_target = 2.0 if max_target_rr is not None else target_rr
        sl_tp: SLTPPlan = self.sl_tp_calculator.calculate(
            **plan_inputs, min_risk_reward=instrument_floor, target_rr=reference_target,
        )

        # Countertrend enforcement: requires reversal confirmation & higher score threshold
        is_countertrend = (
            (direction == "BUY" and mtf.htf_bias == "BEARISH")
            or (direction == "SELL" and mtf.htf_bias == "BULLISH")
            or (m5_score is not None and mtf.primary_bias == (
                "BEARISH" if direction == "BUY" else "BULLISH"
            ))
        )
        if is_countertrend and not self.settings.allow_countertrend:
            safety_failures.append(f"Countertrend {direction} blocked against HTF {mtf.htf_bias}")

        h1 = mtf.timeframes.get("H1") or next(iter(mtf.timeframes.values()))
        if is_countertrend:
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
        if not is_countertrend and mtf.htf_bias == expected_fund:
            s_htf = w.higher_timeframe_alignment * (0.6 + 0.4 * mtf.htf_alignment_score)
        elif mtf.htf_bias == "NEUTRAL":
            s_htf = w.higher_timeframe_alignment * 0.55
        else:
            s_htf = w.higher_timeframe_alignment * 0.15

        # 2. Market structure (15)
        struct_pts = 0.35
        if (direction == "BUY" and h1.structure.trend == "BULLISH") or (direction == "SELL" and h1.structure.trend == "BEARISH"):
            struct_pts += 0.40
        if (direction == "BUY" and (h1.structure.bos_bullish or h1.structure.choch_bullish)) or (direction == "SELL" and (h1.structure.bos_bearish or h1.structure.choch_bearish)):
            struct_pts += 0.25
        s_struct = w.market_structure * min(1.0, struct_pts)

        # 3. Strategy confirmation (15) - capped diminishing bonus so multiple strategies don't double-count excessively
        strat_factor = min(1.0, lead.confidence * 0.75 + min(2, len(chosen_group) - 1) * 0.12 - len(opposing_group) * 0.10)
        s_strat = w.strategy_confirmation * max(0.0, strat_factor)

        # 4. Entry confirmation (15)
        s_entry = w.entry_confirmation * entry_conf.score_ratio

        # 5. Momentum and volatility (10)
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
        total_score = round(min(100.0, sum(breakdown.values())), 2)
        threshold = self.settings.countertrend_min_score if (is_countertrend or fund_conflicts) else self.settings.min_signal_score
        target_evidence = {}
        if max_target_rr is not None:
            if minimum_target > max_target_rr:
                safety_failures.append(f"Required minimum target {minimum_target:g}R exceeds maximum {max_target_rr:g}R")
            else:
                grade, selected_target = graded_target(total_score, minimum_target, max_target_rr)
                sl_tp = self.sl_tp_calculator.calculate(
                    **plan_inputs, min_risk_reward=minimum_target, target_rr=selected_target,
                    max_target_rr=max_target_rr,
                )
                target_evidence = {"entry_strength": grade, "target_rr": selected_target,
                                   "minimum_target_rr": minimum_target, "maximum_target_rr": max_target_rr}
        if not sl_tp.valid:
            safety_failures.append(sl_tp.reason)

        # Decision classification
        if safety_failures:
            decision = SignalDecision.REJECT
            reason = "REJECTED: " + "; ".join(safety_failures)
        elif m5_score is not None and m5_score < 2.25:
            decision = SignalDecision.WAIT
            reason = "WAIT: Mandatory M5 confirmation pending."
        elif not entry_conf.confirmed:
            decision = SignalDecision.WAIT
            reason = "WAIT: " + "; ".join(entry_conf.reasons)
        elif defn.is_gold and gold_report is not None and not gold_report.price_action_confirmed:
            decision = SignalDecision.WAIT
            reason = "WAIT: Gold price-action confirmation pending."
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
            "opposing_strategies": [r.strategy_name for r in opposing_group],
            "lead_evidence": lead.evidence,
            "position_thesis": entry_thesis(lead, mtf),
            "approval_threshold": threshold,
            "candidate_evidence": {r.strategy_name: r.evidence for r in chosen_group},
            "htf_bias": mtf.htf_bias,
            "primary_bias": mtf.primary_bias,
            "entry_bias": mtf.entry_bias,
            "market_condition": mtf.overall_condition.value,
            "fundamental_summary": fundamental_ctx.summary,
            "fundamental_conflict": fund_conflicts,
            "currency_strength_diff": currency_strength_diff,
            "entry_reasons": entry_conf.reasons,
            "gold_report": gold_report.__dict__ if gold_report else None,
            "score_breakdown": breakdown,
            "safety_failures": safety_failures,
            **target_evidence,
        }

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
