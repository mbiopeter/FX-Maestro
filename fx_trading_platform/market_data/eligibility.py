"""Low-cost entry screening before fetching the full timeframe stack."""
from math import isfinite
import numpy as np
from fx_trading_platform.technical_analysis.indicators import compute_indicator_series


def activity(frame, spread, limit, *, compute=compute_indicator_series, details=None):
    if details is not None:
        details.update({"timeframe": "M15", "spread_price": spread, "fraction": limit,
                        "atr_price": None, "atr_source_timestamp": None,
                        "spread_to_atr": None, "outcome": None, "reason": None})
    def done(score, reason):
        if details is not None:
            details["reason"] = reason
            details["outcome"] = "pass" if reason == "eligible" else "fail"
        return score, reason
    if len(frame) < 40 or not frame.timestamp.is_monotonic_increasing or frame.timestamp.duplicated().any():
        return done(0., "insufficient or unordered M15 history")
    recent = frame.tail(21)
    if (not np.isfinite(frame[["open", "high", "low", "close"]]).all().all()
            or (frame.low <= 0).any()
            or (frame.high < frame[["open", "close"]].max(axis=1)).any()
            or (frame.low > frame[["open", "close"]].min(axis=1)).any()):
        return done(0., "inconsistent M15 candle")
    gaps = recent.timestamp.diff().dropna().dt.total_seconds()
    if not gaps.eq(900).all():
        return done(0., "missing or irregular recent M15 candles")
    indicators = compute(frame)
    volatility = indicators.atr_14
    scale = volatility.iloc[-1]
    if details is not None:
        details.update({"atr_price": float(scale) if isfinite(scale) else None,
                        "atr_source_timestamp": frame.timestamp.iloc[-1].isoformat(),
                        "spread_to_atr": spread / scale if isfinite(scale) and scale else None})
    if not isfinite(scale) or scale <= 0 or (recent.high < recent.low).any():
        return done(0., "invalid or flat M15 range")
    cost = spread / scale
    if not 0 <= cost <= limit:
        return done(0., "excessive spread relative to ATR")
    changes = recent.close.diff().dropna()
    travel = changes.abs().sum()
    realized = recent.close.pct_change().std()
    if not isfinite(realized) or travel < scale or changes.ne(0).sum() < 5:
        return done(0., "inactive M15 prices")
    efficiency = abs(changes.sum()) / travel
    displacement = (recent.close - recent.open).abs().mean() / scale
    ticks = frame.get("tick_volume")
    participation = 1.
    if ticks is not None and ticks.median() > 0:
        participation = min(1., ticks.tail(5).mean() / ticks.median())
        if participation < .1:
            return done(0., "tick activity collapsed")
    width = recent.high.max() - recent.low.min()
    compression = (scale < .85*volatility.iloc[-30:-10].median()
                   and indicators.bb_width_pct.iloc[-1] < indicators.bb_width_pct.iloc[-30:-10].median())
    if not compression and efficiency < .08 and width < 1.8*scale:
        return done(0., "insufficient directional structure or range")
    if width <= 4*spread:
        return done(0., "range too narrow for transaction cost")
    clarity = max(efficiency, min(1., width/(5*scale)), .5 if compression else 0.)
    trend_quality = efficiency * min(1., indicators.adx_14.iloc[-1]/35)
    normalized_volatility = min(1., realized * recent.close.iloc[-1]/scale)
    quality = ((1-cost/limit) + clarity + min(1., displacement) + participation
               + .25*trend_quality + .25*normalized_volatility)
    return done(float(quality), "eligible")
