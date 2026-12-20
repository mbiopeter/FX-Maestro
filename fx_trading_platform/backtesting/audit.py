"""Render an exploratory Markdown audit from tick_study JSON lines on stdin."""
from collections import defaultdict
from statistics import median
import json
import sys

from fx_trading_platform.backtesting.results import summarize
from fx_trading_platform.config.strategy_rules import STRATEGY_NAMES


def fmt(value):
    return "—" if value is None else f"{value:.3f}"


def table(header, rows):
    print("| " + " | ".join(header.split()) + " |")
    print("|" + "---|"*len(header.split()))
    for row in rows:
        print("| " + " | ".join(map(str, row)) + " |")
    print()


def cohort(rows, key):
    groups = defaultdict(list)
    for row in rows:
        groups[row[key]].append(row["baseline"]["r"])
    return ", ".join(f"{name} ({len(values)}) {sum(values):+.2f}" for name, values in sorted(groups.items())) or "—"


def detail(row):
    b = row["baseline"]
    evidence = row["evidence"]
    raw = row.get("frictionless")
    feature = next((f"{key}={evidence[key]:.4f}" for key in ("retracement", "strength_gap", "roc_12", "channel_entry")
                    if key in evidence), evidence.get("session", "—"))
    if "strength_gap" in evidence:
        feature += f' (prior {evidence["previous_gap"]:.4f})'
    path = b["long_path"]
    peak = fmt(path["peak_r"]) if path else "—"
    if path and (path["gap"] or path["truncated"]):
        peak += "*"
    return [row["at"][:16], row["symbol"], row["side"], row["strategy"], row["regime"], row["bias"],
            evidence["confirmation_tf"], feature, fmt(b.get("displacement")), b.get("lost_level", "—"),
            *(fmt(b[k]) for k in ("spread_atr", "initial_rr", "r", "mfe_r", "mae_r", "giveback_r")),
            b["exit_kind"], fmt(raw["r"] if raw else None), fmt(b["end_r"]), b["later_target"], peak]


def report(rows):
    rows = sorted(rows, key=lambda r: r["at"])
    stats = summarize(dict(row, phase="exploratory") for row in rows)
    priced = [r for r in rows if r.get("baseline")]
    summary, cohorts, policies, excursions = [], [], [], []
    for name in STRATEGY_NAMES:
        group = [r for r in priced if r["strategy"] == name]
        m = stats.get("baseline/all/strategy/"+name, {})
        stress = stats.get("stress/all/strategy/"+name, {})
        summary.append([name, sum(r["strategy"] == name for r in rows), len(group),
                        fmt(m["win_rate"]*100 if m else None),
                        *(fmt(m.get(k)) for k in ("mean_r", "expectancy", "profit_factor",
                                                  "max_realized_drawdown", "sharpe_per_trade")),
                        m.get("consecutive_losses", "—"), stress.get("trades", 0), fmt(stress.get("mean_r")),
                        sum(r["baseline"]["spread_atr"] == 0 for r in group),
                        sum(r["baseline"]["initial_rr"] < 1.5 for r in group)])
        cohorts.append([name, *(cohort(group, k) for k in ("symbol", "session", "regime"))])
        outcomes = [r["baseline"] for r in group]
        captures = [r["r"]/r["mfe_r"] for r in outcomes if r["mfe_r"] > 0]
        stops = [r for r in outcomes if r["exit_kind"] == "protective"]
        excursions.append([name, m.get("decision_days", 0),
                           *(fmt(median(r[k] for r in outcomes) if outcomes else None)
                             for k in ("mfe_r", "mae_r", "giveback_r")),
                           fmt(median(captures) if captures else None), len(stops),
                           sum(r["later_target"] for r in stops)])
        totals = []
        for key in ("fixed", "atr_2", "atr", "atr_3", "swing", "momentum", "momentum_trail"):
            outcomes = [r["baseline"] if key == "fixed" else r.get("policies", {}).get(key, [None])[0]
                        for r in group]
            totals.append(fmt(sum(o["r"] for o in outcomes) if outcomes and all(outcomes) else None))
        policies.append([name, *totals])
    print("# Exploratory tick audit\n")
    print("See [methods and limitations](strategy-review.md). Baseline technical outcomes before and after "
          "instrumentation. No production score filter. E and DD in USD, Sharpe per trade. Stress uses 1.5× costs.\n")
    table("Strategy Candidates N Win% MeanR E PF DD Sharpe Streak StressN StressMeanR ZeroSpread RR<1.5", summary)
    print("## Median excursions and protective exits\n")
    table("Strategy Dates MFE MAE Giveback Capture Stops LaterTP", excursions)
    print("## Count and total R\n")
    table("Strategy Symbol Session Regime", cohorts)
    print("## Matched policy totals in R\n")
    table("Strategy Fixed ATR2 ATR2.5 ATR3 Swing Swing+extension MomentumTrail", policies)
    print("## Unpriced candidates\n")
    table("UTC Symbol Strategy Status", ([r["at"][:16], r["symbol"], r["strategy"], r["status"]]
                                         for r in rows if not r.get("baseline")))
    for title, loss in (("Losses", True), ("Non-losses", False)):
        print(f"## {title}\n")
        table("UTC Pair Side Rule Regime Bias TF Feature DistanceATR LostLevel SpreadATR RR R MFE MAE Giveback "
              "Exit NoCostR EndR LaterTP SevenDayPeak",
              (detail(r) for r in priced if (r["baseline"]["r"] < 0) == loss))


if __name__ == "__main__":
    report(map(json.loads, sys.stdin))
