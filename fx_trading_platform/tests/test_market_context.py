import hmac
from queue import Queue
import sqlite3
import zlib

import pytest

from fx_trading_platform.backtesting import context_observer as obs, forward
from fx_trading_platform.backtesting.market_context import describe, macro_state, select, swings, thesis
from fx_trading_platform.tests.test_forward_opportunities import sample


def candles(prices):
    snap = sample()
    snap["bars"] = [[forward.START-(len(prices)-i)*900, p, p+.2,p-.2,p] for i,p in enumerate(prices)]
    return snap


def test_right_confirmation_and_sweep():
    assert not swings([1,2,4,3],1)
    assert swings([1,2,4,3,2],1) == [(2,4)]
    path = [100]*12+[101,104,101,98,101,104,107,105,103,102,104,106,105]
    snap = candles(path)
    snap["bars"][-1][3] = 101.
    ctx = describe(snap)
    assert ctx["progression"] == 1 and ctx["sweep"] == 1 and ctx["phase"] != "structural_reversal"
    snap["bars"][-1] = [snap["bars"][-1][0], 105.,106.,99.,100.]
    ctx = describe(snap)
    assert ctx["phase"] == "structural_reversal" and ctx["direction"] == -1
    assert all(t <= snap["at"]-900 for t,_ in ctx["peaks"]+ctx["troughs"])
    snap["bars"][-1][0] += 900
    assert describe(snap) is None


def test_inactive_range_compression_and_correction():
    assert describe(candles([100,101,102,101]*8+[101]))["phase"] == "equilibrium"
    quiet = candles([100.]*30)
    for b in quiet["bars"][-4:]:
        b[2], b[3] = 100.001,99.999
    assert describe(quiet)["phase"] == "inactive"
    for b in quiet["bars"][-4:]:
        b[2], b[3] = 100.05,99.95
    assert describe(quiet)["phase"] == "compression"
    correction = candles([100]*12+[101,104,101,98,101,104,107,105,103,102,104,109,108,107,106.8])
    assert describe(correction)["phase"] == "correction"


def test_thesis_reprices_and_does_not_duplicate_votes():
    snap = sample()
    ctx = describe(snap)
    event, idea = next((e,t) for e,t in select(snap,ctx) if e["name"]=="donchian_turtle")
    assert idea["expected"] and idea["macro"] == "unavailable" and idea["reason"] is None
    assert thesis(event,dict(snap, bid=108., ask=108.01),ctx,idea)["reason"] == "late"
    assert thesis(event,snap,dict(ctx,peaks=[(1,101.70)]))["reason"] == "obstacle"
    assert thesis(event,snap,dict(ctx,phase="exhausted"))["reason"] == "unsupported_phase"
    for b in snap["bars"][-5:-1]:
        b[2], b[3] = 100.5,99.5
    ideas = [i for e,i in select(snap,describe(snap)) if e["kind"] == "break"]
    assert len(ideas) == 2
    assert sum(i["reason"]=="shared_mechanism" for i in ideas)==1


@pytest.mark.parametrize("value,blackout,label", [(None,False,"unavailable"),(1,False,"directional"),
        (-1,False,"contradictory"),(0,False,"neutral"),(1,True,"uncertain")])
def test_macro(value,blackout,label):
    assert macro_state(dict(macro=value, blackout=blackout),1) == label


def test_frozen_identity_backpressure_and_replay(tmp_path):
    direct,wrapped,context = [sqlite3.connect(":memory:") for _ in range(3)]
    for db in (direct,wrapped):
        forward.initialize(db)
    obs.initialize(context)
    queue = Queue(1)
    secret = b"x"*32
    for offset in (0,1,1,303):
        snap = sample(forward.START+offset)
        body = obs.encode(snap).encode()
        packet = hmac.digest(secret,body,"sha256")+body
        forward.receive(direct,packet,secret,snap["at"])
        assert obs.dispatch(wrapped,packet,secret,snap["at"],queue,0) == 0
        wall,payload,_ = queue.get()
        obs.record(context,wall,payload)
    queue.put("full")
    assert obs.dispatch(wrapped,packet,secret,snap["at"],queue,0) == 1
    assert list(direct.iterdump()) == list(wrapped.iterdump())
    assert context.execute("select count(*) from observations").fetchone()[0] == 4
    assert context.execute("select state from trials where strategy='donchian_turtle'").fetchone()[0] == "unresolved"
    replay = sqlite3.connect(":memory:")
    obs.initialize(replay)
    for wall,packed in context.execute("select wall,payload from observations order by id"):
        obs.record(replay,wall,zlib.decompress(packed))
    assert list(context.iterdump()) == list(replay.iterdump())


def test_prospective_report_and_gap_detection(tmp_path):
    from fx_trading_platform.backtesting.context_report import report, WEEK
    with sqlite3.connect(tmp_path/obs.FILE) as archive, sqlite3.connect(tmp_path/"opportunity-v1.sqlite") as baseline:
        obs.initialize(archive)
        forward.initialize(baseline)
        for dt in (0,30,120):
            archive.execute("INSERT INTO health VALUES (?, 'heartbeat',1)", (forward.START+dt,))
        for dt in (0,1,2,304):
            snap = sample(forward.START+dt)
            if dt==2:
                snap.update(bid=98.,ask=98.01)
            obs.record(archive,snap["at"],obs.encode(snap).encode())
            forward.advance(baseline,snap)
        snap = sample(forward.START+18*WEEK)
        obs.record(archive,snap["at"],obs.encode(snap).encode())
    result = report(tmp_path,forward.START+19*WEEK,True)
    assert result["released_weeks"]==16
    assert result["replay"]=={"packets":4,"identical":True}
    assert result["sampling"]["interruptions"]==1
    row = result["families"]["donchian_turtle"]
    assert row["context"]["closed"] == 1
    assert row["context"]["gross"] > row["context"]["result"]
    assert row["matched"]["common"] == 1
    assert row["essential"]["overlap"] == 1
    assert row["matched"]["result"]["delta"] == row["context"]["result"]
    assert row["learning"]["phase/emerging"]["tested_weeks"] == 0


def test_weekly_eligibility_and_exclusion():
    from fx_trading_platform.backtesting.context_report import paired
    left = [dict(key=i,week=i,state="closed",gross=.2,result=.1) for i in range(31)]
    right = [dict(key=i,week=i,state="overlap") for i in range(31)]
    left[0]["state"] = "unresolved"
    result = paired(left,right)
    assert result["usable_weeks"] == 30 and result["excluded_weeks"] == 1
    assert result["result"]["lower"] == pytest.approx(.1)


def test_stopped_follow_up_cannot_rewrite_realized_outcome():
    import json
    db = sqlite3.connect(":memory:")
    obs.initialize(db)
    for seconds, price in [(0,101.5),(5,101.5),(11,98.),(90,120.)]:
        snap = dict(sample(forward.START+seconds), bid=price, ask=price+.01)
        obs.record(db,snap["at"],obs.encode(snap).encode())
    last, raw = db.execute("SELECT last,detail FROM trials WHERE strategy='donchian_turtle'").fetchone()
    detail = json.loads(raw)
    assert detail["post_stop"] == "objective" and detail["seconds_to_objective"] == 79
    assert detail["result"] < -1 and last == forward.START+11
