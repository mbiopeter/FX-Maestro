from dataclasses import replace
from datetime import datetime, timedelta, timezone

from fx_trading_platform.financial_engineering.quantitative import QuantitativeAnalyst, QuantitativeObservation


def _sample():
    anchor = datetime(2024, 1, 1, tzinfo=timezone.utc)
    rows = []
    for index in range(200):
        at = anchor + timedelta(hours=index)
        score = (70, 76, 82, 88, 94)[index % 5]
        pnl = 12.0 if score >= 82 else -10.0
        rows.append(QuantitativeObservation("EURUSD", "smc", "LONDON", "TRENDING", "NEUTRAL",
                                            at, at + timedelta(hours=3), score, pnl, pnl / 10, "BACKTEST"))
    return anchor + timedelta(hours=210), rows


def test_walk_forward_purges_open_outcomes_and_only_predicts_after_fit():
    as_of, rows = _sample()
    analyst = QuantitativeAnalyst()
    future = replace(rows[0], outcome_at=as_of + timedelta(hours=1), net_pnl=100_000)
    assert analyst.calibrate(rows[:50], as_of, "BACKTEST") is None
    result = analyst.calibrate(rows, as_of, "BACKTEST")
    assert result == analyst.calibrate([*rows, future], as_of, "BACKTEST")
    assert result.validated and len(result.folds) == 4
    assert all(f.training_rows == sum(r.outcome_at < f.cutoff for r in rows) for f in result.folds)
    assert result.probability(94, as_of) > result.probability(70, as_of)
    assert result.probability(94, as_of - timedelta(seconds=1)) is None
    assert result.probability(100, as_of) is None


def test_cohort_is_mode_and_outcome_bounded():
    as_of, rows = _sample()
    analyst = QuantitativeAnalyst()
    before = rows[12].outcome_at
    result = analyst.edge.cohorts([*rows, replace(rows[0], mode="LIVE")], before, "BACKTEST")
    edge = result[("strategy by symbol and regime", "smc · EURUSD · TRENDING")]
    assert edge.trades == 12
    assert edge.expectancy == 1
    assert edge.max_realized_drawdown == 20
    assert edge.win_interval_95[0] < edge.win_rate < edge.win_interval_95[1]


def test_calibration_history_survives_restart_and_respects_as_of(tmp_path):
    from fx_trading_platform.database.repository import TradingRepository

    as_of, rows = _sample()
    model = QuantitativeAnalyst().calibrate(rows, as_of, "BACKTEST")
    path = tmp_path / "trades.db"
    model_id = TradingRepository(path).save_calibration(model)
    reopened = TradingRepository(path)
    assert model.sample_size == 200
    assert reopened.latest_calibration("BACKTEST", as_of) == (model_id, model)
    assert reopened.latest_calibration("LIVE", as_of) is None
    assert reopened.latest_calibration("BACKTEST", as_of - timedelta(seconds=1)) is None


def test_uncertainty_and_new_dimensions_require_observed_data():
    _, rows = _sample()
    analyst = QuantitativeAnalyst()
    assert analyst.edge.metrics(rows).expectancy_interval_95 is None
    separated = [replace(r, decision_at=r.decision_at+timedelta(days=i),
                         outcome_at=r.outcome_at+timedelta(days=i), volatility="HIGH",
                         entry_cost="low", management_policy="dynamic") for i, r in enumerate(rows)]
    cohorts = analyst.edge.cohorts(separated, separated[-1].outcome_at+timedelta(days=1), "BACKTEST")
    for key in [("volatility", "HIGH"), ("entry_cost", "low"), ("management_policy", "dynamic")]:
        metric = cohorts[key]
        low, high = metric.expectancy_interval_95
        assert low < metric.expectancy < high


def test_session_cohorts_follow_each_local_clock():
    from fx_trading_platform.financial_engineering.quantitative import session_at
    def session(month, day, hour):
        return session_at(datetime(2026, month, day, hour, tzinfo=timezone.utc))
    assert session(1, 12, 12) == "LONDON"
    assert session(1, 12, 13) == "LONDON_NY_OVERLAP"
    assert session(3, 16, 15) == "LONDON_NY_OVERLAP"
    assert session(7, 13, 15) == "NEW_YORK"
    assert session(7, 13, 7) == "LONDON"
