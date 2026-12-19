"""Fundamental analysis engine for major currencies and XAUUSD."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta

from fx_trading_platform.config.instruments import FIAT, InstrumentDefinition
from fx_trading_platform.database.repository import TradingRepository

MAJOR_CURRENCIES: tuple[str, ...] = ("USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD")


@dataclass(frozen=True)
class CurrencyFundamentalOutlook:
    currency: str
    outlook: str          # BULLISH, BEARISH, NEUTRAL, UNAVAILABLE
    bias_score: float     # -1.0 to +1.0
    surprise_score: float
    news_score: float
    has_data: bool
    summary: str
    drivers: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class InstrumentFundamentalContext:
    canonical_symbol: str
    outlook: str          # BULLISH, BEARISH, NEUTRAL, UNAVAILABLE
    bias_score: float     # -1.0 to +1.0 (for base vs quote)
    has_data: bool
    summary: str
    news_quality_score: float  # 0.0 to 1.0


class FundamentalAnalysisEngine:
    """Synthesizes verifiable news and economic surprises into fundamental currency & asset outlooks."""

    def __init__(self, repository: TradingRepository) -> None:
        self._repo = repository

    def analyze_currencies(
        self,
        news_articles: list[dict],
        economic_events: list[dict],
        has_news_coverage: bool,
        persist: bool = True,
        as_of: datetime | None = None,
    ) -> dict[str, CurrencyFundamentalOutlook]:
        """Compute fundamental outlook for each of the 8 major currencies + XAU."""
        covered = {leg for art in news_articles for leg in _parse_json_list(art.get("currencies_json", []))}
        entities = MAJOR_CURRENCIES + ("XAU", "XAG") + tuple(sorted((covered & FIAT) - set(MAJOR_CURRENCIES)))
        outlooks: dict[str, CurrencyFundamentalOutlook] = {}
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        for entity in entities:
            news_hits = 0
            news_score_sum = 0.0
            news_weight_sum = 0.0
            drivers: list[str] = []

            for art in news_articles:
                ccys = _parse_json_list(art.get("currencies_json", "[]"))
                if entity not in ccys:
                    continue
                cred = float(art.get("source_credibility", 0.5))
                imp = str(art.get("importance", "MEDIUM")).upper()
                imp_w = 1.5 if imp == "HIGH" else (1.0 if imp == "MEDIUM" else 0.5)
                confirmed_w = 1.0 if int(art.get("is_confirmed", 0)) == 1 else 0.5
                w = cred * imp_w * confirmed_w

                sent = str(art.get("sentiment", "NEUTRAL")).upper()
                val = 1.0 if sent == "BULLISH" else (-1.0 if sent == "BEARISH" else 0.0)
                news_score_sum += val * w
                news_weight_sum += w
                news_hits += 1
                if len(drivers) < 3:
                    drivers.append(f"[{art.get('source', 'News')}] {art.get('title', '')[:90]}")

            econ_hits = 0
            econ_score_sum = 0.0
            econ_target = "USD" if entity == "XAU" else entity
            for ev in economic_events:
                if as_of is not None:
                    try:
                        scheduled = datetime.fromisoformat(str(ev["scheduled_at"]).replace("Z", "+00:00"))
                        updated = datetime.fromisoformat(str(ev["updated_at"]).replace("Z", "+00:00"))
                        if not as_of-timedelta(days=7) <= scheduled <= updated <= as_of:
                            continue
                    except (KeyError, ValueError, TypeError):
                        continue
                if str(ev.get("currency", "")).upper() != econ_target:
                    continue
                if str(ev.get("status", "")).upper() != "RELEASED":
                    continue
                imp = str(ev.get("importance", "MEDIUM")).upper()
                w = 1.5 if imp == "HIGH" else 0.8
                direction = str(ev.get("impact_direction", "NEUTRAL")).upper()
                val = 1.0 if direction == "BULLISH" else (-1.0 if direction == "BEARISH" else 0.0)
                if entity == "XAU":
                    # Stronger USD data tends to weigh slightly on gold unless stagflationary, kept dampened
                    val *= -0.5
                econ_score_sum += val * w
                econ_hits += 1
                if len(drivers) < 5:
                    drivers.append(f"[Econ {ev.get('currency')}] {ev.get('title')} ({ev.get('actual')} vs {ev.get('forecast')})")

            news_score = (news_score_sum / news_weight_sum) if news_weight_sum > 0 else 0.0
            surprise_score = max(-1.0, min(1.0, econ_score_sum / max(1, econ_hits))) if econ_hits > 0 else 0.0
            has_data = has_news_coverage and news_hits > 0 and news_weight_sum > 0

            if not has_data:
                outlook_label = "UNAVAILABLE"
                combined = 0.0
                summary = f"No verified fundamental/news data available for {entity}."
            else:
                if news_hits > 0 and econ_hits > 0:
                    combined = 0.55 * news_score + 0.45 * surprise_score
                elif econ_hits > 0:
                    combined = surprise_score
                elif news_hits > 0:
                    combined = news_score
                else:
                    combined = 0.0

                combined = max(-1.0, min(1.0, combined))
                if combined >= 0.18:
                    outlook_label = "BULLISH"
                elif combined <= -0.18:
                    outlook_label = "BEARISH"
                else:
                    outlook_label = "NEUTRAL"
                summary = (
                    f"{entity} fundamental {outlook_label} (score={combined:+.2f}, "
                    f"news_items={news_hits}, econ_releases={econ_hits})."
                )

            item = CurrencyFundamentalOutlook(
                currency=entity,
                outlook=outlook_label,
                bias_score=round(combined, 3),
                surprise_score=round(surprise_score, 3),
                news_score=round(news_score, 3),
                has_data=has_data,
                summary=summary,
                drivers=drivers,
            )
            outlooks[entity] = item

            if persist:
                self._repo.insert_fundamental_analysis(
                    {
                        "entity": entity,
                        "asset_type": "COMMODITY" if entity == "XAU" else "CURRENCY",
                        "outlook": outlook_label,
                        "bias_score": item.bias_score,
                        "summary": summary,
                        "drivers": {"items": drivers, "news_hits": news_hits, "econ_hits": econ_hits},
                        "analyzed_at": now_iso,
                    }
                )

        return outlooks

    def evaluate_instrument(
        self,
        defn: InstrumentDefinition,
        currency_outlooks: dict[str, CurrencyFundamentalOutlook],
        gold_macro_score: float | None = None,
        gold_macro_bias: str | None = None,
    ) -> InstrumentFundamentalContext:
        """Compute pair-level fundamental bias (base minus quote) or dedicated XAUUSD context."""
        if defn.is_gold:
            if (gold_macro_bias in ("UNAVAILABLE", None) or gold_macro_score is None
                    or not all(currency_outlooks.get(k) and currency_outlooks[k].has_data for k in ("USD", "XAU"))):
                return InstrumentFundamentalContext(
                    canonical_symbol=defn.canonical,
                    outlook="UNAVAILABLE",
                    bias_score=0.0,
                    has_data=False,
                    summary="XAUUSD fundamental/news coverage unavailable.",
                    news_quality_score=0.0,
                )
            score = float(gold_macro_score or 0.0)
            return InstrumentFundamentalContext(
                canonical_symbol=defn.canonical,
                outlook=gold_macro_bias,
                bias_score=round(score, 3),
                has_data=True,
                summary=f"XAUUSD macro outlook {gold_macro_bias} (score={score:+.2f}).",
                news_quality_score=min(1.0, 0.5 + abs(score) * 0.5),
            )

        base = currency_outlooks.get(defn.base_currency)
        quote = currency_outlooks.get(defn.quote_currency)
        if not base or not quote or not base.has_data or not quote.has_data:
            return InstrumentFundamentalContext(
                canonical_symbol=defn.canonical,
                outlook="UNAVAILABLE",
                bias_score=0.0,
                has_data=False,
                summary=f"Fundamental data unavailable for {defn.canonical}.",
                news_quality_score=0.0,
            )

        diff = (base.bias_score if base.has_data else 0.0) - (quote.bias_score if quote.has_data else 0.0)
        diff = max(-1.0, min(1.0, diff))
        if diff >= 0.18:
            outlook = "BULLISH"
        elif diff <= -0.18:
            outlook = "BEARISH"
        else:
            outlook = "NEUTRAL"

        quality = 0.4 + 0.3 * (1.0 if base.drivers else 0.0) + 0.3 * (1.0 if quote.drivers else 0.0)
        return InstrumentFundamentalContext(
            canonical_symbol=defn.canonical,
            outlook=outlook,
            bias_score=round(diff, 3),
            has_data=True,
            summary=f"{defn.base_currency}({base.outlook}) vs {defn.quote_currency}({quote.outlook}) -> {outlook} ({diff:+.2f})",
            news_quality_score=round(quality, 3),
        )


def _parse_json_list(val: object) -> list[str]:
    if isinstance(val, list):
        return [str(x) for x in val]
    try:
        parsed = json.loads(str(val))
        return [str(x) for x in parsed] if isinstance(parsed, list) else []
    except Exception:
        return []
