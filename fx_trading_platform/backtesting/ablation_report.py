"""Summarize isolated experiments. No calibration or estimates are exported to trading."""
import argparse
from math import erfc, sqrt
from pathlib import Path

import numpy as np
import pandas as pd

from fx_trading_platform.backtesting.ablation import POLICIES
from fx_trading_platform.backtesting.ablation_events import GATES

FILTERS = (*GATES, "execution", "reward")


def metrics(rows, column="fixed"):
    r = rows[column].dropna()
    if r.empty:
        return {"n": 0}
    # Four-hour decision cohorts settle together for this diagnostic curve.
    curve = r.groupby(level=0).sum().sort_index().cumsum()
    gain, loss = r[r > 0].sum(), -r[r < 0].sum()
    out = dict(n=len(r), mean_r=r.mean(), total_r=r.sum(), win=(r > 0).mean(),
               pf=gain/loss if loss else np.nan, drawdown_r=(curve.cummax().clip(lower=0)-curve).max())
    if column == "fixed":
        out.update(hit=rows.hit.mean(), mfe=rows.mfe.mean(), mae=rows.mae.mean(),
                   stress=rows.stress.mean(), stress_n=rows.stress.count(),
                   normal_on_stress_sample=rows.fixed[rows.stress.notna()].mean(), stop_atr=rows.distance.mean())
    return out


def interval(rows, keep):
    """Cluster influence of a difference in means, keeping simultaneous pairs together."""
    a, b = rows.fixed[keep], rows.fixed[~keep]
    if a.empty or b.empty:
        return {}
    diff = a.mean()-b.mean()
    terms = np.where(keep, (rows.fixed-a.mean())/len(a), -(rows.fixed-b.mean())/len(b))
    week = (rows.index.normalize()-pd.to_timedelta(rows.index.day_of_week, unit="D"))
    sums = pd.Series(terms).groupby(week).sum()
    if min(week[keep].nunique(), week[~keep].nunique()) < 30:
        return dict(diff=diff)
    se = sqrt(len(sums)/(len(sums)-1)*(sums**2).sum())
    return dict(diff=diff, lower=diff-1.96*se, upper=diff+1.96*se,
                p=erfc(abs(diff)/(sqrt(2)*se)) if se else np.nan)


def holm(p):
    raw = p.fillna(1.).to_numpy()
    order = raw.argsort()
    corrected = np.maximum.accumulate(raw[order]*np.arange(len(raw), 0, -1)).clip(0, 1)
    return pd.Series(corrected[order.argsort()], index=p.index).where(p.notna())


def calibrate(rows):
    """Prior-year target hit frequency shrunk toward the training mean, never trained on the test year."""
    folds = []
    for year in (2022, 2023, 2024):
        cutoff = pd.Timestamp(year=year, month=1, day=1, tz="UTC")
        train = rows[rows.index+pd.Timedelta(hours=4) < cutoff]
        test = rows[rows.index.year == year].copy()
        if len(train) < 120 or train.index.normalize().nunique() < 30 or test.empty:
            continue
        prior = train.hit.mean()
        grouped = train.groupby("count_gates").hit.agg(["sum", "size"])
        rate = (grouped["sum"]+prior*100)/(grouped["size"]+100)
        test["estimate"] = test.count_gates.map(rate).fillna(prior)
        test["brier_change"] = (test.hit-prior)**2-(test.hit-test.estimate)**2
        for count, cell in test.groupby("count_gates"):
            folds.append(dict(year=year, evidence=count, estimate=cell.estimate.mean(),
                              brier_gain=cell.brier_change.mean(), **metrics(cell)))
    return folds


def summarize(folder, dest):
    columns = ["at", "strategy", "session", "symbol", "path", "context", "priced", "execution", "rr",
               *GATES, *POLICIES, "mae", "mfe", "hit", "stress", "delay", "waited", "remaining",
               "wait_mfe", "wait_mae", "extensions"]
    rows = pd.concat([pd.read_csv(p, usecols=columns+["distance"]) for p in sorted(folder.glob("*.csv.gz"))])
    rows.index = pd.to_datetime(rows.pop("at"), utc=True)
    rows = rows.sort_index()
    rows["reward"] = rows.rr >= 1.5
    rows["raw_count"] = rows[list(GATES)].sum(axis=1)
    # A close outside the prior 12 or 20 bars implies both the one-bar
    # structural break and the three-bar return sign by construction.
    breakout = rows.strategy.isin(["compression", "donchian_turtle"])
    rows["count_gates"] = rows.raw_count - 2*breakout
    tables = {k: [] for k in ("funnel", "filters", "variants", "confidence", "timing", "management",
                              "cohorts", "redundancy")}
    for strategy, raw in rows.groupby("strategy"):
        eligible = raw[raw.context]
        data = raw[raw.priced].copy()
        funnel = dict(strategy=strategy, candidates=len(raw), context=len(eligible), valid_path=int(raw.path.sum()),
                      priced=len(data), fundamentals=None, production_score=None, production_final=None)
        for key in GATES:
            eligible = eligible[eligible[key]]
            funnel[key] = len(eligible)
        funnel["technical_priced"] = int(eligible.priced.sum())
        funnel["execution"] = int(eligible.execution.sum())
        funnel["reward"] = int((eligible.execution & eligible.reward).sum())
        tables["funnel"].append(funnel)
        for key in FILTERS:
            passed, failed = data[data[key]], data[~data[key]]
            tables["filters"].append(dict(strategy=strategy, gate=key, passed=len(passed), failed=len(failed),
                accepted_r=passed.fixed.mean(), rejected_r=failed.fixed.mean(),
                excluded_wins=int((failed.fixed > 0).sum()), avoided_losses=int((failed.fixed < 0).sum()),
                accepted_hit=passed.hit.mean(), rejected_hit=failed.hit.mean(), **interval(data, data[key])))
        for i, left in enumerate(GATES):
            for right in GATES[i+1:]:
                tables["redundancy"].append(dict(strategy=strategy, left=left, right=right,
                    disagree=(data[left] != data[right]).mean(), both=int((data[left] & data[right]).sum()),
                    left_only=int((data[left] & ~data[right]).sum()), right_only=int((~data[left] & data[right]).sum())))
        variants = {"minimal": data}
        selected = data
        for key in FILTERS:
            selected = selected[selected[key]]
            variants["through_"+key] = selected
            variants["without_"+key] = data[data[[g for g in FILTERS if g != key]].all(axis=1)]
        for floor in (1., 1.5, 2.):
            variants[f"execution_rr_{floor}"] = data[data.execution & (data.rr >= floor)]
        for threshold in (3, 4, 5):
            variants[f"evidence_{threshold}"] = data[data.count_gates >= threshold]
        for variant, sample in variants.items():
            for period, segment in [("all", sample), ("development", sample[sample.index.year < 2022]),
                                    *((str(y), sample[sample.index.year == y]) for y in range(2022, 2025))]:
                tables["variants"].append(dict(strategy=strategy, variant=variant, period=period, **metrics(segment)))
        for key in ("symbol", "session", "regime"):
            for level, sub in data.groupby(key):
                tables["cohorts"].append(dict(strategy=strategy, dimension=key, label=level, **metrics(sub)))
        for policy in POLICIES:
            tables["management"].append(dict(strategy=strategy, policy=policy,
                extensions=int(data.extensions.sum()) if policy == "extend" else 0, **metrics(data, policy)))
        pending = data[~data.lower]
        matched = pending[pending.waited.notna()]
        missed = pending[pending.waited.isna()]
        tables["timing"].append(dict(strategy=strategy, pending=len(pending), matched=len(matched),
            minutes=matched.delay.mean(), immediate=matched.fixed.mean(), waited=matched.waited.mean(),
            remaining=matched.remaining.mean(), initial_mfe=matched.mfe.mean(), later_mfe=matched.wait_mfe.mean(),
            initial_mae=matched.mae.mean(), later_mae=matched.wait_mae.mean(), stop_atr=matched.distance.mean(),
            missed_targets=int(missed.hit.sum()), missed_total=missed.fixed.sum(),
            skipped_as_zero=matched.waited.sum()/len(pending) if len(pending) else None, all_immediate=pending.fixed.mean()))
        for method in ("raw_count", "count_gates"):
            sample = data.assign(count_gates=data[method])
            tables["confidence"].extend(dict(strategy=strategy, method=method, **fold)
                                        for fold in calibrate(sample))
    dest.mkdir(exist_ok=True, parents=True)
    for key, records in tables.items():
        frame = pd.DataFrame(records)
        if key == "filters":
            frame["holm_p"] = holm(frame["p"])
        frame.to_csv(dest/(key+".csv"), index=False, float_format="%.8g")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    summarize(args.folder, args.dest)
