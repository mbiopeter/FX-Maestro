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
            # Weights rise by period while preserving one observation per decision day.
            weights = [weight for weight, period in enumerate(daily, 1) for _ in period]
            average = sum(w*x for w, x in zip(weights, values)) / sum(weights)
            effective = sum(weights)**2 / sum(w*w for w in weights)
            # An additional dispersion check, not a calibrated confidence interval.
            margin = 2.1 * stdev(values) / sqrt(effective)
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


def policy_version(settings):
    """Fingerprint the actual decision settings, excluding observation-only controls."""
    import hashlib
    import json
    document = {key: getattr(settings, key).model_dump(mode="json") for key in (
        "signals", "trade_management", "risk", "sessions", "news",
    )}
    document["direction_policy"] = "strategy-native-v2"
    document["trade_management"] = {k: v for k, v in document["trade_management"].items()
                                    if not k.startswith("runner_") and k != "review_horizon_hours"}
    return "entry-v1/" + hashlib.sha256(json.dumps(document, sort_keys=True).encode()).hexdigest()[:16]


def decision_context(signal, mtf, policy, account, portfolio, now, analysis=None):
    """Freeze evidence before dispatch. No historical lookup or future bar is needed."""
    setup = signal.evidence.get("strategy_setup") or {}
    frame = mtf.timeframes.get(setup.get("confirmation_tf", "M5"))
    side = 1 if signal.direction == "BUY" else -1
    result = {
        "policy": policy, "account": [account.login, account.server], "at": now.isoformat(),
        "session": session_at(now), "direction": signal.direction, "htf": mtf.htf_bias,
        "timeframe": signal.timeframe,
        "confirmation": "M5 reclaim" if signal.evidence.get("m5_pullback_confirmation_bar") else setup.get("confirmation_tf", signal.timeframe),
        "requested_entry": signal.entry_price, "requested_rr": signal.risk_reward,
        "portfolio": [(p.symbol, p.direction) for p in portfolio],
    }
    if analysis:
        result.update(regime=analysis.regime.primary, volatility=analysis.regime.volatility,
                      fundamentals=analysis.macro.outlook, news_count=len(analysis.macro.observations),
                      supporting=analysis.supporting, opposing=analysis.contradictory, score=signal.score,
                      spread_fraction=analysis.execution.spread_as_stop_fraction)
    if frame:
        ind = frame.indicators
        ha = frame.ha_candles[-2:]
        if len(ha) == 2:
            bodies = [side * (c - o) for o, _, _, c in ha]
            result["ha_acceleration"] = bool(bodies[1] > bodies[0] > 0)
        result.update(bar=frame.last_bar_time, structure=frame.structure.structure_event,
                      trend=frame.structure.trend, atr_ratio=ind.atr_ratio, macd=ind.macd_hist,
                      adx=ind.adx_14, rsi=ind.rsi_14, directional_di=side * (ind.plus_di_14 - ind.minus_di_14),
                      ha_follow_through=all(side * (c - o) > 0 for o, _, _, c in ha) if len(ha) == 2 else None,
                      momentum="Aligned" if side * ind.macd_hist > 0 and ind.adx_14 >= 20 else "Mixed")
    return result


def similar_experience(rows, as_of, mode, policy, strategy, symbol, regime, context):
    """Advisory fallback only. Never inherit permission from a broader group."""
    from fx_trading_platform.financial_engineering.quantitative import QuantitativeEdgeEngine

    rows = [r for r in rows if r.mode == mode and r.policy_version == policy and r.strategy == strategy
            and r.regime == regime and r.realized_r is not None and r.outcome_at < as_of
            and as_of - timedelta(days=365) <= r.decision_at]
    exact = [r for r in rows if r.symbol == symbol]
    levels = (
        ("instrument, direction, session and momentum", [r for r in exact if r.direction == context.get("direction")
         and r.session == context.get("session") and r.momentum == context.get("momentum")]),
        ("instrument", exact), ("all instruments", rows),
    )
    for scope, selected in levels:
        days = defaultdict(list)
        for row in selected:
            days[row.decision_at.astimezone(timezone.utc).date()].append(row.realized_r)
        if len(days) >= 30:
            break
    if not days:
        return {"status": "COLLECTING", "trades": 0, "days": 0}
    today = as_of.astimezone(timezone.utc).date()
    daily = sorted(((today-day).days, mean(values)) for day, values in days.items())
    weights = [2 ** (-age / 60) for age, _ in daily]
    weighted = sum(weight * value for weight, (_, value) in zip(weights, daily)) / sum(weights)
    recent = [value for age, value in daily if age <= 60]
    older = [value for age, value in daily if age > 60]
    status = "COLLECTING"
    if len(days) >= 30 and len(recent) >= 10 and len(older) >= 10:
        gap = abs(mean(recent) - mean(older))
        noise = sqrt(stdev(recent)**2 / len(recent) + stdev(older)**2 / len(older))
        status = "DRIFT" if gap > max(.2, 2 * noise) else "STABLE"
    elif daily[0][0] > 60:
        status = "STALE"
    edge = QuantitativeEdgeEngine.metrics(selected)
    return dict(scope=scope, status=status, trades=len(selected), days=len(days), weighted_daily_r=weighted,
                recent_daily_r=mean(recent) if recent else None, older_daily_r=mean(older) if older else None,
                expectancy=edge.expectancy, interval=edge.expectancy_interval_95, mean_capture=edge.mean_capture,
                examples=[r.trade_id for r in sorted(selected, key=lambda r: r.outcome_at, reverse=True)[:5]],
                exceptional_moves=sum(r.mfe_r is not None and r.mfe_r >= 3 for r in selected))


def compare_account_evidence(source, target, *, mode, policy, strategy, symbol, regime, cutoff, as_of):
    """Offline replication report. Each input is (repository, (login, server)). No pooling or writes."""
    from fx_trading_platform.financial_engineering.quantitative import paired_daily_interval

    if (mode not in EXECUTION_MODES or not policy or not all((strategy, symbol, regime))
            or cutoff.utcoffset() is None or as_of.utcoffset() is None or cutoff >= as_of):
        raise ValueError("Specify an execution ledger, policy, setup and ordered UTC-aware windows")
    if tuple(source[1]) == tuple(target[1]):
        raise ValueError("Independent accounts required")

    def summarize(item, end, start=None):
        repo, account = item
        if len(account) != 2 or not all(account):
            raise ValueError("Expected an explicit broker login and server")
        days = defaultdict(list)
        for row in repo.get_quantitative_observations(mode, end, account=account, policy=policy):
            if ((row.strategy, row.symbol, row.regime) != (strategy, symbol, regime)
                    or row.realized_r is None or row.outcome_at >= end or (start and row.decision_at < start)):
                continue
            days[row.decision_at.astimezone(timezone.utc).date()].append(row.realized_r)
        daily = {day: mean(values) for day, values in days.items()}
        stats = paired_daily_interval({}, daily)
        return {"trades": sum(map(len, days.values())), "days": stats["days"],
                "mean_daily_r": stats["mean_delta"], "interval": stats["interval"]}

    before = summarize(source, cutoff)
    after = summarize(target, as_of, cutoff)
    intervals = [before["interval"], after["interval"]]
    replicated = all(intervals) and (all(i[0] > .1 for i in intervals) or all(i[1] < -.1 for i in intervals))
    return dict(mode=mode, policy=policy, strategy=strategy, symbol=symbol, regime=regime,
                cutoff=cutoff.isoformat(), as_of=as_of.isoformat(), source=before, holdout=after,
                replicated=replicated, research_only=True)
