"""Market structure analysis: swing highs/lows, HH/HL/LH/LL, BOS, CHoCH, and reversals."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class SwingPoint:
    index: int
    timestamp: str
    price: float
    kind: str  # "HIGH" or "LOW"
    label: str  # "HH", "LH", "HL", "LL", or "H"/"L"


@dataclass(frozen=True)
class MarketStructureAnalysis:
    swings: list[SwingPoint]
    last_swing_high: float | None
    last_swing_low: float | None
    prev_swing_high: float | None
    prev_swing_low: float | None
    trend: str  # BULLISH, BEARISH, RANGING
    bos_bullish: bool
    bos_bearish: bool
    choch_bullish: bool
    choch_bearish: bool
    structure_event: str  # BOS_BULL, BOS_BEAR, CHOCH_BULL, CHOCH_BEAR, CONTINUATION, CONSOLIDATION
    dealing_range_high: float | None
    dealing_range_low: float | None


def detect_swings(df: pd.DataFrame, left: int = 3, right: int = 3) -> list[SwingPoint]:
    """Detect confirmed pivot swing highs and lows without future-bar look-ahead past `right`."""
    if len(df) < left + right + 1:
        return []

    highs = df["high"].astype(float).to_numpy()
    lows = df["low"].astype(float).to_numpy()
    timestamps = df["timestamp"].astype(str).tolist() if "timestamp" in df.columns else [str(i) for i in range(len(df))]

    raw_swings: list[tuple[int, str, float, str]] = []
    for i in range(left, len(df) - right):
        window_high = highs[i - left : i + right + 1]
        window_low = lows[i - left : i + right + 1]
        if highs[i] == window_high.max() and highs[i] > highs[i - 1]:
            raw_swings.append((i, timestamps[i], float(highs[i]), "HIGH"))
        if lows[i] == window_low.min() and lows[i] < lows[i - 1]:
            raw_swings.append((i, timestamps[i], float(lows[i]), "LOW"))

    labeled: list[SwingPoint] = []
    last_h: float | None = None
    last_l: float | None = None
    for idx, ts, price, kind in raw_swings:
        if kind == "HIGH":
            lbl = "H" if last_h is None else ("HH" if price > last_h else "LH")
            last_h = price
        else:
            lbl = "L" if last_l is None else ("HL" if price > last_l else "LL")
            last_l = price
        labeled.append(SwingPoint(index=idx, timestamp=ts, price=price, kind=kind, label=lbl))
    return labeled


def analyze_market_structure(df: pd.DataFrame, left: int = 3, right: int = 3) -> MarketStructureAnalysis:
    """Classify HH/HL/LH/LL structure, BOS, and CHoCH using confirmed closed candles."""
    swings = detect_swings(df, left=left, right=right)
    swing_highs = [s for s in swings if s.kind == "HIGH"]
    swing_lows = [s for s in swings if s.kind == "LOW"]

    last_sh = swing_highs[-1].price if swing_highs else None
    prev_sh = swing_highs[-2].price if len(swing_highs) >= 2 else None
    last_sl = swing_lows[-1].price if swing_lows else None
    prev_sl = swing_lows[-2].price if len(swing_lows) >= 2 else None

    if len(swing_highs) >= 2 and len(swing_lows) >= 2:
        hh = swing_highs[-1].label == "HH"
        hl = swing_lows[-1].label == "HL"
        lh = swing_highs[-1].label == "LH"
        ll = swing_lows[-1].label == "LL"
        if hh and hl:
            trend = "BULLISH"
        elif lh and ll:
            trend = "BEARISH"
        elif hh and not ll:
            trend = "BULLISH"
        elif ll and not hh:
            trend = "BEARISH"
        else:
            trend = "RANGING"
    else:
        trend = "RANGING"

    recent_closes = df["close"].astype(float).tail(5)
    latest_close = float(recent_closes.iloc[-1])
    prior_close = float(recent_closes.iloc[-2]) if len(recent_closes) >= 2 else latest_close

    # Break of Structure (continuation) & Change of Character (reversal break)
    broke_high = last_sh is not None and latest_close > last_sh and prior_close <= last_sh * 1.001
    broke_low = last_sl is not None and latest_close < last_sl and prior_close >= last_sl * 0.999

    # Also treat recent break within last 3 bars as active BOS/CHoCH
    max_recent_close = float(recent_closes.max())
    min_recent_close = float(recent_closes.min())
    recent_above_high = last_sh is not None and max_recent_close > last_sh and latest_close > last_sh
    recent_below_low = last_sl is not None and min_recent_close < last_sl and latest_close < last_sl

    bos_bullish = (broke_high or recent_above_high) and trend == "BULLISH"
    bos_bearish = (broke_low or recent_below_low) and trend == "BEARISH"
    choch_bullish = (broke_high or recent_above_high) and trend in ("BEARISH", "RANGING")
    choch_bearish = (broke_low or recent_below_low) and trend in ("BULLISH", "RANGING")

    if choch_bullish:
        event = "CHOCH_BULL"
    elif choch_bearish:
        event = "CHOCH_BEAR"
    elif bos_bullish:
        event = "BOS_BULL"
    elif bos_bearish:
        event = "BOS_BEAR"
    elif trend in ("BULLISH", "BEARISH"):
        event = "CONTINUATION"
    else:
        event = "CONSOLIDATION"

    dr_high = max(s.price for s in swing_highs[-3:]) if swing_highs else float(df["high"].tail(50).max())
    dr_low = min(s.price for s in swing_lows[-3:]) if swing_lows else float(df["low"].tail(50).min())

    return MarketStructureAnalysis(
        swings=swings[-16:],
        last_swing_high=last_sh,
        last_swing_low=last_sl,
        prev_swing_high=prev_sh,
        prev_swing_low=prev_sl,
        trend=trend,
        bos_bullish=bos_bullish,
        bos_bearish=bos_bearish,
        choch_bullish=choch_bullish,
        choch_bearish=choch_bearish,
        structure_event=event,
        dealing_range_high=dr_high,
        dealing_range_low=dr_low,
    )
