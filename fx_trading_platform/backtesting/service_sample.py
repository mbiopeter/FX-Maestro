"""Linux user timer. Read cgroup v2, a bounded log tail and the observer heartbeat."""
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import sqlite3
import time

STATE = Path.home()/".local/state/fx-maestro-health"
ROOT = Path("/sys/fs/cgroup")


def memory(group):
    stats = dict(line.split() for line in (group/"memory.stat").read_text().splitlines())
    sample = {k: int(stats[k]) for k in ("anon", "file", "inactive_file", "shmem")}
    sample["total"] = int((group/"memory.current").read_text())
    sample["cpu_us"] = int((group/"cpu.stat").read_text().split()[1])
    sample["generation"] = group.stat().st_ino
    for pid in (group/"cgroup.procs").read_text().split():
        proc = Path("/proc")/pid
        try:
            name = (proc/"comm").read_text().strip()
            kind = {"python.exe": "python", "main": "terminal", "python3": "observer",
                    "Xvfb": "display"}.get(name, "other")
            for line in (proc/"smaps_rollup").read_text().splitlines():
                if line.startswith("Pss:"):
                    sample[kind] = sample.get(kind, 0) + int(line.split()[1])*1024
        except OSError:
            sample["unreadable"] = sample.get("unreadable", 0)+1
    return sample


def tail(path, limit):
    with path.open("rb") as f:
        start = max(0, f.seek(0, 2)-limit)
        f.seek(start)
        if start:
            f.readline(limit)
        return f.read(limit).decode(errors="replace").splitlines()


def status(lines, now):
    result = {}
    for line in lines:
        try:
            age = round(now-datetime.fromisoformat(line[:19]).timestamp(), 2)
            if "MT5 connection lost" in line and 0 <= age <= 90:
                result["reconnect"] = True
            if "Scan diagnostics {" in line:
                data = json.loads(line.split("Scan diagnostics ", 1)[1])
                result["stale"] = data["data_skips"].get("stale quote", 0)
                result["frozen"] = data["frozen_policy_match"]
            if "Pipeline {" in line:
                event = json.loads(line.split("Pipeline ", 1)[1])
                task = event["task"]
                if task in ("scan", "poll") and event["completed"]:
                    result[task+"_age"] = age
                    if age <= 90:
                        key = task+"_max_gap"
                        result[key] = max(result.get(key, 0), event["interval_s"] or 0)
        except (KeyError, ValueError, TypeError):
            continue
    return result


def alerts(row, previous):
    flags = []
    for task, limit in (("poll", 15), ("scan", 60), ("observer", 90)):
        if not 0 <= row.get(task+"_age", -1) <= limit or row.get(task+"_max_gap", 0) > limit:
            flags.append(task+"_late_or_unknown")
    if row.get("reconnect"):
        flags.append("broker_reconnect")
    if row.get("frozen") is not True:
        flags.append("policy_unverified")
    worker = row.get("worker")
    if not worker or "observer" not in row:
        flags.append("missing_service")
    elif previous and previous.get("worker", {}).get("generation") == worker["generation"]:
        if worker["anon"]-previous["worker"]["anon"] > 128*2**20:
            flags.append("anonymous_growth")
    return flags


def collect(now, state=STATE):
    uid = os.getuid()
    row = {"utc": now}
    for name, path in (("worker", "system.slice/fx-maestro.service"),
                       ("observer", f"user.slice/user-{uid}.slice/user@{uid}.service/app.slice/fx-maestro-shadow.service")):
        try:
            row[name] = memory(ROOT/path)
        except OSError:
            pass
    try:
        row.update(status(tail(Path("fx_trading_platform/logs/trading_platform.log"), 262144), now))
    except OSError:
        pass
    db = Path.home()/".local/state/fx-maestro-shadow/market-context-v2.sqlite"
    try:
        with sqlite3.connect(db.as_uri()+"?mode=ro", uri=True, timeout=.1) as con:
            heartbeat = con.execute("SELECT wall FROM health WHERE kind='heartbeat' ORDER BY rowid DESC LIMIT 1").fetchone()
            if heartbeat:
                row["observer_age"] = round(now-heartbeat[0], 2)
    except sqlite3.Error:
        pass
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    day = datetime.fromtimestamp(now, timezone.utc).date()
    previous = None
    for date in (day, day-timedelta(days=1)):
        path = state/f"{date}.jsonl"
        if path.exists():
            for line in reversed(tail(path, 131072)):
                try:
                    old = json.loads(line)
                    if 3600 <= now-old["utc"] < 3900:
                        previous = old
                        break
                except (KeyError, ValueError):
                    continue
        if previous:
            break
    row["alerts"] = alerts(row, previous)
    with (state/f"{day}.jsonl").open("a") as out:
        print(json.dumps(row, separators=(",", ":")), file=out)
    for path in state.glob("????-??-??.jsonl"):
        if path.stem < str(day-timedelta(days=13)):
            path.unlink()
    if row["alerts"]:
        print("FX health", *row["alerts"])


if __name__ == "__main__":
    collect(time.time())
