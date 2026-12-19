from types import SimpleNamespace
import numpy as np
import pandas as pd

from fx_trading_platform.backtesting.walk_forward import closed
from fx_trading_platform.backtesting.tick_study import price
from fx_trading_platform.backtesting.results import summarize


def test_replay_clock_excludes_unfinished_m5():
    bars = pd.DataFrame(index=pd.date_range("2026-01-06", periods=50, freq="5min", tz="UTC"))
    bars["timestamp"] = bars.index
    now = bars.index[-1] + pd.Timedelta(minutes=3)
    assert closed({"M5": bars}, now)["M5"].timestamp.iloc[-1] == bars.index[-2]


def test_stop_first_and_cost_stress():
    at = pd.Timestamp("2026-09-25T09:00Z")
    ts = at.timestamp()*1000 + np.arange(241)*60000
    bid = np.ones(len(ts))
    bid[1:3] = [.998, 1.003]
    ticks = np.stack((ts, bid, bid+.0001), axis=1)
    spec = dict(point=.00001, trade_contract_size=100000, trade_stops_level=0, volume_step=.01,
                volume_max=100, volume_min=.01, leverage=100)
    signal = SimpleNamespace(direction="BUY", proposed_sl=.999, proposed_tp1=1.002,
                             invalidation_price=.9992, evidence={"entry_atr": .001})
    result = price(signal, ticks, at, spec, 1.)
    assert result["r"] < -1 and result["exit_ms"] == ts[1]
    assert price(signal, ticks[10:], at, spec, 1.) is None
    assert price(signal, ticks, at, dict(spec, volume_min=5.), 1.) is None
    assert summarize([])["baseline/holdout/strategy/compression"]["trades"] == 0


def test_census_uses_each_close_without_requiring_a_future_bar():
    from fx_trading_platform.backtesting.grid import decisions
    start = pd.Timestamp("2026-09-15T08:00Z")
    bars = pd.DataFrame(index=pd.date_range(start, periods=3, freq="5min"))
    data = {"A": {"M5": bars}, "B": {"M5": bars.iloc[1:]}}
    assert list(decisions(data, start, start + pd.Timedelta(minutes=16), "M5")) == list(
        bars.index + pd.Timedelta(minutes=5))
