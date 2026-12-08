"""Strategy 4: Fresh Supply & Demand zone entries with displacement validation."""

from __future__ import annotations

from fx_trading_platform.strategies.base import BaseStrategy, StrategyResult
from fx_trading_platform.technical_analysis.mtf_analyzer import MTFAnalysisResult


class SupplyDemandStrategy(BaseStrategy):
    name = "supply_demand"

    def evaluate(self, mtf: MTFAnalysisResult, current_price: float) -> StrategyResult:
        ref = mtf.timeframes.get("H1") or mtf.timeframes.get("M30")
        if ref is None:
            return self.no_signal(self.name, reason="Missing H1/M30")

        atr = max(ref.indicators.atr_14, 1e-9)
        sd = ref.supply_demand

        if sd.nearest_demand and (sd.in_demand_zone or abs(current_price - sd.nearest_demand.top) <= atr * 0.6):
            z = sd.nearest_demand
            sl = z.bottom - atr * 0.5
            risk = max(current_price - sl, atr * 0.8)
            conf = 0.58 + z.strength * 0.25 + (0.10 if mtf.htf_bias == "BULLISH" else 0.0)
            return StrategyResult(
                strategy_name=self.name,
                direction="BUY",
                entry_zone=(z.bottom, z.top),
                invalidation_price=z.bottom,
                proposed_sl=sl,
                proposed_tp1=current_price + risk * 2.2,
                proposed_tp2=current_price + risk * 3.2,
                timeframe=ref.timeframe,
                confidence=round(min(0.95, conf), 3),
                is_countertrend=(mtf.htf_bias == "BEARISH"),
                evidence={"demand_zone": [z.bottom, z.top], "fresh": z.fresh, "displacement_atr": z.displacement_atr},
            )

        if sd.nearest_supply and (sd.in_supply_zone or abs(sd.nearest_supply.bottom - current_price) <= atr * 0.6):
            z = sd.nearest_supply
            sl = z.top + atr * 0.5
            risk = max(sl - current_price, atr * 0.8)
            conf = 0.58 + z.strength * 0.25 + (0.10 if mtf.htf_bias == "BEARISH" else 0.0)
            return StrategyResult(
                strategy_name=self.name,
                direction="SELL",
                entry_zone=(z.bottom, z.top),
                invalidation_price=z.top,
                proposed_sl=sl,
                proposed_tp1=current_price - risk * 2.2,
                proposed_tp2=current_price - risk * 3.2,
                timeframe=ref.timeframe,
                confidence=round(min(0.95, conf), 3),
                is_countertrend=(mtf.htf_bias == "BULLISH"),
                evidence={"supply_zone": [z.bottom, z.top], "fresh": z.fresh, "displacement_atr": z.displacement_atr},
            )

        return self.no_signal(self.name, timeframe=ref.timeframe, reason="Not inside/near active Supply or Demand zone")
