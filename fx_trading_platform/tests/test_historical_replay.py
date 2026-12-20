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
    signal = SimpleNamespace(direction="BUY", proposed_sl=.999, proposed_tp1=1.0022,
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


def test_trailing_policy_respects_prior_bracket_and_symmetry():
    from fx_trading_platform.backtesting.tick_study import managed_exit
    stamp = np.arange(11)*300000
    for side in (-1, 1):
        path = 100 + side*np.array([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 0])
        fixed = managed_exit(stamp, path, 0, side, 100, 100-side, 100+side*7, 0, 0, "fixed")
        assert fixed[0] == 6 and fixed[2] == 0
        extended = managed_exit(stamp, path, 0, side, 100, 100-side, 100+side*7, 0, 0, "momentum")
        assert extended[0] == 10 and extended[2] > 0
        path[2] = 100-2*side
        assert managed_exit(stamp, path, 0, side, 100, 100-side, 100+side*7, 0, 0, "momentum")[0] == 2


def test_cross_conversion_uses_closed_quote_before_decision():
    from fx_trading_platform.backtesting.tick_study import quote_rate
    index = pd.date_range("2026-09-15", periods=40, freq="5min", tz="UTC")
    bars = pd.DataFrame({"close": [150.]*39+[199.]}, index=index)
    data = {"USDJPY": {"M5": bars}}
    assert quote_rate(data, "JPY", index[-1]) == 1/150
    assert quote_rate(data, "SGD", index[-1]) is None
    assert quote_rate(data, "USD", index[-1]) == 1


def test_grid_windows_are_explicit_and_never_infer_a_holdout():
    from fx_trading_platform.backtesting.grid import phase_at
    stamps = list(pd.date_range("2026-09-15", periods=4, freq="D", tz="UTC"))
    assert phase_at(stamps[-1], ()) == "exploratory"
    assert [phase_at(t, stamps[1:]) for t in stamps] == ["development", "forward1", "forward2", "holdout"]


def test_rejections_are_directional_and_do_not_change_abstention():
    from collections import Counter
    from fx_trading_platform.strategies.production import CompressionBreakout, MeanReversion, RSIReversion
    counts = Counter()
    for rule in (CompressionBreakout, MeanReversion, RSIReversion):
        empty = SimpleNamespace(closed_candles={})
        assert rule(rejection_counts=counts).evaluate(empty, 1.) == rule().evaluate(empty, 1.)
        for side in ("BUY", "SELL"):
            assert counts[f"{rule.name}/{side}/history"] == 1


def test_compression_screen_excludes_unclosed_and_stale_context():
    from fx_trading_platform.backtesting.compression_screen import screen
    def frame(periods, freq):
        return pd.DataFrame(dict(open=1., high=2., low=.9, close=1.),
                            index=pd.date_range("2026-01-01", periods=periods, freq=freq, tz="UTC"))
    data = {"M5": frame(200, "5min"), "M15": frame(60, "15min")}
    start = data["M15"].index[-1]
    assert screen(data, start, start+pd.Timedelta(hours=1))["eligible"] == 3


def test_long_path_uses_original_stop_before_same_bar_excursion():
    from fx_trading_platform.backtesting.tick_study import barrier_path
    index = pd.date_range("2026-01-05", periods=4, freq="5min", tz="UTC")
    for side in (-1, 1):
        bars = pd.DataFrame(dict(high=[101., 106., 115., 120.], low=[99., 94., 85., 80.],
                                 spread=0.), index=index)
        base = dict(entry=100., risk_price=1.)
        result = barrier_path(bars, index[0], side, base, 100-10*side,
                              dict(point=.01, trade_contract_size=7))
        assert result == dict(peak_r=5., stopped=True, gap=False, truncated=False)


def test_tick_excursions_separate_recovery_from_captured_movement():
    at = pd.Timestamp("2026-09-25T09:00Z")
    ts = at.timestamp()*1000 + np.arange(241)*60000
    bid = np.ones(len(ts))
    bid[1:4] = [1.001, .998, 1.004]
    ticks = np.stack((ts, bid, bid+.0001), axis=1)
    spec = dict(point=.00001, trade_contract_size=100000, trade_stops_level=0, volume_step=.01,
                volume_max=100, volume_min=.01, leverage=100)
    signal = SimpleNamespace(direction="BUY", proposed_sl=.999, proposed_tp1=1.0022,
                             invalidation_price=.9992, evidence={"entry_atr": .001})
    result = price(signal, ticks, at, spec, 1.)
    assert result["later_target"] and result["exit_kind"] == "protective"
    assert result["window_peak_r"] > result["mfe_r"] > 0 > result["mae_r"]
    assert result["giveback_r"] == result["mfe_r"] - result["r"]
    assert price(signal, ticks[:0], at, spec, 1.) is None


def test_range_screen_does_not_fill_over_missing_bars():
    from fx_trading_platform.backtesting.range_screen import last_closed
    index = pd.date_range("2026-01-05", periods=7, freq="5min", tz="UTC")
    series = pd.Series([1., 2.], index=index[[0, 6]])
    values = last_closed(series, 15, index)
    assert values.iloc[:3].isna().all()
    assert list(values.iloc[3:6]) == [1., 1., 1.]
    assert pd.isna(values.iloc[-1])


def test_research_phase_requires_intact_swing_for_pullback(monkeypatch):
    from fx_trading_platform.backtesting.confirmation_study import phase, MarketRegimeEngine, Regime
    assessment = SimpleNamespace(primary=Regime.TRENDING, direction="BULLISH")
    monkeypatch.setattr(MarketRegimeEngine, "evaluate", lambda self, mtf: assessment)
    bars = pd.DataFrame(dict(close=[11., 10.9, 10.7, 10.6, 10.5], low=[10.2]*5))
    ref = SimpleNamespace(structure=SimpleNamespace(last_swing_low=10., trend="BULLISH"),
                          indicators=SimpleNamespace(trend_direction="BULLISH"))
    mtf = SimpleNamespace(timeframes={"H1": ref}, primary_bias="BULLISH", closed_candles={"M15": bars})
    assert phase(mtf) == "PULLBACK_CANDIDATE"
    bars.loc[3, "low"] = 9.9
    assert phase(mtf) != "PULLBACK_CANDIDATE"
    assessment.primary = Regime.RANGING
    assert phase(mtf) == "EMERGING_CANDIDATE"
    assessment.primary = Regime.REVERSAL
    assert phase(mtf) == "REVERSAL"


def test_quote_integrity_rejects_first_zero_without_looking_for_better_tick():
    from fx_trading_platform.backtesting.eligibility import tick_problem
    at = pd.Timestamp("2026-09-25T09:00Z")
    ts = at.timestamp()*1000 + np.arange(241)*60000
    bid = np.ones(len(ts))
    path = np.column_stack((ts, bid, bid+.0001))
    assert tick_problem(path, at) is None
    assert tick_problem(path[:, :2], at) == "missing_quote_fields"
    assert tick_problem(path[:-2], at) == "incomplete_path"
    path[0, 2] = 1.
    assert tick_problem(path, at) == "zero_opening_spread"
    assert price(None, path, at, {}, 0.) is None
    path[0, 2] = 1.0001
    path[5, 2] = 1.
    assert tick_problem(path, at) == "zero_path_spread"
    path[5, 2] = .99
    assert tick_problem(path, at) == "crossed_quote"
    path[5, 2] = np.nan
    assert tick_problem(path, at) == "invalid_quote"


def test_replay_uses_production_rr_expiry_freeze_and_direction():
    from fx_trading_platform.backtesting.eligibility import entry_check
    at = pd.Timestamp("2026-09-25T09:00Z")
    tick = (at.timestamp()*1000, 1., 1.0001)
    contract = dict(point=.00001, trade_contract_size=100000, trade_stops_level=0, volume_step=.01,
                    volume_max=100, volume_min=.01, leverage=100)
    signal = SimpleNamespace(direction="BUY", proposed_sl=.999, proposed_tp1=1.002,
                             invalidation_price=.9992, evidence={"entry_atr": .001})
    assert "reward-to-risk" in entry_check(signal, tick, contract)[3]
    signal.proposed_tp1 = 1.003
    assert not entry_check(signal, tick, contract)[3]
    assert "freeze" in entry_check(signal, tick, dict(contract, trade_freeze_level=105))[3]
    assert "prohibits" in entry_check(signal, tick, dict(contract, trade_mode=2))[3]
    signal.evidence.update(confirmed_at="2026-09-25T08:55Z", confirmation_tf="M5")
    assert entry_check(signal, tick, contract)[3] == "expired_or_future_confirmation"
