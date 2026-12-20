"""Offline report for a bounded UTC window. Session labels are local business hours."""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
from math import ceil
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo

from fx_trading_platform.backtesting.service_sample import STATE


def session(at):
    names = []
    for city, zone in (("London","Europe/London"), ("NY","America/New_York")):
        local = at.astimezone(ZoneInfo(zone))
        if local.weekday() < 5 and 8 <= local.hour < 17:
            names.append(city)
    return "+".join(names) or "outside"


def stats(series):
    values = sorted(series)
    return dict(n=len(values), median=median(values), p95=values[ceil(.95*len(values))-1],
                maximum=values[-1])


def report(log, start, end, zone, state=STATE):
    groups = defaultdict(lambda: defaultdict(list))
    previous = {}
    completion = None
    with log.open(errors="replace") as lines:
        for line in lines:
            try:
                at = datetime.fromisoformat(line[:19]).replace(tzinfo=zone)
                if not start <= at < end:
                    continue
                label = session(at)
                if "Scan complete: " in line:
                    if completion and completion.date() == at.date() and session(completion) == label:
                        gap = at.timestamp()-completion.timestamp()
                        if gap > 0:
                            groups[label]["completion_gap_s"].append(gap)
                    completion = at
                elif "Pipeline {" in line:
                    event = json.loads(line.split("Pipeline ",1)[1])
                    name = event["task"]
                    group = groups[label]
                    group[name+"_failed"].append(int(not event["completed"]))
                    group[name+"_work_ms"].append(event["ms"])
                    if event["interval_s"] is not None:
                        group[name+"_interval_s"].append(event["interval_s"])
                    for key, (n, total, peak) in event["calls"].items():
                        if n and key in ("tick","rates","positions","sqlite","account"):
                            group[name+"_"+key+"_batch_mean_ms"].append(total/n)
                            group[name+"_"+key+"_worst_ms"].append(peak)
                elif "Scan diagnostics {" in line:
                    data = json.loads(line.split("Scan diagnostics ",1)[1])
                    group = groups[label]
                    if "analyzed" in data:
                        group["analyzed"].append(data["analyzed"])
                    if "elapsed_seconds" in data:
                        group["elapsed_s"].append(data["elapsed_seconds"])
                    for age in data.get("decision_quote_age_ms",{}).values():
                        if isinstance(age,(int,float)):
                            group["decision_age_ms"].append(age)
                    for symbol, reason in data.get("screening",{}).items():
                        group["stale_"+symbol].append(int(reason=="stale quote"))
                        group["inactive_"+symbol].append(int(reason=="inactive M15 prices"))
                        last = previous.get(symbol)
                        if last and last[0] == label and last[1].date() == at.date():
                            gap = at.timestamp()-last[1].timestamp()
                            if gap > 0:
                                group["gap_s_"+symbol].append(gap)
                                for bucket in (60,300):
                                    missed = at.timestamp()//bucket-last[1].timestamp()//bucket-1
                                    group[f"empty_{bucket}s_"+symbol].append(max(0,int(missed)))
                        previous[symbol] = label, at
            except (KeyError, TypeError, ValueError):
                continue
    last = None
    for path in sorted(state.glob("????-??-??.jsonl")):
        with path.open() as lines:
            for line in lines:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                at = datetime.fromtimestamp(row["utc"], timezone.utc)
                if not start <= at < end:
                    continue
                group = groups[session(at)]
                group["alerts"].append(len(row["alerts"]))
                for service in ("worker","observer"):
                    if service not in row:
                        continue
                    sample = row[service]
                    for k in ("total","anon","inactive_file","python","terminal","observer"):
                        if k in sample:
                            group[service+"_"+k+"_MiB"].append(sample[k]/2**20)
                    if last and service in last and last[service]["generation"] == sample["generation"]:
                        elapsed = row["utc"]-last["utc"]
                        delta = sample["cpu_us"]-last[service]["cpu_us"]
                        if 0 < elapsed < 90 and delta >= 0:
                            group[service+"_cpu_pct"].append(delta/elapsed/10000)
                last = row
    return {label:{k: dict(stats(v), total=sum(v)) if k.startswith(
            ("empty_", "stale_", "inactive_")) or k.endswith("_failed") or k=="alerts" else stats(v)
            for k,v in metrics.items() if v} for label,metrics in groups.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log",type=Path)
    parser.add_argument("start",type=datetime.fromisoformat)
    parser.add_argument("end",type=datetime.fromisoformat)
    parser.add_argument("--zone",default="Africa/Nairobi")
    args = parser.parse_args()
    if not args.start.tzinfo or not args.end.tzinfo or args.start >= args.end:
        parser.error("Use ordered timestamps with UTC offsets")
    print(json.dumps(report(args.log,args.start,args.end,ZoneInfo(args.zone)),indent=2))
