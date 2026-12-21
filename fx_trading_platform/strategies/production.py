"""Nine independent rule sets evaluated against the same closed market data."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np

from fx_trading_platform.config.strategy_rules import StrategyRules
from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS
from fx_trading_platform.strategies.base import BaseStrategy, StrategyResult
from fx_trading_platform.strategies.market import (
    StrategyContext, atr, closed_frame, confirmation, ema, extremes, momentum_scores, pivots, rsi,
)


class RuleStrategy(BaseStrategy):
    def __init__(self, rules: StrategyRules | None = None, *, rejection_counts=None):
        self.rules = rules or StrategyRules()
        self.rejection_counts = rejection_counts

    def reject(self, side, reason):
        if self.rejection_counts is not None:
            direction = "BUY" if side > 0 else "SELL"
            self.rejection_counts[f"{self.name}/{direction}/{reason}"] += 1
        return None

    def evaluate(self, mtf, current_price, context=None):
        context = context or StrategyContext(datetime.now(timezone.utc))
        results = [
            result for side in (1, -1)
            if (result := self.setup(mtf, current_price, side, context)) is not None
        ]
        return results[0] if len(results) == 1 else self.no_signal(self.name)

    def result(self, side, timeframe, frame, price, invalidation, volatility, target, *,
               atr_source_frame=None, atr_source_offset=None,
               confirmation_frame=None, confirmation_tf=None, key=None, conviction=.88, **evidence):
        confirmation_frame = frame if confirmation_frame is None else confirmation_frame
        confirmation_tf = confirmation_tf or timeframe
        bar = confirmation_frame.timestamp.iloc[-1]
        closed_at = bar + timedelta(seconds=TIMEFRAME_SECONDS[confirmation_tf])
        stop = invalidation - side * volatility * self.rules.stop_buffer_atr
        if min(price, stop, target, volatility) <= 0 or side * (price - invalidation) <= 0 or side * (target - price) <= 0:
            return self.reject(side, "invalid_bracket")
        return StrategyResult(
            self.name, "BUY" if side > 0 else "SELL", None, float(invalidation), float(stop),
            float(target), evidence.pop("second_target", None), timeframe, conviction,
            evidence={
                "native_setup": True, "setup_key": str(key if key is not None else frame.timestamp.iloc[-1]),
                "confirmed_at": closed_at.isoformat(), "confirmation_tf": confirmation_tf,
                "entry_atr": float(volatility),
                "entry_atr_timeframe": timeframe,
                "entry_atr_source_timestamp": (
                    atr_source_frame.timestamp.iloc[-1-atr_source_offset].isoformat()
                    if atr_source_frame is not None and atr_source_offset is not None
                    and len(atr_source_frame) > atr_source_offset else None
                ),
                "entry_atr_closed_candle_offset": atr_source_offset,
                **evidence,
            },
        )

    def frame(self, mtf, tf, context, minimum=25):
        return closed_frame(mtf, tf, context.as_of, minimum)

    def trend(self, mtf, tf, side):
        item = mtf.timeframes.get(tf)
        return bool(item and item.structure.trend == ("BULLISH" if side > 0 else "BEARISH"))


class OpeningRange(RuleStrategy):
    name, title, category = "opening_range", "London and New York Opening Range Breakout", "Scalping and intraday"
    description = "DST-aware opening range, confirmed breakout, retest and second break."
    def openings(self, now):
        for session, zone, hour in (
            ("London", "Europe/London", self.rules.london_open_hour),
            ("New York", "America/New_York", self.rules.new_york_open_hour),
        ):
            local = now.astimezone(ZoneInfo(zone))
            if local.weekday() < 5:
                start = local.replace(hour=hour, minute=0, second=0, microsecond=0)
                yield session, start.astimezone(timezone.utc)

    def setup(self, mtf, price, side, ctx):
        m5, m1 = (self.frame(mtf, tf, ctx) for tf in ("M5", "M1"))
        h1 = self.frame(mtf, "H1", ctx)
        m15 = self.frame(mtf, "M15", ctx)
        if any(frame is None for frame in (m5, h1, m15)):
            return None
        for session, start in self.openings(ctx.as_of):
            end = start + timedelta(minutes=15)
            if not end < ctx.as_of <= start + timedelta(minutes=self.rules.opening_window_minutes):
                continue
            opening = m15.loc[m15.timestamp == start]
            if opening.empty:
                continue
            top, bottom = float(opening.high.iloc[0]), float(opening.low.iloc[0])
            span = top - bottom
            atr_frame = m5.loc[m5.timestamp < start]
            vol = atr(atr_frame).iloc[-1] if len(atr_frame) >= 15 else 0
            if not 0 < span <= self.rules.opening_max_atr * vol:
                continue
            boundary = top if side > 0 else bottom
            after = m5.loc[m5.timestamp >= end]
            crossed = after.loc[side * (after.close - boundary) > .05 * vol]
            if crossed.empty:
                continue
            breakout = crossed.iloc[0]
            if side * (breakout.close - breakout.open) < self.rules.displacement_atr * vol:
                continue
            if breakout.high - breakout.low < self.rules.opening_min_expansion * vol:
                continue
            if side * (rsi(m5.close).iloc[-1] - 50) <= 2:
                continue
            post = after.loc[after.timestamp > breakout.timestamp]
            if len(post) < 2 or (side * (post.close - boundary) < -.15 * vol).any():
                continue
            pull = post.iloc[:-1]
            edge = extremes(pull, side)[1]
            visits = side * (edge - boundary) <= .20 * vol
            if not visits.any() or (visits & ~visits.shift(fill_value=False)).sum() > 1:
                continue
            entry, tf = (m5, "M5") if confirmation(m5, side) else (m1, "M1")
            if entry is None or not confirmation(entry, side) or entry.timestamp.iloc[-1] < pull.timestamp.iloc[-1] + timedelta(minutes=5):
                continue
            if not 0 < side * (price - boundary) <= .85 * span:
                continue
            stop = float(edge.loc[visits].min() if side > 0 else edge.loc[visits].max())
            target = boundary + side * span
            previous_ranges = {}
            for offset in (0, 1, 2, 3):
                for previous_name, opened in self.openings(start - timedelta(days=offset)):
                    closed = opened + timedelta(hours=9)
                    if closed > start or previous_name in previous_ranges:
                        continue
                    previous = h1[(h1.timestamp >= opened) & (h1.timestamp + timedelta(hours=1) <= closed)]
                    if len(previous) >= 5:
                        previous_ranges[previous_name] = (float(previous.low.min()), float(previous.high.max()))
            for lower, upper in previous_ranges.values():
                previous_level = upper if side > 0 else lower
                if 0 < side * (previous_level - price) < side * (target - price):
                    target = previous_level
            return self.result(side, "M5", m5, price, stop, vol, target, atr_source_frame=atr_frame,
                               atr_source_offset=0, confirmation_frame=entry,
                               confirmation_tf=tf, key=f"{session}/{start.isoformat()}", session=session,
                               range_high=top, range_low=bottom, reclaim=boundary, previous_session_ranges=previous_ranges)
        return None


class MeanReversion(RuleStrategy):
    name, title, category = "mean_reversion", "Bollinger Band Mean Reversion", "Scalping and intraday"
    description = "Established horizontal boundary, Bollinger excursion, RSI extreme and re-entry."

    def setup(self, mtf, price, side, ctx):
        h1, m15, m5 = (self.frame(mtf, tf, ctx) for tf in ("H1", "M15", "M5"))
        if any(frame is None for frame in (h1, m15, m5)):
            return self.reject(side, "history")
        if not confirmation(m5, side):
            return self.reject(side, "confirmation")
        reference = mtf.timeframes.get("H1")
        if reference is None or reference.indicators.adx_14 >= self.rules.range_adx:
            return self.reject(side, "range_adx")
        vol = atr(m15).iloc[-3]
        if not vol > 0 or atr(m15).iloc[-1] > self.rules.range_max_atr_ratio * atr(m15).iloc[-30:].median():
            return self.reject(side, "volatility")
        peaks, troughs = pivots(h1.tail(self.rules.swing_lookback).iloc[:-1], self.rules.pivot_width)
        if min(len(peaks), len(troughs)) < 2:
            return self.reject(side, "pivots")
        if max(abs(peaks[-1][1] - peaks[-2][1]), abs(troughs[-1][1] - troughs[-2][1])) > atr(h1).iloc[-2] * .6:
            return self.reject(side, "unstable_boundaries")
        top = (peaks[-1][1] + peaks[-2][1]) / 2
        bottom = (troughs[-1][1] + troughs[-2][1]) / 2
        if not bottom < h1.close.iloc[-1] < top or top - bottom < 2 * vol:
            return self.reject(side, "range_geometry")
        mean = m15.close.rolling(20).mean()
        band = mean - side * 2 * m15.close.rolling(20).std(ddof=0)
        extreme = extremes(m15, side)[1].iloc[-2]
        boundary = bottom if side > 0 else top
        if abs(extreme - boundary) > .6 * vol:
            return self.reject(side, "boundary")
        if (self.name == "mean_reversion" and side * (extreme - band.iloc[-2]) >= 0):
            return self.reject(side, "band_excursion")
        if side * (rsi(m15.close).iloc[-2] - 50) > self.rules.range_rsi - 50:
            return self.reject(side, "rsi_extreme")
        if self.name == "rsi_reversion":
            if side * (rsi(m15.close).iloc[-1] - 50) <= self.rules.range_rsi - 50:
                return self.reject(side, "rsi_recovery")
        elif side * (m15.close.iloc[-1] - band.iloc[-1]) <= 0:
            return self.reject(side, "band_reentry")
        if side * (m15.close.iloc[-1] - m15.open.iloc[-1]) <= 0:
            return self.reject(side, "candle")
        stop = min((boundary, extreme), key=lambda p: side * p)
        return self.result(side, "M15", m15, price, stop, vol, (top + bottom) / 2,
                           atr_source_frame=m15, atr_source_offset=2,
                           confirmation_frame=m5, confirmation_tf="M5", key=m15.timestamp.iloc[-2],
                           second_target=float(top if side > 0 else bottom), range_adx=reference.indicators.adx_14)


class RSIReversion(MeanReversion):
    name, title = "rsi_reversion", "RSI Mean Reversion"
    description = "Recovery through the RSI threshold at a tested range boundary with M5 confirmation."


class FibonacciTrend(RuleStrategy):
    name, title, category = "fibonacci_trend", "Momentum Pullback Continuation", "Intraday and swing"
    description = "Established trend, confirmed impulse retracement, confluence and renewed momentum."

    def setup(self, mtf, price, side, ctx):
        for tf, entry_tf, corroboration in (("H4", "M15", "H1"), ("H1", "M5", "M30"), ("M30", "M5", "M15")):
            frame = self.frame(mtf, tf, ctx, max(self.rules.trend_emas))
            entry = self.frame(mtf, entry_tf, ctx)
            reference = mtf.timeframes.get(tf)
            if frame is None or entry is None or reference is None or not (
                self.trend(mtf, tf, side) and confirmation(entry, side)
                and reference.indicators.adx_14 >= self.rules.trend_min_adx
            ):
                continue
            corroborating = mtf.timeframes.get(corroboration)
            if corroborating and side * corroborating.indicators.macd_hist < -.2 * corroborating.indicators.atr_14:
                continue
            averages = [ema(frame.close, n).iloc[-1] for n in self.rules.trend_emas]
            if not min(side * (averages[0] - averages[1]), side * (averages[1] - averages[2])) > 0:
                continue
            frame = frame.tail(self.rules.swing_lookback)
            peaks, troughs = pivots(frame, self.rules.pivot_width)
            tops, bases = (peaks, troughs) if side > 0 else (troughs, peaks)
            if len(tops) < 2 or len(bases) < 2:
                continue
            end, extreme = tops[-1]
            origins = [(i, value) for i, value in bases if i < end]
            if not origins:
                continue
            _, origin = origins[-1]
            impulse = side * (extreme - origin)
            vol = atr(frame).iloc[-2]
            if impulse < 1.5 * vol:
                continue
            correction = frame.iloc[end + 1:]
            stop = float(correction.low.min() if side > 0 else correction.high.max())
            depth = side * (extreme - stop) / impulse
            if not self.rules.fibonacci_zone[0] <= depth <= self.rules.fibonacci_zone[1]:
                continue
            if min(abs(stop - level) for level in (*averages[:2], tops[-2][1])) > .55 * vol:
                continue
            closes = correction.close
            if len(closes) < 3 or side * (closes.iloc[-1] - closes.iloc[-2]) <= 0:
                continue
            if side * (entry.close.iloc[-1] - ema(entry.close, 9).iloc[-1]) <= 0:
                continue
            if side * (extreme - price) <= .2 * vol:
                continue
            return self.result(side, tf, frame, price, stop, vol, extreme,
                               atr_source_frame=frame, atr_source_offset=1, confirmation_frame=entry,
                               confirmation_tf=entry_tf, key=frame.timestamp.iloc[end], retracement=float(depth),
                               second_target=float(extreme + side * .272 * impulse))
        return None


class DonchianTurtle(RuleStrategy):
    name, title, category = "donchian_turtle", "Donchian Channel Breakout", "Swing and position"
    description = "M15 channel breakout, H1 context, M5 follow-through and shorter exit channel."

    def setup(self, mtf, price, side, ctx):
        if not self.trend(mtf, "H1", side):
            return None
        for tf, lower_tf in (("M15", "M5"),):
            frame = self.frame(mtf, tf, ctx, max(self.rules.donchian_entries) + 2)
            lower = self.frame(mtf, lower_tf, ctx)
            if frame is None or lower is None:
                continue
            trend = mtf.timeframes.get(tf)
            if trend is None or trend.indicators.adx_14 < self.rules.trend_min_adx:
                continue
            vol = atr(frame).iloc[-2]
            highs, lows = extremes(frame, side)
            extreme = max if side > 0 else min
            last = frame.iloc[-1]
            if not (side * (last.close - last.open) >= self.rules.displacement_atr * vol
                    and last.high - last.low >= self.rules.opening_min_expansion * vol
                    and side * (lower.close.iloc[-1] - ema(lower.close, 20).iloc[-1]) > 0):
                continue
            for horizon, exit_period in zip(self.rules.donchian_entries[:1], self.rules.donchian_exits[:1]):
                boundary = extreme(highs.iloc[-horizon - 1:-1])
                previous = extreme(highs.iloc[-horizon - 2:-2])
                if side * (frame.close.iloc[-2] - previous) > 0 or side * (last.close - boundary) <= 0:
                    continue
                if not 0 < side * (price - boundary) <= vol:
                    continue
                stop = extreme((float(lows.iloc[-1]), last.close - side * self.rules.donchian_stop_atr * vol))
                risk = side * (price - stop) + self.rules.stop_buffer_atr * vol
                target = price + side * 4 * risk
                return self.result(side, tf, frame, price, stop, vol, target,
                                   atr_source_frame=frame, atr_source_offset=1, reclaim=float(boundary),
                                   channel_entry=horizon, channel_exit=exit_period)
        return None



class MovingAverageTrend(RuleStrategy):
    name, title, category = "ma_trend", "Moving-Average Trend Following", "Trend"
    description = "Aligned H1 averages and structure, M15 pullback and M5 renewal."
    momentum = False

    def setup(self, mtf, price, side, ctx):
        h = self.frame(mtf, "H1", ctx, max(self.rules.trend_emas))
        m = self.frame(mtf, "M15", ctx, 40)
        lower = self.frame(mtf, "M5", ctx)
        if h is None or m is None or lower is None or not confirmation(lower, side):
            return None
        fast, medium, slow = [ema(h.close, n).iloc[-1] for n in self.rules.trend_emas]
        if not (self.trend(mtf, "H1", side) and side*(medium-slow) > 0
                and mtf.timeframes["H1"].indicators.adx_14 >= self.rules.trend_min_adx):
            return None
        vol = atr(m).iloc[-2]
        line = ema(m.close, 20).iloc[-1]
        high, low = extremes(m, side)
        if not (0 < side*(price-line) < 2.8*vol and confirmation(m, side)):
            return None
        move = side*(m.close.iloc[-1]-m.close.iloc[-13])
        path = m.close.diff().abs().tail(12).sum()
        boundary = max(high.iloc[-9:-1], key=lambda x: side*x)
        if self.momentum:
            if not (move > vol and move > .35*path and side*(m.close.iloc[-1]-boundary) > .1*vol
                    and 0 < side*(price-boundary) < vol):
                return None
        elif not (side*(fast-medium) > 0 and side*(price-fast) > 0
                  and min(abs(low.iloc[-5:-1]-line)) <= .6*vol):
            return None
        stop = min(low.tail(6), key=lambda x: side*x)
        risk = side*(price-stop) + self.rules.stop_buffer_atr*vol
        return self.result(side, "M15", m, price, stop, vol, price+side*3*risk,
                           atr_source_frame=m, atr_source_offset=1,
                           confirmation_frame=lower, confirmation_tf="M5",
                           reclaim=float(boundary if self.momentum else line),
                           roc_12=float(m.close.iloc[-1]/m.close.iloc[-13]-1))


class TimeSeriesMomentum(MovingAverageTrend):
    name, title = "time_series_momentum", "Time-Series Momentum"
    description = "H1 EMA 50/200, ADX, efficient M15 displacement and M5 confirmation."
    momentum = True


class CompressionBreakout(RuleStrategy):
    name, title, category = "compression", "Volatility Compression Breakout", "Breakout"
    description = "Bollinger squeeze inside Keltner channels, ATR expansion and range break."

    def setup(self, mtf, price, side, ctx):
        m = self.frame(mtf, "M15", ctx, 60)
        lower = self.frame(mtf, "M5", ctx)
        if m is None or lower is None:
            return self.reject(side, "history")
        if not confirmation(lower, side):
            return self.reject(side, "confirmation")
        a = atr(m)
        vol = a.iloc[-2]
        mid = ema(m.close, 20)
        mean = m.close.rolling(20).mean()
        width = m.close.rolling(20).std(ddof=0)*2
        squeeze = (mean-mid).abs()+width < 1.5*a
        if not squeeze.iloc[-5:-1].all():
            return self.reject(side, "squeeze")
        if not 0 < vol < .85*a.iloc[-40:-15].median():
            return self.reject(side, "atr_contraction")
        if not a.iloc[-1] > vol:
            return self.reject(side, "atr_expansion")
        if not side*(m.close.iloc[-1]-m.open.iloc[-1]) > vol:
            return self.reject(side, "displacement")
        high, low = extremes(m.iloc[-13:-1], side)
        level = max(high, key=lambda x: side*x)
        stop = min(low, key=lambda x: side*x)
        if not side*(m.close.iloc[-1]-level) > .15*vol:
            return self.reject(side, "breakout")
        if not 0 < side*(price-level) < 2*vol:
            return self.reject(side, "entry_window")
        if not side*(level-stop) >= .7*vol:
            return self.reject(side, "range_width")
        risk = side*(price-stop)+self.rules.stop_buffer_atr*vol
        return self.result(side, "M15", m, price, stop, vol, price+side*3*risk,
                           atr_source_frame=m, atr_source_offset=1,
                           confirmation_frame=lower, confirmation_tf="M5", reclaim=float(level))


class CurrencyMomentum(RuleStrategy):
    name, title, category = "currency_momentum", "Cross-Sectional Currency Strength and Momentum", "Intraday and swing"
    description = "Broad currency rankings, expanding divergence and directional structure."

    def setup(self, mtf, price, side, ctx):
        for horizon, tf, entry_tf in (("position", "D1", "H1"), ("intraday", "H4", "M15")):
            strength = ctx.relative_strength.get(horizon)
            if not strength or side * strength["gap"] < self.rules.strength_min_gap:
                continue
            if side * (strength["gap"] - strength["previous_gap"]) < 0 or strength["direction"] != side:
                continue
            frame, entry = (self.frame(mtf, name, ctx) for name in (tf, entry_tf))
            if frame is None or entry is None or not (self.trend(mtf, tf, side) and confirmation(entry, side)):
                continue
            if tf == "D1" and not (self.frame(mtf, "W1", ctx) is not None and self.trend(mtf, "W1", side)):
                continue
            vol = atr(frame).iloc[-2]
            edge = extremes(entry.iloc[-7:], side)[1]
            stop = float(min(edge) if side > 0 else max(edge))
            risk = side * (price - stop) + self.rules.stop_buffer_atr * vol
            if not .15 * vol <= risk <= 2.5 * vol:
                continue
            return self.result(side, tf, frame, price, stop, vol, price + side * 3 * risk,
                               atr_source_frame=frame, atr_source_offset=1,
                               confirmation_frame=entry, confirmation_tf=entry_tf, relative_horizon=horizon,
                               strength_gap=strength["gap"], previous_gap=strength["previous_gap"])
        return None
