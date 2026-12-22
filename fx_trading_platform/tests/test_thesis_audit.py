import json

from fx_trading_platform.database.repository import TradingRepository


def test_repeated_assessments_and_once_only_closure(tmp_path):
    repo = TradingRepository(tmp_path / "audit.db")
    opened = "2026-12-21T10:00:00+00:00"
    repo.insert_trade(dict(trade_id="t", ticket=1, magic_number=1, symbol="EURUSD", broker_symbol="EURUSD",
                           direction="BUY", volume=.04, entry_price=1.1, sl_price=1.09, tp_price=1.12,
                           strategy_name="ma_trend", opened_at=opened, mode="DEMO"))
    repo.initialize_position_intelligence("t", {}, opened)
    state = {"health": "INVALIDATED"}
    report = dict(bar="", thesis=dict(state="INVALIDATED", level=1.095, evidence=["EMA reversal"]),
                  management=dict(action="HOLD", reason="Spread"), quote=1.1)
    assert repo.save_position_assessment("t", opened, state, report)
    later = "2026-12-21T10:00:10+00:00"
    assert repo.save_position_assessment("t", later, state, dict(report, quote=1.101))
    assert not repo.save_position_assessment("t", opened, state, report)
    assert repo.get_position_intelligence("t")["state"]["first_invalidation"]["observed_at"] == opened
    events, _ = repo.get_position_management_history("t")
    assert [json.loads(e["evidence_json"])["quote"] for e in events] == [1.101, 1.1]
    close = dict(trade_id="t", close_price=1.101, profit=4, commission=-1, swap=-.5, r_multiple=.2,
                 close_reason="SL", closed_at="2026-12-21T10:00:11Z", broker_deals=[{"ticket": 2}])
    assert repo.update_trade_on_close(**close)
    assert not repo.update_trade_on_close(**close)
    assert not repo.save_position_assessment("t", "2026-12-21T10:00:12+00:00", state, report)
    with repo.connection() as conn:
        rows = conn.execute("SELECT thesis_json FROM financial_thesis_events WHERE state='COMPLETED'").fetchall()
    assert len(rows) == 1
    completed = json.loads(rows[0][0])
    assert completed["net"] == 2.5
    assert completed["last_assessment"]["observed_at"] == later
