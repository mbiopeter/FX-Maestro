"""Audit recorded decisions in observation order. Never connect to the broker."""

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3


def instant(value):
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return stamp.astimezone(timezone.utc) if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def audit(conn, trade):
    opened = instant(trade["opened_at"])
    closed = instant(trade["closed_at"]) if trade["closed_at"] else None
    result = {"symbol": trade["symbol"], "mode": trade["mode"], "strategy": trade["strategy_name"],
              "events": 0, "unavailable": 0, "excluded": 0, "reason_drift": 0, "max_gap_s": 0}
    bars = set()
    previous = opened
    first = None
    rows = conn.execute("""SELECT * FROM position_management_events WHERE trade_id=?
                           ORDER BY julianday(observed_at), id""", (trade["trade_id"],))
    for row in rows:
        at = instant(row["observed_at"])
        data = json.loads(row["evidence_json"])
        bar = instant(data["bar"]) if data.get("bar") else None
        tf = (data.get("references", {}).get("thesis_check") or {}).get("timeframe") or trade["tf"]
        seconds = {"M": 60, "H": 3600, "D": 86400}.get(tf[0]) if tf else None
        if (at < opened or (closed and at > closed)
                or (data.get("quote_at") and instant(data["quote_at"]) > at)
                or (bar and (not seconds or bar < opened or bar + timedelta(seconds=seconds*int(tf[1:])) > at))):
            result["excluded"] += 1
            continue
        result["events"] += 1
        result["max_gap_s"] = max(result["max_gap_s"], round((at-previous).total_seconds(), 1))
        previous = at
        if bar:
            bars.add(bar)
        if row["state"] == "UNAVAILABLE":
            result["unavailable"] += 1
        if row["state"] == "INVALIDATED":
            reason = data["thesis"]["evidence"]
            if first is None:
                first = reason
                result.update(first_trigger=reason, first_at=at.isoformat(), quote=data["quote"])
            result["reason_drift"] += int(reason != first)
    result["bars"] = len(bars)
    if closed:
        deals = json.loads(trade["metadata_json"] or "{}").get("broker_deals", [])
        exits = [d for d in deals if d["entry"] in (1, 2, 3)]
        last = max(exits, key=lambda d: (instant(d["time"]), d["ticket"]), default=None)
        result["deals"] = len(deals)
        result["matched"] = bool(last and len({d["ticket"] for d in deals}) == len(deals)
            and all(d["position_id"] == trade["ticket"] and d["symbol"] == trade["broker_symbol"] for d in deals)
            and abs(sum(d["volume"] * (1 if d["type"] == 0 else -1) for d in deals)) < 1e-8
            and instant(last["time"]) == closed and last["price"] == trade["close_price"]
            and all(round(sum(d[key] + (d.get("fee", 0) if key == "commission" else 0) for d in deals), 2)
                    == trade[key] for key in ("profit", "commission", "swap")))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledgers", nargs="+", type=Path)
    for path in parser.parse_args().ledgers:
        with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN")
            for trade in conn.execute("""SELECT t.*, CASE WHEN json_extract(i.entry_json,
                    '$.signal_evidence.position_thesis.native') THEN json_extract(i.entry_json,
                    '$.signal_evidence.position_thesis.timeframe') ELSE 'M5' END AS tf
                    FROM trades t LEFT JOIN position_intelligence i USING(trade_id) ORDER BY t.opened_at"""):
                print(json.dumps(audit(conn, trade)))
