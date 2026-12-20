"""Isolated DEMO shadow listener. No broker, worker database or outbound socket."""
import argparse
import hmac
import json
import math
from pathlib import Path
import socket
import sqlite3
import time

from fx_trading_platform.backtesting.opportunities import confirm, feasibility, identify, production

VERSION = "opportunity-v1"
START = 1797811200  # 2026-12-21 UTC
PORT = 37942


def initialize(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS scans(symbol TEXT PRIMARY KEY, at REAL, count INTEGER, decision TEXT);
    CREATE TABLE IF NOT EXISTS setups(
        id INTEGER PRIMARY KEY, version TEXT, policy TEXT, symbol TEXT, strategy TEXT,
        event TEXT, detected REAL, last REAL, state TEXT, detail TEXT,
        UNIQUE(version,policy,symbol,strategy,event));
    CREATE INDEX IF NOT EXISTS active ON setups(state,symbol);
    CREATE TABLE IF NOT EXISTS changes(id INTEGER, at REAL, state TEXT, detail TEXT);
    """)


def occupied(db, symbol, policy):
    positions = db.execute("SELECT symbol FROM setups WHERE version=? AND policy=? AND state='open'",
                           (VERSION, policy)).fetchall()
    keys = {symbol[:3], symbol[3:]}
    return len(positions) >= 3 or any(keys.intersection((s[:3], s[3:])) for s, in positions)


def mark(detail, snap):
    side = detail["side"]
    quote = snap["bid"] if side > 0 else snap["ask"]
    price = side*(quote-detail["entry"])
    profit = (min(price, detail["room"])-detail["fee"]-detail["slip"])/detail["risk"]
    detail.update(mfe=max(detail["mfe"], profit), mae=min(detail["mae"], profit))
    reason = ("stop" if side*(quote-detail["stop"]) <= 0 else
              "target" if price >= detail["room"] else
              "timeout" if snap["at"]-detail["opened"] >= 14400 else None)
    if not reason:
        return "open"
    detail.update(exit=reason, result=profit, stress=profit-.5*detail["cost"]/detail["risk"],
                  giveback=detail["mfe"]-profit)
    return "closed"


def note(db, key, at, state, detail):
    db.execute("INSERT INTO changes VALUES (?,?,?,?)", (key, at, state, json.dumps(detail, allow_nan=False)))


def advance(db, snap):
    symbol, now = snap["symbol"], snap["at"]
    if (snap["mode"] != "DEMO" or not now >= START or not 0 < snap["bid"] < snap["ask"]
            or not math.isfinite(snap["ask"]) or len(symbol) != 6):
        return
    updated = db.execute("""INSERT INTO scans VALUES (?,?,1,?) ON CONFLICT(symbol) DO UPDATE SET
        at=excluded.at,count=count+1,decision=excluded.decision WHERE at < excluded.at""",
                         (symbol, now, snap["decision"]))
    if not updated.rowcount:
        return
    # Never infer an uninterrupted holding period over a feed outage.
    stale = db.execute("""SELECT id FROM setups WHERE version=? AND state IN ('open','identified','developing')
                        AND last < ?""", (VERSION, now-300)).fetchall()
    for key, in stale:
        db.execute("UPDATE setups SET state='unresolved' WHERE id=?", (key,))
        note(db, key, now, "unresolved", {"reason": "sampling_gap"})
    # Continue tracking rejected events separately, without reopening or reserving exposure.
    for key, raw in db.execute("""SELECT id,detail FROM setups WHERE symbol=? AND version=?
            AND detected >= ? AND state NOT IN ('open','identified','developing','closed','unresolved')
            AND json_extract(detail,'$.after') IS NULL""", (symbol, VERSION, now-14700)).fetchall():
        event = json.loads(raw)
        d = event["side"]
        quote = snap["bid"] if d > 0 else snap["ask"]
        move = d*(quote-event["anchor"])/event["volatility"]
        event["continuation"] = max(event.get("continuation", 0.), move)
        event["reversal"] = min(event.get("reversal", 0.), move)
        elapsed = now-event["detected"]
        if now-event.get("followed", event["detected"]) > 300:
            event["after"] = "gap"
        elif d*(quote-event["invalid"]) <= 0:
            event["after"] = "invalid"
        elif d*(quote-event["goal"]) >= 0:
            event["after"] = "objective"
        elif elapsed >= 14400:
            event["after"] = "timeout"
        event["followed"] = now
        db.execute("UPDATE setups SET detail=? WHERE id=?", (json.dumps(event, allow_nan=False), key))
    active = db.execute("""SELECT id,policy,state,detail FROM setups WHERE version=? AND symbol=?
        AND state IN ('open','identified','developing') ORDER BY state='open' DESC,id""",
                        (VERSION, symbol)).fetchall()
    for key, policy, old, raw in active:
        detail = json.loads(raw)
        if old == "open":
            state = mark(detail, snap)
        else:
            detail["followed"] = now
            state = confirm(detail, snap, policy)
            levels, rejection = feasibility(detail, snap)
            detail["current"] = levels
            detail["current_macro"] = snap["macro"]
            if state == "ready":
                note(db, key, now, state, levels)
                if rejection:
                    state = rejection
                elif occupied(db, symbol, policy):
                    state = "overlap"
                else:
                    state = "open"
                    detail.update(**levels, opened=now, mfe=0., mae=0.)
                    mark(detail, snap)
        if state != old:
            note(db, key, now, state, detail)
        db.execute("UPDATE setups SET state=?,last=?,detail=? WHERE id=?",
                   (state, now, json.dumps(detail, allow_nan=False), key))
    for event in [*production(snap), *identify(snap)]:
        if event["expiry"] <= now or event["end"] < START:
            continue
        event.update(macro=snap["macro"], regime=snap["regime"], detected=now,
                     initial_bid=snap["bid"], initial_ask=snap["ask"])
        key = event["key"] if event["name"] == "opening_range" else f'{event["side"]}/{event["key"]}'
        for policy in (("production",) if event["kind"] == "native" else ("essential", "location")):
            initial = confirm(event, snap, policy)
            state = "identified" if initial in ("ready", "developing") else initial
            inserted = db.execute("""INSERT OR IGNORE INTO setups
                (version,policy,symbol,strategy,event,detected,last,state,detail)
                VALUES(?,?,?,?,?,?,?,?,?)""", (VERSION, policy, symbol, event["name"], key, now, now,
                                              state, json.dumps(event, allow_nan=False)))
            if inserted.rowcount:
                note(db, inserted.lastrowid, now, "identified", event)
                if state != "identified":
                    note(db, inserted.lastrowid, now, state, event)


def receive(db, packet, secret, now):
    tag, payload = packet[:32], packet[32:]
    if not hmac.compare_digest(tag, hmac.digest(secret, payload, "sha256")):
        return
    snap = json.loads(payload)
    if 0 <= now-snap["at"] <= 60:
        with db:
            advance(db, snap)


def listen(folder):
    secret = Path(".forward-key").read_bytes()
    if len(secret) != 32:
        raise ValueError("Expected private collection key")
    folder.mkdir(mode=0o700, exist_ok=True, parents=True)
    path = folder/"opportunity-v1.sqlite"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", PORT))
        db = sqlite3.connect(path)
        initialize(db)
        print("Listening for authenticated DEMO observations", flush=True)
        while True:
            packet = sock.recv(32768)
            try:
                receive(db, packet, secret, time.time())
            except (ValueError, TypeError, KeyError, ArithmeticError, IndexError):
                print("Rejected invalid observation", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    listen(parser.parse_args().folder)
