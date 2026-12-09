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
    app = AppTest.from_function(_render_advisory_card).run()
    assert not app.exception
    assert [metric.value for metric in app.metric] == ["Ranging", "WAIT", "WAIT", "0.0/100"]
    assert any(text.value == "Await levels" for text in app.markdown)
