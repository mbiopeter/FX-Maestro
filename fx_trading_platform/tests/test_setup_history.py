from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from fx_trading_platform.financial_engineering.quantitative import QuantitativeObservation
from fx_trading_platform.financial_engineering.setup_history import Scope, adjustments, cohort, local_session

NOW = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
SCOPE = Scope("a", "DEMO", "aligned", "v1")


def history():
    for i in range(90):
        at = NOW - timedelta(days=100-i, hours=10)
        yield ("a", QuantitativeObservation(
            "EURUSD", "smc", "unused", "REVERSAL", "BULLISH", at, at+timedelta(minutes=10),
            80., 10., 1., "DEMO", "NORMAL", "cheap", "v1", "aligned", "BUY",
            confirmation="efficient", trade_id=str(i)))


def test_causal_support_and_negative_expectancy():
    rows = list(history())
    key = cohort(rows[0][1])
    assert adjustments(rows, SCOPE, NOW) == {key: .05}
    assert not adjustments(rows[:-1], SCOPE, NOW)
    assert not adjustments(rows, SCOPE, rows[-1][1].outcome_at)
    assert not adjustments(rows, SCOPE, NOW + timedelta(days=20000))
    assert not adjustments(rows[:60] + [(a, replace(r, realized_r=-1)) for a, r in rows[60:]], SCOPE, NOW)
    assert adjustments([(a, replace(r, realized_r=-1)) for a, r in rows], SCOPE, NOW)[key] == -.05
    with pytest.raises(ValueError):
        adjustments(rows + rows, SCOPE, NOW)


@pytest.mark.parametrize("change", [dict(mode="SHADOW"), dict(mode="LIVE"),
    dict(symbol="XAUUSD"), dict(direction="SELL"), dict(policy_version="intraday"),
    dict(management_policy="v2"), dict(entry_cost=None), dict(confirmation="sweep"),
    dict(volatility="EXPANSION"), dict(fundamentals="BEARISH"), dict(regime="TRENDING")])
def test_no_cross_cohort_pooling(change):
    rows = list(history())
    assert not adjustments(rows[:-1]+[("a", replace(rows[-1][1], **change))], SCOPE, NOW)
    assert not adjustments(rows, replace(SCOPE, account="other"), NOW)


def test_session_dst_mismatch_weeks():
    assert local_session(NOW) == "LONDON"
    assert local_session(NOW.replace(month=3, day=17)) == "LONDON_NY"
    assert local_session(NOW.replace(hour=7)) == "OTHER"
    assert local_session(NOW.replace(month=7, hour=7)) == "LONDON"


def test_purge_overlapping_training_labels_and_age():
    rows = list(history())
    boundary = rows[60][1].decision_at
    rows[0] = ("a", replace(rows[0][1], outcome_at=boundary))
    assert not adjustments(rows, SCOPE, NOW)
