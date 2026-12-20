import pandas as pd

from fx_trading_platform.backtesting.opportunity_audit import occupancy, phases


def test_reserved_currency_release_and_crosses():
    at = pd.Timestamp("2024-01-01", tz="UTC")
    frame = pd.DataFrame({"symbol":["AUDUSD","USDJPY","EURJPY","AUDJPY"]},
                         index=[at,at,at,at+pd.Timedelta(hours=4)])
    assert occupancy(frame).symbol.tolist() == ["AUDUSD","EURJPY","AUDJPY"]


def test_phases_ignore_partial_future_and_flag_gaps():
    times = pd.date_range("2024-01-01", periods=69, freq="5min", tz="UTC")
    prices = pd.Series(range(100,169), index=times)
    bid = pd.DataFrame(dict(open=prices, high=prices+1., low=prices-1., close=prices))
    sample = pd.DataFrame(dict(side=[1,-1]), index=[times[66],times[67]])
    expected = ["exhausted", "emerging"]
    assert phases(bid, sample).tolist() == expected
    bid.iloc[-3:] = 1.
    assert phases(bid, sample).tolist() == expected
    assert phases(bid.drop(times[20]), sample).tolist() == ["unknown","unknown"]
