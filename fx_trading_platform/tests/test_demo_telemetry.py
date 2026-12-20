import sqlite3
from types import SimpleNamespace

import pandas as pd
import pytest

from fx_trading_platform.backtesting.demo_telemetry import behavior, export
from fx_trading_platform.financial_engineering.shadow import observe


def test_non_executable_shadow_tick_ignored():
    now = pd.Timestamp("2024-01-01", tz="UTC")
    for ask in (1., .9, float("inf")):
        observe(None, None, SimpleNamespace(time=now, bid=1., ask=ask), now, None, None, None)


def test_export_refuses_live_and_existing(tmp_path):
    path = tmp_path/"source.db"
    with sqlite3.connect(path) as db:
        db.execute("create table account_snapshots(id,mode)")
        db.execute("insert into account_snapshots values (1,'LIVE')")
    before = path.read_bytes()
    with pytest.raises(ValueError):
        export(path, tmp_path/"out")
    with pytest.raises(FileExistsError):
        export(path, path)
    assert before == path.read_bytes()


def test_bid_behavior_skips_in_progress_and_incomplete():
    idx = pd.date_range("2024-01-01", periods=50, freq="5min", tz="UTC")
    bars = pd.DataFrame(dict(open=2., close=2., high=3., low=1.), index=idx)
    bars.iloc[0, 2] = 20.
    row = SimpleNamespace(symbol="TEST", at=idx[0]+pd.Timedelta(seconds=1),
                          direction="BUY", sl_price=1., tp1_price=4.)
    assert behavior(row, {"TEST": bars}, idx[-1])["touched"] == 0
    assert not behavior(row, {"TEST": bars}, idx[-2])
    assert not behavior(row, {"TEST": bars.drop(idx[10])}, idx[-1])
