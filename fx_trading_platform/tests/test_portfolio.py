from dataclasses import replace
from datetime import timedelta

import pytest

from fx_trading_platform.backtesting.portfolio import PortfolioEvent, replay_portfolio, paired_stress
from fx_trading_platform.config.settings import AppSettings
from fx_trading_platform.market_data.data_service import MarketSnapshot
from fx_trading_platform.mt5.client import MT5Client
from fx_trading_platform.signals.signal_engine import SignalDecision, UnifiedSignal
from fx_trading_platform.tests.mock_mt5 import MockMT5Backend


def test_delayed_concurrent_brackets_and_gap(tmp_path):
    settings = AppSettings(base_dir=tmp_path)
    backend = MockMT5Backend()
    client = MT5Client(settings.mt5, backend=backend)
    client.connect()
    start = backend._now
    signals = tuple(UnifiedSignal(
        sym, sym, sym+"m", "BUY", SignalDecision.BUY, 88, .88, "smc", 1.10, 1.098, 1.105, None,
        2., "M5", {}, {}, "", "BACKTEST", start.isoformat()
    ) for sym in ("GBPUSD", "EURUSD"))

    def event(seconds, bid):
        at = start + timedelta(seconds=seconds)
        quotes = {}
        for s in signals:
            sym, name = s.canonical_symbol, s.broker_symbol
            tick = replace(client.get_tick(name), time=at, bid=bid, ask=bid+.0001)
            quotes[sym] = MarketSnapshot(sym, name, client.get_symbol_spec(name), tick, .0001, 1., False, True, 0.)
        return PortfolioEvent(at, quotes, signals if not seconds else ())

    events = [event(0, 1.1), event(1, 1.1), event(2, 1.1), event(3, 1.096)]
    result = replay_portfolio(events, settings, delay=timedelta(seconds=2))
    assert len(result.trades) == 2 and not result.positions
    assert all(t.exit_price < t.sl_price and t.commission < 0 and
               t.entry_time == events[2].at.isoformat() for t in result.trades)
    assert result.equity[-1][1] == pytest.approx(10000 + sum(t.net_profit for t in result.trades))
    passive = replace(signals[0], strategy_name="supply_demand",
                      evidence={"original_entry_zone": (1.099, 1.100)})
    tape = [replace(events[0], signals=(passive,)), events[1], event(2, 1.0992)]
    limit = replay_portfolio(tape, settings, zone_limits=True)
    assert limit.positions["GBPUSD"].price_open == 1.0995
    assert limit.positions["GBPUSD"].time == tape[-1].at
    settings.risk.max_currency_exposure_pct = .5
    constrained = replay_portfolio(events, settings)
    assert len(constrained.trades) == 1 and "USD exposure" in constrained.rejected[0][1]
    assert paired_stress(result, constrained)["status"] == "INSUFFICIENT_EVIDENCE"
    with pytest.raises(ValueError, match="increasing"):
        replay_portfolio(events[::-1], settings)


def test_walk_forward_holds_out_final_dates(tmp_path):
    from datetime import datetime, timezone

    from fx_trading_platform.backtesting.portfolio import rolling_comparison

    settings = AppSettings(base_dir=tmp_path)
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    events = [PortfolioEvent(start + timedelta(days=i), {}) for i in range(10)]
    report = rolling_comparison(events, settings, settings, train_days=4, test_days=2, holdout_days=2)
    assert report["status"] == "INSUFFICIENT_EVIDENCE"
    assert len(report["folds"]) == 2
    for fold in report["folds"]:
        for test in fold["validation"]:
            assert fold["train"]["last"] < test["first"] <= test["last"] < report["holdout"]["first"]


def test_entry_patience_respects_original_zone_and_atr():
    from types import SimpleNamespace

    from fx_trading_platform.signals.entry_confirmation import excessive_drift

    signal = SimpleNamespace(direction="SELL", entry_price=100,
                             evidence={"entry_atr": 1., "original_entry_zone": (99.5, 101.)})
    assert excessive_drift(signal, 99.4, .1, 20)
    assert not excessive_drift(signal, 99.6, .1, 20)
    assert not excessive_drift(signal, 101., .1, 20)
    del signal.evidence["original_entry_zone"]
    assert excessive_drift(signal, 98.9, .1, 20)
