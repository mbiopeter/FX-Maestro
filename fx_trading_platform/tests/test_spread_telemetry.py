import json
import logging
from datetime import datetime, timezone
from types import SimpleNamespace

import pandas as pd
import pytest

from fx_trading_platform.config.strategy_rules import StrategyRules
from fx_trading_platform.config.settings import MT5Settings
from fx_trading_platform.database import TradingRepository
from fx_trading_platform.market_data import MarketDataService
from fx_trading_platform.mt5 import MT5Client, SymbolMapper
from fx_trading_platform.signals.strategy_entry import executable_bracket
from fx_trading_platform.strategies.production import RuleStrategy
from fx_trading_platform.tests.mock_mt5 import MockMT5Backend


class _Spec:
    def __init__(self, digits, point, tick_size, broker_symbol):
        self.digits = digits
        self.point = point
        self.trade_tick_size = tick_size
        self.trade_tick_value = 1.0
        self.trade_stops_level = self.trade_freeze_level = 0
        self.swap_long = self.swap_short = 0.0
        self.swap_mode = 0
        self.broker_symbol = broker_symbol

    def allows(self, _direction):
        return True

    def normalize_price(self, price):
        return round(round(price / self.trade_tick_size) * self.trade_tick_size, self.digits)

    def min_stop_distance(self):
        return 0.0


def _check(caplog, *, canonical="EURUSD", broker="EURUSD.a", bid=1.1, ask=1.1002,
           digits=5, point=.00001, tick_size=.00001, stale=False, evidence=None,
           fraction=.2, prior_checks=None, commission=0.):
    caplog.set_level(logging.INFO, logger="fx_trading_platform.signals.spread")
    spread = ask - bid
    snapshot = SimpleNamespace(
        canonical_symbol=canonical, broker_symbol=broker,
        spec=_Spec(digits, point, tick_size, broker),
        tick=SimpleNamespace(bid=bid, ask=ask, time=datetime(2026, 12, 21, tzinfo=timezone.utc)),
        spread_price=max(0.0, spread), tick_age_seconds=3.0, is_stale=stale, market_open=True,
    )
    rules = StrategyRules(spread_atr_fraction=fraction)
    supplied = {"entry_atr": .001, "holding_days": 0}
    supplied.update(evidence or {})
    result = executable_bracket(
        snapshot, "BUY", 1.099, 1.102, SimpleNamespace(commission_per_lot=commission, stop_slippage_points=0.),
        rules, supplied, 1.0,
        telemetry={"evaluation_id": "eval-1", "scan_id": "scan-1", "strategy": "ma_trend",
                   "strategy_timeframe": "M15", "evaluation_timestamp": "2026-12-21T00:00:01Z",
                   "market_session": "ASIA", "prior_checks": prior_checks or {}},
    )
    record = next((json.loads(line.split("Spread check ", 1)[1])
                   for line in caplog.messages if line.startswith("Spread check ")), None)
    return result, record


@pytest.mark.parametrize("ask,outcome", [(1.1002, "pass"), (1.10020001, "above_threshold")])
def test_threshold_boundary_and_above_preserve_bracket_decision(caplog, ask, outcome):
    result, event = _check(caplog, ask=ask)
    assert event["outcome"] == outcome
    assert event["threshold_price"] == pytest.approx(.0002)
    assert event["spread_to_atr"] == pytest.approx((ask - 1.1) / .001)
    if outcome == "above_threshold":
        assert result[2] == "Spread exceeds strategy volatility allowance"
    else:
        assert result[2] != "Spread exceeds strategy volatility allowance"


@pytest.mark.parametrize("ask,outcome,passed", [
    (1.1, "zero_spread", True), (1.0999, "negative_spread", False),
])
def test_zero_and_negative_raw_spread_are_distinguished(caplog, ask, outcome, passed):
    result, event = _check(caplog, ask=ask)
    assert event["outcome"] == outcome
    assert event["raw_spread_price"] == pytest.approx(ask - 1.1)
    assert event["snapshot_spread_price"] == 0.0
    assert event["spread_check_passed"] is passed
    assert (result[2] == "Spread exceeds strategy volatility allowance") is (not passed)


def test_zero_spread_with_invalid_zero_price_is_rejected(caplog):
    result, event = _check(caplog, bid=0.0, ask=0.0)
    assert event["outcome"] == "zero_spread"
    assert event["spread_check_passed"] is False
    assert result[2] == "Spread exceeds strategy volatility allowance"


def test_zero_spread_still_obeys_reward_to_execution_cost_guard(caplog):
    result, event = _check(caplog, ask=1.1, commission=1000.)
    assert event["spread_check_passed"] is True
    assert result[2] == "Projected reward is too small relative to execution costs"


@pytest.mark.parametrize("canonical,broker,bid,ask,digits,point,tick", [
    ("EURUSD", "EURUSD.a", 1.1, 1.1002, 5, .00001, .00001),
    ("USDJPY", "USDJPYm", 150.0, 150.02, 3, .001, .001),
    ("XAUUSD", "XAUUSDm", 2300.0, 2300.02, 2, .01, .01),
    ("EURUSD", "EURUSD-2", 1.1, 1.1002, 3, .001, .0005),
])
def test_quote_units_and_broker_specs_are_logged_without_conversion(
    caplog, canonical, broker, bid, ask, digits, point, tick
):
    _, event = _check(caplog, canonical=canonical, broker=broker, bid=bid, ask=ask,
                      digits=digits, point=point, tick_size=tick)
    assert event["canonical_symbol"] == canonical
    assert event["broker_symbol"] == broker
    assert event["raw_spread_price"] == pytest.approx(ask - bid)
    assert event["entry_atr_price"] == .001


def test_missing_atr_provenance_and_gate_results_are_explicit(caplog):
    gates = {"absolute_spread": {"outcome": "pass", "unit": "pips"},
             "m15_activity": {"outcome": "pass", "timeframe": "M15"}}
    _, event = _check(caplog, evidence={"entry_atr_timeframe": None,
                                        "entry_atr_source_timestamp": None,
                                        "entry_atr_closed_candle_offset": None}, prior_checks=gates)
    assert event["atr_provenance_present"] is False
    assert event["prior_checks"] == gates
    assert event["outcome"] == "pass"


def test_m15_and_strategy_atr_provenance_remain_separate(caplog):
    evidence = {"entry_atr_timeframe": "H1", "entry_atr_source_timestamp": "2026-12-21T00:00:00+00:00",
                "entry_atr_closed_candle_offset": 1}
    gates = {"m15_activity": {"timeframe": "M15", "atr_price": .0004,
                              "atr_source_timestamp": "2026-12-21T00:15:00+00:00", "outcome": "pass"}}
    _, event = _check(caplog, evidence=evidence, prior_checks=gates)
    assert event["atr_timeframe"] == "H1"
    assert event["prior_checks"]["m15_activity"]["timeframe"] == "M15"
    assert event["prior_checks"]["m15_activity"]["atr_source_timestamp"] != event["atr_source_timestamp"]


def test_stale_quote_returns_before_spread_check_and_emits_no_event(caplog):
    result, event = _check(caplog, stale=True)
    assert result[2] == "Stale market data or market closed"
    assert event is None


def test_missing_quote_is_skipped_before_spread_telemetry(tmp_path, caplog, monkeypatch):
    backend = MockMT5Backend()
    client = MT5Client(MT5Settings(), backend=backend)
    assert client.connect()
    mapped = SymbolMapper(client).discover()["EURUSD"]
    market = MarketDataService(client, TradingRepository(tmp_path / "missing-quote.db"))
    monkeypatch.setattr(client, "get_tick", lambda _symbol: None)
    assert market.get_live_snapshot(mapped, now_utc=backend._now) is None
    assert not [line for line in caplog.messages if line.startswith("Spread check ")]


def test_strategy_result_carries_actual_atr_source_timeframe_and_offset():
    frame = pd.DataFrame({"timestamp": pd.date_range("2026-12-21", periods=4, freq="15min", tz="UTC")})
    result = RuleStrategy().result(1, "M15", frame, 1.1, 1.09, .001, 1.12,
                                   atr_source_frame=frame, atr_source_offset=2)
    assert result.evidence["entry_atr_timeframe"] == "M15"
    assert result.evidence["entry_atr_source_timestamp"] == frame.timestamp.iloc[-3].isoformat()
    assert result.evidence["entry_atr_closed_candle_offset"] == 2
