from fx_trading_platform.market_data.eligibility import activity
from fx_trading_platform.tests.test_production_strategies import bars, momentum_close


def test_ranking_is_scale_independent_and_rejects_costs_and_inactivity():
    frame = momentum_close("M15", 60, 100)
    score, reason = activity(frame, .04, .2)
    assert reason == "eligible"
    frame[["open", "high", "low", "close"]] *= 100
    assert abs(activity(frame, 4., .2)[0] - score) < 1e-8
    assert not activity(frame, 30., .2)[0]
    assert not activity(bars("M15", 60), .01, .2)[0]


def test_activity_screen_can_report_its_own_gate_measurements():
    frame = momentum_close("M15", 60, 100)
    details = {}
    score, reason = activity(frame, .04, .2, details=details)
    assert score > 0 and reason == "eligible"
    assert details["timeframe"] == "M15"
    assert details["spread_price"] == .04
    assert details["atr_price"] > 0
    assert details["atr_source_timestamp"] == frame.timestamp.iloc[-1].isoformat()
    assert details["spread_to_atr"] == .04 / details["atr_price"]
    assert details["fraction"] == .2 and details["outcome"] == "pass"
