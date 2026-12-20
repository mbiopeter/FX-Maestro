"""Read existing rotated log files offline. No broker requests or ledger writes."""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime
import json
from pathlib import Path
from statistics import median


def summarize(path, start, end, symbols=None):
    scans, profiles, current = [], [], {}
    for line in path.read_text(errors="replace").splitlines():
        try:
            at = datetime.fromisoformat(line[:19])
        except ValueError:
            continue
        if not start <= at < end:
            continue
        if "Scan diagnostics {" in line:
            current = json.loads(line.split("Scan diagnostics ",1)[1])
        if "Scan complete: " in line:
            scans.append((at,int(line.split("Scan complete: ")[1].split()[0]),current))
            current = {}
        if "Pipeline {" in line:
            profiles.append(json.loads(line.split("Pipeline ",1)[1]))
    out = dict(scans=len(scans))
    if symbols:
        by_symbol = defaultdict(list)
        for at,_,detail in scans:
            for symbol, reason in detail.get("screening",{}).items():
                by_symbol[symbol].append((at.timestamp(), reason))
        with symbols.open("w",newline="") as f:
            writer = csv.writer(f,lineterminator="\n")
            writer.writerow(["symbol","screens","stale","eligible","monitoring","inactive",
                             "other","median_scan_gap_s","max_scan_gap_s","missed_m1","missed_m5"])
            for sym, items in sorted(by_symbol.items()):
                counts = Counter(reason for _,reason in items)
                gaps = [y[0]-x[0] for x,y in zip(items,items[1:])]
                missed = [sum(max(0,int(y[0]//n-x[0]//n)-1) for x,y in zip(items,items[1:])) for n in (60,300)]
                named = [counts[k] for k in ("stale quote","eligible","position monitoring","inactive M15 prices")]
                writer.writerow([sym,len(items),*named,len(items)-sum(named),
                                 median(gaps) if gaps else None,max(gaps,default=None),*missed])
    for n in (0,1,2):
        pairs = [((b-a).total_seconds(),y.get("elapsed_seconds")) for (a,i,x),(b,j,y) in zip(scans,scans[1:])
                 if min(i,j)>=n and a.date()==b.date() and a<b]
        gaps = [g for g,_ in pairs]
        elapsed = [v for g,v in pairs if v is not None]
        if not gaps:
            continue
        late = [(g,v) for g,v in pairs if g>300 and v is not None]
        out[f"at_least_{n}"] = dict(intervals=len(gaps), median_gap=median(gaps),max_gap=max(gaps),
            over300=sum(g>300 for g in gaps), timed_late=len(late),
            late_work_over300=sum(v>300 for g,v in late),
            late_idle_at_least299=sum(g-v>=299 for g,v in late),
            late_wait_299_to_301=sum(299<=g-v<=301 for g,v in late),
            median_work=median(elapsed) if elapsed else None)
    for kind in sorted({p["task"] for p in profiles}):
        group = [p for p in profiles if p["task"]==kind]
        times = [p["interval_s"] for p in group if p["interval_s"] is not None]
        calls = {}
        for key in sorted({k for p in group for k in p["calls"]}):
            series = [p["calls"][key] for p in group if key in p["calls"]]
            count = sum(item[0] for item in series)
            calls[key] = dict(n=count,mean_ms=round(sum(item[1] for item in series)/count,3),
                              worst_ms=max(item[2] for item in series))
        out[kind] = dict(n=len(group),median_ms=median(p["ms"] for p in group),
            max_ms=max(p["ms"] for p in group),median_cpu_ms=median(p["cpu_ms"] for p in group),
            max_interval_s=max(times,default=None),calls=calls)
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log",type=Path)
    parser.add_argument("start",type=datetime.fromisoformat)
    parser.add_argument("end",type=datetime.fromisoformat)
    parser.add_argument("--symbols",type=Path)
    args = parser.parse_args()
    print(json.dumps(summarize(args.log,args.start,args.end,args.symbols),indent=2))
