from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from fx_trading_platform.backtesting.entry_audit import assess
from fx_trading_platform.backtesting.paired_sessions import simulate
from fx_trading_platform.backtesting.stop_paths import trace
from fx_trading_platform.backtesting.tick_study import managed_exit


AT = pd.Timestamp("2026-09-15T09:00Z")
SPEC = dict(point=.00001, trade_tick_size=.00001, trade_contract_size=100000, trade_stops_level=0,
            trade_freeze_level=0, volume_step=.01, volume_max=100, volume_min=.01, trade_mode=4, leverage=100)
ROW = dict(at=AT.isoformat(), side="BUY", symbol="EURUSD", strategy="ma_trend", stop=.999, target=1.003,
           invalidation=.9992, timeframe="M15", match=True, rate=1., evidence=dict(entry_atr=.001),
           regime="BULLISH", reference="BULLISH", floor=1.5, gold_failures=[], bar_open=1., quote_rechecked=True)


def ticks():
    ts = AT.timestamp()*1000 + np.arange(241)*60000
    bid = np.ones(len(ts))
    return np.column_stack((ts, bid, bid+.0001))


def test_no_verified_production_outcome_without_macro_archive():
    path = ticks()
    result = assess(ROW, path, SPEC)
    assert result["status"] == "technical_only"
    assert result["production"].startswith("unverified")
    assert 0 < result["baseline"]["risk_usd"] <= 50
    assert assess(ROW, None, SPEC)["status"] == "missing_ticks"
    assert assess(dict(ROW, rate=None), path, SPEC)["status"] == "missing_conversion"
    assert assess(dict(ROW, bar_open=2.), path, SPEC)["status"] == "bar_open_mismatch"
    assert assess(dict(ROW, match=False), path, SPEC)["status"] == "decision_mismatch"
    assert assess(dict(ROW, regime="ABNORMAL_VOLATILITY"), path, SPEC)["baseline"] is None
    assert assess(dict(ROW, symbol="XAUUSD", gold_failures=["gold_session"]), path, SPEC)["baseline"] is None


def test_trace_does_not_count_post_stop_recovery_as_profit():
    path = ticks()
    path[1, 1:] -= .002
    path[12, 1:] += .004
    base = assess(ROW, path, SPEC)["baseline"]
    assert base["r"] < 0
    observed = trace(dict(ROW, baseline=base), path)
    assert observed["minutes_stop"] == 1 and observed["minutes_target"] == 12
    with pytest.raises(ValueError):
        trace(dict(ROW, baseline=dict(base, exit_ms=0)), path)


@pytest.mark.parametrize("side", [1, -1])
def test_bar_proxy_prices_executable_side_and_ambiguous_stops_first(side):
    index = pd.date_range(AT, periods=48, freq="5min")
    bid = pd.DataFrame(dict(open=1., high=1.004, low=.996, close=1., active=True), index=index)
    ask = bid.drop(columns="active")+.0001
    signal = SimpleNamespace(direction="BUY" if side == 1 else "SELL", proposed_sl=1-side*.001,
                             proposed_tp1=1+side*.003, invalidation_price=1-side*.0008,
                             evidence={"entry_atr": .001})
    result = simulate(signal, bid, ask, AT, SPEC, 1.)
    assert result["ambiguous"] and result["r"] < 0 and result["later"]
    bid.loc[index[2], "active"] = False
    assert simulate(signal, bid, ask, AT, SPEC, 1.) == {"reason": "gap"}


def test_delayed_trail_keeps_original_protection():
    stamps = np.arange(10)*300000
    quotes = np.array([101., 102., 103., 104., 105., 106., 102., 103., 98., 101.])
    def exit_index(policy):
        return managed_exit(stamps, quotes, 0, 1, 100, 99, 110, 0, 0, policy)[0]
    assert exit_index("atr_2") == 6
    assert exit_index("delayed_2") == exit_index("fixed") == 8
