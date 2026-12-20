"""Financial news intelligence service using public central-bank, statistical, and market RSS feeds."""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Callable

import feedparser
import requests


from fx_trading_platform.pipeline import timed
from fx_trading_platform.config.settings import NewsSettings
from fx_trading_platform.database.repository import TradingRepository

logger = logging.getLogger("fx_trading_platform.news")

CURRENCIES = ("USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD", "XAU")

CURRENCY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "USD": ("usd", "federal reserve", "fed", "fomc", "powell", "us ", "u.s.", "united states", "bls", "bea", "non-farm", "nonfarm", "nfp", "treasury", "dollar"),
    "EUR": ("eur", "ecb", "european central bank", "lagarde", "eurozone", "euro area", "germany", "euro "),
    "GBP": ("gbp", "boe", "bank of england", "bailey", "uk ", "u.k.", "britain", "sterling", "pound"),
    "JPY": ("jpy", "boj", "bank of japan", "ueda", "japan", "yen"),
    "CHF": ("chf", "snb", "swiss national bank", "schlegel", "switzerland", "franc"),
    "CAD": ("cad", "boc", "bank of canada", "macklem", "canada", "loonie"),
    "AUD": ("aud", "rba", "reserve bank of australia", "bullock", "australia", "aussie"),
    "NZD": ("nzd", "rbnz", "reserve bank of new zealand", "orr", "new zealand", "kiwi"),
    "XAG": ("silver", "xag"),
    "XAU": ("gold", "xau", "bullion", "safe haven", "safe-haven", "precious metal", "treasury yield", "real yield"),
}

HIGH_IMPORTANCE_KEYWORDS = (
    "rate decision", "interest rate", "fomc", "cpi", "inflation", "non-farm", "nonfarm", "nfp",
    "payroll", "gdp", "ppi", "unemployment", "employment", "monetary policy", "central bank",
    "retail sales", "pmi", "powell", "lagarde", "bailey", "ueda", "war", "tariff", "sanction",
)

BULLISH_TERMS = ("hike", "hawkish", "beats", "stronger", "accelerates", "surge", "rises", "growth", "resilient", "safe-haven demand", "cuts rates" if False else "tightening")
BEARISH_TERMS = ("cut", "dovish", "misses", "weaker", "slows", "cools", "falls", "contraction", "recession", "easing", "slump")
SPECULATIVE_TERMS = ("rumor", "rumour", "reportedly", "sources say", "could consider", "speculation", "unconfirmed", "might")


@dataclass(frozen=True)
class NewsSourceSpec:
    name: str
    url: str
    credibility: float
    category: str  # CENTRAL_BANK, OFFICIAL_STATS, FINANCIAL_PRESS


DEFAULT_NEWS_SOURCES: tuple[NewsSourceSpec, ...] = (
    NewsSourceSpec("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml", 0.98, "CENTRAL_BANK"),
    NewsSourceSpec("ECB", "https://www.ecb.europa.eu/rss/press.html", 0.98, "CENTRAL_BANK"),
    NewsSourceSpec("Bank of England", "https://www.bankofengland.co.uk/rss/news", 0.96, "CENTRAL_BANK"),
    NewsSourceSpec("Bank of Japan", "https://www.boj.or.jp/en/rss/whatsnew.xml", 0.96, "CENTRAL_BANK"),
    NewsSourceSpec("SNB", "https://www.snb.ch/public/en/rss/pressrel", 0.96, "CENTRAL_BANK"),
    NewsSourceSpec("Bank of Canada", "https://www.bankofcanada.ca/content_type/press-releases/feed/", 0.96, "CENTRAL_BANK"),
    NewsSourceSpec("RBA", "https://www.rba.gov.au/rss/rss-cb-media-releases.xml", 0.96, "CENTRAL_BANK"),
    NewsSourceSpec("RBNZ", "https://www.rbnz.govt.nz/feeds/news", 0.95, "CENTRAL_BANK"),
    NewsSourceSpec("US BLS", "https://www.bls.gov/feed/bls_latest.rss", 0.97, "OFFICIAL_STATS"),
    NewsSourceSpec("US BEA", "https://apps.bea.gov/rss/rss.xml", 0.97, "OFFICIAL_STATS"),
    NewsSourceSpec("FXStreet", "https://www.fxstreet.com/rss/news", 0.80, "FINANCIAL_PRESS"),
    NewsSourceSpec("Yahoo Finance Gold", "https://finance.yahoo.com/rss/headline?s=GC=F,EURUSD=X", 0.78, "FINANCIAL_PRESS"),
)


@dataclass(frozen=True)
class NewsArticle:
    article_hash: str
    title: str
    source: str
    source_credibility: float
    published_at: datetime
    url: str
    summary: str
    currencies: list[str]
    instruments: list[str]
    importance: str       # HIGH, MEDIUM, LOW
    expected_impact: str  # BULLISH, BEARISH, MIXED, NEUTRAL
    sentiment: str        # BULLISH, BEARISH, NEUTRAL
    is_confirmed: bool


@dataclass(frozen=True)
class NewsFetchSummary:
    fetched_count: int
    new_stored_count: int
    sources_succeeded: list[str]
    sources_failed: dict[str, str]
    has_coverage: bool
    conflicting_currencies: list[str] = field(default_factory=list)


class NewsIntelligenceService:
    """Fetches, validates, deduplicates, classifies, and persists financial news without API keys."""

    def __init__(
        self,
        settings: NewsSettings,
        repository: TradingRepository,
        sources: tuple[NewsSourceSpec, ...] = DEFAULT_NEWS_SOURCES,
        http_getter: Callable[[str, int], str] | None = None,
    ) -> None:
        self.settings = settings
        self._repo = repository
        self.sources = sources
        self._http_getter = http_getter or self._default_http_get
        self.last_fetch_summary: NewsFetchSummary | None = None

    @staticmethod
    def _default_http_get(url: str, timeout: int) -> str:
        resp = requests.get(
            url,
            timeout=timeout,
            headers={"User-Agent": "FXGoldTradingDesk/1.0 (+public-rss-reader)"},
        )
        resp.raise_for_status()
        return resp.text

    @timed("news")
    def refresh(self, now_utc: datetime | None = None) -> NewsFetchSummary:
        """Poll configured public sources with per-source fault isolation and deduplication."""
        if not self.settings.enabled:
            summary = NewsFetchSummary(0, 0, [], {"disabled": "News disabled in settings"}, False)
            self.last_fetch_summary = summary
            return summary

        ref_now = now_utc or datetime.now(timezone.utc)
        cutoff = ref_now - timedelta(hours=self.settings.max_article_age_hours)

        succeeded: list[str] = []
        failed: dict[str, str] = {}
        seen_normalized_titles: set[str] = set()
        articles: list[NewsArticle] = []

        for src in self.sources:
            try:
                raw_xml = self._http_getter(src.url, self.settings.request_timeout_seconds)
                parsed = feedparser.parse(raw_xml)
                usable = False
                for entry in parsed.entries[:25]:
                    article = self._parse_entry(entry, src, ref_now)
                    if article is None or article.published_at < cutoff:
                        continue
                    if not article.currencies:
                        continue
                    usable = True
                    norm_title = self._normalize_title(article.title)
                    if norm_title in seen_normalized_titles:
                        continue
                    seen_normalized_titles.add(norm_title)
                    articles.append(article)
                if usable:
                    succeeded.append(src.name)
                else:
                    failed[src.name] = "No fresh relevant articles"
            except Exception as exc:
                failed[src.name] = str(exc)
                logger.debug("News source %s unavailable: %s", src.name, exc)

        records = []
        for art in articles:
            records.append(
                {
                    "article_hash": art.article_hash,
                    "title": art.title,
                    "source": art.source,
                    "source_credibility": art.source_credibility,
                    "published_at": art.published_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "url": art.url,
                    "summary": art.summary,
                    "currencies": art.currencies,
                    "instruments": art.instruments,
                    "importance": art.importance,
                    "expected_impact": art.expected_impact,
                    "sentiment": art.sentiment,
                    "is_confirmed": art.is_confirmed,
                    "raw": {"source": art.source},
                }
            )
        stored_new = self._repo.upsert_news_articles(records) if records else 0

        conflicts = self.detect_conflicting_reports(articles)
        summary = NewsFetchSummary(
            fetched_count=len(articles),
            new_stored_count=stored_new,
            sources_succeeded=succeeded,
            sources_failed=failed,
            has_coverage=len(succeeded) > 0,
            conflicting_currencies=conflicts,
        )
        self.last_fetch_summary = summary
        return summary

    def get_active_news(self, now_utc: datetime | None = None, limit: int = 100) -> tuple[bool, list[dict]]:
        """Return (has_coverage, fresh_articles) avoiding stale items."""
        ref_now = now_utc or datetime.now(timezone.utc)
        cutoff = ref_now - timedelta(hours=self.settings.max_article_age_hours)
        rows = self._repo.get_recent_news(limit=limit)
        fresh: list[dict] = []
        available = set(self.last_fetch_summary.sources_succeeded) if self.last_fetch_summary else set()
        for r in rows:
            if not self.settings.enabled or r.get("source") not in available:
                continue
            try:
                pub = datetime.fromisoformat(str(r["published_at"]).replace("Z", "+00:00"))
                if cutoff <= pub <= ref_now:
                    fresh.append(r)
            except Exception:
                continue
        has_coverage = bool(self.settings.enabled and fresh and self.last_fetch_summary and self.last_fetch_summary.has_coverage)
        return has_coverage, fresh

    @staticmethod
    def detect_conflicting_reports(articles: list[NewsArticle]) -> list[str]:
        """Flag currencies that have both BULLISH and BEARISH high/medium items in the same window."""
        sentiments_by_ccy: dict[str, set[str]] = {}
        for art in articles:
            if art.sentiment in ("BULLISH", "BEARISH") and art.importance in ("HIGH", "MEDIUM"):
                for ccy in art.currencies:
                    sentiments_by_ccy.setdefault(ccy, set()).add(art.sentiment)
        return sorted(ccy for ccy, s in sentiments_by_ccy.items() if "BULLISH" in s and "BEARISH" in s)

    def _parse_entry(self, entry: dict, src: NewsSourceSpec, ref_now: datetime) -> NewsArticle | None:
        title = str(entry.get("title", "")).strip()
        if not title:
            return None
        summary_raw = str(entry.get("summary", entry.get("description", ""))).strip()
        summary = re.sub(r"<[^>]+>", " ", summary_raw)
        summary = re.sub(r"\s+", " ", summary).strip()[:600]
        url = str(entry.get("link", "")).strip()

        pub_dt = self._parse_timestamp(entry)
        if pub_dt is None or pub_dt > ref_now:
            # Do not fabricate freshness if source provided no valid timestamp
            return None

        text_blob = f" {title} {summary} ".lower()
        currencies = [ccy for ccy, kws in CURRENCY_KEYWORDS.items()
                      if any(re.search(r"(?<![a-z])"+re.escape(kw.strip())+r"(?![a-z])", text_blob) for kw in kws)]
        # Explicit quoted ISO pairs cover catalogue currencies outside the keyword dictionary.
        for pair, instrument in getattr(self, "instruments", {}).items():
            if re.search(r"\b"+re.escape(pair[:3])+r"[/ -]?"+re.escape(pair[3:])+r"\b", text_blob, re.I):
                for leg in (instrument.base_currency, instrument.quote_currency):
                    if leg not in currencies:
                        currencies.append(leg)
        if not currencies and src.name == "Federal Reserve":
            currencies = ["USD"]
        elif not currencies and src.name == "ECB":
            currencies = ["EUR"]
        elif not currencies and src.name == "Bank of England":
            currencies = ["GBP"]
        elif not currencies and src.name == "Bank of Japan":
            currencies = ["JPY"]

        instruments = self._map_currencies_to_instruments(currencies)
        importance = "HIGH" if any(k in text_blob for k in HIGH_IMPORTANCE_KEYWORDS) or src.category == "CENTRAL_BANK" else "MEDIUM"
        is_confirmed = (
            src.category == "CENTRAL_BANK" and bool(summary) and bool(url)
            and any(term in text_blob for term in ("decided to", "voted to", "announced", "published"))
            and not any(term in text_blob for term in SPECULATIVE_TERMS)
        )

        bull_hits = sum(1 for t in BULLISH_TERMS if t in text_blob)
        bear_hits = sum(1 for t in BEARISH_TERMS if t in text_blob)
        if bull_hits > bear_hits:
            sentiment = "BULLISH"
            impact = "BULLISH"
        elif bear_hits > bull_hits:
            sentiment = "BEARISH"
            impact = "BEARISH"
        else:
            sentiment = "NEUTRAL"
            impact = "MIXED" if (bull_hits > 0 and bear_hits > 0) else "NEUTRAL"

        norm = self._normalize_title(title)
        art_hash = hashlib.sha256(f"{norm}|{pub_dt.strftime('%Y-%m-%dT%H')}".encode("utf-8")).hexdigest()

        return NewsArticle(
            article_hash=art_hash,
            title=title,
            source=src.name,
            source_credibility=src.credibility,
            published_at=pub_dt,
            url=url,
            summary=summary,
            currencies=currencies,
            instruments=instruments,
            importance=importance,
            expected_impact=impact,
            sentiment=sentiment,
            is_confirmed=is_confirmed,
        )

    @staticmethod
    def _parse_timestamp(entry: dict) -> datetime | None:
        for key in ("published", "updated", "pubDate"):
            val = entry.get(key)
            if val:
                try:
                    dt = parsedate_to_datetime(str(val))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    return dt.astimezone(timezone.utc)
                except Exception:
                    try:
                        dt = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
                        if dt.tzinfo is None:
                            dt = dt.replace(tzinfo=timezone.utc)
                        return dt.astimezone(timezone.utc)
                    except Exception:
                        continue
        struct = entry.get("published_parsed") or entry.get("updated_parsed")
        if struct:
            try:
                return datetime(*struct[:6], tzinfo=timezone.utc)
            except Exception:
                return None
        return None

    @staticmethod
    def _normalize_title(title: str) -> str:
        return re.sub(r"[^a-z0-9 ]", "", title.lower()).strip()

    def _map_currencies_to_instruments(self, currencies: list[str]) -> list[str]:
        if not currencies:
            return []
        affected: list[str] = []
        ccy_set = set(currencies)
        for canonical, defn in getattr(self, "instruments", {}).items():
            if defn.base_currency in ccy_set or defn.quote_currency in ccy_set:
                affected.append(canonical)
        return affected
