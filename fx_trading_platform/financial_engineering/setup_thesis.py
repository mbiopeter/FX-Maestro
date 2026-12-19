"""Fixed entry hypotheses and closed-candle confirmation for supported setups."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS
from fx_trading_platform.strategies.base import StrategyResult
from fx_trading_platform.technical_analysis.mtf_analyzer import TimeframeAnalysis


def entry_thesis(lead: StrategyResult) -> dict:
    fields = ("timeout_bars", "channel_exit", "momentum_horizons", "relative_horizon")
    family, bars, expectation = {
        "mean_reversion": ("reversion", 8, "Reject the Bollinger excursion and return to equilibrium"),
        "rsi_reversion": ("reversion", 8, "Hold the tested range boundary after RSI recovery"),
        "opening_range": ("breakout", 24, "Hold the session range break through the opening impulse"),
        "compression": ("breakout", 8, "Maintain displacement beyond the compression range"),
        "donchian_turtle": ("breakout", 20, "Remain inside the trailing exit channel"),
        "time_series_momentum": ("trend", 12, "Sustain positive directional rate of change"),
        "currency_momentum": ("relative", 6, "Maintain the original relative strength gap"),
        "ma_trend": ("trend", 16, "Hold aligned averages and advance swing structure"),
        "fibonacci_trend": ("trend", 12, "Resume the impulse beyond pullback structure"),
    }.get(lead.strategy_name, ("legacy", None, "Hold the original structural level"))
    return {
        "family": family, "expected_bars": bars, "direction": lead.direction,
        "confirmation_tf": lead.evidence.get("confirmation_tf", lead.timeframe),
        "technical": dict(lead.evidence),
        "strategy": lead.strategy_name, "timeframe": lead.timeframe,
        "level": lead.invalidation_price, "native": True,
        "expectation": expectation,
        **{key: lead.evidence[key] for key in fields if key in lead.evidence},
    }


@dataclass
class SetupConfirmation:
    bar: str = ""
    adverse_close: bool = False
    invalidated: bool = False

    def observe(self, thesis: dict, frame: TimeframeAnalysis, opened: datetime, now: datetime, side: int) -> bool:
        if not frame.last_bar_time:
            return False
        start = datetime.fromisoformat(frame.last_bar_time)
        interval = timedelta(seconds=TIMEFRAME_SECONDS[thesis["timeframe"]])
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
