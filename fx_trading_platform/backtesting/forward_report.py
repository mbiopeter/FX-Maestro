"""Offline shadow aggregates and chronologically trained estimates. No production outputs."""
import argparse
from collections import defaultdict
from contextlib import closing
import json
from math import sqrt
from pathlib import Path
import sqlite3
from statistics import mean, NormalDist, stdev
import time

from fx_trading_platform.backtesting.forward import START, VERSION

WEEK = 604800
FAMILIES = ("compression", "currency_momentum", "donchian_turtle", "fibonacci_trend", "ma_trend",
            "mean_reversion", "opening_range", "rsi_reversion", "time_series_momentum")


def eligible(rows):
    return len(rows) >= 100 and len({row["week"] for row in rows}) >= 30


def calibration(closed):
    """Predict positive net shadow outcomes by phase, using only earlier resolved weeks."""
    prior = []
    errors, reference = [], []
    for week in sorted({r["week"] for r in closed}):
        train = [r for r in prior if r["last"] < START+week*WEEK]
        test = [r for r in closed if r["week"] == week]
        if eligible(train):
            rate = mean(r["result"] > 0 for r in train)
            for row in test:
                group = [r for r in train if r["phase"] == row["phase"]]
                if not eligible(group):
                    continue
                weights = [2**((r["week"]-week)/26) for r in group]
                hits = sum(w*(r["result"] > 0) for w,r in zip(weights, group))
                raw = (hits+100*rate)/(sum(weights)+100)
                estimate = max(rate-.05, min(rate+.05, raw))
                outcome = row["result"] > 0
                errors.append((estimate-outcome)**2)
                reference.append((rate-outcome)**2)
        prior.extend(test)
    return dict(calibrated=len(errors), brier_gain=mean(reference)-mean(errors) if errors else None)


def metrics(rows):
    closed = sorted((r for r in rows if r["state"] == "closed"), key=lambda r: r["last"])
    results = [r["result"] for r in closed]
    curve = peak = drawdown = 0.
    for value in results:
        curve += value
        peak = max(curve, peak)
        drawdown = max(drawdown, peak-curve)
    loss = -sum(x for x in results if x < 0)
    resolved = [r for r in rows if r["state"] not in ("identified","developing","open","unresolved")]
    out = dict(candidates=len(rows), unique=len({(r["symbol"],r["event"]) for r in rows}),
               overlap=sum(r["state"] == "overlap" for r in rows),
               eligible=sum(r["state"] in ("overlap","open","closed") for r in rows),
               gaps=sum(r["state"] == "unresolved" for r in rows),
               missed=sum(r.get("after") == "objective" for r in rows),
               closed=len(results), per_candidate=curve/len(resolved) if resolved else None,
               pf=sum(x for x in results if x > 0)/loss if loss else None,
               drawdown=drawdown if results else None, sufficient=eligible(closed))
    if results:
        out.update(win=mean(x > 0 for x in results), delay=mean(r["opened"]-r["detected"] for r in closed))
        for k in ("result","stress","giveback","cost","mae","mfe","invalid_distance"):
            out[k] = mean(r[k] for r in closed)
    return dict(**out, **calibration(closed))


def contrast(left, right):
    """Equal-weight paired portfolio weeks including abstentions. No imputed unresolved outcomes."""
    def weekly(rows):
        grouped = defaultdict(float)
        bad = set()
        for row in rows:
            week = row["week"]
            if row["state"] in ("identified","developing","open","unresolved"):
                bad.add(week)
            grouped[week] += row.get("result", 0.)
        return {w:v for w,v in grouped.items() if w not in bad}
    a, b = weekly(left), weekly(right)
    diff = [a[w]-b[w] for w in sorted(a.keys() & b.keys())]
    out = dict(weeks=len(diff))
    if len(diff) >= 30:
        margin = NormalDist().inv_cdf(1-.05/36)*stdev(diff)/sqrt(len(diff))
        out.update(delta=mean(diff), lower=mean(diff)-margin, upper=mean(diff)+margin)
    return out


def report(path, now):
    week = max(0, int((now-START)//WEEK))
    limit = 16 if 16 <= week < 24 else week
    groups = defaultdict(list)
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        for arm,name,symbol,event,state,last,details in db.execute(
                """SELECT policy,strategy,symbol,event,state,last,detail FROM setups
                   WHERE version=? AND detected < ?""", (VERSION, START+limit*WEEK)):
            row = json.loads(details)
            row.update(symbol=symbol, state=state, last=last, event=event,
                       week=int((row["detected"]-START)//WEEK))
            groups[name,arm].append(row)
    output = {}
    for name in FAMILIES:
        result = {}
        for arm in ("production", "essential", "location"):
            rows = groups[name,arm]
            result[arm] = metrics(rows)
            for key in ("phase", "regime", "macro"):
                result[arm][key] = {str(v):metrics([r for r in rows if r[key] == v])
                                    for v in {r[key] for r in rows}}
            if arm != "location":
                result["against_"+arm] = contrast(groups[name,"location"], rows)
        output[name] = result
    return dict(version=VERSION, released_weeks=limit, strategies=output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    print(json.dumps(report(parser.parse_args().ledger, time.time()), indent=2, allow_nan=False))
