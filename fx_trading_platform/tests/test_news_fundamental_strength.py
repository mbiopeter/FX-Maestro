"""Unit tests for news intelligence, economic calendar, fundamental analysis, and currency strength."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from fx_trading_platform.config.instruments import get_instrument_definition
from fx_trading_platform.config.settings import NewsSettings
from fx_trading_platform.currency_strength import CurrencyStrengthEngine
from fx_trading_platform.database import TradingRepository
from fx_trading_platform.economic_calendar import EconomicCalendarService
from fx_trading_platform.fundamental_analysis import FundamentalAnalysisEngine
from fx_trading_platform.news_intelligence import NewsIntelligenceService, NewsSourceSpec
from fx_trading_platform.technical_analysis import MultiTimeframeAnalyzer
from fx_trading_platform.tests.mock_mt5 import generate_synthetic_ohlcv

SAMPLE_RSS = """<?xml version="1.0" encoding="UTF-8" ?>
<rss version="2.0"><channel>
  <item>
    <title>Federal Reserve signals hawkish stance as US CPI beats forecast</title>
    <link>https://www.federalreserve.gov/newsevents/pressreleases/monetary20261208a.htm</link>
    <pubDate>Tue, 08 Dec 2026 08:30:00 GMT</pubDate>
    <description>FOMC officials noted inflation growth remains resilient.</description>
  </item>
  <item>
    <title>Federal Reserve signals hawkish stance as US CPI beats forecast!</title>
    <link>https://www.federalreserve.gov/dup</link>
    <pubDate>Tue, 08 Dec 2026 08:35:00 GMT</pubDate>
    <description>Duplicate headline test.</description>
  </item>
  <item>
    <title>Old Eurozone report from last month</title>
    <link>https://www.ecb.europa.eu/old</link>
    <pubDate>Tue, 01 Nov 2026 08:30:00 GMT</pubDate>
    <description>Outdated article should be ignored.</description>
  </item>
</channel></rss>"""

SAMPLE_CALENDAR_JSON = json.dumps(
    [
        {
            "title": "Non-Farm Employment Change",
            "country": "USD",
            "date": "2026-12-08T10:15:00Z",
            "impact": "High",
            "actual": "250K",
            "forecast": "190K",
            "previous": "180K",
        },
        {
            "title": "ECB Press Conference",
            "country": "EUR",
            "date": "2026-12-08T13:45:00Z",
            "impact": "High",
            "actual": "",
            "forecast": "",
            "previous": "",
        },
    ]
)


def test_news_dedup_age_filter_and_unavailable_handling(tmp_path: Path):
    repo = TradingRepository(tmp_path / "news.db")
    now = datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)

    # Failing source => has_coverage is False (never treated as neutral)
    failing_svc = NewsIntelligenceService(
        NewsSettings(),
        repo,
        sources=(NewsSourceSpec("Fed", "https://example.com/rss", 0.98, "CENTRAL_BANK"),),
        http_getter=lambda url, t: (_ for _ in ()).throw(RuntimeError("network down")),
    )
    fail_sum = failing_svc.refresh(now_utc=now)
    assert fail_sum.has_coverage is False

    # Valid RSS => duplicate removed, outdated article filtered
    ok_svc = NewsIntelligenceService(
        NewsSettings(),
        repo,
        sources=(NewsSourceSpec("Federal Reserve", "https://example.com/rss", 0.98, "CENTRAL_BANK"),),
        http_getter=lambda url, t: SAMPLE_RSS,
    )
    ok_sum = ok_svc.refresh(now_utc=now)
    assert ok_sum.has_coverage is True
    assert ok_sum.fetched_count == 1
    assert ok_sum.new_stored_count == 1

    has_cov, articles = ok_svc.get_active_news(now_utc=now)
    assert has_cov is True
    assert len(articles) == 1
    assert articles[0]["sentiment"] == "BULLISH"


def test_economic_calendar_surprise_and_blackout(tmp_path: Path):
    repo = TradingRepository(tmp_path / "cal.db")
    cal = EconomicCalendarService(
        NewsSettings(blackout_before_high_impact_minutes=30, blackout_after_high_impact_minutes=15),
        repo,
        http_getter=lambda url, t: SAMPLE_CALENDAR_JSON,
    )
    events = cal.refresh()
    assert len(events) == 2
    nfp = [e for e in events if "Non-Farm" in e.title][0]
    assert nfp.status == "RELEASED"
    assert nfp.impact_direction == "BULLISH"

    # Inside NFP blackout window (10:15 UTC +/-)
    blocked, reason = cal.is_in_blackout(["XAU", "USD"], now_utc=datetime(2026, 12, 8, 10, 5, tzinfo=timezone.utc))
    assert blocked is True
    assert reason is not None

    # Outside blackout window
    blocked2, _ = cal.is_in_blackout(["EUR", "USD"], now_utc=datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc))
    assert blocked2 is False


def test_fundamental_and_currency_strength(tmp_path: Path):
    repo = TradingRepository(tmp_path / "fa.db")
    fund_engine = FundamentalAnalysisEngine(repo)

    # No news coverage -> UNAVAILABLE
    no_data = fund_engine.analyze_currencies([], [], has_news_coverage=False, persist=False)
    assert no_data["USD"].outlook == "UNAVAILABLE"

    # With bullish USD news + released NFP
    news_rows = [
        {
            "currencies_json": '["USD"]',
            "source_credibility": 0.98,
            "importance": "HIGH",
            "is_confirmed": 1,
            "sentiment": "BULLISH",
            "source": "Federal Reserve",
            "title": "Fed hawkish",
        }
    ]
    econ_rows = [
        {
            "currency": "USD",
            "status": "RELEASED",
            "importance": "HIGH",
            "impact_direction": "BULLISH",
            "title": "NFP",
            "actual": "250K",
            "forecast": "190K",
        }
    ]
    outlooks = fund_engine.analyze_currencies(news_rows, econ_rows, has_news_coverage=True, persist=True)
    assert outlooks["USD"].outlook == "BULLISH"
    eurusd_ctx = fund_engine.evaluate_instrument(get_instrument_definition("EURUSD"), outlooks)
    assert eurusd_ctx.outlook == "UNAVAILABLE" and not eurusd_ctx.has_data
    news_rows.append({**news_rows[0], "currencies_json": '["EUR"]', "sentiment": "NEUTRAL",
                      "source": "ECB", "title": "ECB keeps rates unchanged"})
    verified = fund_engine.analyze_currencies(news_rows, econ_rows, True, persist=False)
    assert fund_engine.evaluate_instrument(get_instrument_definition("EURUSD"), verified).outlook == "BEARISH"

    # Currency strength ranking (Gold excluded from Forex 1..8)
    mtf_analyzer = MultiTimeframeAnalyzer()
    eur_df = pd.DataFrame(generate_synthetic_ohlcv("EURUSDm", "H1", count=160, start_price=1.10, drift=-0.0004, volatility=0.0005, seed=3))
    eur_df["timestamp"] = pd.to_datetime(eur_df["time"], unit="s", utc=True)
    xau_df = pd.DataFrame(generate_synthetic_ohlcv("XAUUSDm", "H1", count=160, start_price=2640.0, drift=0.5, volatility=1.5, seed=4))
    xau_df["timestamp"] = pd.to_datetime(xau_df["time"], unit="s", utc=True)

    mtf_map = {
        "EURUSD": mtf_analyzer.analyze_all("EURUSD", {"H1": eur_df}),
        "XAUUSD": mtf_analyzer.analyze_all("XAUUSD", {"H1": xau_df}),
    }
    cs_engine = CurrencyStrengthEngine(repo)
    ranks = cs_engine.compute(mtf_map, outlooks, persist=True)
    assert len(ranks) == 8
    assert "XAU" not in ranks
    assert ranks["USD"].rank < ranks["EUR"].rank


def test_weekly_feed_health(tmp_path):
    now = datetime(2026, 12, 8, 10, 5, tzinfo=timezone.utc)
    feed = iter([SAMPLE_CALENDAR_JSON, SAMPLE_CALENDAR_JSON, "[]"])
    cal = EconomicCalendarService(NewsSettings(), TradingRepository(tmp_path / "db"),
                                  http_getter=lambda *_: next(feed))
    assert cal.health(now) == "UNAVAILABLE"
    cal.refresh(now)
    assert cal.health(now) == "AVAILABLE"
    assert cal.health(now.replace(hour=12)) == "STALE"
    later = now.replace(day=15)
    cal.refresh(later)
    assert cal.health(later) == "OUT_OF_COVERAGE"
    cal.refresh(later)
    assert cal.health(later) == "UNAVAILABLE"


def test_empty_and_future_only_feeds_fail_coverage(tmp_path):
    now = datetime(2026, 12, 8, 8, tzinfo=timezone.utc)
    for xml in ("<rss><channel/></rss>", SAMPLE_RSS):
        svc = NewsIntelligenceService(
            NewsSettings(), TradingRepository(tmp_path / "news.db"),
            sources=(NewsSourceSpec("Fed", "https://example.com/rss", .98, "CENTRAL_BANK"),),
            http_getter=lambda url, t: xml,
        )
        assert not svc.refresh(now).has_coverage
        assert svc.get_active_news(now) == (False, [])
