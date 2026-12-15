"""Eight independent rule sets evaluated against the same closed market data."""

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
    def __init__(self, rules: StrategyRules | None = None):
        self.rules = rules or StrategyRules()

    def evaluate(self, mtf, current_price, context=None):
        context = context or StrategyContext(datetime.now(timezone.utc))
        results = [
            result for side in (1, -1)
            if (result := self.setup(mtf, current_price, side, context)) is not None
        ]
        return results[0] if len(results) == 1 else self.no_signal(self.name)

    def result(self, side, timeframe, frame, price, invalidation, volatility, target, *,
               confirmation_frame=None, confirmation_tf=None, key=None, conviction=.88, **evidence):
        confirmation_frame = frame if confirmation_frame is None else confirmation_frame
        confirmation_tf = confirmation_tf or timeframe
        bar = confirmation_frame.timestamp.iloc[-1]
        closed_at = bar + timedelta(seconds=TIMEFRAME_SECONDS[confirmation_tf])
        stop = invalidation - side * volatility * self.rules.stop_buffer_atr
        if min(price, stop, target, volatility) <= 0 or side * (price - invalidation) <= 0 or side * (target - price) <= 0:
            return None
        return StrategyResult(
            self.name, "BUY" if side > 0 else "SELL", None, float(invalidation), float(stop),
            float(target), evidence.pop("second_target", None), timeframe, conviction,
            evidence={
                "native_setup": True, "setup_key": str(key if key is not None else frame.timestamp.iloc[-1]),
                "confirmed_at": closed_at.isoformat(), "confirmation_tf": confirmation_tf,
                "entry_atr": float(volatility), **evidence,
            },
        )

    def frame(self, mtf, tf, context, minimum=25):
        return closed_frame(mtf, tf, context.as_of, minimum)

    def trend(self, mtf, tf, side):
        item = mtf.timeframes.get(tf)
        return bool(item and item.structure.trend == ("BULLISH" if side > 0 else "BEARISH"))


class SmartMoney(RuleStrategy):
    name, title, category = "smc_liquidity", "Smart Money Concepts", "Intraday and swing"
    description = "Confirmed liquidity sweep, displacement, structural shift and zone retest."

    def setup(self, mtf, price, side, ctx):
        lower = self.frame(mtf, "M5", ctx)
        micro = self.frame(mtf, "M1", ctx)
        if lower is None or not (confirmation(lower, side) or (micro is not None and confirmation(micro, side))):
            return None
        entry, entry_tf = (lower, "M5") if confirmation(lower, side) else (micro, "M1")
        for tf in ("H4", "H1", "M15"):
            frame = self.frame(mtf, tf, ctx)
            if frame is None:
                continue
            setup = self.sweep_zone(frame, entry, price, side, tf)
            if setup:
                level, stop, target, vol, key, details = setup
                return self.result(side, tf, frame, price, stop, vol, target, confirmation_frame=entry,
                                   confirmation_tf=entry_tf, key=key, reclaim=float(level), **details)
        return None

    def sweep_zone(self, frame, entry, price, side, timeframe):
        frame = frame.tail(self.rules.swing_lookback).reset_index(drop=True)
        width = self.rules.pivot_width
        peaks, troughs = pivots(frame, width)
        opposing, swept = (peaks, troughs) if side > 0 else (troughs, peaks)
        highs, lows = extremes(frame, side)
        vol_series = atr(frame).shift()
        for i in range(len(frame) - 2, max(20, len(frame) - self.rules.smc_zone_bars) - 1, -1):
            vol = vol_series.iloc[i]
            old = [p for j, p in swept if j + width < i]
            breaks = [p for j, p in opposing if j + width < i]
            if not old or not breaks or not vol > 0:
                continue
            pool, shift = old[-1], breaks[-1]
            if not (side * (lows.iloc[i] - pool) < -.05 * vol < 0 < side * (frame.close.iloc[i] - pool)):
                continue
            for j in range(i, min(i + 4, len(frame))):
                candle = frame.iloc[j]
                if side * (candle.close - candle.open) < self.rules.displacement_atr * vol:
                    continue
                if side * (candle.close - shift) < .05 * vol:
                    continue
                zones = []
                if j >= 2 and side * (lows.iloc[j] - highs.iloc[j - 2]) >= .1 * vol:
                    zones.append(("FVG", sorted((lows.iloc[j], highs.iloc[j - 2]))))
                prior = frame.iloc[max(0, i - 3):j]
                prior = prior[side * (prior.close - prior.open) < 0]
                if len(prior):
                    block = prior.iloc[-1]
                    zones.append(("order block", (block.low, block.high)))
                confirmed = candle.timestamp + timedelta(seconds=TIMEFRAME_SECONDS[timeframe])
                after = entry.loc[entry.timestamp >= confirmed]
                stop = lows.iloc[i]
                target = min(
                    (p for index, p in opposing if index + width < i and side * (p - price) > 0
                     and (side * (highs.iloc[index + width + 1:] - p) < 0).all()),
                    key=lambda p: abs(p - price), default=None,
                )
                if target is None or len(after) < 2:
                    continue
                midpoint = (shift + stop) / 2
                for kind, (bottom, top) in zones:
                    edge = top if side > 0 else bottom
                    far = bottom if side > 0 else top
                    if side * ((bottom + top) / 2 - midpoint) > .35 * vol:
                        continue
                    touching = (after.low <= top) & (after.high >= bottom)
                    visits = (touching & ~touching.shift(fill_value=False)).sum()
                    if not touching.iloc[-3:].any() or visits != 1 or (side * (after.close - far) < 0).any():
                        continue
                    if side * (price - edge) < 0 or side * (price - edge) > vol:
                        continue
                    return edge, stop, target, vol, candle.timestamp, {
                        "zone": [float(bottom), float(top)], "zone_type": kind, "sweep_level": pool,
                        "equal_level_pool": any(abs(p - pool) <= self.rules.equal_level_atr * vol for p in old[:-1]),
                        "structural_shift": shift, "premium_discount_midpoint": float(midpoint),
                        "shift_type": "BOS" if len(breaks) > 1 and side * (breaks[-1] - breaks[-2]) > 0 else "CHoCH",
                    }
        return None


class MomentumScalp(RuleStrategy):
    name, title, category = "momentum_scalp", "Momentum Pullback Scalping", "Scalping"
    description = "Aligned EMAs, RSI, a controlled pullback and a closed M1 rejection break."

    def setup(self, mtf, price, side, ctx):
        m15, m5, m1 = (self.frame(mtf, tf, ctx, max(self.rules.scalp_emas)) for tf in ("M15", "M5", "M1"))
        if m15 is None or m5 is None or m1 is None or not confirmation(m1, side):
            return None
        fast, medium, slow = (ema(m5.close, n) for n in self.rules.scalp_emas)
        vol = atr(m5).iloc[-2]
        if not min(side * (fast.iloc[-1] - medium.iloc[-1]), side * (medium.iloc[-1] - slow.iloc[-1]),
                   side * (m15.close.iloc[-1] - ema(m15.close, self.rules.scalp_emas[1]).iloc[-1])) > 0:
            return None
        if side * (rsi(m5.close).iloc[-1] - 50) < self.rules.scalp_rsi - 50:
            return None
        pull = m5.iloc[-4:-1]
        edge = extremes(pull, side)[1]
        if not ((side * (edge - fast.loc[pull.index]) <= .15 * vol).any()
                and (side * (pull.close - medium.loc[pull.index]) >= -.4 * vol).all()):
            return None
        if not 0 < side * (price - medium.iloc[-1]) <= self.rules.scalp_max_extension_atr * vol:
            return None
        pull_break = (pull.high.max() if side > 0 else pull.low.min())
        if side * (m1.close.iloc[-1] - pull_break) <= 0 or side * (price - pull_break) <= 0:
            return None
        if "tick_volume" in m1 and (baseline := m1.tick_volume.iloc[-21:-1].median()) > 0:
            if m1.tick_volume.iloc[-1] < baseline * self.rules.scalp_min_volume_ratio:
                return None
        stop = edge.min() if side > 0 else edge.max()
        risk = side * (price - stop) + self.rules.stop_buffer_atr * vol
        target = price + side * risk * self.rules.scalp_target_r
        peaks, troughs = pivots(m15.tail(45), self.rules.pivot_width)
        obstacles = [p for _, p in (peaks if side > 0 else troughs) if 0 < side * (p - price) < risk * self.rules.scalp_target_r]
        if obstacles:
            target = min(obstacles, key=lambda p: abs(p - price))
        return self.result(side, "M5", m5, price, stop, vol, target, confirmation_frame=m1, confirmation_tf="M1",
                           key=pull.timestamp.iloc[-1], reclaim=float(pull_break),
                           timeout_bars=self.rules.scalp_timeout_bars)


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
            vol = atr(m5.loc[m5.timestamp < start]).iloc[-1] if (m5.timestamp < start).sum() >= 15 else 0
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
            return self.result(side, "M5", m5, price, stop, vol, target, confirmation_frame=entry,
                               confirmation_tf=tf, key=f"{session}/{start.isoformat()}", session=session,
                               range_high=top, range_low=bottom, reclaim=boundary, previous_session_ranges=previous_ranges)
        return None


class MeanReversion(RuleStrategy):
    name, title, category = "mean_reversion", "Mean Reversion and Range Trading", "Scalping and intraday"
    description = "Established horizontal boundary, Bollinger excursion, RSI extreme and re-entry."

    def setup(self, mtf, price, side, ctx):
        h1, m15, m5 = (self.frame(mtf, tf, ctx) for tf in ("H1", "M15", "M5"))
        if any(frame is None for frame in (h1, m15, m5)) or not confirmation(m5, side):
            return None
        reference = mtf.timeframes.get("H1")
        if reference is None or reference.indicators.adx_14 >= self.rules.range_adx:
            return None
        vol = atr(m15).iloc[-3]
        if not vol > 0 or atr(m15).iloc[-1] > self.rules.range_max_atr_ratio * atr(m15).iloc[-30:].median():
            return None
        peaks, troughs = pivots(h1.tail(self.rules.swing_lookback).iloc[:-1], self.rules.pivot_width)
        if min(len(peaks), len(troughs)) < 2:
            return None
        if max(abs(peaks[-1][1] - peaks[-2][1]), abs(troughs[-1][1] - troughs[-2][1])) > atr(h1).iloc[-2] * .6:
            return None
        top = (peaks[-1][1] + peaks[-2][1]) / 2
        bottom = (troughs[-1][1] + troughs[-2][1]) / 2
        if not bottom < h1.close.iloc[-1] < top or top - bottom < 2 * vol:
            return None
        mean = m15.close.rolling(20).mean()
        band = mean - side * 2 * m15.close.rolling(20).std(ddof=0)
        extreme = extremes(m15, side)[1].iloc[-2]
        boundary = bottom if side > 0 else top
        if abs(extreme - boundary) > .6 * vol or side * (extreme - band.iloc[-2]) >= 0:
            return None
        if side * (rsi(m15.close).iloc[-2] - 50) > self.rules.range_rsi - 50:
            return None
        if not side * (m15.close.iloc[-1] - band.iloc[-1]) > 0 or not side * (m15.close.iloc[-1] - m15.open.iloc[-1]) > 0:
            return None
        stop = min((boundary, extreme), key=lambda p: side * p)
        return self.result(side, "M15", m15, price, stop, vol, (top + bottom) / 2,
                           confirmation_frame=m5, confirmation_tf="M5", key=m15.timestamp.iloc[-2],
                           second_target=float(top if side > 0 else bottom), range_adx=reference.indicators.adx_14)


class FibonacciTrend(RuleStrategy):
    name, title, category = "fibonacci_trend", "Trend Following and Fibonacci Pullback", "Intraday and swing"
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
            return self.result(side, tf, frame, price, stop, vol, extreme, confirmation_frame=entry,
                               confirmation_tf=entry_tf, key=frame.timestamp.iloc[end], retracement=float(depth),
                               second_target=float(extreme + side * .272 * impulse))
        return None


class DonchianTurtle(RuleStrategy):
    name, title, category = "donchian_turtle", "Donchian Channel Breakout", "Swing and position"
    description = "Closed 20/55-bar breakout, volatility stop and paired 10/20-bar channel exit."

    def setup(self, mtf, price, side, ctx):
        for tf, lower_tf in (("D1", "H4"), ("H4", "H1")):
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
            for horizon, exit_period in reversed(tuple(zip(self.rules.donchian_entries, self.rules.donchian_exits))):
                boundary = extreme(highs.iloc[-horizon - 1:-1])
                previous = extreme(highs.iloc[-horizon - 2:-2])
                if side * (frame.close.iloc[-2] - previous) > 0 or side * (last.close - boundary) <= 0:
                    continue
                if not 0 < side * (price - boundary) <= vol:
                    continue
                stop = extreme((float(lows.iloc[-1]), last.close - side * self.rules.donchian_stop_atr * vol))
                risk = side * (price - stop) + self.rules.stop_buffer_atr * vol
                target = price + side * 4 * risk
                return self.result(side, tf, frame, price, stop, vol, target, reclaim=float(boundary),
                                   channel_entry=horizon, channel_exit=exit_period)
        return None


class TimeSeriesMomentum(RuleStrategy):
    name, title, category = "time_series_momentum", "Multi-Timeframe Time-Series Momentum", "Swing and position"
    description = "Volatility-normalised multi-horizon daily returns with weekly structure and timed entry."

    def setup(self, mtf, price, side, ctx):
        daily = self.frame(mtf, "D1", ctx, max(self.rules.momentum_horizons) + 1)
        weekly = self.frame(mtf, "W1", ctx)
        h4, h1 = (self.frame(mtf, tf, ctx) for tf in ("H4", "H1"))
        if any(frame is None for frame in (daily, weekly, h4, h1)):
            return None
        scores = momentum_scores(daily.close, self.rules.momentum_horizons)
        if scores is None:
            return None
        signed = side * np.asarray(scores)
        score = float(signed.mean())
        if score < self.rules.momentum_min_score or (signed > 0).sum() < 3:
            return None
        vol = atr(daily).iloc[-2]
        if not self.trend(mtf, "W1", side) or atr(daily).iloc[-1] > 1.8 * atr(daily).iloc[-30:].median():
            return None
        if not confirmation(h1, side) or side * (h4.close.iloc[-1] - ema(h4.close, 20).iloc[-1]) <= 0:
            return None
        if not -.5 * vol <= side * (price - ema(daily.close, 20).iloc[-1]) <= 3 * vol:
            return None
        edge = extremes(h4.iloc[-8:], side)[1]
        stop = float(min(edge) if side > 0 else max(edge))
        risk = side * (price - stop) + self.rules.stop_buffer_atr * vol
        return self.result(side, "D1", daily, price, stop, vol, price + side * 4 * risk,
                           confirmation_frame=h1, confirmation_tf="H1", conviction=.82 + .16 * score,
                           momentum=score, momentum_horizons=self.rules.momentum_horizons)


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
                               confirmation_frame=entry, confirmation_tf=entry_tf, relative_horizon=horizon,
                               strength_gap=strength["gap"], previous_gap=strength["previous_gap"])
        return None
