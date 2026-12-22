from streamlit.testing.v1 import AppTest


def _render_advisory_card():
    import streamlit as st
    from types import SimpleNamespace
    from fx_trading_platform.dashboard.financial_views import render_financial_section

    report = {
        "regime": {"primary": "RANGING", "direction": "NEUTRAL", "volatility": "NORMAL", "evidence": ["ADX 12"]},
        "narrative": {"summary": "Range holds", "continuation": "Wait for a breakout", "reversal": "Wait for a sweep",
                      "bullish": [], "bearish": []},
        "macro": {"summary": "Unavailable", "blackout": None, "gold_drivers": [],
                  "observations": [], "missing_topics": ["Employment"]},
        "recommendation": "WAIT", "authoritative_decision": "WAIT", "score": 0,
        "reason": "No setup", "as_of": "2025-01-01T00:00:00+00:00", "version": "director-v1",
        "supporting": [], "contradictory": [], "scenarios": [{
            "role": "ALTERNATIVE", "bias": "BULLISH", "state": "UNAVAILABLE", "confidence": "LOW",
            "activation": "Await levels", "trigger": 1.2, "objective": None, "invalidation": None,
        }],
    }
    orch = SimpleNamespace(
        repository=SimpleNamespace(get_latest_financial_analyses=lambda mode: {"EURUSD": report}),
        settings=SimpleNamespace(trading_mode=SimpleNamespace(value="DEMO")),
        latest_financial_analyses={},
    )
    render_financial_section(st, orch, "Intelligence")


def test_intelligence_renders_archived_reports_and_partial_scenario_levels():
    app = AppTest.from_function(_render_advisory_card, default_timeout=30).run()
    assert not app.exception
    assert [metric.value for metric in app.metric] == ["Ranging", "WAIT", "WAIT", "0.0/100"]
    assert any(text.value == "Await levels" for text in app.markdown)


def _render_open_position():
    from types import SimpleNamespace

    import streamlit as st

    from fx_trading_platform.dashboard.financial_views import render_thesis_health

    record = {
        "entry": {"provenance": "entry-time inputs", "entry_reason": "Breakout confirmed",
                  "entry_price": 1.1, "initial_sl": 1.099, "recorded_tp": 1.103},
        "assessment": {"thesis": {"state": "STRENGTHENING", "confidence": 80, "evidence": ["M5 continuation break"]},
                       "management": {"action": "TRAIL_STOP", "current_r": 1.75, "reason": "Confirmed higher low"},
                       "stop": 1.1, "target": 1.103},
        "observed_at": "2026-01-05T10:00:00+00:00",
    }
    orch = SimpleNamespace(
        repository=SimpleNamespace(
            get_open_theses=lambda mode: [
                {"trade_id": "trade", "ticket": 100, "symbol": "EURUSD", "direction": "BUY", "thesis_state": "STRENGTHENING"}
            ],
            get_position_intelligence=lambda trade: record,
            get_position_management_history=lambda trade: ([], []),
        ),
        settings=SimpleNamespace(trading_mode=SimpleNamespace(value="DEMO"),
                                 trade_management=SimpleNamespace(adaptive_management_enabled=True, position_poll_seconds=10)),
    )
    render_thesis_health(st, orch)


def test_open_position_dashboard_shows_thesis_confidence_and_proposed_action():
    app = AppTest.from_function(_render_open_position, default_timeout=30).run()
    assert not app.exception
    assert [metric.value for metric in app.metric] == ["Strengthening", "80/100", "Trail Stop"]
    assert any("assessment is stale" in item.value for item in app.warning)
    assert any(item.value == "Breakout confirmed" for item in app.markdown)
