"""Supplemental point samples. Never infer a barrier order between broker observations."""
from collections import Counter
import json
import math
from statistics import median


def initialize(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS path_quotes(
      id INTEGER PRIMARY KEY, symbol TEXT, received REAL, observed REAL, quote REAL,
      bid REAL, ask REAL, state TEXT, delay REAL,
      UNIQUE(symbol,observed));
    CREATE INDEX IF NOT EXISTS path_window ON path_quotes(symbol,observed);
    """)


def append(db, wall, packet):
    batch = json.loads(packet[5:])
    if not isinstance(batch,list) or len(batch)>128:
        raise ValueError("Invalid supplemental packet")
    rows = []
    for symbol,observed,at,bid,ask,state in batch:
        if not (isinstance(symbol,str) and len(symbol)==6 and symbol.isalpha() and math.isfinite(observed)):
            raise ValueError("Invalid market sample")
        delay = wall-observed
        if delay < -1 or delay > 60:
            state = "transport_delay"
        elif at is None or not math.isfinite(at):
            state = "unavailable"
        elif not (0 < bid < ask and math.isfinite(ask)):
            state = "invalid"
        elif not 0 <= observed-at <= 60:
            state = "clock_or_age"
        rows.append((symbol,wall,observed,at,bid,ask,state,delay))
    db.executemany("""INSERT OR IGNORE INTO path_quotes
        (symbol,received,observed,quote,bid,ask,state,delay) VALUES(?,?,?,?,?,?,?,?)""",rows)


def path_summary(db, start, end):
    """Return diagnostics only. Even complete sampling cadence is not tick coverage."""
    results = {}
    for symbol, in db.execute("SELECT DISTINCT symbol FROM path_quotes"):
        counts = Counter()
        intervals, ages, delays = [], [], []
        previous = None
        missed = {60:0,300:0}
        for wall,at,state,delay in db.execute("""SELECT observed,quote,state,delay FROM path_quotes
                WHERE symbol=? AND observed>=? AND observed<? ORDER BY observed""",(symbol,start,end)):
            counts[state] += 1
            delays.append(delay)
            if state != "sample":
                continue
            if previous is not None:
                intervals.append(wall-previous)
                for seconds in missed:
                    missed[seconds] += max(0,int(wall//seconds-previous//seconds)-1)
            ages.append(wall-at)
            previous = wall
        results[symbol] = dict(states=dict(counts), median_interval=median(intervals) if intervals else None,
            longest_interval=max(intervals,default=None), missed_between_samples=missed,
            last_valid_age=end-previous if previous else None, max_quote_age=max(ages,default=None),
            max_delivery_delay=max(delays,default=None), tick_complete=False)
    return results
