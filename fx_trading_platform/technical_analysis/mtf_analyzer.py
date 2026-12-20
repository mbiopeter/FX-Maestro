"""Standardized Multi-Timeframe Analysis framework across D1, H4, H1, M30, M15, M5, and M1."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
from enum import Enum

import pandas as pd

from fx_trading_platform.pipeline import timed
from fx_trading_platform.technical_analysis.indicators import IndicatorSnapshot, compute_indicators, heikin_ashi
from fx_trading_platform.technical_analysis.liquidity import LiquidityAnalysis, analyze_liquidity
from fx_trading_platform.technical_analysis.market_structure import MarketStructureAnalysis, analyze_market_structure
from fx_trading_platform.technical_analysis.price_action import PriceActionSignals, detect_price_action
from fx_trading_platform.technical_analysis.smc import SMCAnalysis, analyze_smc
from fx_trading_platform.technical_analysis.supply_demand import SupplyDemandAnalysis, analyze_supply_demand

TIMEFRAME_HIERARCHY: tuple[str, ...] = ("W1", "D1", "H4", "H1", "M30", "M15", "M5", "M1")


class MarketCondition(str, Enum):
    STRONGLY_BULLISH = "STRONGLY_BULLISH"
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"
    STRONGLY_BEARISH = "STRONGLY_BEARISH"
    SIDEWAYS = "SIDEWAYS"
    CONSOLIDATING = "CONSOLIDATING"
    BREAKING_OUT = "BREAKING_OUT"
    POTENTIAL_REVERSAL = "POTENTIAL_REVERSAL"
    ABNORMAL_VOLATILITY = "ABNORMAL_VOLATILITY"


@dataclass(frozen=True)
class TimeframeAnalysis:
    timeframe: str
    bars_count: int
    last_bar_time: str
    indicators: IndicatorSnapshot
    price_action: PriceActionSignals
    structure: MarketStructureAnalysis
    liquidity: LiquidityAnalysis
    supply_demand: SupplyDemandAnalysis
    smc: SMCAnalysis
    condition: MarketCondition
    ha_candles: tuple[tuple[float, float, float, float], ...] = ()  # open, high, low, close


@dataclass(frozen=True)
class MTFAnalysisResult:
    symbol: str
    timeframes: dict[str, TimeframeAnalysis]
    htf_bias: str               # BULLISH, BEARISH, NEUTRAL (from D1/H4)
    primary_bias: str           # BULLISH, BEARISH, NEUTRAL (from H1/M30/M15)
    entry_bias: str             # BULLISH, BEARISH, NEUTRAL (from M5/M1)
    htf_alignment_score: float  # 0.0 to 1.0
    overall_condition: MarketCondition
    countertrend_warning: bool
    closed_candles: dict[str, pd.DataFrame] = field(default_factory=dict, repr=False, compare=False)

    @property
    def daily_bias(self) -> str:
        """Derive directional bias from the closed D1 analysis alone."""
        return MultiTimeframeAnalyzer._combine_bias([self.timeframes.get("D1")], weights=[1.0])


class MultiTimeframeAnalyzer:
    """Evaluates D1..M1 consistently using closed-candle OHLCV data."""

    def __init__(self):
        self._completed = OrderedDict()

    @timed("indicator_miss")
    def analyze_timeframe(self, timeframe: str, df: pd.DataFrame) -> TimeframeAnalysis:
        if df.empty or len(df) < 20:
            raise ValueError(f"Insufficient closed candles for {timeframe}: got {len(df)}")

        ind = compute_indicators(df)
        pa = detect_price_action(df, atr=ind.atr_14)
        ms = analyze_market_structure(df)
        liq = analyze_liquidity(df, ms.swings, atr=ind.atr_14)
        sd = analyze_supply_demand(df, atr=ind.atr_14)
        smc = analyze_smc(df, ms, atr=ind.atr_14)
        condition = self._classify_condition(ind, pa, ms)

        last_ts = str(df.iloc[-1]["timestamp"]) if "timestamp" in df.columns else ""
        return TimeframeAnalysis(
            timeframe=timeframe.upper(),
            bars_count=len(df),
            last_bar_time=last_ts,
            indicators=ind,
            price_action=pa,
            structure=ms,
            liquidity=liq,
            supply_demand=sd,
            smc=smc,
            condition=condition,
            ha_candles=tuple(heikin_ashi(df.iloc[-60:]).tail(5).itertuples(index=False, name=None))
            if timeframe.upper() == "M5" else (),
        )

    @timed("mtf")
    def analyze_all(self, symbol: str, data_by_tf: dict[str, pd.DataFrame], *, checkpoint=None) -> MTFAnalysisResult:
        """Analyze all available timeframes in the D1 -> M1 hierarchy."""
        results: dict[str, TimeframeAnalysis] = {}
        for tf in TIMEFRAME_HIERARCHY:
            df = data_by_tf.get(tf)
            if df is not None and len(df) >= 20:
                key = (symbol, tf)
                cached = self._completed.get(key)
                if cached is None or not cached[0].equals(df):
                    if checkpoint is not None:
                        checkpoint()
                    cached = (df.copy(), self.analyze_timeframe(tf, df))
                    self._completed[key] = cached
                self._completed.move_to_end(key)
                if len(self._completed) > 4096:
                    self._completed.popitem(last=False)
                results[tf] = cached[1]

        return self.combine(symbol, results, data_by_tf)

    def combine(
        self, symbol: str, results: dict[str, TimeframeAnalysis], data_by_tf: dict[str, pd.DataFrame],
    ) -> MTFAnalysisResult:
        """Combine per-timeframe analyses into a single instrument assessment."""
        if not results:
            raise ValueError(f"No valid timeframe data provided for {symbol}")

        htf_bias = self._combine_bias([results.get("D1"), results.get("H4")], weights=[0.55, 0.45])
        primary_bias = self._combine_bias([results.get("H1"), results.get("M30"), results.get("M15")], weights=[0.45, 0.30, 0.25])
        entry_bias = self._combine_bias([results.get("M5"), results.get("M1")], weights=[0.6, 0.4])

        # Alignment score measures agreement across D1/H4/H1/M30/M15
        alignment_tfs = [results.get(tf) for tf in ("D1", "H4", "H1", "M30", "M15") if results.get(tf) is not None]
        if htf_bias in ("BULLISH", "BEARISH") and alignment_tfs:
            aligned_weight = sum(1.0 for r in alignment_tfs if r.indicators.trend_direction == htf_bias)
            htf_alignment_score = aligned_weight / len(alignment_tfs)
        elif primary_bias in ("BULLISH", "BEARISH") and alignment_tfs:
            aligned_weight = sum(0.7 for r in alignment_tfs if r.indicators.trend_direction == primary_bias)
            htf_alignment_score = min(0.75, aligned_weight / len(alignment_tfs))
        else:
            htf_alignment_score = 0.25

        overall_condition = (
            results["H1"].condition
            if "H1" in results
            else next(iter(results.values())).condition
        )
        countertrend_warning = (
            htf_bias in ("BULLISH", "BEARISH")
            and primary_bias in ("BULLISH", "BEARISH")
            and htf_bias != primary_bias
        )

        return MTFAnalysisResult(
            symbol=symbol,
            timeframes=results,
            htf_bias=htf_bias,
            primary_bias=primary_bias,
            entry_bias=entry_bias,
            htf_alignment_score=round(htf_alignment_score, 3),
            overall_condition=overall_condition,
            countertrend_warning=countertrend_warning,
            closed_candles=data_by_tf,
        )

    @staticmethod
    def _classify_condition(
        ind: IndicatorSnapshot,
        pa: PriceActionSignals,
        ms: MarketStructureAnalysis,
    ) -> MarketCondition:
        if ind.atr_ratio >= 2.2:
            return MarketCondition.ABNORMAL_VOLATILITY
        if pa.bullish_breakout or pa.bearish_breakout:
            return MarketCondition.BREAKING_OUT
        if ms.choch_bullish or ms.choch_bearish:
            return MarketCondition.POTENTIAL_REVERSAL
        if ind.trend_direction == "BULLISH":
            if ind.trend_strength >= 0.72 and ms.trend == "BULLISH":
                return MarketCondition.STRONGLY_BULLISH
            return MarketCondition.BULLISH
        if ind.trend_direction == "BEARISH":
            if ind.trend_strength >= 0.72 and ms.trend == "BEARISH":
                return MarketCondition.STRONGLY_BEARISH
            return MarketCondition.BEARISH
        if ind.bb_width_pct < 0.8 and ind.adx_14 < 18.0:
            return MarketCondition.CONSOLIDATING
        return MarketCondition.SIDEWAYS

    @staticmethod
    def _combine_bias(items: list[TimeframeAnalysis | None], weights: list[float]) -> str:
        score = 0.0
        total_w = 0.0
        for item, w in zip(items, weights):
            if item is None:
                continue
            total_w += w
            val = 0.0
            if item.indicators.trend_direction == "BULLISH":
                val += 0.65 * item.indicators.trend_strength
            elif item.indicators.trend_direction == "BEARISH":
                val -= 0.65 * item.indicators.trend_strength
            if item.structure.trend == "BULLISH":
                val += 0.35
            elif item.structure.trend == "BEARISH":
                val -= 0.35
            score += val * w

        if total_w == 0:
            return "NEUTRAL"
        norm = score / total_w
        if norm >= 0.18:
            return "BULLISH"
        if norm <= -0.18:
            return "BEARISH"
        return "NEUTRAL"
