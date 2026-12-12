"""Fixed entry hypotheses and closed-candle confirmation for supported setups."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite

from fx_trading_platform.strategies.base import StrategyResult
from fx_trading_platform.technical_analysis.mtf_analyzer import MTFAnalysisResult, TimeframeAnalysis


def entry_thesis(lead: StrategyResult, mtf: MTFAnalysisResult) -> dict | None:
    if lead.strategy_name in ("supply_demand", "support_resistance"):
        if lead.timeframe not in ("H1", "M30") or lead.timeframe not in mtf.timeframes:
            return None
        if lead.strategy_name == "supply_demand":
            level = lead.invalidation_price
            expectation = "The original zone boundary holds or is reclaimed on the next setup candle"
        else:
            level = lead.evidence.get("support_level" if lead.direction == "BUY" else "resistance_level")
            expectation = "The original reaction level holds or is reclaimed on the next setup candle"
        if level and isfinite(level) and level > 0:
            return {"strategy": lead.strategy_name, "timeframe": lead.timeframe, "level": level,
                    "expectation": expectation, "shadow_only": True}
        return None
    if lead.strategy_name not in ("trend_following", "breakout_retest"):
        return None
    frame = mtf.timeframes.get(lead.timeframe)
    if frame is None:
        return None
    buy = lead.direction == "BUY"
    if lead.strategy_name == "trend_following":
        level = frame.structure.last_swing_low if buy else frame.structure.last_swing_high
        timeframe = lead.timeframe
        expectation = "Continuation while the entry-time swing holds on the setup timeframe"
    else:
        level = lead.evidence.get("broken_resistance" if buy else "broken_support")
        timeframe = "M5"
        expectation = "The breakout level holds or is reclaimed on the next closed M5 candle"
    if level is None or not isfinite(level) or level <= 0:
        return None
    return {"strategy": lead.strategy_name, "timeframe": timeframe, "level": level, "expectation": expectation}


@dataclass
class SetupConfirmation:
    bar: str = ""
    adverse_close: bool = False
    invalidated: bool = False

    def observe(self, thesis: dict, frame: TimeframeAnalysis, opened: datetime, now: datetime, side: int) -> bool:
        if not frame.last_bar_time:
            return False
        start = datetime.fromisoformat(frame.last_bar_time)
        interval = timedelta(minutes={"M5": 5, "M30": 30, "H1": 60}[thesis["timeframe"]])
        if start < opened or not start + interval <= now < start + 2 * interval:
            return False
        if self.bar:
            previous = datetime.fromisoformat(self.bar)
            if start <= previous:
                return start == previous
        contiguous = bool(self.bar and start - datetime.fromisoformat(self.bar) == interval)
        adverse = side * (frame.indicators.close - thesis["level"]) < 0
        self.invalidated |= adverse and (
            thesis["strategy"] == "trend_following" or (contiguous and self.adverse_close)
        )
        self.bar, self.adverse_close = start.isoformat(), adverse
        return True
