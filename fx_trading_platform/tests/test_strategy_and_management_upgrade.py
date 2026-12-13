"""Regression coverage for the opt-in strategies and shared position policy."""

from dataclasses import replace
from datetime import timedelta
import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from fx_trading_platform.application.orchestrator import TradingOrchestrator
from fx_trading_platform.backtesting import BacktestConfig, BacktestEngine
from fx_trading_platform.config.instruments import get_instrument_definition
from fx_trading_platform.config.settings import AppSettings, RiskSettings, SignalSettings, TradeManagementSettings, TradingMode
from fx_trading_platform.fundamental_analysis import InstrumentFundamentalContext
from fx_trading_platform.market_data.data_service import MarketSnapshot
from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS
from fx_trading_platform.mt5.models import SymbolSpec, TickData
from fx_trading_platform.signals.entry_confirmation import EntryConfirmationResult
from fx_trading_platform.signals.signal_engine import SignalDecision, SignalEngine, UnifiedSignal
from fx_trading_platform.signals.sl_tp_calculator import SLTPPlan, entry_reward_to_risk
from fx_trading_platform.technical_analysis.market_structure import SwingPoint
from fx_trading_platform.strategies import LEGACY_STRATEGIES
from fx_trading_platform.strategies.additional import ADDITIONAL_STRATEGIES
from fx_trading_platform.technical_analysis.mtf_analyzer import MarketCondition, MTFAnalysisResult, MultiTimeframeAnalyzer
from fx_trading_platform.tests.mock_mt5 import MockMT5Backend
from fx_trading_platform.trade_monitoring.management import ReversalEvidence, ReversalState, decide_management


def setup_bars(name):
    rows = [(100, 101, 99, 100)] * 64
    if name == "ict":
        rows[-3:] = [(99, 101, 98, 100), (100, 105, 100, 104), (104, 106, 102, 105)]
    elif name == "trendpull":
        rows = [(c - 0.01, c + 0.04, c - 0.04, c) for c in np.linspace(98, 100, 64)]
        rows[-1] = (99.70, 100.02, 99.50, 100)
    elif name in ("emacross", "squeeze", "donchian", "sessionbreak"):
        rows[-1] = (100, 103, 100, 102)
    elif name in ("setforget", "bbrevert"):
        rows[-1] = (99, 101, 98, 100.5)
    elif name == "failbreak":
        rows[-2:] = [(98, 99.5, 97, 98), (98.5, 101, 98, 100)]
    elif name == "retest":
        rows[-2:] = [(100.5, 103, 100, 102), (101, 103, 100.9, 102)]
    elif name == "nr7":
        rows[-2:] = [(100, 100.2, 99.8, 100), (100, 101, 99.9, 100.6)]
    elif name in ("rsi2", "hastoch"):
        path = [100] * 52 + list(np.linspace(100, 95, 11)) + [98]
        rows = [(c + 0.1, c + 0.2, c - 0.2, c) for c in path]
    if name == "bbrevert":
        rows[-9:-1] = [(c, c + 0.2, c - 0.2, c) for c in (99, 101) * 4]
    frame = pd.DataFrame(rows, columns=["open", "high", "low", "close"])
    frame["timestamp"] = pd.date_range(end="2026-04-08T08:00:00Z", periods=len(frame), freq="15min")
    return frame


def setup_mtf(engine, frame, buy=True):
    regime = MarketCondition(engine.regimes[0])
    bias = "BULLISH" if buy else "BEARISH"
    analysis = SimpleNamespace(condition=regime, indicators=SimpleNamespace(trend_direction=bias))
    return MTFAnalysisResult("EURUSD", {engine.timeframe: analysis, "H1": analysis},
                             bias, bias, bias, 1.0, regime, False, {engine.timeframe: frame})


@pytest.mark.parametrize("strategy_class", ADDITIONAL_STRATEGIES, ids=lambda cls: cls.name)
@pytest.mark.parametrize("buy", [True, False], ids=["buy", "sell"])
def test_additional_strategy_direction_evidence_and_invalidation(strategy_class, buy):
    engine = strategy_class()
    frame = setup_bars(engine.name)
    if not buy:
        frame[["open", "close"]] = 200 - frame[["open", "close"]]
        frame[["high", "low"]] = 200 - frame[["low", "high"]].to_numpy()
    mtf = setup_mtf(engine, frame, buy)
    result = engine.evaluate(mtf, frame.close.iloc[-1])
    assert result.direction == ("BUY" if buy else "SELL"), result.evidence
    assert result.evidence["closed_bar"] and result.evidence["period"] == engine.period
    assert result.invalidation_price == result.proposed_sl
    assert engine.evaluate(mtf, result.invalidation_price).direction == "NONE"
    assert engine.evaluate(replace(mtf, closed_candles={}), frame.close.iloc[-1]).direction == "NONE"
    assert engine.evaluate(replace(mtf, overall_condition=MarketCondition.ABNORMAL_VOLATILITY),
                           frame.close.iloc[-1]).direction == "NONE"


@pytest.fixture
def spec():
    return SymbolSpec("EURUSDm", "EURUSD", 5, 0.00001, 0.00001, 1.0, 100000,
                      0.01, 100, 0.01, 5, 12, 4)


def test_range_strategy_reaches_entry_gate_with_neutral_higher_timeframes(spec):
    frame = setup_bars("bbrevert")
    h1 = MultiTimeframeAnalyzer().analyze_timeframe("H1", frame)
    h1 = replace(h1, indicators=replace(h1.indicators, adx_14=18, macd_hist=.1),
                 structure=replace(h1.structure, trend="BULLISH", bos_bearish=False, choch_bearish=False))
    sideway_m15 = replace(h1, timeframe="M15", condition=MarketCondition.SIDEWAYS)
    daily = replace(h1, timeframe="D1", structure=replace(h1.structure, trend="BULLISH"))
    mtf = MTFAnalysisResult("EURUSD", {"D1": daily, "H1": h1, "M15": sideway_m15}, "NEUTRAL", "NEUTRAL",
                            "NEUTRAL", 0.25, MarketCondition.SIDEWAYS, False, {"M15": frame})
    now = frame.timestamp.iloc[-1] + timedelta(minutes=15)
    price = frame.close.iloc[-1]
    snapshot = MarketSnapshot("EURUSD", spec.broker_symbol, spec,
                              TickData(spec.broker_symbol, price, price, price, now), 0, 0, False, True, 0)
    engine = SignalEngine(
        SignalSettings(enabled_strategies={"bbrevert": True}),
        sl_tp_calculator=SimpleNamespace(calculate=lambda **_: SLTPPlan(True, 98, 106, None, 2.5, 5.5, 2.2)),
    )
    signal = engine.evaluate(
        get_instrument_definition("EURUSD"), snapshot, mtf,
        InstrumentFundamentalContext("EURUSD", "NEUTRAL", 0, True, "", 1), 0, now_utc=now,
    )
    assert signal.direction == "BUY"
    assert signal.agreeing_strategies == ["bbrevert"]
    assert signal.decision == SignalDecision.WAIT
    assert "M5 pullback" in signal.reason


def test_range_strategies_require_a_valid_range_and_complete_session():
    strategies = {cls.name: cls() for cls in ADDITIONAL_STRATEGIES}
    frame = setup_bars("bbrevert")
    frame.loc[frame.index[-1], ["high", "close"]] = [104, 103]
    assert strategies["bbrevert"].detect(frame, None) is None

    frame = setup_bars("sessionbreak")
    frame.loc[frame.index[-1], "timestamp"] += timedelta(minutes=15)
    assert strategies["sessionbreak"].detect(frame, None) is None


@pytest.mark.parametrize("strategy_class", LEGACY_STRATEGIES, ids=lambda cls: cls.name)
@pytest.mark.parametrize("side", [1, -1], ids=["buy", "sell"])
def test_legacy_direction_and_shared_m5_entry_gate(strategy_class, side, spec):
    buy = side == 1
    direction = "BUY" if buy else "SELL"
    bias = "BULLISH" if buy else "BEARISH"
    analyzer = MultiTimeframeAnalyzer()
    h1 = analyzer.analyze_timeframe("H1", setup_bars("nr7"))
    zone = SimpleNamespace(bottom=99.6 if buy else 100.1, top=99.9 if buy else 100.4,
                           strength=0.8, fresh=True, displacement_atr=2.0)
    h1 = replace(
        h1,
        indicators=replace(h1.indicators, trend_direction=bias, ema_20=100, atr_14=1,
                           adx_14=25, rsi_14=50, macd_hist=side, atr_ratio=1),
        structure=replace(h1.structure, trend=bias, last_swing_low=99.8 if buy else 100.1,
                          last_swing_high=99.9 if buy else 100.2, bos_bullish=buy,
                          bos_bearish=not buy, choch_bullish=buy, choch_bearish=not buy),
        price_action=replace(h1.price_action, bullish_rejection=buy, bearish_rejection=not buy),
        smc=replace(h1.smc, in_bullish_fvg=buy, in_bearish_fvg=not buy),
        supply_demand=replace(h1.supply_demand, nearest_demand=zone if buy else None,
                              nearest_supply=None if buy else zone, in_demand_zone=buy, in_supply_zone=not buy),
    )
    daily = replace(h1, timeframe="D1")
    mtf = MTFAnalysisResult("EURUSD", {"D1": daily, "H1": h1, "M15": replace(h1, timeframe="M15")}, bias, bias, bias, 1.0, MarketCondition(bias), False)
    strategy = strategy_class()
    setup = strategy.evaluate(mtf, 100)
    assert setup.direction == direction
    assert side * (100 - setup.invalidation_price) > 0
    assert strategy.evaluate(replace(mtf, timeframes={}), 100).direction == "NONE"
    if strategy.name in ("breakout_retest", "supply_demand"):
        assert strategy.evaluate(mtf, 100 - side).direction == "NONE"

    now = pd.Timestamp("2026-04-08T10:00:00Z")
    m5 = pd.DataFrame({
        "timestamp": [now - timedelta(minutes=10), now - timedelta(minutes=5)],
        "open": [100 - 0.25 * side, 100 - side],
        "close": [100 - side, 100 + side],
    })
    engine = SignalEngine(
        SignalSettings(min_signal_score=0, countertrend_min_score=65), strategies=[strategy],
        entry_confirmer=SimpleNamespace(confirm=lambda *_: EntryConfirmationResult(True, 1, "MARKET", 100, True)),
        sl_tp_calculator=SimpleNamespace(calculate=lambda **_: SLTPPlan(True, 100 - side, 100 + 2 * side, None, 1, 2, 2)),
    )
    snapshot = MarketSnapshot("EURUSD", spec.broker_symbol, spec,
                              TickData(spec.broker_symbol, 100, 100, 100, now), 0, 0, False, True, 0)
    fund = InstrumentFundamentalContext("EURUSD", bias, 0.5, True, "", 1)

    def evaluate(frame, at=now, analysis=mtf, mode=TradingMode.DEMO):
        return engine.evaluate(get_instrument_definition("EURUSD"), snapshot,
                               replace(analysis, closed_candles={"M5": frame}), fund, 0, now_utc=at, mode=mode)

    signal = evaluate(m5)
    assert signal.decision == SignalDecision(direction)
    assert signal.evidence["daily_bias"] == bias
    opposite = "BEARISH" if buy else "BULLISH"
    for blocked_daily in (opposite, "NEUTRAL", None):
        frames = {"H1": h1}
        if blocked_daily:
            frames["D1"] = replace(daily, indicators=replace(daily.indicators, trend_direction=blocked_daily),
                                   structure=replace(daily.structure, trend=blocked_daily))
        blocked = evaluate(m5, analysis=replace(mtf, timeframes=frames))
        assert blocked.decision == SignalDecision.WAIT
        assert blocked.evidence["daily_bias"] == (blocked_daily or "NEUTRAL")
        assert "intraday" in blocked.reason
        frames["M15"] = replace(h1, timeframe="M15")
        supported = replace(mtf, timeframes=frames, htf_bias=opposite, primary_bias=opposite)
        candidate = evaluate(m5, analysis=supported)
        assert candidate.decision == SignalDecision(direction), candidate.reason
        assert candidate.evidence["approval_threshold"] == (65 if blocked_daily == opposite else 0)
        live = evaluate(m5, analysis=supported, mode=TradingMode.LIVE)
        assert live.mode == "LIVE" and candidate.mode == "DEMO"
        assert replace(live, mode=candidate.mode, signal_id=candidate.signal_id) == candidate
        if blocked_daily == opposite:
            full = replace(supported, timeframes={
                **frames, "M30": replace(h1, timeframe="M30"), "H4": replace(h1, timeframe="H4"),
            })
            engine.settings.countertrend_min_score = 85
            for mode in TradingMode:
                assert evaluate(m5, analysis=full, mode=mode).decision == SignalDecision(direction)
                assert evaluate(m5.iloc[:0], analysis=full, mode=mode).decision == SignalDecision.WAIT
            engine.settings.allow_countertrend = False
            for mode in TradingMode:
                assert evaluate(m5, analysis=full, mode=mode).decision == SignalDecision.REJECT
            engine.settings.allow_countertrend = True
            engine.settings.countertrend_min_score = 65
        weak = replace(h1, timeframe="M15", indicators=replace(h1.indicators, adx_14=18))
        frames["M15"] = weak
        assert evaluate(m5, analysis=supported).decision == (
            SignalDecision.WAIT if blocked_daily == opposite else SignalDecision(direction)
        )
    assert signal.evidence["m5_pullback_confirmation_bar"] == m5.timestamp.iloc[-1].isoformat()
    assert signal.evidence["m5_pullback_reclaim_level"] == m5.open.iloc[0]
    assert evaluate(m5.assign(close=[100 - side, m5.open.iloc[0]])).decision == SignalDecision.WAIT
    lost_reclaim = evaluate(m5.assign(open=[100 + 0.25 * side, 100 - side]))
    assert lost_reclaim.decision == SignalDecision.WAIT
    assert "lost the M5 reclaim" in lost_reclaim.reason
    assert evaluate(m5, now - timedelta(seconds=1)).decision == SignalDecision.WAIT
    assert evaluate(m5, now + timedelta(minutes=5)).decision == SignalDecision.WAIT
    assert evaluate(m5.iloc[:0]).decision == SignalDecision.WAIT
    assert evaluate(m5.assign(timestamp=m5.timestamp - pd.to_timedelta([5, 0], unit="min"))).decision == SignalDecision.WAIT
    assert evaluate(m5.assign(close=[100 + side, 100 + 2 * side])).decision == SignalDecision.WAIT
    assert evaluate(m5.assign(close=[100 - side, 100 - 0.5 * side])).decision == SignalDecision.WAIT


def test_default_preservation_empty_selection_and_persisted_configuration(tmp_path):
    default_names = [cls.name for cls in LEGACY_STRATEGIES]
    assert [s.name for s in SignalEngine(SignalSettings()).strategies] == default_names
    assert SignalEngine(SignalSettings(enabled_strategies={})).strategies == []
    settings = AppSettings(base_dir=tmp_path)
    orch = TradingOrchestrator(settings=settings, mt5_backend=MockMT5Backend())
    selected = SignalSettings(enabled_strategies={"nr7": True}, strategy_periods={"nr7": 9})
    orch.repository.set_config("signal_settings", selected.model_dump())
    orch.reload_analysis_settings()
    restarted = TradingOrchestrator(settings=AppSettings(base_dir=tmp_path), mt5_backend=MockMT5Backend())
    assert restarted.settings.signals == selected
    live = [(s.name, s.period) for s in orch.signal_engine.strategies]
    historical = BacktestEngine(settings=restarted.settings)
    assert live == historical.strategy_selection == [("nr7", 9)]


@pytest.mark.parametrize("side, stop, target", [(1, 1.10010, 1.10278), (-1, 1.10210, 1.09977)])
def test_revalidated_structural_bracket_uses_actual_quote(spec, side, stop, target):
    assert entry_reward_to_risk(side, 1.10117, 1.10117, stop, target, spec) > 0
    assert entry_reward_to_risk(side, 1.10117, target, stop, target, spec) == 0


STRONG = ReversalEvidence({"opposing_bos_or_choch": 35, "opposing_displacement": 25, "momentum_deterioration": 15})
WEAK = ReversalEvidence({"opposing_displacement": 25, "momentum_deterioration": 15})


def manage(spec, state, *, quote=1.1010, bar="1", evidence=STRONG, **overrides):
    settings = overrides.pop("settings", TradeManagementSettings(breakeven_enabled=False))
    args = dict(direction="BUY", entry=1.1, initial_sl=1.099, current_sl=1.099, target=1.102,
                quote=quote, spec=spec, spread_ok=True, volume=0.2, partial_taken=False,
                bar_key=bar, evidence=evidence, reversal_ready=True)
    return decide_management(settings, RiskSettings(), state, **{**args, **overrides})


def test_activation_and_noise_prevention(spec):
    state = ReversalState()
    assert manage(spec, state, quote=1.10099, bar="before", reversal_ready=False).action == "HOLD"
    assert state.consecutive == 0
    assert manage(spec, state, evidence=WEAK, bar="1R").action == "HOLD"
    assert state.activated
    assert manage(spec, state, bar="next").action == "HOLD"
    assert manage(spec, state, bar="next").confirmations == 1
    assert manage(spec, state, bar="gap", contiguous=False).confirmations == 1
    assert manage(spec, state, bar="weak", evidence=WEAK).confirmations == 0
    assert manage(spec, state, bar="new", quote=1.1008).action == "HOLD"
    decision = manage(spec, state, bar="confirmed", quote=1.1007)
    assert decision.action == "REVERSAL"
    assert decision.current_r == pytest.approx(0.7)
    assert decision.evidence.confidence == 75


def test_custom_activation_toggle_spread_and_broker_freeze(spec):
    state = ReversalState()
    custom = TradeManagementSettings(breakeven_enabled=False, confirmation_bars=3)
    assert manage(spec, state, bar="0", settings=custom, reversal_ready=False).confirmations == 0
    assert manage(spec, state, quote=1.1013, bar="1", settings=custom).confirmations == 1
    assert manage(spec, state, quote=1.1013, bar="2", settings=custom).action == "HOLD"
    assert manage(spec, state, quote=1.1013, bar="3", settings=custom, spread_ok=False).action == "HOLD"
    disabled = custom.model_copy(update={"reversal_enabled": False})
    assert manage(spec, state, quote=1.1013, bar="4", settings=disabled).confirmations == 0
    be = TradeManagementSettings()
    frozen = replace(spec, trade_freeze_level=110)
    assert manage(frozen, ReversalState(), settings=be, breakeven_ready=True).action == "HOLD"
    assert manage(spec, ReversalState(), settings=be, breakeven_ready=True).stop == 1.1


def test_position_isolation_and_live_reversal_execution(tmp_path, monkeypatch):
    import fx_trading_platform.trade_monitoring.position_monitor as monitoring

    backend = MockMT5Backend()
    orch = TradingOrchestrator(AppSettings(base_dir=tmp_path), mt5_backend=backend)
    assert orch.mt5_client.connect()
    mapped = orch.symbol_mapper.discover()["EURUSD"]
    magic = orch.settings.mt5.magic_number
    now = backend._now
    symbol = mapped.broker_symbol
    tick = backend._ticks[symbol]
    tick.ask, tick.bid = 1.10012, 1.1000
    request = {"action": 1, "symbol": symbol, "type": 0, "volume": 0.10,
               "price": tick.ask, "sl": 1.09912, "tp": 1.10212}
    bot = backend.order_send({**request, "magic": magic})
    manual = backend.order_send({**request, "magic": 0})
    orch.repository.insert_trade({
        "trade_id": "bot-1", "ticket": bot.order, "magic_number": magic, "symbol": "EURUSD",
        "broker_symbol": symbol, "direction": "BUY", "volume": 0.10, "entry_price": 1.10012,
        "sl_price": 1.09912, "tp_price": 1.10212, "strategy_name": "nr7",
    })
    backend._positions[0].time = int((now - timedelta(minutes=20)).timestamp())
    tick.bid, tick.ask = 1.10122, 1.10134
    monkeypatch.setattr(monitoring, "reversal_evidence", lambda *args: STRONG if tick.time > now.timestamp() else ReversalEvidence())
    monitor = orch.position_monitor
    monitor.management = TradeManagementSettings(dynamic_management_enabled=False)
    stub_history = setup_bars("nr7")
    analyze = monitor._analyzer.analyze_timeframe

    def closed_structure(timeframe, frame):
        report = analyze(timeframe, frame)
        swing = SwingPoint(len(frame) - 4, (now - timedelta(minutes=10)).isoformat(), 1.1005, "LOW", "HL")
        return replace(report, indicators=replace(report.indicators, atr_14=.0002),
                       structure=replace(report.structure, swings=[swing]))

    monkeypatch.setattr(monitor._analyzer, "analyze_timeframe", closed_structure)
    for offset in (0, 0, 5, 10):
        evaluation_time = now + timedelta(minutes=offset)
        closed = pd.Timestamp(evaluation_time).floor("5min") - timedelta(minutes=5)
        stub_history["timestamp"] = pd.date_range(end=closed, periods=len(stub_history), freq="5min")
        monkeypatch.setattr(orch.market_data, "sync_ohlcv", lambda *args, **kwargs: stub_history)
        tick.time = int(evaluation_time.timestamp())
        tick.time_msc = tick.time * 1000
        monitor.reconcile(now_utc=evaluation_time)
        if offset == 0:
            assert any(p.ticket == bot.order for p in backend._positions)
    assert {p.ticket for p in backend._positions} == {manual.order}
    with orch.repository.connection() as conn:
        event = conn.execute("SELECT * FROM trade_executions WHERE action_type='REVERSAL'").fetchone()
        breakeven = conn.execute("SELECT * FROM trade_executions WHERE action_type='BREAKEVEN'").fetchone()
    assert breakeven["ticket"] == bot.order and breakeven["status"] == "FILLED"
    assert breakeven["requested_volume"] == breakeven["filled_volume"] == 0.0
    assert breakeven["sl_price"] == 1.10012
    assert breakeven["tp_price"] == 1.10212
    assert event["ticket"] == bot.order and event["status"] == "FILLED"
    audit = json.loads(event["raw_json"])
    assert audit["confidence"] == 75 and audit["confirmation_bars"] == 2
    assert audit["achieved_r"] >= 1


def test_backtest_replays_same_reversal_policy_and_charges_costs(spec, monkeypatch):
    import fx_trading_platform.backtesting.backtest_engine as replay

    now = pd.Timestamp("2026-04-08T10:00:00Z")
    start = now - timedelta(minutes=130)
    frames = {}
    for tf in BacktestEngine.required_timeframes:
        interval = timedelta(seconds=TIMEFRAME_SECONDS[tf])
        end = now + timedelta(minutes=20) if tf == "M5" else start
        timestamps = pd.date_range(end=end, periods=100, freq=interval)
        frames[tf] = pd.DataFrame(dict(timestamp=timestamps, open=1.1000, high=1.1001,
                                        low=1.09995, close=1.10, spread=12))
    m5 = frames["M5"]
    future = m5.timestamp > now
    m5.loc[future, ["open", "high", "low", "close"]] = [1.10122, 1.1014, 1.1010, 1.1011]

    def evaluate(self, definition, snapshot, *args, **kwargs):
        decision = SignalDecision.BUY if snapshot.tick.time == now else SignalDecision.WAIT
        return UnifiedSignal(
            "signal", "EURUSD", spec.broker_symbol, "BUY", decision, 90, 0.9, "nr7",
            1.10012, 1.09912, 1.10212, None, 2.0, "M15", {}, {}, "", "DEMO", now.isoformat(),
            agreeing_strategies=["nr7", "donchian"],
        )

    monkeypatch.setattr(SignalEngine, "evaluate", evaluate)
    monkeypatch.setattr(replay, "reversal_evidence", lambda *args: STRONG)
    settings = AppSettings(trade_management=TradeManagementSettings(breakeven_enabled=False, dynamic_management_enabled=False))
    settings.risk.partial_tp_enabled = False
    engine = BacktestEngine(settings=settings, load_saved_settings=False)
    result = engine.run(frames, get_instrument_definition("EURUSD"), spec, BacktestConfig(slippage_points=0))
    # The synthetic fixture is shorter than the default replay warmup.
    assert result.trades == []
    result = engine.run(frames, get_instrument_definition("EURUSD"), spec,
                        BacktestConfig(warmup_bars=30, slippage_points=1))
    assert len(result.trades) == 1
    trade = result.trades[0]
    assert trade.exit_reason == "REVERSAL", trade.management_history
    assert pd.Timestamp(trade.exit_time) == now + timedelta(minutes=10)
    assert trade.commission < 0 and trade.net_profit < trade.gross_profit
    assert trade.entry_price == 1.10013
    assert trade.tp_price == 1.10212
    assert trade.exit_evidence["confidence"] == STRONG.confidence
    assert trade.exit_evidence["confirmations"] == 2
    assert trade.agreeing_strategies == ("nr7", "donchian")

    # An opening candle spanning both protective orders is charged the stop first.
    touched_both = m5.timestamp == now
    m5.loc[touched_both, ["high", "low"]] = [1.104, 1.098]
    stopped = engine.run(frames, get_instrument_definition("EURUSD"), spec,
                         BacktestConfig(warmup_bars=30, slippage_points=1)).trades[0]
    assert stopped.exit_reason == "SL"
    assert stopped.exit_price == 1.09911
    assert stopped.net_profit < 0


def test_live_structural_target_survives_fill_slippage(tmp_path, monkeypatch):
    backend = MockMT5Backend()
    settings = AppSettings(base_dir=tmp_path)
    settings.sessions.enforce_sessions = False
    orch = TradingOrchestrator(settings, mt5_backend=backend)
    assert orch.mt5_client.connect()
    mapped = orch.symbol_mapper.discover()["EURUSD"]
    snap = orch.market_data.get_live_snapshot(mapped, now_utc=backend._now)
    entry = snap.tick.ask
    stop = mapped.spec.normalize_price(entry - 0.0020)
    signal = UnifiedSignal(
        "fill-test", "EURUSD", mapped.broker_symbol, "BUY", SignalDecision.BUY, 85, 0.85,
        "trend_following", entry, stop, entry + 0.004, None, 2, "H1", {}, {}, "",
        "DEMO", backend._now.isoformat(), agreeing_strategies=["trend_following"],
    )
    orch.repository.insert_signal({
        "signal_id": signal.signal_id, "symbol": "EURUSD", "broker_symbol": mapped.broker_symbol,
        "direction": "BUY", "decision": "BUY", "score": 85, "confidence": 0.85,
        "strategy_name": signal.strategy_name, "timeframe": "H1", "reason": "Test fill adjustment",
    })
    original_send = backend.order_send

    def send_with_slippage(request):
        result = original_send(request)
        if request["action"] == 1 and "position" not in request:
            filled = mapped.spec.normalize_price(result.price + 0.00005)
            backend._positions[-1].price_open = result.price = filled
        return result

    monkeypatch.setattr(backend, "order_send", send_with_slippage)
    assert not orch.executor.execute_signal(signal, mapped, now_utc=backend._now).executed
    assert not backend.sent_requests
    monkeypatch.setattr(orch.executor, "calendar_allowed", lambda *_: True)
    result = orch.executor.execute_signal(signal, mapped, now_utc=backend._now)
    assert result.executed
    assert result.executed_price > entry
    entry_request, = backend.sent_requests
    assert entry_request["tp"] == backend._positions[-1].tp == mapped.spec.normalize_price(signal.tp1_price)

    # Duplicate protection survives executor restart and rejects an opposite setup in the same hour.
    backend.simulate_position_close(result.ticket, entry_request["tp"])
    other = replace(signal, signal_id="opposite", direction="SELL", decision=SignalDecision.SELL,
                    sl_price=entry + 0.002, tp1_price=entry - 0.004)
    orch = TradingOrchestrator(orch.settings, mt5_backend=backend)
    assert orch.mt5_client.connect()
    assert "Duplicate" in orch.executor.execute_signal(other, mapped, now_utc=backend._now).message
