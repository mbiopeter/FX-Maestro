from datetime import datetime, timezone

from fx_trading_platform.config.instruments import get_instrument_definition
from fx_trading_platform.financial_engineering.macro import MacroAnalyst
from fx_trading_platform.fundamental_analysis.fundamental_engine import InstrumentFundamentalContext


def test_macro_uses_release_versions_and_headlines_only_after_observation():
    as_of = datetime(2025, 1, 5, 12, tzinfo=timezone.utc)
    article = dict(title="US Treasury yields rise", source="Test", currencies_json='["USD"]',
                   published_at="2025-01-05T09:00:00Z", fetched_at="2025-01-05T10:00:00Z",
                   is_confirmed=1, sentiment="BULLISH")
    event = dict(title="CPI", source="Test calendar", currency="USD", status="RELEASED",
                 scheduled_at="2025-01-05T10:00:00Z", updated_at="2025-01-05T11:00:00Z",
                 actual="3.1%", forecast="3.0%", impact_direction="BULLISH")
    analyst = MacroAnalyst()
    rows = analyst.collect([article, dict(article, fetched_at="2025-01-05T13:00:00Z")],
                           [event, dict(event, updated_at="2025-01-06T00:00:00Z")], as_of)
    result = analyst.evaluate(
        get_instrument_definition("EURUSD"),
        InstrumentFundamentalContext("EURUSD", "BEARISH", -.4, True, "USD strength", .7),
        as_of, rows, -.2, None, (True, "CPI blackout"),
    )
    assert [r.title for r in result.observations] == ["CPI", "US Treasury yields rise"]
    assert result.observations[0].actual == "3.1%"
    assert "Employment" in result.missing_topics
    assert result.blackout == "CPI blackout"


def test_surprise_units_and_ambiguity():
    from fx_trading_platform.economic_calendar.calendar_service import release_difference

    assert release_difference("1.2M", "950K") == (250000, "units")
    assert release_difference("3.1%", "3%") == (.1, "percentage points")
    assert release_difference("3%", "3") is None
    assert release_difference("2-4%", "3%") is None
    assert release_difference("N/A", "0") is None
