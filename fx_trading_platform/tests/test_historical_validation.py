from dataclasses import replace
from zipfile import BadZipFile

import numpy as np
import pandas as pd
import pytest

from fx_trading_platform.backtesting import BacktestConfig, BacktestEngine
from fx_trading_platform.backtesting.history import checked_bars, load_mt5_history
from fx_trading_platform.backtesting.validation import monte_carlo, performance, validate_history
from fx_trading_platform.config.instruments import get_instrument_definition
from fx_trading_platform.config.settings import AppSettings
from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS
from fx_trading_platform.mt5.models import SymbolSpec
from fx_trading_platform.signals.signal_engine import SignalDecision, SignalEngine, UnifiedSignal


START = pd.Timestamp("2025-01-06T09:00Z")
SPEC = SymbolSpec("EURUSDm", "EURUSD", 5, .00001, .00001, 1, 100000, .01, 100, .01, 0, 10, 4)
DEFINITION = get_instrument_definition("EURUSD")


def candles(times):
    return pd.DataFrame(dict(timestamp=times, open=1.1, high=1.1001, low=1.0999, close=1.1, spread=10))


def test_chunk_cache_checks_integrity_and_replays_offline(tmp_path):
    start = pd.Timestamp("2023-01-01T00:00Z")
    end = pd.Timestamp("2025-02-01T00:00Z")
    calls = []

    def reader(symbol, tf, left, right):
        calls.append((left, right))
        return candles(pd.date_range(left, right, freq="D"))

    args = tmp_path, "broker A", "EURUSDm", ["D1"], start, end
    bars = load_mt5_history(*args, reader=reader)["D1"]
    assert len(calls) == 25 and bars.timestamp.iloc[-1] == end - pd.Timedelta(days=1)
    pd.testing.assert_frame_equal(bars, load_mt5_history(*args)["D1"])
    with pytest.raises(FileNotFoundError):
        load_mt5_history(tmp_path, "broker B", *args[2:])
    next(tmp_path.rglob("*.zip")).write_bytes(b"damaged")
    with pytest.raises(BadZipFile):
        load_mt5_history(*args)


@pytest.mark.parametrize("damage", ["duplicate", "order", "ohlc", "spread", "nan"])
def test_history_rejects_bad_bars(damage):
    bars = candles(pd.date_range(START, periods=2, freq="5min"))
    if damage == "duplicate":
        bars.loc[1, "timestamp"] = START
    elif damage == "order":
        bars = bars.iloc[::-1]
    elif damage == "ohlc":
        bars.loc[0, "low"] = 2
    elif damage == "spread":
        bars.loc[0, "spread"] = -1
    else:
        bars.loc[0, "open"] = np.nan
    with pytest.raises(ValueError):
        checked_bars(bars)


@pytest.fixture
def replay(monkeypatch, tmp_path):
    frames = {}
    for tf in BacktestEngine.required_timeframes:
        step = pd.Timedelta(seconds=TIMEFRAME_SECONDS[tf])
        times = pd.date_range(end=START-step, periods=35, freq=step)
        frames[tf] = candles(times)
    frames["M5"] = pd.concat([frames["M5"], candles(pd.date_range(START, periods=10, freq="5min"))],
                             ignore_index=True)
    settings = AppSettings(base_dir=tmp_path)
    settings.sessions.enforce_sessions = False

    def signal(self, definition, snapshot, *args, **kwargs):
        decision = SignalDecision.BUY if snapshot.tick.time == START else SignalDecision.WAIT
        return UnifiedSignal("fixture", "EURUSD", "EURUSDm", "BUY", decision, 90, .9, "smc",
                             1.1001, 1.0991, 1.1031, None, 3, "M15", {}, {}, "fixture",
                             "BACKTEST", snapshot.tick.time.isoformat())

    monkeypatch.setattr(SignalEngine, "evaluate", signal)
    return frames, settings


def test_latency_reprices_original_decision_and_excludes_pre_fill_touches(replay):
    frames, settings = replay
    cfg = BacktestConfig(selection="operational", warmup_bars=35, slippage_points=0,
                         latency_seconds=1, static_brackets=True)
    m5 = frames["M5"]
    m5.loc[m5.timestamp == START, "low"] = 1.09
    m5.loc[m5.timestamp == START + pd.Timedelta(minutes=5), ["open", "low", "high"]] = [1.10005, 1.098, 1.104]
    engine = BacktestEngine(settings=settings, load_saved_settings=False)
    result = engine.run(frames, DEFINITION, SPEC, cfg)
    trade, = result.trades
    assert pd.Timestamp(trade.entry_time) == START + pd.Timedelta(minutes=5)
    assert trade.analysis.as_of == START and trade.entry_price == 1.10015
    assert trade.exit_reason == "SL" and trade.exit_price == 1.0991
    assert pd.Timestamp(trade.outcome_available_at) == START + pd.Timedelta(minutes=10)
    assert trade.analysis.experience["assessment"] == "COLLECTING"
    assert set(performance(result)["breakdown"]["regime"]) == {trade.analysis.regime.primary}
    m5.loc[m5.timestamp == START + pd.Timedelta(minutes=5), "open"] = 1.102
    assert not engine.run(frames, DEFINITION, SPEC, cfg).trades


def test_holdout_is_disjoint_and_future_changes_cannot_affect_training(replay):
    frames, settings = replay
    cfg = BacktestConfig(selection="operational", warmup_bars=35)
    settings_before = settings.model_dump()
    def run():
        return validate_history(frames, DEFINITION, SPEC, settings, config=cfg, draws=5)
    baseline = run()
    assert baseline == run()
    phases = baseline["phases"]
    assert phases["train"]["static"]["trades"] == 1
    assert phases["train"]["end_exclusive"] == phases["forward_1"]["start"]
    assert phases["forward_2"]["end_exclusive"] == phases["holdout"]["start"]
    frames["M5"].loc[frames["M5"].timestamp >= pd.Timestamp(phases["holdout"]["start"]), "low"] = .8
    assert run()["phases"]["train"] == phases["train"]
    assert settings.model_dump() == settings_before
    assert not settings.resolved_db_path.exists()


def test_bootstrap_is_seeded_and_reports_insufficient_evidence():
    daily = np.tile([-40, 10, 10, -30, 100], 12)
    first = monte_carlo(daily, 10000, seed=12, draws=60, block_days=3)
    assert first == monte_carlo(daily, 10000, seed=12, draws=60, block_days=3)
    assert first["max_drawdown_pct_p95"] > 0
    assert monte_carlo([5], 10000)["status"] == "INSUFFICIENT_EVIDENCE"


def test_delayed_minute_fill_uses_only_remaining_minutes(replay):
    frames, settings = replay
    cfg = BacktestConfig(selection="operational", warmup_bars=35, slippage_points=0,
                         latency_seconds=1, static_brackets=True)
    clock = pd.date_range(START - pd.Timedelta(minutes=30), periods=35, freq="min")
    frames["M1"] = candles(clock)
    frames["M1"].loc[clock == START, "low"] = 1.09
    frames["M1"].loc[clock == START + pd.Timedelta(minutes=3), "high"] = 1.104
    frames["M5"].loc[frames["M5"].timestamp == START, ["low", "high"]] = [1.09, 1.104]
    result = BacktestEngine(settings=settings, load_saved_settings=False).run(frames, DEFINITION, SPEC, cfg)
    trade, = result.trades
    assert trade.analysis.as_of == START
    assert pd.Timestamp(trade.entry_time) == START + pd.Timedelta(minutes=1)
    assert trade.exit_reason == "TP" and pd.Timestamp(trade.outcome_available_at) == START + pd.Timedelta(minutes=4)


def test_cli_uses_only_market_history(tmp_path, monkeypatch):
    from fx_trading_platform.backtesting import cli
    from fx_trading_platform.mt5.client import MT5Client
    from fx_trading_platform.tests.mock_mt5 import MockMT5Backend

    settings = AppSettings(base_dir=tmp_path)
    backend = MockMT5Backend()
    client = MT5Client(settings.mt5, backend=backend)
    monkeypatch.setattr(cli, "MT5Client", lambda _: client)
    monkeypatch.setattr(client, "get_rates", lambda *args, **kwargs: candles(pd.date_range(START, periods=2, freq="D")))
    report = cli.run_cli(settings, "EURUSD")
    assert report["missing_timeframes"]
    assert not backend.sent_requests and not settings.resolved_db_path.exists()
    assert not client.is_connected


def test_learning_gate_uses_only_prior_replay_outcomes(replay):
    from fx_trading_platform.financial_engineering.quantitative import QuantitativeObservation

    frames, settings = replay
    settings.signals.min_signal_score = 90
    engine = BacktestEngine(settings=settings, load_saved_settings=False)
    args = frames, DEFINITION, SPEC, BacktestConfig(warmup_bars=35, selection="operational")
    trade, = engine.run(*args, trade_from=START).trades
    rows = []
    for days in list(range(1, 11)) + list(range(61, 71)) + list(range(121, 131)):
        day = START - pd.Timedelta(days=days)
        rows.append(QuantitativeObservation("EURUSD", "smc", "LONDON", trade.analysis.regime.primary,
                    "UNAVAILABLE", day, day + pd.Timedelta(hours=1), 90, -10, -1, "BACKTEST"))
    assert not engine.run(*args, trade_from=START, prior_observations=rows).trades
    assert engine.run(*args, trade_from=START).trades
    for invalid in [replace(rows[0], mode="LIVE"), replace(rows[0], outcome_at=START + pd.Timedelta(days=1))]:
        with pytest.raises(ValueError, match="Prior observations"):
            engine.run(*args, trade_from=START, prior_observations=[invalid])


@pytest.mark.parametrize("options", [["--backtest", "EURUSD", "--once"], ["--history-start", "2020-01-01"]])
def test_history_options_cannot_enter_an_execution_command(monkeypatch, options):
    from fx_trading_platform.main import main

    monkeypatch.setattr("sys.argv", ["fx-maestro", *options])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
