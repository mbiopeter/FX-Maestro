"""Deterministic competition for capital, using only pre-decision observations."""


def priority(signal, snapshot, lesson, positions):
    # Historical returns already include costs. Use spread as a tie breaker only.
    distance = abs(signal.entry_price - signal.sl_price) if signal.entry_price and signal.sl_price else 0.
    spread_r = snapshot.tick.spread_price / distance if distance else float("inf")
    supported = lesson is not None and lesson.assessment == "SUPPORT"
    symbol = signal.canonical_symbol
    overlap = sum(bool({symbol[:3], symbol[3:]} & {p.symbol[:3], p.symbol[3:6]}) for p in positions)
    return (not supported, -lesson.mean_daily_r if supported else 0., overlap, spread_r, symbol)
