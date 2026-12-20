"""Read-only context-v2 comparisons. No fitting or updates to either portfolio ledger."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import json
import math
from pathlib import Path
import sqlite3
from statistics import NormalDist, mean, stdev
import time
import zlib

from fx_trading_platform.backtesting import context_observer as observer, forward
from fx_trading_platform.backtesting.forward_report import FAMILIES, WEEK, metrics

CENSORED = {"identified","developing","open","unresolved"}


def readonly(path):
    return closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=.2))


def cadence(db, now):
    service = db.execute("SELECT wall,kind,n FROM health ORDER BY rowid").fetchall()
    beats = [at for at,k,n in service if k in ("start","heartbeat")]
    gaps = [b-a for a,b in zip(beats,beats[1:]) if b-a > 60]
    symbols = {}
    for sym,last,n,over,maximum,missing in db.execute("""SELECT symbol,max(at),count(*),
        sum(interval>300),max(interval),sum(context='null') FROM observations
        WHERE status='accepted' GROUP BY symbol"""):
        symbols[sym] = dict(samples=n, over_300=over or 0, max_interval=maximum,
                            age=now-last, silent=now-last>300, missing_context=missing)
    return dict(heartbeat_age=now-beats[-1] if beats else None,
                interruptions=len(gaps), longest_interruption=max(gaps,default=None),
                service=dict(db.execute("SELECT kind,sum(n) FROM health GROUP BY kind")),
                packets=dict(db.execute("SELECT status,count(*) FROM observations GROUP BY status")),
                symbols=symbols)


def replay(db, cutoff):
    """Re-evaluate released packets in memory and check deterministic decision histories."""
    with closing(sqlite3.connect(":memory:")) as scratch:
        observer.initialize(scratch)
        count = 0
        for wall,packed in db.execute("SELECT wall,payload FROM observations WHERE wall<? ORDER BY id", (cutoff,)):
            observer.record(scratch,wall,zlib.decompress(packed))
            count += 1
        sql = "SELECT trial,observation,state,detail FROM transitions WHERE observation<=? ORDER BY rowid"
        # Compare incrementally to avoid retaining a second copy of the transition history.
        left, right = db.execute(sql,(count,)), scratch.execute(sql,(count,))
        from itertools import zip_longest
        return dict(packets=count, identical=all(a == b for a,b in zip_longest(left,right)))


def unpack(symbol, event, detected, last, state, raw):
    row = json.loads(raw)
    row["event"] = event
    row.update(symbol=symbol, key=(symbol,event,detected), last=last, state=state,
               week=int((detected-forward.START)//WEEK))
    if state == "closed":
        row["burden"] = row["cost"]/row["risk"]
        row["gross"] = row["result"]+row["burden"]
    return row


def summarize(rows):
    result = metrics(rows)
    closed = [r for r in rows if r["state"]=="closed"]
    result.update(states=dict(Counter(r["state"] for r in rows)),
                  exposure_hours=sum(r["last"]-r["opened"] for r in closed)/3600,
                  gross=mean(r["gross"] for r in closed) if closed else None,
                  cost_r=mean(r["burden"] for r in closed) if closed else None)
    return result


def paired(left, right):
    """Estimate per-common-candidate movement and weekly portfolio contribution."""
    a,b = ({r["key"]:r for r in rows} for rows in (left,right))
    common = a.keys() & b.keys()
    out = dict(common=len(common), context_only=len(a)-len(common), reference_only=len(b)-len(common))
    weekly = defaultdict(list)
    invalid = {r["week"] for r in left+right if r["state"] in CENSORED}
    invalid.update(a[k]["week"] for k in a.keys()-common)
    invalid.update(b[k]["week"] for k in b.keys()-common)
    for k in sorted(common):
        week = a[k]["week"]
        if week not in invalid:
            weekly[week].append((a[k],b[k]))
    out.update(usable_weeks=len(weekly), excluded_weeks=len(invalid))
    for field in ("gross","result"):
        values = []
        for pairs in weekly.values():
            diffs = [x.get(field,0.)-y.get(field,0.) for x,y in pairs]
            values.append(mean(diffs) if field=="gross" else sum(diffs))
        if values:
            out[field] = dict(delta=mean(values))
            if len(values) >= 30:
                radius = NormalDist().inv_cdf(1-.05/36)*stdev(values)/math.sqrt(len(values))
                out[field].update(lower=mean(values)-radius,upper=mean(values)+radius)
    return out


def learn(rows):
    """Prior-week estimates only. Aggregate correlated observations by UTC decision week."""
    cells = defaultdict(list)
    closed = [r for r in rows if r["state"]=="closed"]
    for r in closed:
        for dim in ("phase","progression","volatility","sweep","age","depth","location","macro","burden"):
            value = r.get(dim)
            if dim == "age":
                value = "under12" if value < 12 else "12plus"
            elif dim == "depth":
                value = "shallow" if value <= 1/3 else "deep"
            elif dim == "location":
                value = "early" if r["current"]["fraction"] >= .75 else "later"
            elif dim == "macro":
                value = r["current"]["macro"]
            elif dim == "burden":
                value = "under0.1R" if value < .1 else "0.1Rplus"
            cells[f"{dim}/{value}"].append(r)
    output = {}
    for name, group in cells.items():
        by_week = defaultdict(list)
        for r in group:
            by_week[r["week"]].append(r)
        stats = dict(n=len(group), weeks=len(by_week), mean_r=mean(r["result"] for r in group),
                     gross=mean(r["gross"] for r in group), cost_r=mean(r["burden"] for r in group),
                     mae=mean(r["mae"] for r in group), mfe=mean(r["mfe"] for r in group),
                     stops=sum(r["exit"]=="stop" for r in group),
                     after_stop=dict(Counter(r.get("post_stop","pending") for r in group if r["exit"]=="stop")),
                     tested_weeks=0)
        output[name] = stats
        if len(group)<100 or len(by_week)<30:
            continue
        means = [mean(r["result"] for r in week) for week in by_week.values()]
        stats["weekly_se"] = stdev(means)/math.sqrt(len(means))
        errors = []
        for week, test in sorted(by_week.items()):
            cutoff = forward.START+week*WEEK
            past = [r for r in group if r["last"]<cutoff]
            if (len({int(r["detected"]//86400) for r in past})<100
                    or len({r["week"] for r in past})<30):
                continue
            base = mean(r["result"] for r in closed if r["last"]<cutoff)
            weights = [2**((r["week"]-week)/26) for r in past]
            effect = sum(w*(r["result"]-base) for w,r in zip(weights,past))/(100+sum(weights))
            estimate = base+max(-.05,min(.05,effect))
            actual = mean(r["result"] for r in test)
            errors.append(abs(actual-base)-abs(actual-estimate))
        if errors:
            stats.update(tested_weeks=len(errors), mae_gain_r=mean(errors))
    return output


def report(folder, now, verify=False):
    week = max(0,int((now-forward.START)//WEEK))
    limit = 16 if 16 <= week < 24 else week
    cutoff = forward.START+limit*WEEK
    rows = defaultdict(list)
    result = dict(version=observer.VERSION, released_weeks=limit, families={})
    with readonly(folder/observer.FILE) as db:
        db.execute("BEGIN")
        result["sampling"] = cadence(db,now)
        if verify:
            result["replay"] = replay(db,cutoff)
        for name,*record in db.execute("""SELECT strategy,symbol,event,detected,last,state,detail
                FROM trials WHERE detected<?""", (cutoff,)):
            rows[name,"context"].append(unpack(*record))
    with readonly(folder/"opportunity-v1.sqlite") as db:
        for name,policy,*record in db.execute("""SELECT strategy,policy,symbol,event,detected,last,state,detail
                FROM setups WHERE version=? AND detected<?""",(forward.VERSION,cutoff)):
            rows[name,policy].append(unpack(*record))
    for name in FAMILIES:
        candidate = rows[name,"context"]
        cell = {p:summarize(rows[name,p]) for p in ("context","production","essential","location")}
        cell["matched"] = paired(candidate,rows[name,"essential"])
        cell["learning"] = learn(candidate)
        cell["periods"] = {}
        for label,first,end in (("development",0,8),("walk_forward",8,16),("sealed",16,24)):
            if first >= limit:
                continue
            groups = {p:[r for r in rows[name,p] if first <= r["week"] < end]
                      for p in ("context","essential")}
            cell["periods"][label] = {p:summarize(g) for p,g in groups.items()}
            cell["periods"][label]["matched"] = paired(groups["context"],groups["essential"])
        result["families"][name] = cell
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    print(json.dumps(report(args.folder,time.time(),args.verify), indent=2, allow_nan=False))
