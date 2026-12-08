"""Dedicated XAUUSD intelligence engine combining macro drivers, session volatility, liquidity, and price action."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from fx_trading_platform.technical_analysis.mtf_analyzer import MarketCondition, MTFAnalysisResult


@dataclass(frozen=True)
class GoldIntelligenceReport:
    symbol: str
    session_name: str               # ASIAN, LONDON, LONDON_NY_OVERLAP, NEW_YORK, ROLLOVER
    session_tradable: bool
    usd_context: str                # WEAK_USD, STRONG_USD, NEUTRAL_USD, UNKNOWN
    yield_rate_context: str         # DOVISH_RATES, HAWKISH_RATES, NEUTRAL_RATES, UNKNOWN
    safe_haven_demand: str          # ELEVATED, NORMAL, LOW, UNKNOWN
    inflation_context: str          # RISING, COOLING, NEUTRAL, UNKNOWN
    macro_bias: str                 # BULLISH, BEARISH, NEUTRAL, UNAVAILABLE
    macro_score: float              # -1.0 to +1.0
    technical_bias: str             # BULLISH, BEARISH, NEUTRAL
    price_action_confirmed: bool
    h1_atr_dollars: float
    atr_regime: str                 # NORMAL, ELEVATED, ABNORMAL_SPIKE, COMPRESSED
    spread_dollars: float
    spread_acceptable: bool
    sl_buffer_dollars: float
    key_support_levels: list[float]
    key_resistance_levels: list[float]
    min_rr_required: float
    notes: list[str] = field(default_factory=list)


class GoldAnalysisEngine:
    """First-class XAUUSD analytical profile independent of Forex currency-strength assumptions."""

    def __init__(
        self,
        max_spread_dollars: float = 0.55,
        max_atr_ratio: float = 2.4,
        min_atr_dollars: float = 1.2,
    ) -> None:
        self.max_spread_dollars = max_spread_dollars
        self.max_atr_ratio = max_atr_ratio
        self.min_atr_dollars = min_atr_dollars

    def classify_session(self, now_utc: datetime | None = None) -> tuple[str, bool]:
        dt = now_utc or datetime.now(timezone.utc)
        hour = dt.hour
        if 22 <= hour or hour < 1:
            return "ROLLOVER", False
        if 1 <= hour < 7:
            return "ASIAN", True
        if 7 <= hour < 12:
            return "LONDON", True
        if 12 <= hour < 17:
            return "LONDON_NY_OVERLAP", True
        return "NEW_YORK", True

    def analyze(
        self,
        mtf: MTFAnalysisResult,
        spread_dollars: float,
        usd_strength_score: float | None = None,
        news_items: list[dict] | None = None,
        fundamental_gold_bias: float | None = None,
        has_news_coverage: bool = False,
        now_utc: datetime | None = None,
    ) -> GoldIntelligenceReport:
        """
        Evaluate XAUUSD macro drivers, volatility regime, session, and price-action confirmation.
        Does NOT blindly invert USD strength or assume geopolitical events are automatically bullish
        without price-action confirmation.
        """
        session_name, session_ok = self.classify_session(now_utc)
        notes: list[str] = []

        h1 = mtf.timeframes.get("H1") or next(iter(mtf.timeframes.values()))
        h4 = mtf.timeframes.get("H4")
        d1 = mtf.timeframes.get("D1")

        atr_val = h1.indicators.atr_14
        atr_ratio = h1.indicators.atr_ratio
        if atr_ratio >= self.max_atr_ratio:
            atr_regime = "ABNORMAL_SPIKE"
            notes.append(f"Gold ATR ratio {atr_ratio:.2f}x exceeds threshold {self.max_atr_ratio:.2f}x")
        elif atr_ratio >= 1.45:
            atr_regime = "ELEVATED"
        elif atr_val < self.min_atr_dollars:
            atr_regime = "COMPRESSED"
            notes.append(f"Gold H1 ATR ${atr_val:.2f} below active threshold ${self.min_atr_dollars:.2f}")
        else:
            atr_regime = "NORMAL"

        spread_ok = spread_dollars <= self.max_spread_dollars
        if not spread_ok:
            notes.append(f"Gold spread ${spread_dollars:.3f} exceeds max ${self.max_spread_dollars:.3f}")

        # Macro driver parsing from verified news/fundamental inputs
        usd_ctx = "UNKNOWN"
        if usd_strength_score is not None:
            if usd_strength_score >= 0.25:
                usd_ctx = "STRONG_USD"
            elif usd_strength_score <= -0.25:
                usd_ctx = "WEAK_USD"
            else:
                usd_ctx = "NEUTRAL_USD"

        yield_ctx = "UNKNOWN"
        safe_haven = "UNKNOWN"
        inflation_ctx = "UNKNOWN"
        macro_score = 0.0
        driver_signals = 0

        if has_news_coverage and news_items:
            for item in news_items:
                title = f"{item.get('title', '')} {item.get('summary', '')}".lower()
                sentiment = str(item.get("sentiment", "NEUTRAL")).upper()

                if any(k in title for k in ("fed", "fomc", "powell", "treasury", "yield", "rate cut", "rate hike")):
                    driver_signals += 1
                    if any(k in title for k in ("rate cut", "dovish", "yields fall", "lower yields", "pause")):
                        yield_ctx = "DOVISH_RATES"
                        macro_score += 0.35
                    elif any(k in title for k in ("rate hike", "hawkish", "yields rise", "higher for longer")):
                        yield_ctx = "HAWKISH_RATES"
                        macro_score -= 0.35

                if any(k in title for k in ("geopolit", "conflict", "war", "safe haven", "safe-haven", "tariff", "central bank gold")):
                    driver_signals += 1
                    safe_haven = "ELEVATED"
                    if sentiment == "BULLISH" or "gold" in title or "safe" in title:
                        macro_score += 0.25

                if any(k in title for k in ("cpi", "inflation", "pce", "ppi")):
                    driver_signals += 1
                    if any(k in title for k in ("hot", "rises", "accelerates", "sticky")):
                        inflation_ctx = "RISING"
                    elif any(k in title for k in ("cools", "eases", "slows", "below forecast")):
                        inflation_ctx = "COOLING"

        if fundamental_gold_bias is not None:
            macro_score = (macro_score + fundamental_gold_bias) / (2.0 if driver_signals > 0 else 1.0)
            driver_signals += 1

        # USD context adds measured weight (not an automatic inverse rule)
        if usd_ctx == "WEAK_USD":
            macro_score += 0.15
        elif usd_ctx == "STRONG_USD":
            macro_score -= 0.15

        macro_score = max(-1.0, min(1.0, macro_score))
        if not has_news_coverage and fundamental_gold_bias is None:
            macro_bias = "UNAVAILABLE"
            notes.append("Gold macro/news data unavailable; cannot assume neutral macro context.")
        elif macro_score >= 0.20:
            macro_bias = "BULLISH"
        elif macro_score <= -0.20:
            macro_bias = "BEARISH"
        else:
            macro_bias = "NEUTRAL"

        # Technical bias & mandatory price-action confirmation
        tech_bias = mtf.primary_bias if mtf.primary_bias != "NEUTRAL" else mtf.htf_bias
        pa_confirmed = (
            (tech_bias == "BULLISH" and h1.price_action.bias == "BULLISH")
            or (tech_bias == "BEARISH" and h1.price_action.bias == "BEARISH")
            or (
                mtf.entry_bias == tech_bias
                and tech_bias in ("BULLISH", "BEARISH")
                and (h1.structure.bos_bullish or h1.structure.bos_bearish or h1.liquidity.recent_sweep is not None)
            )
        )
        if not pa_confirmed:
            notes.append("Awaiting gold price-action confirmation on H1/M5 before qualifying setup.")

        # Support & resistance levels from H4/H1 swings and zones
        supports: list[float] = []
        resistances: list[float] = []
        for tf_res in (d1, h4, h1):
            if tf_res is None:
                continue
            if tf_res.structure.last_swing_low:
                supports.append(tf_res.structure.last_swing_low)
            if tf_res.structure.last_swing_high:
                resistances.append(tf_res.structure.last_swing_high)
            if tf_res.supply_demand.nearest_demand:
                supports.append(tf_res.supply_demand.nearest_demand.top)
            if tf_res.supply_demand.nearest_supply:
                resistances.append(tf_res.supply_demand.nearest_supply.bottom)

        supports = sorted({round(p, 3) for p in supports if p < h1.indicators.close}, reverse=True)[:4]
        resistances = sorted({round(p, 3) for p in resistances if p > h1.indicators.close})[:4]

        # Gold-specific SL buffer (wider in London/NY overlap or elevated ATR)
        buffer_mult = 0.45 if session_name == "LONDON_NY_OVERLAP" or atr_regime == "ELEVATED" else 0.35
        sl_buffer = round(max(0.8, atr_val * buffer_mult), 3)
        min_rr = 2.2 if atr_regime in ("ELEVATED", "ABNORMAL_SPIKE") or mtf.countertrend_warning else 2.0

        if h1.condition == MarketCondition.ABNORMAL_VOLATILITY:
            notes.append("Gold showing abnormal volatility; stricter filters applied.")

        return GoldIntelligenceReport(
            symbol="XAUUSD",
            session_name=session_name,
            session_tradable=session_ok,
            usd_context=usd_ctx,
            yield_rate_context=yield_ctx,
            safe_haven_demand=safe_haven,
            inflation_context=inflation_ctx,
            macro_bias=macro_bias,
            macro_score=round(macro_score, 3),
            technical_bias=tech_bias,
            price_action_confirmed=pa_confirmed,
            h1_atr_dollars=round(atr_val, 3),
            atr_regime=atr_regime,
            spread_dollars=round(spread_dollars, 3),
            spread_acceptable=spread_ok,
            sl_buffer_dollars=sl_buffer,
            key_support_levels=supports,
            key_resistance_levels=resistances,
            min_rr_required=min_rr,
            notes=notes,
        )
