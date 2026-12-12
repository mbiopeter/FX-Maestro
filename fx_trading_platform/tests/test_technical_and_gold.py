"""Unit tests for indicators, price action, market structure, liquidity, zones, SMC, MTF, and Gold analysis."""

from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

from fx_trading_platform.gold_analysis import GoldAnalysisEngine
from fx_trading_platform.technical_analysis import (
    MarketCondition,
    MultiTimeframeAnalyzer,
    analyze_liquidity,
    analyze_market_structure,
    analyze_smc,
    analyze_supply_demand,
    compute_indicators,
    detect_price_action,
)
from fx_trading_platform.tests.mock_mt5 import generate_synthetic_ohlcv


def _make_df(bars: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(bars)
    df["timestamp"] = pd.to_datetime(df["time"], unit="s", utc=True)
    return df


def test_indicators_and_trend_direction():
    bull_bars = generate_synthetic_ohlcv("EURUSDm", "H1", count=260, start_price=1.0500, drift=0.0005, volatility=0.0006, seed=7)
    df = _make_df(bull_bars)
    snap = compute_indicators(df)
    assert snap.ema_20 > snap.ema_50 > snap.ema_200
    assert snap.trend_direction == "BULLISH"
    assert snap.trend_strength > 0.5
    assert 0.0 <= snap.rsi_14 <= 100.0
    assert snap.atr_14 > 0


def test_price_action_engulfing_and_pin_bar():
    rows = [
        {"open": 1.1020, "high": 1.1025, "low": 1.1000, "close": 1.1005},
        {"open": 1.1015, "high": 1.1020, "low": 1.0998, "close": 1.1002},
        {"open": 1.1010, "high": 1.1015, "low": 1.0995, "close": 1.1000},
        {"open": 1.1010, "high": 1.1012, "low": 1.0998, "close": 1.1000},  # small bearish
        {"open": 1.0999, "high": 1.1025, "low": 1.0997, "close": 1.1022},  # bullish engulfing
    ]
    df = pd.DataFrame(rows)
    pa = detect_price_action(df, atr=0.0015)
    assert pa.bullish_engulfing is True
    assert pa.bias == "BULLISH"

    pin_rows = rows[:-1] + [
        {"open": 1.1015, "high": 1.1020, "low": 1.0950, "close": 1.1018},  # long lower wick
    ]
    pa_pin = detect_price_action(pd.DataFrame(pin_rows), atr=0.0015)
    assert pa_pin.bullish_pin_bar is True


def test_market_structure_liquidity_zones_smc():
    bars = generate_synthetic_ohlcv("XAUUSDm", "H1", count=180, start_price=2600.0, drift=0.45, volatility=1.5, seed=11)
    df = _make_df(bars)
    ind = compute_indicators(df)
    ms = analyze_market_structure(df, left=3, right=3)
    assert len(ms.swings) >= 4
    liq = analyze_liquidity(df, ms.swings, atr=ind.atr_14)
    assert isinstance(liq.bsl_levels, list)
    sd = analyze_supply_demand(df, atr=ind.atr_14)
    assert isinstance(sd.demand_zones, list)
    smc = analyze_smc(df, ms, atr=ind.atr_14)
    assert smc.price_zone in ("DISCOUNT", "PREMIUM", "EQUILIBRIUM")


def test_mtf_analyzer_and_gold_engine():
    analyzer = MultiTimeframeAnalyzer()
    data_by_tf = {}
    for idx, tf in enumerate(("D1", "H4", "H1", "M30", "M15", "M5", "M1")):
        bars = generate_synthetic_ohlcv("XAUUSDm", tf, count=220, start_price=2620.0, drift=0.35, volatility=1.4, seed=20 + idx)
        data_by_tf[tf] = _make_df(bars)

    mtf = analyzer.analyze_all("XAUUSD", data_by_tf)
    assert len(mtf.timeframes) == 7
    assert mtf.overall_condition in MarketCondition

    gold_engine = GoldAnalysisEngine(max_spread_dollars=0.55)
    # Without news coverage, macro_bias must be UNAVAILABLE (never assumed NEUTRAL)
    report_no_news = gold_engine.analyze(
        mtf=mtf,
        spread_dollars=0.20,
        usd_strength_score=-0.4,
        has_news_coverage=False,
        now_utc=datetime(2026, 12, 8, 13, 30, tzinfo=timezone.utc),
    )
    assert report_no_news.session_name == "LONDON_NY_OVERLAP"
    assert report_no_news.session_tradable is True
    assert report_no_news.spread_acceptable is True
    assert report_no_news.macro_bias == "UNAVAILABLE"

    report_with_news = gold_engine.analyze(
        mtf=mtf,
        spread_dollars=0.20,
        usd_strength_score=-0.4,
        news_items=[{"title": "Fed signals rate cut as Treasury yields fall", "sentiment": "BULLISH"}],
        fundamental_gold_bias=0.4,
        has_news_coverage=True,
        now_utc=datetime(2026, 12, 8, 23, 30, tzinfo=timezone.utc),
    )
    assert report_with_news.session_name == "ROLLOVER"
    assert report_with_news.session_tradable is False
    assert report_with_news.macro_bias == "BULLISH"


def test_completed_frame_cache_detects_corrections():
    bars = generate_synthetic_ohlcv("EURUSDm", "H1", count=120, start_price=1.05,
                                    drift=.0005, volatility=.0006, seed=7)
    df = _make_df(bars)
    analyzer = MultiTimeframeAnalyzer()

    def analyze():
        return analyzer.analyze_all("EURUSD", {"H1": df}).timeframes["H1"]

    original = analyze()
    assert analyze() is original
    df.loc[0, "close"] += .0001
    assert analyze() is not original
