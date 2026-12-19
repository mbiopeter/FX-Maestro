"""Summarize independent opportunities. No portfolio or LIVE inference."""
from collections import defaultdict
from dataclasses import asdict
from datetime import datetime, timezone
import json
import sys

from fx_trading_platform.financial_engineering.quantitative import QuantitativeEdgeEngine, QuantitativeObservation
from fx_trading_platform.config.strategy_rules import STRATEGY_NAMES


def summarize(rows):
    groups = defaultdict(list)
    for row in rows:
        at = datetime.fromisoformat(row["at"])
        for scenario in ("baseline", "stress"):
            outcome = row.get(scenario)
            if not outcome:
                continue
            sample = QuantitativeObservation(
                row["symbol"], row["strategy"], row["session"], row["regime"], "UNAVAILABLE",
                at, datetime.fromtimestamp(outcome["exit_ms"]/1000, timezone.utc),
                0., outcome["net"], outcome["r"], "RESEARCH")
            for dimension in ("strategy", "session", "regime", "symbol", "month"):
                label = at.strftime("%Y-%m") if dimension == "month" else row[dimension]
                for phase in (row["phase"], "all"):
                    groups[scenario, phase, dimension, label].append(sample)
                    if dimension != "strategy":
                        groups[scenario, phase, row["strategy"], dimension, label].append(sample)
    result = {}
    for key, group in groups.items():
        metrics = asdict(QuantitativeEdgeEngine.metrics(group))
        streak = longest = 0
        for sample in sorted(group, key=lambda r: r.outcome_at):
            streak = streak+1 if sample.net_pnl < 0 else 0
            longest = max(streak, longest)
        result["/".join(key)] = dict(metrics, consecutive_losses=longest)
    for name in STRATEGY_NAMES:
        result.setdefault("baseline/holdout/strategy/"+name, {"trades": 0})
    return result


if __name__ == "__main__":
    print(json.dumps(summarize(map(json.loads, sys.stdin)), indent=2, allow_nan=False))
