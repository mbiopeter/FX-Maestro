from datetime import datetime, timedelta, timezone

import pytest

from fx_trading_platform.financial_engineering.reviews import review_trade

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def test_process_review_independent_of_profit():
    trade = dict(trade_id="case", symbol="EURUSD", mode="DEMO", strategy_name="trend_following",
                 direction="BUY", closed_at=NOW.isoformat(), commission=-1, swap=0, profit=11, r_multiple=1,
                 close_reason="SL", entry_price=100, close_price=101)
    snapshot = {"entry": {"initial_sl": 99, "signal_evidence": {"position_thesis": {"level": 99.5}}},
                "state": {"highest_r": 8.1, "lowest_r": -.1}}
    result = review_trade(trade, {}, [], None, snapshot=snapshot)
    assert result.experience["excursion_band"] == 8 and result.experience["winner_band"] is None
    assert result.experience["capture"] == pytest.approx(1 / 8.1)
    assert any(f["category"] == "Potential mistake" for f in result.experience["findings"])
    snapshot["state"] = {"highest_r": .4, "lowest_r": -.5}
    opening = dict(action_type="OPEN_DEAL", status="FILLED", raw_json='{"execution_quality":{"fill_verified":true}}')
    loss = review_trade(dict(trade, profit=-9, r_multiple=-1, close_price=99), {}, [opening], None, snapshot=snapshot)
    assert loss.outcome == "LOSS"
    assert any(f["category"] == "Market uncertainty" for f in loss.experience["findings"])
    missing = review_trade(trade, None, [], None)
    assert missing.experience["mfe_r"] is None and missing.experience["initial_tp"] is None
