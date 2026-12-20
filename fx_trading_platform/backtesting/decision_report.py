"""Publish decision evidence separately from eligible technical results."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path
from statistics import mean

from fx_trading_platform.backtesting.audit import cohort, fmt, table
from fx_trading_platform.backtesting.results import summarize
from fx_trading_platform.config.strategy_rules import STRATEGY_NAMES


def report(rows, csv_path):
    fields = ("source at symbol strategy side session regime timeframe quote_status spread_points delay_ms "
              "bar_spread gross_rr rr status production").split()
    with csv_path.open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(fields+["blockers", "risk_usd", "r", "net", "mfe_r", "mae_r", "giveback_r", "stress_r"])
        for row in rows:
            base = row.get("baseline") or {}
            writer.writerow([row.get(k) for k in fields]+[" | ".join(row.get("blockers", []))]
                            +[base.get(k) for k in ("risk_usd", "r", "net", "mfe_r", "mae_r", "giveback_r")]
                            +[(row.get("stress") or {}).get("r")])
    print("# Rechecked MT5 technical opportunities\n")
    print("See [scope and definitions](execution-review.md). No observations are production-validated. "
          "Expectancy and drawdown in USD, excursions in R and stress at 1.5×.\n")
    stats = summarize(rows)
    summary, breakdown, policies, rejects = [], [], [], []
    for name in STRATEGY_NAMES:
        group = [row for row in rows if row["strategy"] == name]
        priced = [r for r in group if r.get("baseline")]
        m = stats.get("baseline/all/strategy/"+name, {})
        stress = stats.get("stress/all/strategy/"+name, {})
        summary.append([name, len(group), len(priced), fmt(m["win_rate"]*100 if m else None),
                        *(fmt(m.get(k)) for k in ("mean_r", "expectancy", "profit_factor",
                                                  "sharpe_per_trade", "max_realized_drawdown")),
                        m.get("consecutive_losses", "—"),
                        *(fmt(mean(r["baseline"][k] for r in priced) if priced else None)
                          for k in ("mfe_r", "mae_r", "giveback_r")),
                        stress.get("trades", 0), fmt(stress.get("mean_r"))])
        breakdown.append([name, *(cohort(priced, key) for key in ("symbol", "session", "regime"))])
        rejects.append([name, ", ".join(f"{k} ({v})" for k, v in Counter(
            r["status"] for r in group if not r.get("baseline")).most_common())])
        if priced:
            policies.append([name, fmt(sum(x["baseline"]["r"] for x in priced)),
                             *(fmt(sum(x["policies"][k][0]["r"] for x in priced))
                               for k in ("atr_2", "atr", "atr_3", "swing", "momentum", "momentum_trail",
                                         "delayed_2", "slow_2"))])
    table("Strategy Candidates N Win% MeanR E PF Sharpe DD Streak MFE MAE Giveback StressN StressMeanR", summary)
    print("## First exclusion per candidate\n")
    table("Strategy Exclusions", rejects)
    print("## Count and total R\n")
    table("Strategy Instrument Session Regime", breakdown)
    print("## Matched management totals in R\n")
    table("Strategy Fixed ATR2 ATR2.5 ATR3 Swing Swing+extension MomentumTrail Delayed2 Slow2", policies)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checked", type=Path)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    rows = sorted(map(json.loads, args.checked.read_text().splitlines()), key=lambda r: r["at"])
    report(rows, args.csv)
