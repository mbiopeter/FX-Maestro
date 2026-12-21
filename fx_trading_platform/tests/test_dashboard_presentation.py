"""Dashboard rendering against disposable records only."""
from copy import deepcopy
import json
from pathlib import Path

from streamlit.testing.v1 import AppTest

from fx_trading_platform.dashboard.presentation import details, record, text


def test_nested_displays_preserve_precision_order_and_input():
    payload = {"signed_stop_risk_pct": {"CHF": -0.25, "SGD": 0.5},
               "evidence": [json.dumps({"state": "APPROVED", "entry_price": 1.12345678}),
                            "{'reason': 'Price < invalidation', 'days': (1, 2)}"],
               "first_seen": "2026-01-01T22:04:05.321Z", "last_seen": None,
               "<script>": ["<b>test</b>", False, 0]}
    original = deepcopy(payload)
    html = details(payload)
    for value in ("-0.25%", "0.50%", "1.12345678", "Price &lt; invalidation", "2026-01-02 01:04:05.321 EAT",
                  "Unavailable", "&lt;script&gt;", "&lt;b&gt;", "No", "status-up"):
        assert value in html
    assert "<script>" not in html and "{" not in html and "[" not in html
    assert payload == original
    assert record("damaged") == {}
    assert text("Rejected "+json.dumps({"status": "WAIT"})+" at gateway") == "Rejected Status — WAIT at gateway"
    assert text([1.1, 1.2], "Demand") == "1.1 – 1.2"
    assert text("2026-01-02 01:04:05 EAT") == "2026-01-02 01:04:05 EAT"


def _thesis():
    import streamlit as st
    from types import SimpleNamespace as NS
    from fx_trading_platform.dashboard.financial_views import render_thesis_health

    position = {
        "entry": {"entry_analysis": {"supporting": ["Higher low"], "contradictory": ["Falling volume"]},
                  "signal_evidence": {"entry_reasons": [{"side": "BULLISH"}]}},
        "assessment": {"market": {"timeframes": {"M5": {"demand": [1.11,1.12], "sweep": {"level": 1.13}}}},
                       "thesis": {"state": "ACTIVE", "level": 1.1}},
        "observed_at": None,
    }
    history = ([{"observed_at": "2026-01-01T00:00:00Z", "state": "ACTIVE", "action": "WAIT",
                 "evidence_json": None}],
               [{"created_at": None, "status": "UNCERTAIN", "action": "TRAIL_STOP",
                 "broker_json": '{"comment":{"issue":"No reply"}}', "request_json": None}])
    repo = NS(get_open_theses=lambda mode: [dict(ticket=7, trade_id="t", symbol="EURUSD",
                                                  direction="BUY", thesis_state="ACTIVE")],
              get_position_intelligence=lambda _: position, get_position_management_history=lambda _: history)
    render_thesis_health(st, NS(repository=repo, settings=NS(trading_mode=NS(value="DEMO"),
                         trade_management=NS(adaptive_management_enabled=True, position_poll_seconds=10))))


def test_partial_position_and_nested_broker_history():
    app = AppTest.from_function(_thesis, default_timeout=30).run()
    assert not app.exception and not app.get("json")
    assert any("awaiting verification" in x.value for x in app.warning)
    assert any("Structural invalidation" in x.value for x in app.markdown)
    assert any("Falling volume" in x.value for x in app.caption)
    cells = [str(value) for frame in app.dataframe for value in frame.value.to_numpy().flatten()]
    assert "1.11 – 1.12" in cells and "Issue — No reply" in cells
    assert "2026-01-01 03:00:00 EAT" in cells
    assert not any("{" in value or "[" in value for value in cells)


def test_populated_monitoring_panels(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from fx_trading_platform.tests.test_terminal import make_orchestrator, AppSettings, terminal

    orch = make_orchestrator(AppSettings(base_dir=tmp_path))
    assert orch.initialize()
    monkeypatch.setattr(terminal, "active_orchestrator", orch)
    orch.risk_manager.settlements = {"net_realized": 12.5, "withdrawals": -10}
    orch.risk_manager.last_exposure = {"gross_stop_risk_pct": 0.5, "signed_stop_risk_pct": {"CHF": -0.25}}
    orch._last_cycle = SimpleNamespace(diagnostics={"screening": {"CHFSGD": "stale quote"},
                                                   "data_skips": {"stale quote": 1}})
    app = AppTest.from_file(Path(__file__).parents[1]/"dashboard"/"app.py", default_timeout=30).run()
    assert not app.exception and not app.get("json")
    assert any("12.50" in x.value for x in app.markdown)
    assert app.dataframe[0].value.iloc[0]["Eligibility / reason"] == "stale quote"
    app.segmented_control(key="terminal_navigation").set_value("Intelligence").run()
    assert not app.exception and not app.get("json")
    assert any("-0.25%" in x.value for x in app.markdown)
    monkeypatch.setattr(orch.repository, "get_system_logs", lambda **kwargs: [
        dict(module="gateway", message='Timeout {"attempt":2}', created_at=None,
             details_json=json.dumps({"responses": [{"reason": "No connection"}]}))])
    app.segmented_control(key="terminal_navigation").set_value("Controls").run()
    assert not app.exception and not app.get("json")
    assert any("Attempt — 2" in x.value for x in app.markdown)
    assert any("No connection" in x.value for x in app.markdown)


def _preview():
    import streamlit as st
    from types import SimpleNamespace as NS
    from fx_trading_platform.config import AppSettings
    from fx_trading_platform.risk_management.profiles import preview

    account = NS(equity=800., balance=800., margin_free=701., margin=99., leverage=50,
                 currency="USD", ledger_identity="sample")
    settings = AppSettings(_env_file=None, trading_mode="DEMO")
    orch = NS(settings=settings, mt5_client=NS(get_account_info=lambda: account, is_connected=True),
              repository=NS(bind_ledger=lambda *_: True), _latest_signals={})
    before = settings.risk.model_dump()
    preview(st, orch)
    assert settings.risk.model_dump() == before


def test_auto_configuration_shows_exact_preview_without_applying():
    app = AppTest.from_function(_preview, default_timeout=30).run()
    app.button[0].click().run()
    assert not app.exception and not app.get("json")
    limits = app.dataframe[0].value
    assert list(limits) == ["Limit", "Current", "Proposed"]
    assert "0.4381%" in limits["Proposed"].tolist()


def test_shared_cards_keep_nested_values_and_safe_status_labels():
    from fx_trading_platform.dashboard.presentation import alert, card, metrics, status

    payload = {"confidence_basis": {"observations": [0, False, None],
                                    "entry_price": 1.123456789012345,
                                    "risk_pct": 0.438123456789},
               "warnings": ["<script>unavailable</script>"]}
    original = deepcopy(payload)
    rendered = card("Strategy setup", payload)
    assert "1.123456789012345" in rendered
    assert "0.438123456789%" in rendered
    assert "Confidence basis" in rendered
    assert "fx-alert" in rendered and "Warning" in rendered
    assert "&lt;script&gt;" in rendered and "<script>" not in rendered
    assert payload == original
    for value in ("SUCCESS", "REJECTED", "PENDING", "UNAVAILABLE", "WARNING", "CRITICAL"):
        assert value in status(value) and "evidence-badge" in status(value)
    assert "role=\"note\"" in alert("Connection", "No reply", severity="error")
    grid = metrics([("Balance", "123456789012345.123456789", "Account <value>", "flat")])
    assert "123456789012345.123456789" in grid and "Account &lt;value&gt;" in grid


def test_tables_expand_to_content_and_keep_numeric_cells():
    from types import SimpleNamespace
    from fx_trading_platform.dashboard.presentation import table

    rendered = []
    table(SimpleNamespace(dataframe=lambda data, **kwargs: rendered.append((data, kwargs))),
          [{"entry_price": 1.123456789012345, "evidence": {"status": "PENDING"}}])
    data, options = rendered[0]
    assert options["height"] == "content"
    assert data[0]["entry_price"] == 1.123456789012345
    assert data[0]["evidence"] == "Status — PENDING"
