"""Closed-candle setup rules. Execution and confirmation belong to SignalEngine."""

from __future__ import annotations

from abc import abstractmethod
from dataclasses import dataclass
from typing import ClassVar

import pandas as pd

from fx_trading_platform.strategies.base import BaseStrategy, StrategyResult
from fx_trading_platform.technical_analysis.indicators import heikin_ashi
from fx_trading_platform.technical_analysis.mtf_analyzer import MarketCondition, MTFAnalysisResult

TREND = ("BULLISH", "BEARISH", "STRONGLY_BULLISH", "STRONGLY_BEARISH")
RANGE = ("SIDEWAYS", "CONSOLIDATING")
BREAKOUT = (*TREND, *RANGE, "BREAKING_OUT")
REVERSAL = (*RANGE, "POTENTIAL_REVERSAL", "BREAKING_OUT")


@dataclass(frozen=True)
class Setup:
    side: int
    stop: float
    evidence: dict


class CandleStrategy(BaseStrategy):
    title: ClassVar[str]
    abbreviation: ClassVar[str]
    category: ClassVar[str]
    description: ClassVar[str]
    regimes: ClassVar[tuple[str, ...]]
    default_period: ClassVar[int] = 20
    timeframe: ClassVar[str] = "M15"

    def __init__(self, period: int | None = None) -> None:
        self.period = period if period is not None else self.default_period

    def evaluate(self, mtf: MTFAnalysisResult, current_price: float) -> StrategyResult:
        df = mtf.closed_candles.get(self.timeframe)
        if (
            df is None or len(df) < self.period + 4
            or mtf.overall_condition == MarketCondition.ABNORMAL_VOLATILITY
            or self.timeframe not in mtf.timeframes
            or mtf.timeframes[self.timeframe].condition.value not in self.regimes
        ):
            return self.no_signal(self.name, self.timeframe, "Insufficient candles or unsuitable regime")
        setup = self.detect(df, mtf)
        if setup is None or (current_price - setup.stop) * setup.side <= 0:
            return self.no_signal(self.name, self.timeframe, "Setup absent or invalidated")
        close = float(df.close.iloc[-1])
        return StrategyResult(
            self.name, "BUY" if setup.side == 1 else "SELL",
            (min(close, current_price), max(close, current_price)),
            setup.stop, setup.stop, None, None, self.timeframe, 0.74,
            evidence={**setup.evidence, "closed_bar": str(df.timestamp.iloc[-1]), "setup_engine": self.name,
                      "regime": mtf.timeframes[self.timeframe].condition.value, "period": self.period},
        )

    @abstractmethod
    def detect(self, df: pd.DataFrame, mtf: MTFAnalysisResult) -> Setup | None:
        """Return direction, price invalidation, and observed evidence."""


def bounds(df: pd.DataFrame) -> tuple[float, float]:
    return float(df.high.max()), float(df.low.min())


def breakout(bar: pd.Series, high: float, low: float) -> Setup | None:
    if bar.close > high:
        return Setup(1, float(bar.low), {"broken_high": high})
    if bar.close < low:
        return Setup(-1, float(bar.high), {"broken_low": low})
    return None


def rejection(bar: pd.Series, high: float, low: float) -> Setup | None:
    if bar.low < low < bar.close and bar.close > bar.open:
        return Setup(1, float(bar.low), {"reclaimed_low": low})
    if bar.high > high > bar.close and bar.close < bar.open:
        return Setup(-1, float(bar.high), {"reclaimed_high": high})
    return None


class ICT(CandleStrategy):
    name, title, abbreviation = "ict", "Inner Circle Trader", "ICT"
    category, regimes = "Reversal", (*REVERSAL, *TREND)
    description = "Liquidity sweep followed by displacement and a three-candle fair value gap."

    def detect(self, df, mtf):
        high, low = bounds(df.iloc[-self.period-3:-3])
        sweep, impulse, last = (df.iloc[i] for i in (-3, -2, -1))
        setup = rejection(sweep, high, low)
        if setup is None:
            return None
        typical = float((df.high - df.low).iloc[-self.period-3:-3].median())
        gap = last.low - sweep.high if setup.side == 1 else sweep.low - last.high
        if gap > 0 and setup.side * (impulse.close - impulse.open) > typical:
            return Setup(setup.side, setup.stop, {**setup.evidence, "fair_value_gap": float(gap)})
        return None


class TrendPullback(CandleStrategy):
    name, title, abbreviation = "trendpull", "Trend Pullback", "Trendpull"
    category, regimes = "Continuation", TREND
    description = "Trending EMA alignment, a pullback to the fast EMA, and a rejection close."

    def detect(self, df, mtf):
        fast = df.close.ewm(span=self.period, adjust=False).mean().iloc[-1]
        slow = df.close.ewm(span=self.period * 2, adjust=False).mean().iloc[-1]
        return rejection(df.iloc[-1], fast if fast < slow else float("inf"),
                         fast if fast > slow else float("-inf"))


class EMACrossover(CandleStrategy):
    name, title, abbreviation = "emacross", "EMA Crossover", "EMAcross"
    category, regimes = "Continuation", (*TREND, "BREAKING_OUT")
    description = "Fresh crossover of fast and slow EMAs on a closed candle."

    def detect(self, df, mtf):
        fast = df.close.ewm(span=max(2, self.period // 2), adjust=False).mean()
        slow = df.close.ewm(span=self.period, adjust=False).mean()
        prev, last = (fast - slow).iloc[-2:]
        high, low = bounds(df.iloc[-3:])
        if prev <= 0 < last:
            return Setup(1, low, {"ema_difference": float(last)})
        if prev >= 0 > last:
            return Setup(-1, high, {"ema_difference": float(last)})
        return None


class SetAndForget(CandleStrategy):
    name, title, abbreviation = "setforget", "Set and Forget", "Setforget"
    category, regimes = "Continuation", TREND
    timeframe = "M30"
    description = "H1-aligned rejection of a prior M30 range extreme, with candle-defined risk."

    def detect(self, df, mtf):
        setup = rejection(df.iloc[-1], *bounds(df.iloc[-self.period-1:-1]))
        h1 = mtf.timeframes.get("H1")
        if setup and h1 and h1.indicators.trend_direction == ("BULLISH" if setup.side == 1 else "BEARISH"):
            return setup
        return None


class FailedBreakout(CandleStrategy):
    name, title, abbreviation = "failbreak", "Failed Breakout", "Failbreak"
    category, regimes = "Reversal", REVERSAL
    description = "A close outside a prior range followed by a close back inside it."

    def detect(self, df, mtf):
        high, low = bounds(df.iloc[-self.period-2:-2])
        prior, bar = df.iloc[-2], df.iloc[-1]
        if low < bar.close < high:
            if prior.close > high and bar.close < bar.open:
                return Setup(-1, max(float(prior.high), float(bar.high)), {"failed_high": high})
            if prior.close < low and bar.close > bar.open:
                return Setup(1, min(float(prior.low), float(bar.low)), {"failed_low": low})
        return None


class Donchian(CandleStrategy):
    name, title, abbreviation = "donchian", "Donchian Channel", "Donchian"
    category, regimes = "Breakout", BREAKOUT
    description = "Close beyond the highest high or lowest low of the preceding channel."

    def detect(self, df, mtf):
        return breakout(df.iloc[-1], *bounds(df.iloc[-self.period-1:-1]))


class Retest(CandleStrategy):
    name, title, abbreviation = "retest", "Retest", "Retest"
    category, regimes = "Continuation", (*TREND, "BREAKING_OUT")
    description = "A closed breakout followed by a directional rejection of the broken level."

    def detect(self, df, mtf):
        high, low = bounds(df.iloc[-self.period-2:-2])
        prior = breakout(df.iloc[-2], high, low)
        if prior is None:
            return None
        if prior.side == 1:
            return rejection(df.iloc[-1], float("inf"), high)
        return rejection(df.iloc[-1], low, float("-inf"))


class Squeeze(CandleStrategy):
    name, title, abbreviation = "squeeze", "Volatility Squeeze", "Squeeze"
    category, regimes = "Breakout", BREAKOUT
    description = "Bollinger envelope inside a Keltner channel followed by a band breakout."

    def detect(self, df, mtf):
        prior = df.iloc[-self.period-1:-1]
        center = float(prior.close.mean())
        width = 2 * float(prior.close.std(ddof=0))
        tr = pd.concat([df.high - df.low, (df.high - df.close.shift()).abs(),
                        (df.low - df.close.shift()).abs()], axis=1).max(axis=1)
        keltner_center = df.close.ewm(span=self.period, adjust=False).mean().iloc[-2]
        keltner_width = 1.5 * tr.iloc[-self.period-1:-1].mean()
        if abs(center - keltner_center) + width < keltner_width:
            return breakout(df.iloc[-1], center + width, center - width)
        return None


class NR7(CandleStrategy):
    name, title, abbreviation = "nr7", "Narrow Range 7", "NR7"
    category, regimes = "Breakout", BREAKOUT
    default_period = 7
    description = "Break of a candle whose range was strictly narrower than the preceding six."

    def detect(self, df, mtf):
        prior = df.iloc[-self.period-1:-1]
        ranges = prior.high - prior.low
        if ranges.iloc[-1] < ranges.iloc[:-1].min():
            return breakout(df.iloc[-1], float(prior.high.iloc[-1]), float(prior.low.iloc[-1]))
        return None


class RSI2(CandleStrategy):
    name, title, abbreviation = "rsi2", "RSI 2", "RSI2"
    category, regimes = "Mean reversion", (*TREND, *RANGE)
    default_period = 2
    description = "RSI recovery above 10 or reversal below 90 in the broader trend direction."

    def detect(self, df, mtf):
        delta = df.close.diff()
        gains = delta.clip(lower=0).ewm(alpha=1/self.period, adjust=False).mean()
        losses = (-delta.clip(upper=0)).ewm(alpha=1/self.period, adjust=False).mean()
        prev, last = (100 * gains / (gains + losses)).iloc[-2:]
        high, low = bounds(df.iloc[-2:])
        if (mtf.intraday_selection or mtf.htf_bias == "BULLISH") and prev <= 10 < last:
            return Setup(1, low, {"rsi": float(last), "previous_rsi": float(prev)})
        if (mtf.intraday_selection or mtf.htf_bias == "BEARISH") and prev >= 90 > last:
            return Setup(-1, high, {"rsi": float(last), "previous_rsi": float(prev)})
        return None


class BBReversion(CandleStrategy):
    name, title, abbreviation = "bbrevert", "Bollinger Band Reversion", "BBRevert"
    category, regimes = "Mean reversion", (*RANGE, "POTENTIAL_REVERSAL")
    description = "Directional rejection back inside a prior two-standard-deviation envelope."

    def detect(self, df, mtf):
        prior = df.close.iloc[-self.period-1:-1]
        center, width = float(prior.mean()), 2 * float(prior.std(ddof=0))
        bar = df.iloc[-1]
        high, low = center + width, center - width
        return rejection(bar, high, low) if low < bar.close < high else None


class SessionBreakout(CandleStrategy):
    name, title, abbreviation = "sessionbreak", "Session Breakout", "Sessionbreak"
    category, regimes = "Breakout", BREAKOUT
    default_period = 4
    description = "First close outside the opening M15 range after 07:00 UTC, before 12:00 UTC."

    def detect(self, df, mtf):
        times = pd.to_datetime(df.timestamp, utc=True)
        start = times.iloc[-1].normalize() + pd.Timedelta(hours=7)
        end = start + pd.Timedelta(minutes=15 * self.period)
        if not end <= times.iloc[-1] < start + pd.Timedelta(hours=5):
            return None
        opening = df[(times >= start) & (times < end)]
        if len(opening) != self.period or times.loc[opening.index].tolist() != list(
            pd.date_range(start, periods=self.period, freq="15min")
        ):
            return None
        high, low = bounds(opening)
        prior_mask = (times >= end) & (times < times.iloc[-1])
        if times[prior_mask].tolist() != list(pd.date_range(end, times.iloc[-1], freq="15min", inclusive="left")):
            return None
        prior = df[prior_mask]
        if ((prior.close > high) | (prior.close < low)).any():
            return None
        return breakout(df.iloc[-1], high, low)


class HAStochastic(CandleStrategy):
    name, title, abbreviation = "hastoch", "Heikin-Ashi and Stochastic", "HAStoch"
    category, regimes = "Reversal", (*REVERSAL, *TREND)
    default_period = 14
    description = "Heikin-Ashi color reversal with a stochastic crossover out of an extreme."

    def detect(self, df, mtf):
        candles = heikin_ashi(df).iloc[-2:]
        prior_body, last_body = candles.close - candles.open
        low, high = df.low.rolling(self.period).min(), df.high.rolling(self.period).max()
        k = 100 * (df.close - low) / (high - low)
        d = k.rolling(3).mean()
        prev, last = (k - d).iloc[-2:]
        if prior_body < 0 < last_body and prev <= 0 < last and k.iloc[-2] <= 20:
            return Setup(1, float(df.low.iloc[-2:].min()), {"stochastic_k": float(k.iloc[-1])})
        if prior_body > 0 > last_body and prev >= 0 > last and k.iloc[-2] >= 80:
            return Setup(-1, float(df.high.iloc[-2:].max()), {"stochastic_k": float(k.iloc[-1])})
        return None


ADDITIONAL_STRATEGIES = (
    ICT, TrendPullback, EMACrossover, SetAndForget, FailedBreakout, Donchian, Retest,
    Squeeze, NR7, RSI2, BBReversion, SessionBreakout, HAStochastic,
)
