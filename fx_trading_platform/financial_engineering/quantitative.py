"""Causal trade cohorts and chronological score calibration."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from math import exp, isfinite, sqrt
from statistics import mean, pstdev
from typing import Iterable
from zoneinfo import ZoneInfo

import numpy as np


@dataclass(frozen=True)
class QuantitativeObservation:
    symbol: str
    strategy: str
    session: str
    regime: str
    fundamentals: str
    decision_at: datetime
    outcome_at: datetime
    score: float
    net_pnl: float
    realized_r: float | None
    mode: str
    volatility: str | None = None
    entry_cost: str | None = None
    management_policy: str | None = None
    policy_version: str | None = None
    direction: str | None = None
    momentum: str | None = None
    structure: str | None = None
    confirmation: str | None = None
    mfe_r: float | None = None
    mae_r: float | None = None
    trade_id: str | None = None
    htf: str | None = None
    ha_follow_through: bool | None = None
    timeframe: str | None = None
    requested_rr: float | None = None
    financing_and_commission: float | None = None

    def __post_init__(self) -> None:
        if (self.decision_at.utcoffset() is None or self.outcome_at.utcoffset() is None
                or self.outcome_at < self.decision_at):
            raise ValueError("Observation timestamps must be timezone-aware and ordered")
        if not 0 <= self.score <= 100 or not isfinite(self.net_pnl):
            raise ValueError("Invalid score or outcome")
        if self.realized_r is not None and not isfinite(self.realized_r):
            raise ValueError("Invalid realized R")


@dataclass(frozen=True)
class EdgeMetrics:
    trades: int
    wins: int
    win_rate: float
    win_interval_95: tuple[float, float]
    expectancy: float
    profit_factor: float | None
    max_realized_drawdown: float
    mean_r: float | None
    sharpe_per_trade: float | None
    sortino_per_trade: float | None
    expectancy_interval_95: tuple[float, float] | None = None
    mean_winner: float | None = None
    mean_loser: float | None = None
    total_r: float | None = None
    mean_capture: float | None = None
    decision_days: int = 0
    average_requested_rr: float | None = None
    average_financing_and_commission: float | None = None


def spread_band(fraction):
    if fraction is None:
        return None
    return "<5% of stop" if fraction < .05 else "5–10% of stop" if fraction < .10 else "≥10% of stop"


def session_at(at: datetime) -> str:
    """Eight-hour research sessions from local 08:00, including staggered DST changes."""
    if at.utcoffset() is None:
        raise ValueError("Session timestamp must be timezone-aware")
    london = at.astimezone(ZoneInfo("Europe/London"))
    new_york = at.astimezone(ZoneInfo("America/New_York"))
    in_london = london.weekday() < 5 and 8 <= london.hour < 16
    in_new_york = new_york.weekday() < 5 and 8 <= new_york.hour < 16
    if in_london and in_new_york:
        return "LONDON_NY_OVERLAP"
    if in_london:
        return "LONDON"
    if in_new_york:
        return "NEW_YORK"
    if at.astimezone(timezone.utc).hour >= 21:
        return "ROLLOVER"
    return "ASIA" if london.hour < 8 and london.weekday() < 5 else "OTHER"


class QuantitativeEdgeEngine:
    @staticmethod
    def metrics(rows: Iterable[QuantitativeObservation]) -> EdgeMetrics | None:
        ordered = sorted(rows, key=lambda row: row.outcome_at)
        if not ordered:
            return None
        # Aggregate simultaneous closes so arbitrary tie order cannot inflate drawdown.
        equity, peak, dd = 0.0, 0.0, 0.0
        by_time: dict[datetime, float] = defaultdict(float)
        for row in ordered:
            by_time[row.outcome_at] += row.net_pnl
        for pnl in by_time.values():
            equity += pnl
            peak = max(peak, equity)
            dd = max(dd, peak - equity)
        returns = [row.net_pnl for row in ordered]
        r_values = [row.realized_r for row in ordered if row.realized_r is not None]
        wins = sum(x > 0 for x in returns)
        count, rate = len(returns), wins / len(returns)
        z = 1.959963984540054
        denominator = 1 + z * z / count
        center = (rate + z * z / (2 * count)) / denominator
        margin = z * sqrt(rate * (1 - rate) / count + z * z / (4 * count * count)) / denominator
        gross_loss = -sum(x for x in returns if x < 0)
        fully_covered = len(r_values) == count and count >= 2
        sigma = pstdev(r_values) if fully_covered else 0.0
        downside = sqrt(mean(min(r, 0.0) ** 2 for r in r_values)) if fully_covered else 0.0
        # Cluster the mean's standard error by decision day. Require 30 independent dates.
        average = mean(returns)
        residuals = defaultdict(float)
        for row in ordered:
            residuals[row.decision_at.astimezone(timezone.utc).date()] += row.net_pnl - average
        days = len(residuals)
        interval = None
        if days >= 30:
            error = sqrt(days / (days - 1) * sum(x*x for x in residuals.values())) / count
            interval = (average - z * error, average + z * error)
        captures = [r.realized_r / r.mfe_r for r in ordered if r.realized_r is not None and r.mfe_r and r.mfe_r > 0]
        requested = [row.requested_rr for row in ordered if row.requested_rr is not None]
        fees = [row.financing_and_commission for row in ordered if row.financing_and_commission is not None]
        return EdgeMetrics(
            count, wins, rate, (max(0.0, center - margin), min(1.0, center + margin)), mean(returns),
            sum(x for x in returns if x > 0) / gross_loss if gross_loss else None,
            dd, mean(r_values) if r_values else None, mean(r_values) / sigma if sigma else None,
            mean(r_values) / downside if downside else None, interval,
            mean(x for x in returns if x > 0) if wins else None,
            mean(x for x in returns if x < 0) if gross_loss else None,
            sum(r_values) if len(r_values) == count else None, mean(captures) if captures else None, days,
            mean(requested) if requested else None, mean(fees) if fees else None,
        )

    def cohorts(
        self, rows: Iterable[QuantitativeObservation], as_of: datetime, mode: str,
    ) -> dict[tuple[str, str], EdgeMetrics]:
        grouped = defaultdict(list)
        for row in rows:
            if row.mode != mode or row.outcome_at >= as_of:
                continue
            for dimension in ("strategy", "symbol", "session", "regime", "fundamentals"):
                grouped[(dimension, getattr(row, dimension))].append(row)
            for dimension in ("volatility", "entry_cost", "management_policy", "policy_version", "direction",
                              "momentum", "structure", "confirmation", "htf"):
                if value := getattr(row, dimension):
                    grouped[(dimension, value)].append(row)
            if row.management_policy:
                grouped[("management by setup", f"{row.strategy} · {row.regime} · {row.management_policy}")].append(row)
            if row.timeframe and row.direction:
                grouped[("full setup cohort", " · ".join((row.strategy, row.symbol, row.timeframe, row.regime,
                                                         row.session, row.direction)))].append(row)
            grouped[("strategy by regime", f"{row.strategy} · {row.regime}")].append(row)
            grouped[("strategy by symbol and regime", f"{row.strategy} · {row.symbol} · {row.regime}")].append(row)
        return {key: self.metrics(values) for key, values in grouped.items()}


@dataclass(frozen=True)
class CalibrationFold:
    cutoff: datetime
    until: datetime
    training_rows: int
    test_rows: int
    brier: float
    baseline_brier: float


@dataclass(frozen=True)
class CalibrationResult:
    version: str
    mode: str
    fitted_as_of: datetime
    intercept: float
    coefficient: float
    folds: tuple[CalibrationFold, ...]
    validated: bool
    score_range: tuple[float, float]
    brier_improvement_95: tuple[float, float] | None
    sample_size: int = 0
    policy_version: str | None = None

    def probability(self, score: float, at: datetime) -> float | None:
        if not self.validated or at < self.fitted_as_of or not self.score_range[0] <= score <= self.score_range[1]:
            return None
        logit = max(-40.0, min(40.0, self.intercept + self.coefficient * ((score - 50.0) / 25.0)))
        return 1.0 / (1.0 + exp(-logit))


class QuantitativeAnalyst:
    """Fit a regularized score-only logistic model and compare forward Brier loss to prevalence."""

    def __init__(self) -> None:
        self.edge = QuantitativeEdgeEngine()

    @staticmethod
    def _data(rows: list[QuantitativeObservation]) -> tuple[np.ndarray, np.ndarray]:
        scores = np.asarray([(row.score - 50.0) / 25.0 for row in rows])
        return np.column_stack((np.ones(len(rows)), scores)), np.asarray([row.net_pnl > 0 for row in rows], dtype=float)

    @classmethod
    def _fit(cls, rows: list[QuantitativeObservation]) -> np.ndarray:
        x, y = cls._data(rows)
        beta = np.zeros(2)
        penalty = np.diag([0.0, 1.0])
        for _ in range(40):
            p = 1 / (1 + np.exp(-np.clip(x @ beta, -40, 40)))
            w = np.maximum(p * (1 - p), 1e-9)
            step = np.linalg.solve(x.T @ (w[:, None] * x) + penalty, x.T @ (y - p) - penalty @ beta)
            beta += step
            if np.max(np.abs(step)) < 1e-9:
                break
        return beta

    def calibrate(
        self, rows: Iterable[QuantitativeObservation], as_of: datetime, mode: str,
    ) -> CalibrationResult | None:
        """Walk forward over unique decision timestamps, purging outcomes unknown at each fold boundary."""
        if as_of.utcoffset() is None:
            raise ValueError("Calibration as-of must be timezone-aware")
        data = sorted((r for r in rows if r.mode == mode and r.outcome_at < as_of), key=lambda r: r.decision_at)
        times = sorted({r.decision_at for r in data})
        if len(times) < 120 or min(sum(r.net_pnl > 0 for r in data), sum(r.net_pnl <= 0 for r in data)) < 20:
            return None
        folds = []
        daily_deltas = defaultdict(list)
        for start, end in ((.4, .55), (.55, .7), (.7, .85), (.85, 1.0)):
            cutoff = times[int(len(times) * start)]
            until = times[int(len(times) * end)] if end < 1.0 else as_of
            train = [r for r in data if r.outcome_at < cutoff]
            test = [r for r in data if cutoff <= r.decision_at < until]
            if min(sum(r.net_pnl > 0 for r in train), sum(r.net_pnl <= 0 for r in train)) < 10 or len(test) < 15:
                return None
            x, y = self._data(test)
            beta = self._fit(train)
            p = 1 / (1 + np.exp(-np.clip(x @ beta, -40, 40)))
            baseline = mean(r.net_pnl > 0 for r in train)
            for row, delta in zip(test, (y - baseline) ** 2 - (y - p) ** 2):
                daily_deltas[row.decision_at.astimezone(timezone.utc).date()].append(float(delta))
            folds.append(CalibrationFold(cutoff, until, len(train), len(test), float(np.mean((y - p) ** 2)),
                                         float(np.mean((y - baseline) ** 2))))
        beta = self._fit(data)
        interval = None
        if len(daily_deltas) >= 5:
            block_sums = np.asarray([sum(xs) for xs in daily_deltas.values()])
            block_sizes = np.asarray([len(xs) for xs in daily_deltas.values()])
            samples = np.random.default_rng(20261209).integers(0, len(block_sums), size=(1000, len(block_sums)))
            pooled = block_sums[samples].sum(axis=1) / block_sizes[samples].sum(axis=1)
            lower, upper = np.quantile(pooled, (.025, .975))
            interval = (float(lower), float(upper))
        score_range = (min(r.score for r in data), max(r.score for r in data))
        validated = (interval is not None and interval[0] > 1e-6 and score_range[0] < score_range[1]
                     and sum(f.brier < f.baseline_brier for f in folds) >= 3)
        return CalibrationResult("logistic-score-v2", mode, as_of, float(beta[0]), float(beta[1]), tuple(folds),
                                 validated, score_range, interval, sample_size=len(data))


def paired_daily_interval(baseline, candidate):
    """Paired change in net totals per active UTC date, circular five-date block bootstrap."""
    dates = sorted(set(baseline) | set(candidate))
    if not dates:
        return {"days": 0, "mean_delta": None, "interval": None}
    changes = np.asarray([candidate.get(day, 0.) - baseline.get(day, 0.) for day in dates], dtype=float)
    interval = None
    n = len(dates)
    if n >= 30:
        starts = np.random.default_rng(20261213).integers(0, n, size=(2000, (n + 4) // 5))
        indices = ((starts[:, :, None] + np.arange(5)) % n).reshape(2000, -1)[:, :n]
        limits = np.quantile(changes[indices].mean(axis=1), (.025, .975))
        interval = tuple(float(x) for x in limits)
    return {"days": n, "mean_delta": float(changes.mean()), "interval": interval}
