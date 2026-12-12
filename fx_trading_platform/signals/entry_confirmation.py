"""Standardized M5/M1 entry confirmation using structure, candle action, momentum, liquidity, and spread."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import pandas as pd

from fx_trading_platform.config.instruments import InstrumentDefinition
from fx_trading_platform.market_data.data_service import MarketSnapshot
from fx_trading_platform.technical_analysis.mtf_analyzer import MTFAnalysisResult, TimeframeAnalysis


M5_INTERVAL = pd.Timedelta(minutes=5)


def excessive_drift(signal, price, point, deviation):
    """Require a fresh decision after an adverse move through the approved zone or tolerance."""
    desired = signal.entry_price
    if not desired:
        return True
    side = 1 if signal.direction == "BUY" else -1
    movement = side * (price - desired)
    if movement <= 0:
        return False
    zone = signal.evidence.get("original_entry_zone")
    if zone and min(zone) <= desired <= max(zone) and not min(zone) <= price <= max(zone):
        return True
    atr = signal.evidence.get("entry_atr")
    maximum = deviation * point
    if atr and atr > 0:
        maximum = min(maximum, atr)
    return movement > maximum + 1e-12


@dataclass(frozen=True)
class PullbackConfirmation:
    bar_open: str
    level: float
    reclaim_bar: str | None = None


def pullback_still_confirmed(direction: str, bid: float, level: float) -> bool:
    """MT5 OHLC and the current bid use the same price basis."""
    return bid > level if direction == "BUY" else bid < level


def confirmed_m5_pullback(
    mtf: MTFAnalysisResult, direction: str, now_utc: datetime,
) -> PullbackConfirmation | None:
    """Require a fresh closed M5 bar to close through the pullback's open."""
    candles = mtf.closed_candles.get("M5")
    if candles is None or len(candles) < 2:
        return None

    return _closed_m5_reclaim(candles, direction, now_utc)


def _closed_m5_reclaim(
    candles: pd.DataFrame, direction: str, now_utc: datetime,
) -> PullbackConfirmation | None:
    pullback, reclaim = candles.iloc[-2], candles.iloc[-1]
    pullback_at, reclaim_at = pd.to_datetime([pullback.timestamp, reclaim.timestamp], utc=True)
    now = pd.to_datetime(now_utc, utc=True)
    if reclaim_at - pullback_at != M5_INTERVAL or not reclaim_at + M5_INTERVAL <= now < reclaim_at + 2 * M5_INTERVAL:
        return None

    side = 1 if direction == "BUY" else -1
    if (
        side * (pullback.close - pullback.open) < 0
        and side * (reclaim.close - reclaim.open) > 0
        and pullback_still_confirmed(direction, reclaim.close, pullback.open)
    ):
        return PullbackConfirmation(reclaim_at.isoformat(), float(pullback.open))
    return None


def fresh_m5_sequence(mtf: MTFAnalysisResult, now_utc: datetime) -> pd.DataFrame | None:
    candles = mtf.closed_candles.get("M5")
    if candles is None or len(candles) < 3:
        return None
    recent = candles.tail(3)
    timestamps = pd.to_datetime(recent.timestamp, utc=True)
    now = pd.to_datetime(now_utc, utc=True)
    if not (timestamps.diff().iloc[1:] == M5_INTERVAL).all():
        return None
    if timestamps.iloc[-1] + M5_INTERVAL <= now < timestamps.iloc[-1] + 2 * M5_INTERVAL:
        return recent
    return None


def confirmed_m5_retest(
    mtf: MTFAnalysisResult, direction: str, now_utc: datetime, bid: float,
) -> PullbackConfirmation | None:
    recent = fresh_m5_sequence(mtf, now_utc)
    if recent is None:
        return None
    last = recent.iloc[-1]
    retest_at = pd.to_datetime(last.timestamp, utc=True)
    reclaim = _closed_m5_reclaim(recent.iloc[:2], direction, retest_at)
    if reclaim is None:
        return None
    touch = last.low if direction == "BUY" else last.high
    if (
        not pullback_still_confirmed(direction, touch, reclaim.level)
        and pullback_still_confirmed(direction, last.open, reclaim.level)
        and pullback_still_confirmed(direction, last.close, reclaim.level)
        and pullback_still_confirmed(direction, bid, reclaim.level)
    ):
        return PullbackConfirmation(retest_at.isoformat(), reclaim.level, reclaim.bar_open)
    return None


@dataclass(frozen=True)
class EntryConfirmationResult:
    confirmed: bool
    score_ratio: float  # 0.0 to 1.0
    order_type: str     # "MARKET" or "LIMIT"
    entry_price: float
    spread_ok: bool
    reasons: list[str] = field(default_factory=list)


class EntryConfirmer:
    """Standardized M5/M1 confirmation gate applied uniformly to every strategy signal."""

    def confirm(
        self,
        direction: str,
        defn: InstrumentDefinition,
        mtf: MTFAnalysisResult,
        snapshot: MarketSnapshot,
    ) -> EntryConfirmationResult:
        if direction not in ("BUY", "SELL"):
            return EntryConfirmationResult(False, 0.0, "MARKET", snapshot.tick.mid, False, ["No trade direction"])

        spread_ok = snapshot.spread_pips_or_points <= defn.max_spread_pips_or_points
        entry_px = snapshot.tick.ask if direction == "BUY" else snapshot.tick.bid
        entry_px = snapshot.spec.normalize_price(entry_px)

        if not spread_ok:
            return EntryConfirmationResult(
                confirmed=False,
                score_ratio=0.0,
                order_type="MARKET",
                entry_price=entry_px,
                spread_ok=False,
                reasons=[
                    f"Spread {snapshot.spread_pips_or_points:.3f} exceeds max {defn.max_spread_pips_or_points:.3f}"
                ],
            )

        m5 = mtf.timeframes.get("M5")
        m1 = mtf.timeframes.get("M1")
        if m5 is None and m1 is None:
            return EntryConfirmationResult(False, 0.0, "MARKET", entry_px, True, ["Missing M5/M1 closed candles"])

        points = 0.0
        max_points = 5.0
        reasons: list[str] = []

        for tf_item, weight in ((m5, 1.0), (m1, 0.8)):
            if tf_item is None:
                continue
            tf_score, tf_reasons = self._score_ltf(direction, tf_item)
            points += tf_score * weight
            reasons.extend(tf_reasons)

        # Normalize against the available timeframes' weighted maximum.
        denom = (1.0 if m5 is not None else 0.0) * max_points + (0.8 if m1 is not None else 0.0) * max_points
        ratio = min(1.0, points / denom) if denom > 0 else 0.0
        confirmed = ratio >= 0.45 and spread_ok
        if confirmed:
            reasons.append(f"LTF entry confirmed ({ratio:.0%}) at {entry_px}")
        else:
            reasons.append(f"Insufficient M5/M1 entry confirmation ({ratio:.0%})")

        return EntryConfirmationResult(
            confirmed=confirmed,
            score_ratio=round(ratio, 3),
            order_type="MARKET",
            entry_price=entry_px,
            spread_ok=spread_ok,
            reasons=reasons,
        )

    @staticmethod
    def _score_ltf(direction: str, tf_item: TimeframeAnalysis) -> tuple[float, list[str]]:
        score = 0.0
        reasons: list[str] = []
        ind = tf_item.indicators
        pa = tf_item.price_action
        ms = tf_item.structure
        liq = tf_item.liquidity

        if direction == "BUY":
            if ind.trend_direction == "BULLISH" or ind.close > ind.ema_20:
                score += 1.25
                reasons.append(f"{tf_item.timeframe}: price above/aligned with EMA20")
            if pa.bias == "BULLISH" or pa.bullish_engulfing or pa.bullish_pin_bar or pa.bullish_momentum:
                score += 1.5
                reasons.append(f"{tf_item.timeframe}: bullish candle confirmation")
            if ms.bos_bullish or ms.choch_bullish or ms.trend == "BULLISH":
                score += 1.25
                reasons.append(f"{tf_item.timeframe}: bullish structure ({ms.structure_event})")
            if ind.macd_hist > 0 and 35.0 <= ind.rsi_14 <= 72.0:
                score += 0.5
            if liq.recent_sweep and liq.recent_sweep.direction == "BULLISH_SWEEP":
                score += 0.5
                reasons.append(f"{tf_item.timeframe}: bullish liquidity sweep")
        else:
            if ind.trend_direction == "BEARISH" or ind.close < ind.ema_20:
                score += 1.25
                reasons.append(f"{tf_item.timeframe}: price below/aligned with EMA20")
            if pa.bias == "BEARISH" or pa.bearish_engulfing or pa.bearish_pin_bar or pa.bearish_momentum:
                score += 1.5
                reasons.append(f"{tf_item.timeframe}: bearish candle confirmation")
            if ms.bos_bearish or ms.choch_bearish or ms.trend == "BEARISH":
                score += 1.25
                reasons.append(f"{tf_item.timeframe}: bearish structure ({ms.structure_event})")
            if ind.macd_hist < 0 and 28.0 <= ind.rsi_14 <= 65.0:
                score += 0.5
            if liq.recent_sweep and liq.recent_sweep.direction == "BEARISH_SWEEP":
                score += 0.5
                reasons.append(f"{tf_item.timeframe}: bearish liquidity sweep")

        return min(5.0, score), reasons
