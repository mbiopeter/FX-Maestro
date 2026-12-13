"""Recent setup evidence from confirmed closed trades."""

from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from math import sqrt
from statistics import mean, stdev
from typing import Iterable

from fx_trading_platform.financial_engineering.quantitative import QuantitativeObservation, session_at

EXECUTION_MODES = ("DEMO", "LIVE")


@dataclass(frozen=True)
class SetupExperience:
    trades: int
    decision_days: int
    mean_daily_r: float
    period_mean_r: tuple[float | None, ...]
    assessment: str


def learn_setups(
    rows: Iterable[QuantitativeObservation], as_of: datetime, mode: str | tuple[str, ...],
) -> dict[tuple[str, str, str], SetupExperience]:
    """Require agreement across three 60-day periods, weighting active days equally."""
    groups = defaultdict(lambda: [defaultdict(list) for _ in range(3)])
    modes = (mode,) if isinstance(mode, str) else mode
    start = as_of.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=179)
    for row in rows:
        if row.mode not in modes or row.realized_r is None or not start <= row.decision_at <= row.outcome_at < as_of:
            continue
        if not row.strategy or not row.symbol or row.regime in ("", "UNAVAILABLE", "UNKNOWN"):
            continue
        day = row.decision_at.astimezone(timezone.utc).date()
        period = (day - start.date()).days // 60
        groups[(row.strategy, row.symbol, row.regime)][period][day].append(row.realized_r)

    learned = {}
    for key, periods in groups.items():
        daily = [[mean(day) for day in period.values()] for period in periods]
        values = [value for period in daily for value in period]
        means = tuple(mean(period) if period else None for period in daily)
        assessment = "COLLECTING"
        if all(len(period) >= 10 for period in daily):
            average = mean(values)
            # An additional dispersion check, not a calibrated confidence interval.
            margin = 2 * stdev(values) / sqrt(len(values))
            if all(value < -0.10 for value in means) and average + margin < -0.10:
                assessment = "CAUTION"
            elif all(value > 0.10 for value in means) and average - margin > 0.10:
                assessment = "SUPPORT"
            else:
                assessment = "MIXED"
        learned[key] = SetupExperience(
            sum(len(day) for period in periods for day in period.values()),
            len(values), mean(values), means, assessment,
        )
    return learned


def entry_experience(
    lesson: SetupExperience | None, mode: str, enabled: bool, score: float, threshold: float,
) -> dict:
    if lesson is None:
        return {"assessment": "COLLECTING", "trades": 0, "decision_days": 0, "defer": False}
    adjusted = min(100.0, threshold + 2.5)
    return {**asdict(lesson), "review_score": adjusted,
            "defer": mode in EXECUTION_MODES and enabled and lesson.assessment == "CAUTION" and score < adjusted}


def summarize_exit_lessons(rows: Iterable[dict]) -> list[dict]:
    grouped = defaultdict(list)
    for row in rows:
        grouped[(row.get("Symbol", "Unknown"), row["Strategy"], row["Comparison"])].append(row)
    summaries = []
    for (symbol, strategy, action), comparable in sorted(grouped.items()):
        outcomes = [row["24h original bracket outcome"] for row in comparable]
        differences = [row["Hold minus exit (account currency)"] for row in comparable
                       if row["Hold minus exit (account currency)"] is not None]
        summaries.append({
            "Symbol": symbol, "Strategy": strategy, "Exit": action,
            "Target reached first": outcomes.count("Original target first"),
            "Stop reached first": outcomes.count("Original stop first"),
            "Unresolved or ambiguous": len(comparable) - len(differences),
            "Mean hold minus exit": round(mean(differences), 2) if differences else None,
        })
    return summaries


def policy_version(settings):
    """Fingerprint the actual decision settings, excluding observation-only controls."""
    import hashlib
    import json
    from fx_trading_platform.financial_engineering.optimization import configuration_baseline

    document = configuration_baseline(settings)
    document["trade_management"] = {k: v for k, v in document["trade_management"].items()
                                    if not k.startswith("runner_") and k != "review_horizon_hours"}
    return "entry-v1/" + hashlib.sha256(json.dumps(document, sort_keys=True).encode()).hexdigest()[:16]


def decision_context(signal, mtf, policy, account, portfolio, now):
    """Freeze evidence before dispatch. No historical lookup or future bar is needed."""
    frame = mtf.timeframes.get("M5")
    side = 1 if signal.direction == "BUY" else -1
    result = {
        "policy": policy, "account": [account.login, account.server], "at": now.isoformat(),
        "session": session_at(now), "direction": signal.direction, "htf": mtf.htf_bias,
        "confirmation": "M5 reclaim" if signal.evidence.get("m5_pullback_confirmation_bar") else signal.timeframe,
        "requested_entry": signal.entry_price, "requested_rr": signal.risk_reward,
        "portfolio": [(p.symbol, p.direction) for p in portfolio],
    }
    if frame:
        ind = frame.indicators
        ha = frame.ha_candles[-2:]
        result.update(bar=frame.last_bar_time, structure=frame.structure.structure_event,
                      trend=frame.structure.trend, atr_ratio=ind.atr_ratio, macd=ind.macd_hist,
                      adx=ind.adx_14, rsi=ind.rsi_14, directional_di=side * (ind.plus_di_14 - ind.minus_di_14),
                      ha_follow_through=all(side * (c - o) > 0 for o, _, _, c in ha) if len(ha) == 2 else None,
                      momentum="Aligned" if side * ind.macd_hist > 0 and ind.adx_14 >= 20 else "Mixed")
    return result
