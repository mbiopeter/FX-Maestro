"""Strategy 3: Key Support & Resistance reaction with rejection confirmation."""

from __future__ import annotations

from fx_trading_platform.strategies.base import BaseStrategy, StrategyResult
from fx_trading_platform.technical_analysis.mtf_analyzer import MTFAnalysisResult


class SupportResistanceStrategy(BaseStrategy):
    name = "support_resistance"

    def evaluate(self, mtf: MTFAnalysisResult, current_price: float) -> StrategyResult:
        h4 = mtf.timeframes.get("H4")
        h1 = mtf.timeframes.get("H1")
        ref = h1 or mtf.timeframes.get("M30")
        if ref is None:
            return self.no_signal(self.name, reason="Missing H1/M30")

        atr = max(ref.indicators.atr_14, 1e-9)
        supports = [s for s in (ref.structure.last_swing_low, ref.structure.prev_swing_low, h4.structure.last_swing_low if h4 else None) if s is not None]
        resistances = [r for r in (ref.structure.last_swing_high, ref.structure.prev_swing_high, h4.structure.last_swing_high if h4 else None) if r is not None]

        near_sup = min(supports, key=lambda lvl: abs(current_price - lvl)) if supports else None
        near_res = min(resistances, key=lambda lvl: abs(current_price - lvl)) if resistances else None

        if (
            near_sup is not None
            and abs(current_price - near_sup) <= atr * 0.9
            and (ref.price_action.bullish_rejection or ref.price_action.bullish_engulfing or ref.indicators.rsi_14 < 45.0)
        ):
            sl = near_sup - atr * 0.9
            risk = max(current_price - sl, atr * 0.8)
            tp1 = near_res if (near_res and near_res - current_price >= risk * 2.0) else current_price + risk * 2.2
            conf = 0.62 + (0.14 if ref.price_action.bullish_rejection else 0.0) + (0.12 if mtf.htf_bias == "BULLISH" else 0.0)
            return StrategyResult(
                strategy_name=self.name,
                direction="BUY",
                entry_zone=(near_sup - atr * 0.25, near_sup + atr * 0.4),
                invalidation_price=sl,
                proposed_sl=sl,
                proposed_tp1=tp1,
                proposed_tp2=current_price + risk * 3.0,
                timeframe=ref.timeframe,
                confidence=round(min(0.92, conf), 3),
                is_countertrend=(mtf.htf_bias == "BEARISH"),
                evidence={"support_level": near_sup, "bullish_rejection": ref.price_action.bullish_rejection},
            )

        if (
            near_res is not None
            and abs(current_price - near_res) <= atr * 0.9
            and (ref.price_action.bearish_rejection or ref.price_action.bearish_engulfing or ref.indicators.rsi_14 > 55.0)
        ):
            sl = near_res + atr * 0.9
            risk = max(sl - current_price, atr * 0.8)
            tp1 = near_sup if (near_sup and current_price - near_sup >= risk * 2.0) else current_price - risk * 2.2
            conf = 0.62 + (0.14 if ref.price_action.bearish_rejection else 0.0) + (0.12 if mtf.htf_bias == "BEARISH" else 0.0)
            return StrategyResult(
                strategy_name=self.name,
                direction="SELL",
                entry_zone=(near_res - atr * 0.4, near_res + atr * 0.25),
                invalidation_price=sl,
                proposed_sl=sl,
                proposed_tp1=tp1,
                proposed_tp2=current_price - risk * 3.0,
                timeframe=ref.timeframe,
                confidence=round(min(0.92, conf), 3),
                is_countertrend=(mtf.htf_bias == "BULLISH"),
                evidence={"resistance_level": near_res, "bearish_rejection": ref.price_action.bearish_rejection},
            )

        return self.no_signal(self.name, timeframe=ref.timeframe, reason="Price not reacting at key S/R")
