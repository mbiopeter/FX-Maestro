"""Strategy 1: Multi-timeframe trend following with EMA pullback and momentum alignment."""

from __future__ import annotations

from fx_trading_platform.strategies.base import BaseStrategy, StrategyResult
from fx_trading_platform.technical_analysis.mtf_analyzer import MTFAnalysisResult


class TrendFollowingStrategy(BaseStrategy):
    name = "trend_following"

    def evaluate(self, mtf: MTFAnalysisResult, current_price: float) -> StrategyResult:
        h1 = mtf.timeframes.get("H1")
        h4 = mtf.timeframes.get("H4")
        m15 = mtf.timeframes.get("M15")
        ref = h1 or mtf.timeframes.get("M30")
        if ref is None:
            return self.no_signal(self.name, reason="Missing H1/M30 data")

        ind = ref.indicators
        atr = max(ind.atr_14, 1e-9)
        htf_bull = mtf.htf_bias == "BULLISH" or (h4 is not None and h4.indicators.trend_direction == "BULLISH")
        htf_bear = mtf.htf_bias == "BEARISH" or (h4 is not None and h4.indicators.trend_direction == "BEARISH")

        # Bullish trend continuation: aligned EMA stack, ADX >= 18, pullback near EMA20/50 or positive momentum
        if (
            ind.trend_direction == "BULLISH"
            and (mtf.intraday_selection or htf_bull)
            and ind.adx_14 >= 16.0
            and 40.0 <= ind.rsi_14 <= 72.0
            and abs(current_price - ind.ema_20) <= atr * 2.2
        ):
            swing_low = ref.structure.last_swing_low or (ind.ema_50 - atr * 0.8)
            sl = min(swing_low - atr * 0.25, current_price - atr * 1.2)
            risk = max(current_price - sl, atr * 0.8)
            tp1 = current_price + risk * 2.0
            tp2 = current_price + risk * 3.0
            m15_agree = m15 is not None and m15.indicators.trend_direction == "BULLISH"
            conf = min(0.95, 0.55 + ind.trend_strength * 0.25 + (0.12 if m15_agree else 0.0) + (0.08 if ref.structure.bos_bullish else 0.0))
            return StrategyResult(
                strategy_name=self.name,
                direction="BUY",
                entry_zone=(min(current_price, ind.ema_20), max(current_price, ind.ema_20)),
                invalidation_price=sl,
                proposed_sl=sl,
                proposed_tp1=tp1,
                proposed_tp2=tp2,
                timeframe=ref.timeframe,
                confidence=round(conf, 3),
                evidence={
                    "ema_stack": "BULLISH",
                    "adx": round(ind.adx_14, 2),
                    "rsi": round(ind.rsi_14, 2),
                    "htf_bias": mtf.htf_bias,
                    "m15_aligned": m15_agree,
                },
            )

        if (
            ind.trend_direction == "BEARISH"
            and (mtf.intraday_selection or htf_bear)
            and ind.adx_14 >= 16.0
            and 28.0 <= ind.rsi_14 <= 60.0
            and abs(current_price - ind.ema_20) <= atr * 2.2
        ):
            swing_high = ref.structure.last_swing_high or (ind.ema_50 + atr * 0.8)
            sl = max(swing_high + atr * 0.25, current_price + atr * 1.2)
            risk = max(sl - current_price, atr * 0.8)
            tp1 = current_price - risk * 2.0
            tp2 = current_price - risk * 3.0
            m15_agree = m15 is not None and m15.indicators.trend_direction == "BEARISH"
            conf = min(0.95, 0.55 + ind.trend_strength * 0.25 + (0.12 if m15_agree else 0.0) + (0.08 if ref.structure.bos_bearish else 0.0))
            return StrategyResult(
                strategy_name=self.name,
                direction="SELL",
                entry_zone=(min(current_price, ind.ema_20), max(current_price, ind.ema_20)),
                invalidation_price=sl,
                proposed_sl=sl,
                proposed_tp1=tp1,
                proposed_tp2=tp2,
                timeframe=ref.timeframe,
                confidence=round(conf, 3),
                evidence={
                    "ema_stack": "BEARISH",
                    "adx": round(ind.adx_14, 2),
                    "rsi": round(ind.rsi_14, 2),
                    "htf_bias": mtf.htf_bias,
                    "m15_aligned": m15_agree,
                },
            )

        return self.no_signal(self.name, timeframe=ref.timeframe, reason="Trend criteria not satisfied")
