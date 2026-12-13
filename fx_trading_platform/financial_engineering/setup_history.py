"""Offline setup attribution. Never query or merge execution ledgers."""
from dataclasses import dataclass
from datetime import datetime
from statistics import mean, stdev
from zoneinfo import ZoneInfo

from .quantitative import QuantitativeObservation


def local_session(at: datetime) -> str:
    if at.utcoffset() is None:
        raise ValueError("Timezone required")
    active = [label for label, zone in (("LONDON", "Europe/London"), ("NY", "America/New_York"))
              if 8 <= at.astimezone(ZoneInfo(zone)).hour < 17]
    return "_".join(active) or "OTHER"


@dataclass(frozen=True)
class Scope:
    account: str
    mode: str
    policy: str
    management: str

    def __post_init__(self):
        if not all((self.account, self.policy, self.management)) or self.mode not in {
            "DEMO", "LIVE", "BACKTEST", "SHADOW"
        }:
            raise ValueError("Incomplete research scope")


def cohort(row: QuantitativeObservation):
    return (row.symbol, row.strategy, row.direction, local_session(row.decision_at),
            row.regime, row.volatility, row.confirmation, row.fundamentals, row.entry_cost)


def adjustments(records, scope: Scope, cutoff: datetime) -> dict[tuple, float]:
    """Freeze before replay. Input tuples contain account, observation with net R and costs."""
    if cutoff.utcoffset() is None:
        raise ValueError("Timezone required")
    groups = {}
    seen = set()
    for account, row in records:
        if (account, row.mode, row.policy_version, row.management_policy) != (
            scope.account, scope.mode, scope.policy, scope.management
        ) or row.outcome_at >= cutoff or row.realized_r is None or not row.trade_id:
            continue
        key = cohort(row)
        if not all(key):
            continue
        if row.trade_id in seen:
            raise ValueError("Duplicate outcome")
        seen.add(row.trade_id)
        groups.setdefault(key, []).append(row)

    result = {}
    for key, rows in groups.items():
        rows.sort(key=lambda row: row.decision_at)
        split = rows[len(rows) * 2 // 3].decision_at
        train = [r for r in rows if r.outcome_at < split]
        check = [r for r in rows if r.decision_at >= split]
        if len(train) < 60 or len(check) < 30:
            continue
        bounds = []
        for block in (train, check):
            days = {}
            for row in block:
                days.setdefault(row.decision_at.timestamp() // 86400, []).append(row.realized_r)
            if len(days) < 20:
                break
            values = [mean(v) for v in days.values()]
            margin = 2.58 * stdev(values) / len(values)**.5
            center = mean(values)
            bounds.append((center - margin, center + margin))
        if len(bounds) != 2:
            continue
        low, high = max(0., min(x[0] for x in bounds)), min(0., max(x[1] for x in bounds))
        decay = [2 ** (-(cutoff - r.outcome_at).total_seconds() / (180 * 86400)) for r in rows]
        if sum(decay) < 30:
            continue
        recent = sum(w * r.realized_r for w, r in zip(decay, rows)) / (sum(decay) + 30)
        edge = min(low, max(0., recent)) + max(high, min(0., recent))
        if edge:
            result[key] = max(-.05, min(.05, edge / 10))
    return result
