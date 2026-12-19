"""Low-cost entry screening before fetching the full timeframe stack."""
from math import isfinite
from fx_trading_platform.strategies.market import atr


def activity(frame, spread, limit):
    if len(frame) < 40 or not frame.timestamp.is_monotonic_increasing or frame.timestamp.duplicated().any():
        return 0., "insufficient or unordered M15 history"
    recent = frame.tail(21)
    scale = atr(frame).iloc[-1]
    if not isfinite(scale) or scale <= 0 or (recent.high < recent.low).any():
        return 0., "invalid or flat M15 range"
    cost = spread / scale
    if not 0 <= cost <= limit:
        return 0., "excessive spread relative to ATR"
    changes = recent.close.diff().dropna()
    travel = changes.abs().sum()
    realized = recent.close.pct_change().std()
    if not isfinite(realized) or travel < scale or changes.ne(0).sum() < 5:
        return 0., "inactive M15 prices"
    efficiency = abs(changes.sum()) / travel
    displacement = (recent.close - recent.open).abs().mean() / scale
    ticks = frame.get("tick_volume")
    participation = 1.
    if ticks is not None and ticks.median() > 0:
        participation = min(1., ticks.tail(5).mean() / ticks.median())
        if participation < .1:
            return 0., "tick activity collapsed"
    quality = (1-cost/limit) + efficiency + min(1., displacement) + participation
    return float(quality), "eligible"
