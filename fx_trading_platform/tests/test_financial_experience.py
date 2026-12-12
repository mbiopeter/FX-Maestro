from dataclasses import replace
from datetime import datetime, timedelta, timezone

from fx_trading_platform.financial_engineering.experience import EXECUTION_MODES, entry_experience, learn_setups, summarize_exit_lessons
from fx_trading_platform.financial_engineering.quantitative import QuantitativeObservation


NOW = datetime(2026, 12, 8, 14, tzinfo=timezone.utc)
KEY = ("trend_following", "XAUUSD", "TRENDING")


def rows_for_setup():
    for block in (165, 105, 45):
        for day in range(10):
            decision = NOW - timedelta(days=block - day)
            yield QuantitativeObservation(
                KEY[1], KEY[0], "LONDON", KEY[2], "NEUTRAL",
                decision, decision + timedelta(hours=1), 78, -15, -.5, "DEMO",
            )


def test_learning_requires_recent_independent_days_and_mode_matched_available_outcomes():
    rows = list(rows_for_setup())
    duplicates = [rows[0]] * 30
    premature = [replace(row, outcome_at=NOW, realized_r=100) for row in rows]
    other_mode = [replace(row, mode="LIVE", realized_r=100) for row in rows]
    lesson = learn_setups([*rows, *duplicates, *premature, *other_mode], NOW, "DEMO")[KEY]
    assert lesson.assessment == "CAUTION"
    assert lesson.decision_days == 30 and lesson.trades == 60
    assert learn_setups(rows[:20], NOW, "DEMO")[KEY].assessment == "COLLECTING"
    assert learn_setups(rows, NOW + timedelta(days=60), "DEMO")[KEY].assessment == "COLLECTING"
    changed = [*rows[:20], *(replace(row, realized_r=.7, net_pnl=15) for row in rows[20:])]
    assert learn_setups(changed, NOW, "DEMO")[KEY].assessment == "MIXED"


def test_shared_experience_defers_marginal_entries_in_either_execution_mode():
    rows = [replace(row, mode="LIVE") if index % 2 else row for index, row in enumerate(rows_for_setup())]
    assert learn_setups(rows, NOW, "LIVE")[KEY].assessment == "COLLECTING"
    lesson = learn_setups(rows, NOW, EXECUTION_MODES)[KEY]
    assert lesson.assessment == "CAUTION"
    assert entry_experience(lesson, "DEMO", True, 76, 75)["defer"]
    assert not entry_experience(lesson, "DEMO", True, 77.5, 75)["defer"]
    assert not entry_experience(lesson, "DEMO", False, 76, 75)["defer"]
    assert entry_experience(lesson, "LIVE", True, 76, 75)["defer"]
    assert not entry_experience(lesson, "BACKTEST", True, 76, 75)["defer"]
    assert not entry_experience(None, "DEMO", True, 76, 75)["defer"]


def test_exit_lessons_keep_unresolved_rows_out_of_the_mean():
    base = {"Symbol": "XAUUSD", "Strategy": "trend_following", "Comparison": "Candidate exit"}
    observations = [
        {**base, "24h original bracket outcome": outcome, "Hold minus exit (account currency)": pnl}
        for outcome, pnl in (("Original target first", 10), ("Original stop first", -5), ("Unresolved", None))
    ]
    result, = summarize_exit_lessons(observations)
    assert result["Target reached first"] == result["Stop reached first"] == result["Unresolved or ambiguous"] == 1
    assert result["Mean hold minus exit"] == 2.5


def test_allocation_uses_supported_returns_then_concentration_and_cost():
    from types import SimpleNamespace as Row

    from fx_trading_platform.financial_engineering.allocation import priority

    def rank(symbol, spread, assessment):
        return priority(Row(canonical_symbol=symbol, entry_price=2, sl_price=1),
                        Row(tick=Row(spread_price=spread)), Row(assessment=assessment, mean_daily_r=.4),
                        [Row(symbol="AUDUSDm")])

    assert rank("EURUSD", .2, "SUPPORT") < rank("EURJPY", .1, "COLLECTING")
    assert rank("EURJPY", .2, "SUPPORT") < rank("EURUSD", .1, "SUPPORT")
    assert rank("EURJPY", .1, "SUPPORT") < rank("EURJPY", .2, "SUPPORT")


def test_correlation_uses_completed_contiguous_hours_and_signed_exposure():
    from types import SimpleNamespace

    import pandas as pd

    from fx_trading_platform.financial_engineering.allocation import aligned_correlations, redundant_exposure

    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    frame = pd.DataFrame({"timestamp": pd.date_range(end=now, periods=62, freq="h"),
                          "close": list(range(100, 161)) + [1]})
    other = frame.copy()
    other.loc[61, "close"] = 100000
    signal = SimpleNamespace(canonical_symbol="EURUSD", direction="BUY")
    corr = aligned_correlations({"EURUSD": frame, "GBPUSD": other}, now)
    assert redundant_exposure(signal, [("GBPUSD", "BUY")], corr)
    assert not redundant_exposure(signal, [("GBPUSD", "SELL")], corr)
    missing = aligned_correlations({"EURUSD": frame, "GBPUSD": other.drop(40)}, now)
    assert not redundant_exposure(signal, [("GBPUSD", "BUY")], missing)
