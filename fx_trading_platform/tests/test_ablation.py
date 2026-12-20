import numpy as np
import pandas as pd
import pytest

from fx_trading_platform.backtesting.ablation import manage, price_batch
from fx_trading_platform.backtesting.ablation_events import aggregate, opening_events, sessions
from fx_trading_platform.backtesting.ablation_report import calibrate, holm
from fx_trading_platform.backtesting.paired_cache import ingest


def test_pair_alignment_and_nonpositive(tmp_path):
    bid = tmp_path/"eurusd-m5-bid-2024-01-01-2024-01-02.csv"
    ask = tmp_path/bid.name.replace("bid", "ask")
    data = "timestamp,open,high,low,close\n1704067200000,2,3,1,2\n"
    bid.write_text(data)
    ask.write_text(data.replace("7200000", "7500000"))
    with pytest.raises(ValueError, match="Unpaired"):
        ingest(tmp_path, tmp_path/"cache")
    ask.write_text(data)
    ingest(tmp_path, tmp_path/"cache")
    with np.load(tmp_path/"cache/EURUSD.npz") as record:
        assert not record["positive"].any()


def test_closed_range_dst_without_future_bars():
    times = pd.to_datetime(["2024-03-15 12:30", "2024-03-01 12:30"], utc=True)
    assert sessions(times)[0].tolist() == ["overlap", "London"]
    idx = pd.date_range("2024-03-15 08:00", periods=5, freq="5min", tz="UTC")
    bars = pd.DataFrame(dict(open=2., high=[3,3,3,5,6], low=1., close=[2,2,2,4,5]), index=idx)
    for size in (4, 5):
        at, side, target = next(opening_events(aggregate(bars.iloc[:size], 5)))
        assert list(at) == [idx[4]] and side.iloc[0] == 1 and target.iloc[0] == 5
    assert aggregate(bars.drop(idx[1]), 15).empty


@pytest.mark.parametrize("side", [1, -1])
def test_crossed_level_consumes_setup_and_bad_future_quote_censors(side):
    idx = pd.date_range("2024-01-01", periods=48, freq="5min", tz="UTC")
    bid = pd.DataFrame(dict(open=100., high=103., low=97., close=100.), index=idx)
    rows = pd.DataFrame(dict(side=side, stop=100-side, objective=100+side, context=True, atr=1.), index=idx[:1])
    spec = dict(trade_contract_size=100000, point=.001, trade_stops_level=0, trade_freeze_level=0,
                volume_step=.01, volume_min=.01, volume_max=100.)
    valid = np.ones(48, bool)
    args = rows, bid, bid+.01, valid, spec, np.ones(1), pd.Series(side, index=idx)
    result = price_batch(*args)
    assert result["fixed"][0] == pytest.approx(-1)
    assert np.isnan(result["waited"][0])
    valid[-1] = False
    assert not price_batch(*args)["priced"][0]


def test_trailing_never_retreats():
    prices = np.array([[10., 11., 12., 13., 14., 15., 14., 13., 9.]])
    result = manage(prices+.1, prices-.1, prices, prices, *[np.array([x]) for x in (10., 9., 20., 0., 0.)], "atr2")
    assert result["r"][0] > 2


def test_week_family_and_purged_calibration():
    assert holm(pd.Series([.03, .01, np.nan])).tolist()[:2] == pytest.approx([.06, .03])
    idx = pd.date_range("2021-08-01", periods=140, tz="UTC").append(
        pd.to_datetime(["2021-12-31 23:00", "2022-01-01 01:00"], utc=True))
    rows = pd.DataFrame(dict(hit=0., count_gates=3, fixed=1., mfe=1., mae=0., distance=1., stress=.9), index=idx)
    rows.loc[idx[-2:], "hit"] = 1.
    assert calibrate(rows)[0]["estimate"] == 0
