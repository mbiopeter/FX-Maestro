"""Strategy 6: Structural reversal trading requiring CHoCH + liquidity sweep/rejection."""

from __future__ import annotations

from fx_trading_platform.strategies.base import BaseStrategy, StrategyResult
from fx_trading_platform.technical_analysis.mtf_analyzer import MTFAnalysisResult


class ReversalTradingStrategy(BaseStrategy):
    name = "reversal_trading"

    def evaluate(self, mtf: MTFAnalysisResult, current_price: float) -> StrategyResult:
        ref = mtf.timeframes.get("H1") or mtf.timeframes.get("M30")
        if ref is None:
            return self.no_signal(self.name, reason="Missing H1/M30")

        atr = max(ref.indicators.atr_14, 1e-9)
        ms = ref.structure
        liq = ref.liquidity
        pa = ref.price_action

        bull_rev = (
            (ms.choch_bullish or (liq.recent_sweep is not None and liq.recent_sweep.direction == "BULLISH_SWEEP") or pa.failed_bear_breakout)
            and (pa.bullish_rejection or pa.bullish_engulfing or ref.indicators.rsi_14 <= 38.0)
        )
        if bull_rev:
            sweep_low = liq.recent_sweep.extreme_price if (liq.recent_sweep and liq.recent_sweep.direction == "BULLISH_SWEEP") else (ms.last_swing_low or current_price - atr)
            sl = min(sweep_low - atr * 0.35, current_price - atr * 1.1)
            risk = max(current_price - sl, atr * 0.9)
            conf = 0.62 + (0.14 if ms.choch_bullish else 0.0) + (0.12 if liq.recent_sweep else 0.0)
            return StrategyResult(
                strategy_name=self.name,
                direction="BUY",
                entry_zone=(current_price - atr * 0.25, current_price + atr * 0.2),
                invalidation_price=sl,
                proposed_sl=sl,
                proposed_tp1=current_price + risk * 2.4,
                proposed_tp2=current_price + risk * 3.4,
                timeframe=ref.timeframe,
                confidence=round(min(0.92, conf), 3),
                is_countertrend=(mtf.htf_bias == "BEARISH"),
                evidence={"choch_bullish": ms.choch_bullish, "failed_bear_breakout": pa.failed_bear_breakout, "rsi": round(ref.indicators.rsi_14, 2)},
            )

        bear_rev = (
            (ms.choch_bearish or (liq.recent_sweep is not None and liq.recent_sweep.direction == "BEARISH_SWEEP") or pa.failed_bull_breakout)
            and (pa.bearish_rejection or pa.bearish_engulfing or ref.indicators.rsi_14 >= 62.0)
        )
        if bear_rev:
            sweep_high = liq.recent_sweep.extreme_price if (liq.recent_sweep and liq.recent_sweep.direction == "BEARISH_SWEEP") else (ms.last_swing_high or current_price + atr)
            sl = max(sweep_high + atr * 0.35, current_price + atr * 1.1)
            risk = max(sl - current_price, atr * 0.9)
            conf = 0.62 + (0.14 if ms.choch_bearish else 0.0) + (0.12 if liq.recent_sweep else 0.0)
            return StrategyResult(
                strategy_name=self.name,
                direction="SELL",
                entry_zone=(current_price - atr * 0.2, current_price + atr * 0.25),
                invalidation_price=sl,
                proposed_sl=sl,
                proposed_tp1=current_price - risk * 2.4,
                proposed_tp2=current_price - risk * 3.4,
                timeframe=ref.timeframe,
                confidence=round(min(0.92, conf), 3),
                is_countertrend=(mtf.htf_bias == "BULLISH"),
                evidence={"choch_bearish": ms.choch_bearish, "failed_bull_breakout": pa.failed_bull_breakout, "rsi": round(ref.indicators.rsi_14, 2)},
            )

        return self.no_signal(self.name, timeframe=ref.timeframe, reason="No reversal confirmation")
