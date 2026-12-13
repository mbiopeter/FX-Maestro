from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from fx_trading_platform.backtesting.archived_context import archived_context_provider
from fx_trading_platform.backtesting.backtest_engine import BacktestMetrics, WalkForwardReport
from fx_trading_platform.config.settings import AppSettings
from fx_trading_platform.database.repository import TradingRepository
from fx_trading_platform.financial_engineering.optimization import StrategyPeriodChange, assess_proposal, configuration_baseline


def test_archived_context_cannot_be_used_before_capture_or_after_expiry():
    decision = datetime(2025, 2, 20, 12, tzinfo=timezone.utc)
    available = decision + timedelta(seconds=20)
    macro = dict(outlook="BULLISH", summary="Known after scan", has_data=True, bias_score=.4,
                 news_quality_score=.7, blackout=None, observations=[], currency_strength_difference=.3)
    at = archived_context_provider("EURUSD", [(available, {"as_of": decision.isoformat(), "macro": macro})])
    assert not at(decision).fundamentals.has_data
    assert at(available).fundamentals.bias_score == .4
    assert not at(decision + timedelta(minutes=9)).fundamentals.has_data


def test_proposal_requires_approval_and_cannot_overwrite_changed_configuration(tmp_path):
    settings = AppSettings(base_dir=tmp_path)
    repo = TradingRepository(settings.resolved_db_path)
    baseline = configuration_baseline(settings)
    metrics = BacktestMetrics("BACKTEST", "EURUSD", 30, 15, 15, 50, 1.1, 1, 30, .5, .4, .4, .1, 2, 10030)
    dates = {name: {str(i + offset): 1 for i in range(30)}
             for name, offset in (("train", 0), ("validation", 30), ("test", 60))}
    report = WalkForwardReport("EURUSD", metrics, metrics, metrics, daily_net=dates)
    improved = replace(metrics, expectancy=2, net_profit=60, max_drawdown_pct=.4)
    candidate = WalkForwardReport("EURUSD", improved, improved, improved,
                                  daily_net={name: {day: 2 for day in rows} for name, rows in dates.items()})
    at = datetime(2025, 2, 20, 12, tzinfo=timezone.utc)
    proposal = assess_proposal("EURUSD", at, at + timedelta(days=7), baseline, {"signal_settings": None},
                               report, candidate)
    assert proposal.eligible
    repo.save_configuration_proposal(proposal)
    assert repo.get_config("signal_settings") is None
    with pytest.raises(ValueError, match="Explicit approval"):
        repo.approve_configuration_proposal(proposal.proposal_id, baseline, confirmed=False)
    with pytest.raises(ValueError, match="Settings changed"):
        repo.approve_configuration_proposal(proposal.proposal_id, {}, confirmed=True)
    repo.approve_configuration_proposal(proposal.proposal_id, baseline, confirmed=True)
    settings_after = repo.get_config("signal_settings")
    assert settings_after == {**baseline["signals"], "min_signal_score": 77.5}
    assert repo.get_configuration_proposals()[0]["status"] == "APPLIED"
    assert not assess_proposal("EURUSD", at, at + timedelta(days=7), baseline, {}, report, report).eligible

    settings.signals.enabled_strategies["donchian"] = True
    settings.signals.min_signal_score = 77.5
    saved = settings.signals.model_dump(mode="json")
    repo.set_config("signal_settings", saved)
    baseline = configuration_baseline(settings)
    lookback = assess_proposal("EURUSD", at, at + timedelta(days=7), baseline, {"signal_settings": saved},
                               report, candidate, period_change=StrategyPeriodChange("donchian", 20, 22))
    repo.save_configuration_proposal(lookback)
    repo.approve_configuration_proposal(lookback.proposal_id, baseline, confirmed=True)
    assert repo.get_config("signal_settings") == {**saved, "strategy_periods": {"donchian": 22}}
