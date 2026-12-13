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


@pytest.mark.parametrize("side", [1, -1])
def test_exit_observation_uses_next_quote_once_and_resumes(tmp_path, side):
    from types import SimpleNamespace
    from fx_trading_platform.database.repository import TradingRepository
    from fx_trading_platform.financial_engineering.shadow import observe_exits

    repo = TradingRepository(tmp_path / "ledger")
    trade = dict(trade_id="probe", symbol="EURUSD", broker_symbol="EURUSD", magic_number=42, mode="DEMO",
                 direction="BUY" if side == 1 else "SELL", entry_price=100., volume=.1,
                 sl_price=100-side, tp_price=100+2*side, strategy_name="trend_following",
                 opened_at=(NOW - timedelta(hours=1)).isoformat(),
                 metadata={"initial_tp": 100+2*side, "initial_risk": 10})
    repo.insert_trade(trade)
    repo.update_trade_on_close("probe", 100+.5*side, 5, 0, 0, .5, "SL", NOW.isoformat())
    row, = repo.get_unreviewed_trades("DEMO", NOW)
    review = review_trade(row, {}, [], None)
    repo.insert_trade_review(review, 1)
    repo.insert_trade_review(review, 2)
    assert not repo.get_unreviewed_trades("DEMO", NOW)
    assert len(repo.get_trade_reviews("DEMO")) == 1
    repo = TradingRepository(repo.db_path)
    with repo.connection() as db:
        for seconds, price in ((0, 3), (1, 1), (1, -2), (2, 3), (3, -1)):
            quote = 100 + side * price
            tick = SimpleNamespace(time=NOW+timedelta(seconds=seconds),
                                   bid=quote if side == 1 else quote-.1, ask=quote if side == -1 else quote+.1)
            observe_exits(db, "DEMO", "EURUSD", tick)
    assert not repo.get_exit_observations("LIVE", NOW + timedelta(hours=1))
    result, = repo.get_exit_observations("DEMO", NOW + timedelta(hours=1))
    assert result["samples"] == 2 and result["state"] == "TARGET" and result["difference_r"] == 1.5
    assert result["deadline"] - result["closed"] == 3600


def test_advisory_fallback_decay_drift_and_censoring():
    from dataclasses import replace
    from fx_trading_platform.financial_engineering.experience import similar_experience
    from fx_trading_platform.financial_engineering.quantitative import QuantitativeObservation

    rows = []
    for i in range(40):
        at = NOW - timedelta(days=i * 3 + 1)
        r = -1 if i < 20 else 1
        rows.append(QuantitativeObservation("EURUSD", "smc", "LONDON", "TRENDING", "NEUTRAL", at,
                    at + timedelta(hours=1), 80, r * 10, r, "DEMO", policy_version="v1", direction="BUY"))
    args = (NOW, "DEMO", "v1", "smc", "EURUSD", {"direction": "SELL"})
    def lookup(data):
        return similar_experience(data, *args[:-1], "TRENDING", args[-1])
    result = lookup(rows + [replace(rows[0], mode="LIVE"), replace(rows[1], policy_version="v2"),
                            replace(rows[2], outcome_at=NOW)])
    assert result["status"] == "DRIFT" and result["scope"] == "instrument"
    assert result["trades"] == 40 and result["days"] == 40
    assert result["weighted_daily_r"] < 0 and result["expectancy"] == 0
    assert lookup(rows[-10:])["status"] == "STALE"
    assert lookup([rows[0]] * 300)["interval"] is None


def test_paired_dates_and_non_reusable_holdouts(tmp_path):
    from fx_trading_platform.database.repository import TradingRepository
    from fx_trading_platform.financial_engineering.quantitative import paired_daily_interval
    repo = TradingRepository(tmp_path / "ledger")
    repo.reserve_holdout("EURUSD", NOW, NOW + timedelta(days=30), {"candidate": "A"})
    repo = TradingRepository(repo.db_path)
    with pytest.raises(ValueError, match="fresh history"):
        repo.reserve_holdout("EURUSD", NOW - timedelta(days=10), NOW + timedelta(days=10), {"candidate": "B"})
    dates = {i: 0. for i in range(30)}
    assert paired_daily_interval({}, {1: 9})["interval"] is None
    assert paired_daily_interval(dates, {i: 2 for i in dates})["interval"] == (2., 2.)
    noisy = {i: (-1 if i < 15 else 1.1) for i in dates}
    assert paired_daily_interval(dates, noisy)["interval"][0] < 0
    assert paired_daily_interval(dates, noisy) == paired_daily_interval(dates, noisy)
    report = {"mode": "BACKTEST", "groups": [], "symbol": "EURUSD"}
    assert repo.save_policy_comparison("EURUSD", report) == repo.save_policy_comparison("EURUSD", report)
    assert TradingRepository(repo.db_path).latest_policy_comparison("EURUSD") == report


def test_research_worker_never_blocks_for_replay_or_overlaps():
    from threading import Event, Lock
    from fx_trading_platform.application.orchestrator import TradingOrchestrator
    orch = object.__new__(TradingOrchestrator)
    orch._scheduler_lock = Lock()
    release = Event()
    job = orch._research_task(lambda: release.wait(5), True)
    try:
        with pytest.raises(ValueError, match="already running"):
            orch._research_task(lambda: None, True)
    finally:
        release.set()
    assert job.result(timeout=5)


def test_action_attribution_counts_trades_once_and_keeps_unresolved():
    from fx_trading_platform.financial_engineering.reviews import review_patterns
    base = dict(strategy="trend", entry_regime="TRENDING", realized_r=2, outcome="WIN",
                management_actions=[{"action": "TRAIL_STOP", "status": "FILLED"}] * 3,
                experience={"policy": "v1", "capture": .25, "mfe_r": 8, "mae_r": -.1,
                            "excursion_band": 8, "runner_observations": 3})
    _, actions, extremes = review_patterns([dict(base, trade_id="a"), dict(base, trade_id="b")],
                                         [{"trade_id": "a", "difference_r": .2}])
    assert len(extremes) == 2 and extremes[0]["Realized band"] is None
    assert len(actions) == 2
    assert all(a["Trades"] == 2 and a["Resolved holds"] == 1 and a["Better sampled hold"] == 1 for a in actions)


def test_cross_account_report_requires_explicit_distinct_accounts_and_future_replication():
    from types import SimpleNamespace
    from fx_trading_platform.financial_engineering.experience import compare_account_evidence
    from fx_trading_platform.financial_engineering.quantitative import QuantitativeObservation
    cutoff = NOW - timedelta(days=40)
    def observations(mode, end, *, account, policy):
        assert mode == "DEMO" and policy == "v1"
        for i in range(80):
            at = NOW - timedelta(days=i + 1)
            r = .4 if account[0] == 1 or at >= cutoff else -1.
            yield QuantitativeObservation("EURUSD", "smc", "NY", "TREND", "BULLISH", at,
                                          at + timedelta(hours=1), 80, r*10, r, mode, policy_version=policy)
    repo = SimpleNamespace(get_quantitative_observations=observations)
    sample = (repo, (1, "demo"))
    config = dict(mode="DEMO", policy="v1", strategy="smc", symbol="EURUSD", regime="TREND", cutoff=cutoff, as_of=NOW)
    with pytest.raises(ValueError, match="Independent"):
        compare_account_evidence(sample, sample, **config)
    report = compare_account_evidence(sample, (repo, (2, "demo")), **config)
    assert report["research_only"] and report["replicated"]
    assert report["source"]["days"] == report["holdout"]["days"] == 40
