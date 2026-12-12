"""Point-in-time interpretation of attributable macro observations."""

import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from fx_trading_platform.economic_calendar.calendar_service import release_difference
from fx_trading_platform.config.instruments import InstrumentDefinition
from fx_trading_platform.fundamental_analysis.fundamental_engine import InstrumentFundamentalContext
from fx_trading_platform.gold_analysis.gold_engine import GoldIntelligenceReport

TOPICS = {
    "Economic growth": r"\b(gdp|gross domestic product|pmi|industrial production|retail sales)\b",
    "Rate differentials": r"\b(rate differential|yield spread|policy divergence)s?\b",
    "Risk sentiment": r"\b(risk[- ]on|risk[- ]off|risk appetite|risk aversion)\b",
    "Real yields": r"\b(real yields?|tips yields?)\b",
    "Inflation": r"\b(cpi|ppi|pce|inflation)\b",
    "Employment": r"\b(payrolls?|employment|unemployment|jobless|jobs|wages?)\b",
    "Central bank policy": r"\b(fomc|ecb|boe|boj|rba|rbnz|boc|snb|central bank|rate decision|monetary policy)\b",
    "Interest-rate expectations": r"\b(rate cuts?|rate hikes?|rate expectations|policy expectations|rate futures|ois)\b",
    "Treasury yields": r"\b(treasur(?:y|ies)|real yields?|bond yields?)\b",
    "USD strength": r"\b(dxy|dollar index|us dollar|usd)\b",
    "Geopolitics and safe-haven demand": r"\b(geopoliti\w*|safe[- ]haven|conflict|sanctions|ceasefire|war)\b",
}


@dataclass(frozen=True)
class MacroObservation:
    title: str
    source: str
    available_at: datetime
    topics: tuple[str, ...]
    entities: tuple[str, ...]
    actual: str | None = None
    forecast: str | None = None
    direction: str = "UNAVAILABLE"
    surprise: tuple[float, str] | None = None
    source_credibility: float | None = None
    freshness: float | None = None


@dataclass(frozen=True)
class MacroAssessment:
    outlook: str
    summary: str
    observations: tuple[MacroObservation, ...]
    missing_topics: tuple[str, ...]
    gold_drivers: tuple[str, ...]
    currency_strength_difference: float
    blackout: str | None
    has_data: bool = False
    bias_score: float = 0.0
    news_quality_score: float = 0.0


def _timestamp(value: object) -> datetime | None:
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.utcoffset() is not None else None


def _entities(value: object) -> tuple[str, ...]:
    try:
        parsed = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        return ()
    return tuple(str(item).upper() for item in parsed) if isinstance(parsed, (list, tuple)) else ()


class MacroAnalyst:
    @staticmethod
    def collect(news: list[dict], events: list[dict], as_of: datetime) -> tuple[MacroObservation, ...]:
        """Use current stored values only from the time their current version was available."""
        observations = []
        for rows, published_key, observed_key in (
            (news, "published_at", "fetched_at"), (events, "scheduled_at", "updated_at")
        ):
            for row in rows:
                published, observed = _timestamp(row.get(published_key)), _timestamp(row.get(observed_key))
                if published is None or observed is None or max(published, observed) > as_of:
                    continue
                title = str(row.get("title") or "")
                topics = tuple(topic for topic, pattern in TOPICS.items() if re.search(pattern, title, re.I))
                if published_key == "scheduled_at":
                    if row.get("status") != "RELEASED" or published < as_of - timedelta(days=14):
                        continue
                    entities = (str(row.get("currency", "")).upper(),)
                    surprise = release_difference(row.get("actual"), row.get("forecast"))
                    observation = MacroObservation(
                        title, str(row.get("source") or "Calendar"), max(published, observed), topics or ("Economic release",),
                        entities, row.get("actual"), row.get("forecast"),
                        str(row.get("impact_direction") or "UNAVAILABLE") if surprise else "UNAVAILABLE",
                        surprise=surprise, freshness=2 ** (-(as_of-published).total_seconds()/604800),
                    )
                else:
                    if not topics:
                        continue
                    observation = MacroObservation(
                        title, str(row.get("source") or "News"), max(published, observed), topics,
                        _entities(row.get("currencies_json")), direction=str(row.get("sentiment") or "UNAVAILABLE")
                        if row.get("is_confirmed") else "UNAVAILABLE",
                        source_credibility=row.get("source_credibility"),
                        freshness=2 ** (-(as_of-published).total_seconds()/86400),
                    )
                observations.append(observation)
        return tuple(sorted(observations, key=lambda row: row.available_at, reverse=True))

    def evaluate(
        self, instrument: InstrumentDefinition, context: InstrumentFundamentalContext, as_of: datetime,
        observations: tuple[MacroObservation, ...], strength: float,
        gold: GoldIntelligenceReport | None, blackout: tuple[bool, str | None],
    ) -> MacroAssessment:
        currencies = {instrument.base_currency, instrument.quote_currency}
        relevant = tuple(
            row for row in observations if row.available_at <= as_of and
            (currencies.intersection(row.entities) or (instrument.is_gold and
             {"Treasury yields", "Geopolitics and safe-haven demand"}.intersection(row.topics)))
        )[:12]
        covered = {topic for row in relevant for topic in row.topics}
        return MacroAssessment(
            context.outlook, context.summary, relevant, tuple(topic for topic in TOPICS if topic not in covered),
            (gold.usd_context, gold.yield_rate_context, gold.safe_haven_demand, gold.inflation_context,
             *gold.notes) if gold is not None else (), strength,
            (blackout[1] or "Economic calendar blackout") if blackout[0] else None,
            context.has_data, context.bias_score, context.news_quality_score,
        )
