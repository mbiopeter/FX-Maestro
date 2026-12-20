"""One-way audit of authenticated shadow scans. V1 runs first on its original connection."""
import argparse
import hmac
import json
import math
from pathlib import Path
from queue import Empty, Full, Queue
import socket
import sqlite3
import threading
import time
import zlib

from fx_trading_platform.backtesting import forward, path_audit
from fx_trading_platform.backtesting.market_context import describe, select, thesis

VERSION = "market-context-v2"
FILE = VERSION+".sqlite"


def encode(value):
    return json.dumps(value, allow_nan=False, separators=(",", ":"))


def initialize(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS health(wall REAL,kind TEXT,n INTEGER);
    CREATE TABLE IF NOT EXISTS observations(
        id INTEGER PRIMARY KEY,wall REAL,symbol TEXT,at REAL,bid REAL,ask REAL,
        status TEXT,interval REAL,payload BLOB,context TEXT);
    CREATE INDEX IF NOT EXISTS chronology ON observations(symbol,status,at);
    CREATE TABLE IF NOT EXISTS trials(
        id INTEGER PRIMARY KEY,symbol TEXT,strategy TEXT,event TEXT,detected REAL,last REAL,
        state TEXT,detail TEXT,UNIQUE(symbol,strategy,event));
    CREATE INDEX IF NOT EXISTS by_exit ON trials(symbol,state,last);
    CREATE INDEX IF NOT EXISTS watching ON trials(state,symbol);
    CREATE INDEX IF NOT EXISTS by_detection ON trials(symbol,detected);
    CREATE TABLE IF NOT EXISTS transitions(trial INTEGER,observation INTEGER,state TEXT,detail TEXT);
    """)


def busy(db, symbol):
    held = db.execute("SELECT symbol FROM trials WHERE state='open'").fetchall()
    currencies = {symbol[:3],symbol[3:]}
    return len(held) >= 3 or any(currencies.intersection({s[:3],s[3:]}) for s, in held)


def transition(db, row, obs, state, data):
    db.execute("INSERT INTO transitions VALUES(?,?,?,?)", (row, obs, state, encode(data)))


def update(db, obs, snap, ctx):
    now, symbol = snap["at"], snap["symbol"]
    stale = db.execute("SELECT id FROM trials WHERE state IN ('open','identified') AND last<?",
                       (now-300,)).fetchall()
    for key, in stale:
        db.execute("UPDATE trials SET state='unresolved' WHERE id=?", (key,))
        transition(db, key, obs, "unresolved", {"reason":"sampling_gap"})
    active = db.execute("""SELECT id,state,detail FROM trials WHERE symbol=?
        AND state IN ('open','identified') ORDER BY state='open' DESC,id""", (symbol,)).fetchall()
    for key, state, raw in active:
        data = json.loads(raw)
        if state == "open":
            state = forward.mark(data, snap)
        elif ctx is None:
            state = "unresolved"
            data["reason"] = "missing_context"
        else:
            idea = thesis(data["event"], snap, ctx, data["idea"])
            data["current"] = idea
            state = idea["reason"]
            if not state:
                transition(db, key, obs, "ready", idea)
                if busy(db, symbol):
                    state = "overlap"
                else:
                    data.update(**idea["levels"], opened=now, mfe=0., mae=0.)
                    state = forward.mark(data, snap)
        transition(db, key, obs, state, data)
        db.execute("UPDATE trials SET state=?,last=?,detail=? WHERE id=?", (state,now,encode(data),key))
    # Check objective after a stop using later observations only. This never
    # alters exit time, realized outcome, occupancy or the protective stop.
    stopped = db.execute("""SELECT id,last,detail FROM trials WHERE symbol=? AND state='closed'
        AND last>=? AND last<? AND json_extract(detail,'$.exit')='stop'
        AND json_extract(detail,'$.post_stop') IS NULL""",(symbol,now-14700,now)).fetchall()
    for key,last,raw in stopped:
        data = json.loads(raw)
        side = data["side"]
        quote = snap["bid"] if side > 0 else snap["ask"]
        since = now-last
        if now-data.get("followed",last)>300:
            data["post_stop"] = "gap"
        elif since > 14400:
            data["post_stop"] = "timeout"
        elif side*(quote-data["target"]) >= 0:
            data.update(post_stop="objective", seconds_to_objective=since)
        elif since == 14400:
            data["post_stop"] = "timeout"
        if "post_stop" in data:
            transition(db,key,obs,"post_stop",data)
        data["followed"] = now
        db.execute("UPDATE trials SET detail=? WHERE id=?", (encode(data),key))
    # Follow abstentions independently. A later objective touch never becomes a fill.
    rejected = db.execute("""SELECT id,last,detail FROM trials WHERE symbol=? AND detected>=?
        AND state NOT IN ('open','closed','unresolved','identified')
        AND json_extract(detail,'$.after') IS NULL""", (symbol,now-14700)).fetchall()
    for key, last, raw in rejected:
        if last >= now:
            continue
        data = json.loads(raw)
        event, d = data["event"], data["side"]
        price = snap["bid"] if d > 0 else snap["ask"]
        if now-last > 300:
            data["after"] = "gap"
        elif d*(price-event["invalid"]) <= 0:
            data["after"] = "invalidation"
        elif d*(price-event["goal"]) >= 0:
            data["after"] = "objective"
        elif now-data["detected"] >= 14400:
            data["after"] = "timeout"
        if "after" in data:
            transition(db, key, obs, "follow_up", data)
        db.execute("UPDATE trials SET detail=?,last=? WHERE id=?", (encode(data),now,key))
    if ctx is None:
        return
    for event, idea in select(snap, ctx):
        if event["end"] < forward.START or event["expiry"] <= now:
            continue
        ident = event["key"] if event["name"] == "opening_range" else f'{event["side"]}/{event["key"]}'
        data = dict(event=event, idea=idea, side=event["side"], phase=ctx["phase"], detected=now,
                    age=ctx["age"], depth=ctx["depth"], progression=ctx["progression"],
                    expansion=ctx["expansion"], sweep=ctx["sweep"], volatility=ctx["volatility"])
        state = idea["reason"] or "identified"
        result = db.execute("""INSERT OR IGNORE INTO trials
            (symbol,strategy,event,detected,last,state,detail) VALUES(?,?,?,?,?,?,?)""",
            (symbol,event["name"],ident,now,now,state,encode(data)))
        if result.rowcount:
            transition(db, result.lastrowid, obs, state, data)


def record(db, wall, payload):
    snap = json.loads(payload)
    if snap["mode"] != "DEMO":
        return
    at, symbol = snap["at"], snap["symbol"]
    bid, ask = snap["bid"], snap["ask"]
    previous = db.execute("""SELECT max(at) FROM observations
        WHERE symbol=? AND status='accepted'""", (symbol,)).fetchone()[0]
    interval = at-previous if previous is not None else None
    status = ("invalid" if not (0 < bid < ask and math.isfinite(ask) and len(symbol) == 6)
              else "stale" if not 0 <= wall-at <= 60 else "pre_start" if at < forward.START
              else "duplicate_or_late" if interval is not None and interval <= 0 else "accepted")
    ctx = describe(snap) if status == "accepted" else None
    obs = db.execute("""INSERT INTO observations(wall,symbol,at,bid,ask,status,interval,payload,context)
        VALUES(?,?,?,?,?,?,?,?,?)""", (wall,symbol,at,bid,ask,status,interval,zlib.compress(payload,1),
                                      encode(ctx))).lastrowid
    if status == "accepted":
        update(db, obs, snap, ctx)


def archive(path, queue):
    db = sqlite3.connect(path)
    initialize(db)
    path_audit.initialize(db)
    heartbeat = 0
    with db:
        db.execute("INSERT INTO health VALUES(?, 'start', 1)", (time.time(),))
    while True:
        now = time.time()
        if now-heartbeat >= 30:
            with db:
                db.execute("INSERT INTO health VALUES(?, 'heartbeat', 1)", (now,))
            heartbeat = now
        try:
            wall, packet, dropped = queue.get(timeout=10)
        except Empty:
            continue
        try:
            with db:
                if dropped:
                    db.execute("INSERT INTO health VALUES(?, 'dropped', ?)", (wall,dropped))
                if packet is not None and packet.startswith(b"PATH1"):
                    path_audit.append(db,wall,packet)
                elif packet is not None:
                    record(db, wall, packet)
                else:
                    db.execute("INSERT INTO health VALUES(?, 'bad_auth', 1)", (wall,))
        except (ValueError, TypeError, KeyError, ArithmeticError, IndexError):
            with db:
                db.execute("INSERT INTO health VALUES(?, 'invalid', 1)", (wall,))


def dispatch(db, packet, secret, now, queue, dropped):
    try:
        if packet[32:37] != b"PATH1":
            forward.receive(db, packet, secret, now)
    except (ValueError, TypeError, KeyError, ArithmeticError, IndexError):
        print("Rejected invalid v1 observation", flush=True)
    payload = packet[32:]
    valid = hmac.compare_digest(packet[:32], hmac.digest(secret, payload, "sha256"))
    try:
        queue.put_nowait((now,payload if valid else None,dropped))
    except Full:
        return dropped+1
    return 0


def supervise(path, queue):
    while True:
        try:
            archive(path, queue)
        except Exception:
            # Storage and audit errors may never interrupt the v1 listener.
            print("Context archive interrupted, retrying in 30 seconds", flush=True)
            time.sleep(30)


def listen(folder):
    secret = Path(".forward-key").read_bytes()
    if len(secret) != 32:
        raise ValueError("Expected private collection key")
    folder.mkdir(mode=0o700, exist_ok=True, parents=True)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", forward.PORT))
        db = sqlite3.connect(folder/"opportunity-v1.sqlite")
        forward.initialize(db)
        queue = Queue(maxsize=256)
        worker = threading.Thread(target=supervise, args=(folder/FILE,queue), daemon=True)
        worker.start()
        dropped = 0
        print("Listening for DEMO observations with independent context archive", flush=True)
        while True:
            packet = sock.recv(32768)
            dropped = dispatch(db,packet,secret,time.time(),queue,dropped)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    listen(parser.parse_args().folder)
