"""Directional evidence from closed intraday frames, independent of strategy count."""


def direction_evidence(mtf, direction, daily):
    buy = direction == "BUY"
    expected = "BULLISH" if buy else "BEARISH"
    counter = daily is not None and daily != direction
    structure, momentum, shifts, sweeps, strong = [], [], [], [], []
    for tf in ("H4", "H1", "M30", "M15"):
        frame = mtf.timeframes.get(tf)
        if frame is None:
            continue
        s, ind = frame.structure, frame.indicators
        up = s.bos_bullish or s.choch_bullish
        down = s.bos_bearish or s.choch_bearish
        # A confirmed break supersedes a lagging swing label.
        aligned, opposed = (up, down) if buy else (down, up)
        if not opposed:
            if aligned:
                shifts.append(tf)
                structure.append(tf)
            elif s.trend == expected:
                structure.append(tf)
        if ind.adx_14 >= 16 and (ind.macd_hist > 0 if buy else ind.macd_hist < 0):
            momentum.append(tf)
            if ind.adx_14 >= 22:
                strong.append(tf)
        sweep = frame.liquidity.recent_sweep
        if sweep and sweep.direction == expected + "_SWEEP":
            sweeps.append(tf)

    supported = bool(structure and momentum and len(set(structure + momentum)) >= 2)
    if counter:
        supported = bool(shifts and len(structure) >= 2 and len(strong) >= 2)
    points = 2 * (len(structure) + len(momentum)) + len(shifts) + len(sweeps)
    return dict(points=points, structure=structure, momentum=momentum, strong=strong, shifts=shifts,
                sweeps=sweeps, counter=counter, supported=supported)


def choose_direction(rows, mtf, daily):
    evidence = {side: direction_evidence(mtf, side, daily) for side in ("BUY", "SELL")}
    # Compare both sides even if only one strategy fired. Abstain on close calls.
    for side, other in (("BUY", "SELL"), ("SELL", "BUY")):
        margin = evidence[side]["points"] - evidence[other]["points"]
        if evidence[side]["supported"] and margin >= 2:
            return [r for r in rows if r.direction == side], evidence, margin
    return [], evidence, 0
