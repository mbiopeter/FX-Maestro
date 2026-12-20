"""Fail-closed quote integrity and replayable production entry checks.

Passing these checks establishes technical eligibility only. Historical account,
news, market status and broker acknowledgement require independent evidence.
"""
from decimal import Decimal
from types import SimpleNamespace

import numpy as np
import pandas as pd

from fx_trading_platform.config.settings import RiskSettings
from fx_trading_platform.config.strategy_rules import StrategyRules
from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS
from fx_trading_platform.mt5.models import SymbolSpec
from fx_trading_platform.signals.sl_tp_calculator import round_behind_level
from fx_trading_platform.signals.strategy_entry import executable_bracket


def tick_problem(ticks, at, minutes=240):
    if ticks is None or not ticks.size:
        return "missing_ticks"
    if ticks.ndim != 2 or ticks.shape[1] != 3:
        return "missing_quote_fields"
    stamp, bid, ask = ticks.T
    if not np.isfinite(ticks).all() or (bid <= 0).any() or (ask <= 0).any():
        return "invalid_quote"
    if (ask < bid).any():
        return "crossed_quote"
    if at.utcoffset() is None:
        raise ValueError("Timezone-aware decision time required")
    start = at.timestamp()*1000
    if (np.diff(stamp) < 0).any() or not 0 <= stamp[0]-start <= 60000:
        return "timestamp_mismatch"
    if bid[0] == ask[0]:
        return "zero_opening_spread"
    if not 0 <= start+minutes*60000-stamp[-1] <= 60000 or np.diff(stamp).max(initial=0) > 300000:
        return "incomplete_path"
    if (bid == ask).any():
        return "zero_path_spread"
    return None


def entry_check(signal, tick, contract, stress=1., risk=None):
    """Use the production bracket routine. Contract size includes the closed FX conversion."""
    risk = risk or RiskSettings()
    rules = StrategyRules()
    point = contract["point"]
    step = contract.get("trade_tick_size", point)
    spec = SymbolSpec(
        contract.get("name", ""), "", -Decimal(str(point)).normalize().as_tuple().exponent,
        point, step, step*contract["trade_contract_size"], contract["trade_contract_size"],
        contract["volume_min"], contract["volume_max"], contract["volume_step"],
        contract["trade_stops_level"], 0, contract.get("trade_mode", 4),
        trade_freeze_level=contract.get("trade_freeze_level", 0), swap_mode=contract.get("swap_mode"),
        swap_long=contract.get("swap_long", 0.), swap_short=contract.get("swap_short", 0.))
    if not spec.is_valid() or signal.direction not in ("BUY", "SELL"):
        return None, None, 0., "invalid_contract_or_side"
    stamp, bid, ask = tick
    if not 0 < bid < ask:
        return None, None, 0., "nonpositive_spread"
    side = 1 if signal.direction == "BUY" else -1
    evidence = signal.evidence
    if "confirmed_at" in evidence:
        confirmed = pd.Timestamp(evidence["confirmed_at"])
        elapsed = stamp/1000-confirmed.timestamp()
        if not 0 <= elapsed < TIMEFRAME_SECONDS[evidence["confirmation_tf"]]:
            return None, None, 0., "expired_or_future_confirmation"
    if "reclaim" in evidence and side*(bid-evidence["reclaim"]) <= 0:
        return None, None, 0., "lost_confirmation"
    extra = (ask-bid)*(stress-1)/2
    bid, ask = bid-extra, ask+extra
    if side*((bid if side == 1 else ask)-signal.invalidation_price) <= 0:
        return None, None, 0., "invalidated"
    snapshot = SimpleNamespace(spec=spec, tick=SimpleNamespace(bid=bid, ask=ask),
                               market_open=True, is_stale=False)
    stop = round_behind_level(signal.proposed_sl, side, spec)
    target = round_behind_level(signal.proposed_tp1, side, spec)
    horizon = getattr(signal, "timeframe", "") in ("H4", "D1", "W1")
    costs = risk.model_copy(update=dict(commission_per_lot=risk.commission_per_lot*stress,
                                        stop_slippage_points=risk.stop_slippage_points*stress))
    context = dict(evidence, holding_days=rules.overnight_cost_days if horizon else 0)
    floor = max(risk.min_risk_reward, contract.get("minimum_rr", 0.))
    _, rr, reason = executable_bracket(snapshot, signal.direction, stop, target, costs, rules, context, floor)
    return stop, target, float(rr), reason
