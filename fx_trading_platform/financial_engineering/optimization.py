"""Bounded and predeclared configuration research."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from hashlib import sha256
import json
from typing import TYPE_CHECKING, Any

from fx_trading_platform.financial_engineering.quantitative import paired_daily_interval

if TYPE_CHECKING:
    from fx_trading_platform.backtesting.backtest_engine import WalkForwardReport
    from fx_trading_platform.config.settings import AppSettings


@dataclass(frozen=True)
class StrategyPeriodChange:
    strategy: str
    current: int
    proposed: int


@dataclass(frozen=True)
class ConfigurationProposal:
    proposal_id: str
    symbol: str
    tested_from: str
    tested_until: str
    settings_before: dict[str, Any]
    stored_configuration: dict[str, Any]
    proposed_minimum_score: float
    evidence: tuple[dict[str, Any], ...]
    eligible: bool
    reason: str
    version: str = "score-threshold-research-v1"
    strategy_period_change: StrategyPeriodChange | None = None


def configuration_baseline(settings: AppSettings) -> dict:
    return {key: getattr(settings, key).model_dump(mode="json") for key in (
        "signals", "trade_management", "risk", "sessions", "news",
    )}


def assess_proposal(
    symbol: str, start: datetime, end: datetime, baseline_settings: dict, stored_configuration: dict,
    baseline: WalkForwardReport, candidate: WalkForwardReport,
    *, period_change: StrategyPeriodChange | None = None,
) -> ConfigurationProposal:
    baseline_score = baseline_settings["signals"]["min_signal_score"]
    candidate_score = baseline_score if period_change else min(100.0, baseline_score + 2.5)
    evidence = []
    sufficient = True
    improved = True
    for name in ("train", "validation", "test"):
        original = getattr(baseline, f"{name}_metrics")
        proposed = getattr(candidate, f"{name}_metrics")
        sufficient &= min(original.total_trades, proposed.total_trades) >= 20
        improved &= (proposed.expectancy > original.expectancy and proposed.net_profit > 0
                     and proposed.max_drawdown_pct <= original.max_drawdown_pct)
        comparison = paired_daily_interval(baseline.daily_net.get(name, {}), candidate.daily_net.get(name, {}))
        if name != "train":
            sufficient &= comparison["interval"] is not None
            improved &= bool(comparison["interval"] and comparison["interval"][0] > 0)
        evidence.append({"window": name, "baseline": asdict(original), "candidate": asdict(proposed),
                         "paired": comparison})
    changed = period_change.proposed > period_change.current if period_change else candidate_score > baseline_score
    eligible = bool(not baseline.missing_timeframes and not candidate.missing_timeframes and sufficient and improved and changed)
    reason = (
        "Candidate passed the preregistered sample, paired daily return, expectancy, net P&L and drawdown conditions."
        if eligible else "Candidate lacked coverage or failed at least one preregistered sample, paired interval, expectancy, P&L or drawdown condition."
    )
    fingerprint = sha256(json.dumps(
        [symbol, start.isoformat(), end.isoformat(), baseline_settings, stored_configuration, candidate_score,
         asdict(period_change) if period_change else None, evidence], sort_keys=True,
    ).encode("utf-8")).hexdigest()
    return ConfigurationProposal(fingerprint, symbol, start.isoformat(), end.isoformat(), baseline_settings,
                                 stored_configuration, candidate_score, tuple(evidence), eligible, reason,
                                 "strategy-period-research-v2" if period_change else "score-threshold-research-v2",
                                 period_change)
