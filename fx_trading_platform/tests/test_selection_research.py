from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pandas as pd
import pytest

from fx_trading_platform.backtesting.backtest_engine import BacktestConfig, BacktestEngine
from fx_trading_platform.backtesting.selection import FAMILY, Selection, entry_features, independent, rank, score
from fx_trading_platform.backtesting.selection_validation import compare
from fx_trading_platform.config.instruments import get_instrument_definition
from fx_trading_platform.config.settings import AppSettings, SignalSettings, TradingMode
from fx_trading_platform.financial_engineering.quantitative import QuantitativeObservation
from fx_trading_platform.financial_engineering.setup_history import Scope, adjustments, cohort, local_session
from fx_trading_platform.mt5.models import SymbolSpec
from fx_trading_platform.signals.signal_engine import SignalEngine
from fx_trading_platform.strategies import ALL_STRATEGIES
from fx_trading_platform.technical_analysis.mtf_analyzer import MarketCondition

NOW = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
FUND = NS(has_data=True, outlook="BULLISH", bias_score=.8, news_quality_score=.75)
SCOPE = Scope("a", "BACKTEST", "aligned", "v1")


def setup(name, side="BUY", confidence=.8):
    return NS(strategy_name=name, direction=side, confidence=confidence, evidence={}, proposed_sl=98.)


def test_independence_and_directional_symmetry():
    assert set(FAMILY) == {c.name for c in ALL_STRATEGIES}
    assert not independent("retest", "donchian")
    assert not independent("smc", "supply_demand")
    assert not independent("trend_following", "rsi2")
    lead = setup("trend_following")
    correlated = [(setup(name), .7) for name in ("trendpull", "emacross")]
    assert rank([(lead, .8)] + correlated) == (.8, [lead])
    assert rank([(lead, .8), (setup("supply_demand"), .7)])[0] > .8
    strong = setup("smc", "SELL")
    assert rank(correlated * 4 + [(strong, .9)]) == (.9, [strong])
    for q in (.8, .84):
        tied = [(strong, .8), (lead, q)]
        assert rank(tied) == rank(tied[::-1]) == (0., [])


def market():
    def frame(tf):
        return NS(timeframe=tf, structure=NS(trend="BEARISH" if tf == "H1" else "BULLISH",
                  choch_bullish=tf == "H1", choch_bearish=False, structure_event="shift"),
                  indicators=NS(atr_ratio=1., adx_14=25., macd_hist=.2, atr_14=1., trend_direction="BULLISH"),
                  price_action=NS(bullish_breakout=False, bearish_breakout=False),
                  liquidity=NS(recent_sweep=None))
    return NS(symbol="EURUSD", timeframes={tf: frame(tf) for tf in ("H4", "H1", "M30", "M15", "M5")},
              htf_bias="NEUTRAL", primary_bias="BULLISH", overall_condition=MarketCondition.POTENTIAL_REVERSAL,
              closed_candles={"M5": pd.DataFrame([dict(open=99.4, high=100.1, low=99.3, close=100.)])})


def test_intraday_requires_shift_support_and_momentum():
    m = market()
    args = ([setup("reversal_trading")], m, "SELL", None)
    policy = Selection("intraday", .5, {})
    assert not Selection("aligned", .5, {}).choose(*args, FUND, NOW)[1]
    assert not policy.choose(*args, NS(has_data=False), NOW)[1]
    assert policy.choose(*args, FUND, NOW)[1]
    m.timeframes["M30"].indicators.macd_hist = -.1
    assert not policy.choose(*args, FUND, NOW)[1]
    m.timeframes.pop("H4")
    assert not policy.choose(*args, FUND, NOW)[1]


def test_regime_and_conflicts():
    m = market()
    policy = Selection("aligned", .5, {})
    def choose(name):
        return policy.choose([setup(name)], m, "BUY", None, FUND, NOW)[1]
    assert choose("smc") and not choose("emacross")
    h1 = m.timeframes["H1"]
    h1.price_action.bearish_breakout = True
    assert not choose("smc")
    h1.price_action.bearish_breakout = h1.structure.choch_bullish = False
    h1.structure.trend = "BULLISH"
    assert choose("emacross") and not choose("smc")
    for condition in (MarketCondition.ABNORMAL_VOLATILITY, MarketCondition.CONSOLIDATING):
        m.overall_condition = condition
        assert not choose("emacross")


def test_score_does_not_impute_missing_data():
    assert score(.8, .7, .8, NS(has_data=False), "BUY") == dict(
        setup=44., entry=14., reward_risk=8., macro=0.)
    assert score(1, 1, 1, FUND, "BUY")["macro"] == 9.
    assert score(1, 1, 1, FUND, "SELL")["macro"] == 0.


def test_entry_rejects_chasing_adverse_move_spread_and_opposing_sweep():
    m = market()
    def entry(bid=100., spread=.05, floor=.5):
        return entry_features(m, NS(tick=NS(bid=bid, ask=bid+spread)), "BUY", 99.5, 99., floor)
    assert entry() == "efficient"
    assert not entry(100.4) and not entry(99.8) and not entry(spread=.2) and not entry(floor=.9)
    m.timeframes["M5"].liquidity.recent_sweep = NS(direction="BEARISH_SWEEP")
    assert not entry()


def history():
    for i in range(90):
        at = NOW - timedelta(days=100-i, hours=10)
        yield ("a", QuantitativeObservation(
            "EURUSD", "smc", "unused", "REVERSAL", "BULLISH", at, at+timedelta(minutes=10),
            80., 10., 1., "BACKTEST", "NORMAL", "cheap", "v1", "aligned", "BUY",
            confirmation="efficient", trade_id=str(i)))


def test_causal_support_and_negative_expectancy():
    rows = list(history())
    key = cohort(rows[0][1])
    assert adjustments(rows, SCOPE, NOW) == {key: .05}
    assert not adjustments(rows[:-1], SCOPE, NOW)
    assert not adjustments(rows, SCOPE, rows[-1][1].outcome_at)
    assert not adjustments(rows, SCOPE, NOW + timedelta(days=20000))
    assert not adjustments(rows[:60] + [(a, replace(r, realized_r=-1)) for a, r in rows[60:]], SCOPE, NOW)
    assert adjustments([(a, replace(r, realized_r=-1)) for a, r in rows], SCOPE, NOW)[key] == -.05
    with pytest.raises(ValueError):
        adjustments(rows + rows, SCOPE, NOW)


@pytest.mark.parametrize("change", [dict(mode="SHADOW"), dict(mode="DEMO"), dict(mode="LIVE"),
    dict(symbol="XAUUSD"), dict(direction="SELL"), dict(policy_version="intraday"),
    dict(management_policy="v2"), dict(entry_cost=None), dict(confirmation="sweep"),
    dict(volatility="EXPANSION"), dict(fundamentals="BEARISH"), dict(regime="TRENDING")])
def test_no_cross_cohort_pooling(change):
    rows = list(history())
    assert not adjustments(rows[:-1]+[("a", replace(rows[-1][1], **change))], SCOPE, NOW)
    assert not adjustments(rows, replace(SCOPE, account="other"), NOW)


def test_session_dst_mismatch_weeks():
    assert local_session(NOW) == "LONDON"
    assert local_session(NOW.replace(month=3, day=17)) == "LONDON_NY"
    assert local_session(NOW.replace(hour=7)) == "OTHER"
    assert local_session(NOW.replace(month=7, hour=7)) == "LONDON"


@pytest.mark.parametrize("mode", [TradingMode.LIVE, TradingMode.DEMO])
def test_execution_mode_cannot_use_research(mode):
    engine = SignalEngine(SignalSettings())
    assert engine._selection is None
    baseline = SignalEngine(SignalSettings(), replay_baseline=True)
    with pytest.raises(ValueError, match="replay-only"):
        baseline.evaluate(None, None, None, None, 0., mode=mode)
    engine._selection = Selection("intraday", .5, {})
    with pytest.raises(ValueError, match="replay-only"):
        engine.evaluate(None, None, None, None, 0., mode=mode)


def test_fold_integration_and_default_baseline():
    end = pd.Timestamp(NOW)
    frames = {}
    for tf, minutes in zip(BacktestEngine.required_timeframes, (1440, 240, 60, 30, 15, 5)):
        frames[tf] = pd.DataFrame(dict(timestamp=pd.date_range(end=end, periods=36, freq=f"{minutes}min"),
            open=1., high=1.01, low=.99, close=1., tick_volume=10, spread=10, real_volume=1))
    spec = SymbolSpec("EURUSD", "EURUSD", 5, .00001, .00001, 1, 100000, .01, 100, .01, 2, 12, 4)
    cfg = BacktestConfig(warmup_bars=26)
    assert cfg.selection == "baseline"
    report = compare(frames, get_instrument_definition("EURUSD"), spec, AppSettings(), cfg)
    assert len(report) == 4 and "eff40" not in report["holdout"]
    for fold in report.values():
        assert all(r["decisions"] == r["bars"] and r["trades"] == 0 for r in fold.values())
        assert fold["operational"]["paired_daily_r"]["interval"] is None
        assert fold["aligned"]["paired_daily_r"]["interval"] is None


def test_purge_overlapping_training_labels_and_age():
    rows = list(history())
    boundary = rows[60][1].decision_at
    rows[0] = ("a", replace(rows[0][1], outcome_at=boundary))
    assert not adjustments(rows, SCOPE, NOW)


def test_rejected_and_unfilled_shadow_moves_stay_out_of_realized_results():
    from fx_trading_platform.backtesting.selection_validation import summary
    from fx_trading_platform.signals.signal_engine import SignalDecision
    times = pd.date_range(NOW, periods=4, freq="5min")
    bars = pd.DataFrame(dict(timestamp=times, open=100., close=102.))
    signals = {times[i]: NS(decision=d, direction="BUY", strategy_name="smc", entry_price=100.,
                           evidence={"entry_atr": 2.})
               for i, d in enumerate((SignalDecision.REJECT, SignalDecision.BUY))}
    report, daily = summary(NS(metrics=NS(losing_trades=0), trades=[]), signals, bars)
    assert not daily and report["trades"] == 0 and report["expectancy_r"] is None
    assert report["shadow"] == {"REJECT": 1, "missed": 1}
    assert report["shadow_15m_bid_move_atr"]["missed"] == {"n": 1, "mean": 1.}


def test_history_changes_only_the_matching_setup():
    policy = Selection("aligned", .5, {})
    m = market()
    row = setup("smc")
    snap = NS(tick=NS(mid=100.), spread_price=.01)
    key = policy.key(row, m, snap, FUND, NOW)
    policy.weights[key] = -.05
    assert policy.choose([row], m, "BUY", snap, FUND, NOW)[0] == .75
    m.symbol = "XAUUSD"
    assert policy.choose([row], m, "BUY", snap, FUND, NOW)[0] == .8


def test_sell_reclaim_efficiency_and_breakout_distance():
    m = market()
    m.closed_candles["M5"] = pd.DataFrame([dict(open=100.6, high=100.7, low=99.9, close=100.)])
    m.timeframes["M5"].indicators.macd_hist = -.2
    snap = NS(tick=NS(bid=100., ask=100.05))
    assert entry_features(m, snap, "SELL", 100.5, 101., .5)
    h1 = m.timeframes["H1"]
    h1.structure.choch_bullish = False
    h1.price_action.bullish_breakout = True
    row = setup("donchian")
    policy = Selection("aligned", .5, {})
    for level, allowed in ((99.8, True), (98., False), (100.1, False)):
        row.evidence = {"broken_high": level}
        assert bool(policy.choose([row], m, "BUY", snap, FUND, NOW)[1]) == allowed
