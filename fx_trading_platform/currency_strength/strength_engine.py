"""Currency strength engine combining multi-pair technical strength, momentum, and fundamentals."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from fx_trading_platform.config.instruments import get_instrument_definition
from fx_trading_platform.database.repository import TradingRepository
from fx_trading_platform.fundamental_analysis.fundamental_engine import MAJOR_CURRENCIES, CurrencyFundamentalOutlook
from fx_trading_platform.technical_analysis.mtf_analyzer import MTFAnalysisResult


@dataclass(frozen=True)
class CurrencyStrengthItem:
    currency: str
    technical_score: float    # -1.0 to +1.0
    fundamental_score: float  # -1.0 to +1.0
    combined_score: float     # -1.0 to +1.0
    rank: int                 # 1 = strongest, 8 = weakest
    momentum_delta: float     # change vs prior calculation
    pair_count: int


class CurrencyStrengthEngine:
    """Ranks the 8 major Forex currencies (excluding XAUUSD from Forex ranking)."""

    def __init__(self, repository: TradingRepository) -> None:
        self._repo = repository

    def compute(
        self,
        mtf_by_symbol: dict[str, MTFAnalysisResult],
        fundamental_by_currency: dict[str, CurrencyFundamentalOutlook],
        persist: bool = True,
    ) -> dict[str, CurrencyStrengthItem]:
        """Calculate relative technical + fundamental strength and rank currencies 1..8."""
        previous = {r["currency"]: float(r["combined_score"]) for r in self._repo.get_latest_currency_strength()}
        tech_accum: dict[str, list[float]] = {c: [] for c in MAJOR_CURRENCIES}

        for canonical, mtf in mtf_by_symbol.items():
            defn = get_instrument_definition(canonical)
            if defn is None or defn.is_metal:
                continue  # Never force Gold/Silver into Forex currency ranking
            h1 = mtf.timeframes.get("H1")
            h4 = mtf.timeframes.get("H4")
            ref = h1 or h4
            if ref is None:
                continue

            # Signed technical strength from trend direction, strength, and RSI deviation
            sign = 1.0 if ref.indicators.trend_direction == "BULLISH" else (-1.0 if ref.indicators.trend_direction == "BEARISH" else 0.0)
            rsi_component = max(-0.4, min(0.4, (ref.indicators.rsi_14 - 50.0) / 50.0))
            pair_score = max(-1.0, min(1.0, sign * ref.indicators.trend_strength * 0.7 + rsi_component * 0.3))

            if defn.base_currency in tech_accum:
                tech_accum[defn.base_currency].append(pair_score)
            if defn.quote_currency in tech_accum:
                tech_accum[defn.quote_currency].append(-pair_score)

        raw_items: list[tuple[str, float, float, float, int]] = []
        for ccy in MAJOR_CURRENCIES:
            vals = tech_accum[ccy]
            tech_score = sum(vals) / len(vals) if vals else 0.0
            fund = fundamental_by_currency.get(ccy)
            fund_score = fund.bias_score if (fund and fund.has_data) else 0.0
            combined = 0.65 * tech_score + 0.35 * fund_score if (fund and fund.has_data) else tech_score
            raw_items.append((ccy, tech_score, fund_score, combined, len(vals)))

        raw_items.sort(key=lambda x: x[3], reverse=True)

        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        results: dict[str, CurrencyStrengthItem] = {}
        db_records: list[dict] = []

        for rank, (ccy, tech_s, fund_s, comb_s, p_count) in enumerate(raw_items, start=1):
            delta = comb_s - previous.get(ccy, comb_s)
            item = CurrencyStrengthItem(
                currency=ccy,
                technical_score=round(tech_s, 3),
                fundamental_score=round(fund_s, 3),
                combined_score=round(comb_s, 3),
                rank=rank,
                momentum_delta=round(delta, 3),
                pair_count=p_count,
            )
            results[ccy] = item
            db_records.append(
                {
                    "currency": ccy,
                    "technical_score": item.technical_score,
                    "fundamental_score": item.fundamental_score,
                    "combined_score": item.combined_score,
                    "rank": item.rank,
                    "momentum_delta": item.momentum_delta,
                    "details": {"pair_count": p_count},
                    "calculated_at": now_iso,
                }
            )

        if persist and db_records:
            self._repo.insert_currency_strength_batch(db_records)
        return results

    @staticmethod
    def pair_differential(
        base_ccy: str,
        quote_ccy: str,
        strength_map: dict[str, CurrencyStrengthItem],
    ) -> float:
        """Positive => base stronger than quote (bullish pair alignment)."""
        b = strength_map.get(base_ccy)
        q = strength_map.get(quote_ccy)
        if not b or not q:
            return 0.0
        return round(b.combined_score - q.combined_score, 3)
