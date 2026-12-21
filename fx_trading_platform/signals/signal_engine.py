"""Unified 100-point explainable signal generation engine."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any

from fx_trading_platform.pipeline import timed
from fx_trading_platform.backtesting.frozen import verify
from fx_trading_platform.config.instruments import InstrumentDefinition
from fx_trading_platform.config.settings import RiskSettings, SignalSettings, TradingMode
from fx_trading_platform.financial_engineering.setup_thesis import entry_thesis
from fx_trading_platform.fundamental_analysis.fundamental_engine import InstrumentFundamentalContext
from fx_trading_platform.gold_analysis.gold_engine import GoldIntelligenceReport
from fx_trading_platform.market_data.data_service import MarketSnapshot
from fx_trading_platform.strategies import enabled_strategies
from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS
from fx_trading_platform.signals.forward_feed import publish
from fx_trading_platform.signals.strategy_entry import executable_bracket, native_scores, strategy_prices
from fx_trading_platform.financial_engineering.quantitative import session_at
from fx_trading_platform.strategies.market import StrategyContext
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
        setup = self.evidence.get("strategy_setup")
        if setup:
            direction = "session" if self.strategy_name == "opening_range" else self.direction
            key = f"{self.canonical_symbol}/{self.strategy_name}/{direction}/{setup['setup_key']}"
            return hashlib.sha256(key.encode()).hexdigest()[:32]
        return f"{self.canonical_symbol}:{self.created_at[:13]}"


class SignalEngine:
    """Scores enabled strategy candidates with shared market context."""

    def __init__(self, settings: SignalSettings) -> None:
        self.settings = settings

    @property
    def strategies(self):
        return enabled_strategies(self.settings)

    @timed("strategy")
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
        *,
        relative_strength: dict | None = None,
        risk_settings: RiskSettings | None = None,
        strategy_history: dict | None = None,
        scan_id: str | None = None,
        prior_spread_checks: dict | None = None,
    ) -> UnifiedSignal:
        now = now_utc or datetime.now(timezone.utc)
        now_iso = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        sig_id = f"sig-{defn.canonical}-{uuid.uuid4().hex[:10]}"
        signal = self._native(snapshot, mtf, fundamental_ctx, currency_strength_diff, gold_report,
                            news_blackout, min_risk_reward, mode, now, now_iso, sig_id,
                            relative_strength or {}, risk_settings or RiskSettings(), strategy_history or {},
                            scan_id=scan_id, prior_spread_checks=prior_spread_checks,
                            emit_spread_telemetry=True)

        # Production keeps its existing learned ranking. Shadow input is
        # evaluated against the inception history (no settled DEMO trades).
        policy = getattr(self, "forward_policy", None)
        if mode == TradingMode.DEMO and (policy is None or policy == verify()):
            reference = signal
            if strategy_history:
                try:
                    reference = self._native(snapshot, mtf, fundamental_ctx, currency_strength_diff, gold_report,
                                             news_blackout, min_risk_reward, mode, now, now_iso, sig_id,
                                             relative_strength or {}, risk_settings or RiskSettings(), {})
                except Exception:
                    return signal
            publish(reference, snapshot, mtf, fundamental_ctx, news_blackout, relative_strength or {})
        return signal

    def _native(self, snapshot, mtf, fundamental, strength, gold, blackout, floor, mode,
                now, now_iso, sig_id, relative_strength, risk, history, *, scan_id=None,
                prior_spread_checks=None, emit_spread_telemetry=False):
        rules = self.settings.strategy_rules
        floor = max(floor, gold.min_rr_required if gold else floor)
        try:
            market_session = session_at(now)
        except Exception:
            market_session = None
        base = dict(signal_id=sig_id, canonical_symbol=snapshot.canonical_symbol, broker_symbol=snapshot.broker_symbol,
                    mode=mode.value, created_at=now_iso)
        results = []
        dispositions = {}
        probes = {}
        for strategy in self.strategies:
            result = strategy.evaluate(mtf, snapshot.tick.mid, StrategyContext(now, relative_strength))
            if result.direction == "NONE":
                dispositions[strategy.name] = result.evidence.get("reason", "No confirmed directional setup")
                continue
            context = dict(result.evidence)
            side = 1 if result.direction == "BUY" else -1
            expected = "BULLISH" if side > 0 else "BEARISH"
            context["holding_days"] = rules.overnight_cost_days if result.timeframe in ("H4", "D1", "W1") else 0
            context["expires_at"] = (datetime.fromisoformat(context["confirmed_at"]) + timedelta(
                seconds=TIMEFRAME_SECONDS[context["confirmation_tf"]])).isoformat()
            sl, tp, tp2 = strategy_prices(result, snapshot.spec)
            entry, net_rr, failure = executable_bracket(
                snapshot, result.direction, sl, tp, risk, rules, context, floor,
                telemetry={
                    "evaluation_id": sig_id, "scan_id": scan_id, "strategy": result.strategy_name,
                    "strategy_timeframe": result.timeframe, "evaluation_timestamp": now_iso,
                    "market_session": market_session,
                    "prior_checks": (prior_spread_checks or {}).copy(),
                } if emit_spread_telemetry else None,
            )
            context.update(invalidation=result.invalidation_price, expected_net_rr=net_rr)
            opposing = "BEARISH" if side > 0 else "BULLISH"
            counter = (mtf.primary_bias == opposing and result.strategy_name in ("rsi_reversion", "mean_reversion"))
            fund_conflict = fundamental.has_data and fundamental.outlook == opposing
            threshold = self.settings.countertrend_min_score if counter or fund_conflict else self.settings.min_signal_score
            breakdown = native_scores(result, mtf, fundamental, strength, gold, self.settings.weights, net_rr, floor)
            score = round(min(100., sum(breakdown.values())), 2)
            # Keep legacy authorization and ranking unchanged. Report the remaining
            # context separately, never as an empirical win probability.
            excluded = {"entry_confirmation", "strategy_confirmation"}
            if result.strategy_name in ("donchian_turtle", "compression", "opening_range"):
                excluded.update(("market_structure", "momentum_volatility"))
            if result.strategy_name == "currency_momentum":
                excluded.add("currency_strength")
            included = set(breakdown)-excluded
            possible = sum(getattr(self.settings.weights, key) for key in sorted(included))
            support = sum(breakdown[key] for key in sorted(included))
            confidence = max(0., min(1., support / possible)) if possible > 0 else 0.
            failures = [failure] if failure else []
            quote = snapshot.tick.bid if side > 0 else snapshot.tick.ask
            if side * (quote - result.invalidation_price) <= 0:
                failures.append("Executable quote has breached setup invalidation")
            if context.get("reclaim") is not None and side * (snapshot.tick.bid - context["reclaim"]) <= 0:
                failures.append("Current bid has lost the strategy confirmation level")
            if now >= datetime.fromisoformat(context["expires_at"]):
                failures.append("Strategy confirmation expired")
            if not fundamental.has_data or fundamental.news_quality_score <= 0:
                failures.append("Insufficient fundamental or news coverage")
            if result.strategy_name == "currency_momentum" and fundamental.outlook != expected:
                failures.append("Relative momentum lacks directional fundamental support")
            if blackout[0]:
                failures.append(blackout[1] or "Economic news blackout active")
            ref = mtf.timeframes.get(result.timeframe)
            if (ref and ref.condition == MarketCondition.ABNORMAL_VOLATILITY
                    or mtf.overall_condition == MarketCondition.ABNORMAL_VOLATILITY):
                failures.append("Abnormal volatility condition detected")
            if counter and not self.settings.allow_countertrend:
                failures.append("Confirmed countertrend setup disabled")
            if gold and (not gold.session_tradable or not gold.spread_acceptable or gold.atr_regime == "ABNORMAL_SPIKE"):
                failures.append("Gold session, spread or volatility restriction")
            if failures:
                decision, reason = SignalDecision.REJECT, "REJECTED: " + "; ".join(failures)
            elif score < threshold:
                decision, reason = SignalDecision.WAIT, f"WAIT: Score {score:.2f} below minimum {threshold:.2f}"
            elif gold and not gold.price_action_confirmed and not context["holding_days"]:
                decision, reason = SignalDecision.WAIT, "WAIT: Gold price-action confirmation pending"
            else:
                decision, reason = SignalDecision(result.direction), f"APPROVED {result.direction} via {result.strategy_name}"
            dispositions[strategy.name] = decision.value if decision in (SignalDecision.BUY, SignalDecision.SELL) else reason
            # Only observe the completed decision. Never feed probes into ranking or sizing.
            probes[strategy.name] = dict(
                setup=context.get("setup_key"), side=result.direction, decision=decision.value,
                expires=context["expires_at"], entry=entry, stop=sl, target=tp, rr=net_rr,
                invalidation=result.invalidation_price, spread=snapshot.tick.ask-snapshot.tick.bid,
                bracket_failure=failure or None, unexpired=now < datetime.fromisoformat(context["expires_at"]),
                invalidation_intact=bool(side*(quote-result.invalidation_price) > 0),
                reclaim_intact=None if context.get("reclaim") is None else
                bool(side*(snapshot.tick.bid-context["reclaim"]) > 0),
                fundamental=fundamental.outlook if fundamental.has_data else None,
                news_covered=fundamental.news_quality_score > 0, blackout=bool(blackout[0]),
                regime=mtf.overall_condition.value, rr_floor=floor, score=score, threshold=threshold,
                components=breakdown.copy(), failures=list(failures),
            )
            evidence = {
                "confidence_basis": dict(version="context-v1", kind="heuristic", probability=None,
                                         excluded=sorted(excluded), macro_available=bool(fundamental.has_data),
                                         net_rr=net_rr, cost_gate=failure or None),
                "strategy_setup": context, "lead_evidence": result.evidence, "score_breakdown": breakdown,
                "daily_bias": mtf.daily_bias, "htf_bias": mtf.htf_bias, "entry_bias": mtf.entry_bias,
                "entry_atr": context["entry_atr"], "market_condition": mtf.overall_condition.value,
                "fundamental_summary": fundamental.summary, "fundamental_conflict": fund_conflict,
                "currency_strength_diff": strength, "gold_report": gold.__dict__ if gold else None,
                "approval_threshold": threshold, "minimum_target_rr": floor, "safety_failures": failures,
                "position_thesis": {
                    **entry_thesis(result), "regime": mtf.overall_condition.value,
                    "fundamentals": fundamental.summary, "state": "CONFIRMED" if decision in (
                        SignalDecision.BUY, SignalDecision.SELL) else "PROPOSED",
                    "planned_stop": sl, "planned_target": tp, "planned_entry": entry, "net_rr": net_rr,
                },
                "structural_target_basis": result.strategy_name,
            }
            lesson = history.get((result.strategy_name, result.timeframe, result.direction))
            historical_priority = max(-2., min(2., lesson or 0.))
            rank = score + min(3., max(0., net_rr - floor)) + historical_priority
            results.append((UnifiedSignal(
                **base, direction=result.direction, decision=decision, score=score, confidence=confidence,
                strategy_name=result.strategy_name, entry_price=entry, sl_price=sl, tp1_price=tp, tp2_price=tp2,
                risk_reward=net_rr, timeframe=result.timeframe, score_breakdown=breakdown,
                evidence=evidence, reason=reason, agreeing_strategies=[result.strategy_name],
            ), rank))
        if results:
            actionable = [item for item in results if item[0].decision in (SignalDecision.BUY, SignalDecision.SELL)]
            ranked = actionable or results
            best, rank = max(ranked, key=lambda item: (item[0].decision != SignalDecision.REJECT, item[1]))
            opposing = [(signal, other) for signal, other in actionable if signal.direction != best.direction]
            if not opposing or rank - max(other for _, other in opposing) >= rules.direction_margin:
                same = [signal.strategy_name for signal, _ in ranked if signal.direction == best.direction]
                return replace(best, agreeing_strategies=same, evidence={
                    **best.evidence, "candidate_filters": probes, "agreeing_strategies": same, "strategy_dispositions": dispositions,
                    "opposing_strategies": [signal.strategy_name for signal, _ in opposing],
                })
            reason = "WAIT: Opposing valid strategies have materially similar evidence."
        else:
            reason = "No strategy produced an active directional setup."
        return UnifiedSignal(**base, direction="NONE", decision=SignalDecision.WAIT, score=0., confidence=0.,
                             strategy_name="none", entry_price=None, sl_price=None, tp1_price=None, tp2_price=None,
                             risk_reward=None, timeframe="H1", score_breakdown={},
                             evidence={"candidate_filters": probes, "strategy_dispositions": dispositions}, reason=reason)
