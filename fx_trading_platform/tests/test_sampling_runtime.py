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
