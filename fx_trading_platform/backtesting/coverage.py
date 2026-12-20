"""Combine released frozen results and supplemental point coverage without repricing trades."""
import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import time

from fx_trading_platform.backtesting import context_observer, forward
from fx_trading_platform.backtesting.context_report import WEEK, readonly, report, unpack
from fx_trading_platform.backtesting.frozen import verify
from fx_trading_platform.backtesting.path_audit import path_summary


def interval(rows):
    """Descriptive week-clustered mean net R uncertainty, not a promotion rule."""
    values = [r for r in rows if r["state"] == "closed"]
    if len(values) < 100:
        return None
    mean = sum(r["result"] for r in values)/len(values)
    weeks = defaultdict(float)
    for r in values:
        weeks[r["week"]] += (r["result"]-mean)/len(values)
    n = len(weeks)
    if n < 30:
        return None
    radius = 1.96*math.sqrt(n/(n-1)*sum(x*x for x in weeks.values()))
    return [mean-radius,mean+radius]


def audit(folder, now):
    policy = verify()
    if not policy:
        raise ValueError("Study checksums failed")
    output = report(folder, now)
    output.update(policy=policy, source="hypothetical only", tick_validated=0)
    end = forward.START+output["released_weeks"]*WEEK
    groups = defaultdict(list)
    with readonly(folder/context_observer.FILE) as shadow, readonly(folder/"opportunity-v1.sqlite") as base:
        output["path_sampling"] = path_summary(shadow,forward.START,end)
        for name,*row in shadow.execute("""SELECT strategy,symbol,event,detected,last,state,detail
                FROM trials WHERE detected<?""",(end,)):
            groups[name,"context"].append(unpack(*row))
        for name,policy,*row in base.execute("""SELECT strategy,policy,symbol,event,detected,last,state,detail
                FROM setups WHERE version=? AND detected<?""",(forward.VERSION,end)):
            groups[name,policy].append(unpack(*row))
        for name,family in output["families"].items():
            for policy in ("essential","production","location","context"):
                rows = groups[name,policy]
                sampled = gaps = touches = 0
                for r in rows:
                    if r["state"] != "closed":
                        continue
                    previous = r["opened"]
                    gap = False
                    count = 0
                    crossed = False
                    for at,bid,ask in shadow.execute("""SELECT observed,bid,ask FROM path_quotes
                            WHERE symbol=? AND observed>? AND observed<? AND state='sample'
                            ORDER BY observed""",(r["symbol"],previous,min(end,r["last"]))):
                        gap |= at-previous>60
                        previous = at
                        count += 1
                        d = r["side"]
                        price = bid if d>0 else ask
                        if d*(price-r["stop"]) <= 0 or d*(price-r["target"]) >= 0:
                            crossed = True
                    touches += crossed
                    sampled += count>0
                    gaps += gap or r["last"]-previous>60 or not count
                family[policy].update(net_r_ci95=interval(rows), supplemental_sampled=sampled,
                    sparse_or_unobserved=gaps, interim_boundary_observed=touches,
                    tick_incomplete=family[policy]["closed"])
    return output


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    args=parser.parse_args()
    print(json.dumps(audit(args.folder,time.time()),indent=2,allow_nan=False))
