"""Deterministic competition for capital, using only pre-decision observations."""


def priority(signal, snapshot, lesson, positions):
    # Historical returns already include costs. Use spread as a tie breaker only.
    distance = abs(signal.entry_price - signal.sl_price) if signal.entry_price and signal.sl_price else 0.
    spread_r = snapshot.tick.spread_price / distance if distance else float("inf")
    supported = lesson is not None and lesson.assessment == "SUPPORT"
    symbol = signal.canonical_symbol
    overlap = sum(bool({symbol[:3], symbol[3:]} & {p.symbol[:3], p.symbol[3:6]}) for p in positions)
    experience = min(4., max(-4., lesson.mean_daily_r * 4)) if supported else 0.
    net_rr = min(4., signal.risk_reward or 0.)
    return (-signal.score - experience - net_rr, overlap, spread_r, symbol)


def aligned_correlations(frames, as_of):
    """Pairwise H1 close returns. Never bridge market gaps or carry forward missing candles."""
    import pandas as pd

    hour = pd.Timedelta(hours=1)
    returns = {}
    for symbol, frame in frames.items():
        series = frame.set_index("timestamp").close.sort_index()
        series = series.loc[series.index + hour <= as_of]
        if series.empty or as_of - series.index[-1] >= 2*hour:
            continue
        changes = series.pct_change(fill_method=None)
        returns[symbol] = changes.where(series.index.to_series().diff() == hour)
    return pd.DataFrame(returns).corr(min_periods=60)


def redundant_exposure(signal, holdings, correlations):
    """Opposite sides invert return correlation. Missing pairs never earn diversification credit."""
    symbol = signal.canonical_symbol
    if signal.strategy_name == "currency_momentum":
        sign = 1 if signal.direction == "BUY" else -1
        exposure = {(symbol[:3], sign), (symbol[3:], -sign)}
        for held, direction in holdings:
            held_sign = 1 if direction == "BUY" else -1
            if exposure & {(held[:3], held_sign), (held[3:], -held_sign)}:
                return f"WAIT for lower currency concentration. Directional exposure overlaps {held}"
    if symbol in correlations:
        for held, direction in holdings:
            if held not in correlations or symbol == held:
                continue
            rho = correlations.at[symbol, held] * (1 if direction == signal.direction else -1)
            if rho >= .85:
                return f"WAIT for lower concentration. Directional H1 correlation with {held} is {rho:.2f}"
    return None
