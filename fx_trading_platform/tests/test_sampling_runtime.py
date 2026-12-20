from datetime import datetime, timezone
import hmac
from queue import Queue
import sqlite3
from threading import Event
from types import SimpleNamespace as Obj

from fx_trading_platform.application.sampling import Refresh, Sampler, cadence
from fx_trading_platform.backtesting import context_observer, forward, path_audit
from fx_trading_platform.backtesting.frozen import verify
from fx_trading_platform.market_data.data_service import MarketDataService
from fx_trading_platform.market_data.eligibility import activity
from fx_trading_platform.signals import forward_feed
from fx_trading_platform.tests.test_production_strategies import bars


def test_cap_and_manifest(monkeypatch):
    assert verify() == "entry-v1/b0844ab46de83593"
    monkeypatch.setenv("FX_MAESTRO_DEMO_SCAN_CAP","30")
    assert cadence(300,"DEMO")==30 and cadence(300,"LIVE")==300
    assert cadence(10,"DEMO")==10


def test_refresh_nonblocking_single_flight_and_coverage_gate():
    entered, finish = Event(), Event()
    calls = []
    def refresh(now):
        calls.append(now)
        entered.set()
        finish.wait(3)
    owner = Obj(news_service=Obj(last_fetch_summary=True), calendar_service=Obj(last_refresh_ok=True),
                refresh_intelligence=refresh)
    task = Refresh()
    try:
        task.start(owner,1)
        assert entered.wait(1)
        task.start(owner,2)
        assert calls == [1] and not task.future.done()
        assert not owner.news_service.last_fetch_summary and not owner.calendar_service.last_refresh_ok
    finally:
        finish.set()
        task.close(True)


def test_transport_separate_and_duplicates(monkeypatch):
    db = sqlite3.connect(":memory:")
    forward.initialize(db)
    other = sqlite3.connect(":memory:")
    path_audit.initialize(other)
    messages = []
    link = Obj(sendto=lambda data,_:messages.append(data))
    monkeypatch.setattr(forward_feed,"channel",lambda:(link,b"k"*32))
    snap = Obj(is_stale=False,market_open=True,canonical_symbol="EURUSD",broker_symbol="EURUSD.a")
    tick = Obj(time=datetime.now(timezone.utc), bid=1.,ask=1.01)
    client = Obj(get_tick=lambda name:tick, get_account_info=lambda:Obj(is_demo=True),connection_generation=1)
    owner = Obj(settings=Obj(trading_mode=Obj(value="DEMO"),mt5=Obj(max_tick_age_seconds=60)),
                mt5_client=client, symbol_mapper=Obj(get=lambda name:snap), stream=None)
    sampler = Sampler()
    sampler.note(snap)
    sampler.sample(owner)
    sampler.sample(owner)
    queue = Queue()
    for data in messages:
        assert hmac.compare_digest(data[:32],hmac.digest(b"k"*32,data[32:],"sha256"))
        now = tick.time.timestamp()+1
        context_observer.dispatch(db,data,b"k"*32,now,queue,0)
        path_audit.append(other,now,queue.get()[1])
    assert db.execute("SELECT count(*) FROM scans").fetchone()==(0,)
    assert other.execute("SELECT state FROM path_quotes ORDER BY id").fetchall()==[("sample",),("duplicate",)]
    owner.settings.trading_mode.value="LIVE"
    sampler.sample(owner)
    assert len(messages)==2


def test_screen_invalidation():
    market = MarketDataService(None,None)
    frame = bars("M15",[100+i*.1 for i in range(120)])
    for spread in (.01,.01,.5,.02):
        assert market.screen("EURUSD",frame,spread,.2)==activity(frame,spread,.2)
    frame.loc[119,"close"] = 1000.
    assert not market.screen("EURUSD",frame,.02,.2)[0]


from fx_trading_platform.tests.test_trade_management_recovery import broker_trade


def test_stale_broker_still_reconciles_without_rates(broker_trade, monkeypatch):
    from datetime import timedelta
    orch,backend,_ = broker_trade
    calls = []
    monkeypatch.setattr(orch.market_data,"sync_ohlcv",lambda *a,**k:calls.append(1))
    result = orch.position_monitor.reconcile(now_utc=backend._now+timedelta(hours=2),poll_blackout=lambda _:False)
    assert result.open_bot_positions==1 and result.closed_detected==0
    assert not calls and orch.repository.get_open_trades("DEMO")


def test_deferred_poll_runs_when_scan_releases_lease(broker_trade,monkeypatch):
    from fx_trading_platform.application.orchestrator import BotStatus
    orch,backend,_ = broker_trade
    orch.status = BotStatus.PAUSED
    called = []
    def scan(*args,**kwargs):
        assert orch._scheduled_reconciliation() is False
        assert orch._deferred_poll.is_set()
        return "finished"
    def poll(now):
        assert orch._cycle_lock.locked()
        called.append(now)
        orch._deferred_poll.clear()
    monkeypatch.setattr(orch,"_run_cycle",scan)
    monkeypatch.setattr(orch,"_reconcile_broker",poll)
    assert orch.run_cycle(scheduled=True)=="finished"
    assert len(called)==1 and not orch._deferred_poll.is_set()


def test_interval_and_path_quality(tmp_path):
    import json
    from fx_trading_platform.backtesting.coverage import audit, interval, WEEK
    from fx_trading_platform.tests.test_forward_opportunities import sample
    rows = [dict(state="closed",result=1.,week=i//4) for i in range(120)]
    assert interval(rows[:-4]) is None and interval(rows) == [1.,1.]
    with sqlite3.connect(tmp_path/context_observer.FILE) as db, sqlite3.connect(tmp_path/"opportunity-v1.sqlite") as f:
        forward.initialize(f)
        context_observer.initialize(db)
        path_audit.initialize(db)
        for delta in (0,1,50):
            snap = sample(forward.START+delta)
            if delta==50:
                snap.update(bid=98.,ask=98.01)
            context_observer.record(db,snap["at"],json.dumps(snap).encode())
            forward.advance(f,snap)
        t=forward.START+20
        path_audit.append(db,t,b"PATH1"+json.dumps([["EURUSD",t,t,98.,98.01,"sample"]]).encode())
    result=audit(tmp_path,forward.START+WEEK)
    arm=result["families"]["donchian_turtle"]["context"]
    assert arm["interim_boundary_observed"]==arm["tick_incomplete"]==1
    assert result["tick_validated"]==0
