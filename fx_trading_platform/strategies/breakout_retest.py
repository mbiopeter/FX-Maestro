"""Strategy 2: Breakout and retest of structural swing levels."""

from __future__ import annotations

from fx_trading_platform.strategies.base import BaseStrategy, StrategyResult
from fx_trading_platform.technical_analysis.mtf_analyzer import MTFAnalysisResult


class BreakoutRetestStrategy(BaseStrategy):
    name = "breakout_retest"

    def evaluate(self, mtf: MTFAnalysisResult, current_price: float) -> StrategyResult:
        ref = mtf.timeframes.get("H1") or mtf.timeframes.get("M30")
        if ref is None:
            return self.no_signal(self.name, reason="Missing H1/M30")

        ind = ref.indicators
        atr = max(ind.atr_14, 1e-9)
        ms = ref.structure
        pa = ref.price_action

        # Bullish breakout or retest above broken swing high
        if ms.last_swing_high is not None and current_price >= ms.last_swing_high - atr * 0.2 and (
            pa.bullish_breakout
            or ms.bos_bullish
            or (0.0 <= current_price - ms.last_swing_high <= atr * 1.1 and ind.macd_hist > 0)
        ):
            level = ms.last_swing_high
            sl = level - atr * 1.15
            risk = max(current_price - sl, atr * 0.9)
            conf = 0.65 + (0.15 if mtf.htf_bias == "BULLISH" else 0.0) + (0.1 if pa.bullish_breakout or pa.bullish_momentum else 0.0)
            return StrategyResult(
                strategy_name=self.name,
                direction="BUY",
                entry_zone=(level - atr * 0.2, level + atr * 0.4),
                invalidation_price=sl,
                proposed_sl=sl,
                proposed_tp1=current_price + risk * 2.0,
                proposed_tp2=current_price + risk * 3.0,
                timeframe=ref.timeframe,
                confidence=round(min(0.95, conf), 3),
                is_countertrend=(mtf.htf_bias == "BEARISH"),
                evidence={"broken_resistance": level, "bos_bullish": ms.bos_bullish, "breakout_candle": pa.bullish_breakout},
            )

        if ms.last_swing_low is not None and current_price <= ms.last_swing_low + atr * 0.2 and (
            pa.bearish_breakout
            or ms.bos_bearish
            or (0.0 <= ms.last_swing_low - current_price <= atr * 1.1 and ind.macd_hist < 0)
        ):
            level = ms.last_swing_low
            sl = level + atr * 1.15
            risk = max(sl - current_price, atr * 0.9)
            conf = 0.65 + (0.15 if mtf.htf_bias == "BEARISH" else 0.0) + (0.1 if pa.bearish_breakout or pa.bearish_momentum else 0.0)
            return StrategyResult(
                strategy_name=self.name,
                direction="SELL",
                entry_zone=(level - atr * 0.4, level + atr * 0.2),
                invalidation_price=sl,
                proposed_sl=sl,
                proposed_tp1=current_price - risk * 2.0,
                proposed_tp2=current_price - risk * 3.0,
                timeframe=ref.timeframe,
                confidence=round(min(0.95, conf), 3),
                is_countertrend=(mtf.htf_bias == "BULLISH"),
                evidence={"broken_support": level, "bos_bearish": ms.bos_bearish, "breakout_candle": pa.bearish_breakout},
            )

        return self.no_signal(self.name, timeframe=ref.timeframe, reason="No breakout/retest setup")
