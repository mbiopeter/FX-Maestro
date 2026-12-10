"""Strategy 5: Smart Money Concepts (FVG + Order Block + Liquidity Sweep + Premium/Discount)."""

from __future__ import annotations

from fx_trading_platform.strategies.base import BaseStrategy, StrategyResult
from fx_trading_platform.technical_analysis.mtf_analyzer import MTFAnalysisResult


class SMCStrategy(BaseStrategy):
    name = "smc"

    def evaluate(self, mtf: MTFAnalysisResult, current_price: float) -> StrategyResult:
        ref = mtf.timeframes.get("H1") or mtf.timeframes.get("M15")
        if ref is None:
            return self.no_signal(self.name, reason="Missing H1/M15")

        atr = max(ref.indicators.atr_14, 1e-9)
        smc = ref.smc
        liq = ref.liquidity
        sweep = liq.recent_sweep
        bull_sweep = sweep is not None and sweep.direction == "BULLISH_SWEEP"
        bear_sweep = sweep is not None and sweep.direction == "BEARISH_SWEEP"
        ms = ref.structure

        bull_triggers = sum([
            smc.in_bullish_fvg,
            smc.in_bullish_ob,
            smc.price_zone == "DISCOUNT",
            bull_sweep,
            ms.bos_bullish or ms.choch_bullish,
        ])
        bear_triggers = sum([
            smc.in_bearish_fvg,
            smc.in_bearish_ob,
            smc.price_zone == "PREMIUM",
            bear_sweep,
            ms.bos_bearish or ms.choch_bearish,
        ])

        if bull_triggers >= 2 and bull_triggers > bear_triggers:
            ob_low = smc.bullish_obs[-1].bottom if smc.bullish_obs else (sweep.extreme_price if bull_sweep else current_price - atr)
            sl = min(ob_low - atr * 0.3, current_price - atr * 1.0)
            risk = max(current_price - sl, atr * 0.8)
            tp1 = liq.nearest_bsl_target if (liq.nearest_bsl_target and liq.nearest_bsl_target - current_price >= risk * 2.0) else current_price + risk * 2.3
            conf = min(0.95, 0.50 + 0.12 * bull_triggers + (0.10 if mtf.htf_bias == "BULLISH" else 0.0))
            return StrategyResult(
                strategy_name=self.name,
                direction="BUY",
                entry_zone=(current_price - atr * 0.3, current_price + atr * 0.2),
                invalidation_price=sl,
                proposed_sl=sl,
                proposed_tp1=tp1,
                proposed_tp2=current_price + risk * 3.2,
                timeframe=ref.timeframe,
                confidence=round(conf, 3),
                is_countertrend=(mtf.htf_bias == "BEARISH"),
                evidence={
                    "price_zone": smc.price_zone,
                    "in_fvg": smc.in_bullish_fvg,
                    "in_ob": smc.in_bullish_ob,
                    "sweep": liq.recent_sweep.direction if liq.recent_sweep else None,
                    "structure_event": ms.structure_event,
                },
            )

        if bear_triggers >= 2 and bear_triggers > bull_triggers:
            ob_high = smc.bearish_obs[-1].top if smc.bearish_obs else (sweep.extreme_price if bear_sweep else current_price + atr)
            sl = max(ob_high + atr * 0.3, current_price + atr * 1.0)
            risk = max(sl - current_price, atr * 0.8)
            tp1 = liq.nearest_ssl_target if (liq.nearest_ssl_target and current_price - liq.nearest_ssl_target >= risk * 2.0) else current_price - risk * 2.3
            conf = min(0.95, 0.50 + 0.12 * bear_triggers + (0.10 if mtf.htf_bias == "BEARISH" else 0.0))
            return StrategyResult(
                strategy_name=self.name,
                direction="SELL",
                entry_zone=(current_price - atr * 0.2, current_price + atr * 0.3),
                invalidation_price=sl,
                proposed_sl=sl,
                proposed_tp1=tp1,
                proposed_tp2=current_price - risk * 3.2,
                timeframe=ref.timeframe,
                confidence=round(conf, 3),
                is_countertrend=(mtf.htf_bias == "BULLISH"),
                evidence={
                    "price_zone": smc.price_zone,
                    "in_fvg": smc.in_bearish_fvg,
                    "in_ob": smc.in_bearish_ob,
                    "sweep": liq.recent_sweep.direction if liq.recent_sweep else None,
                    "structure_event": ms.structure_event,
                },
            )

        return self.no_signal(self.name, timeframe=ref.timeframe, reason="Insufficient SMC confluences")
