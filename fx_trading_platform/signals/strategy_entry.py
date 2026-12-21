"""Strategy-native brackets and quote-sensitive transaction cost checks."""

import json
import logging
from math import isfinite

from fx_trading_platform.signals.sl_tp_calculator import entry_reward_to_risk, round_behind_level

logger = logging.getLogger("fx_trading_platform.signals.spread")


def quote_cost(spec, risk, side, holding_days):
    """Estimate non-spread costs per lot in price units from broker contract data."""
    commission = risk.commission_per_lot * spec.trade_tick_size / spec.trade_tick_value
    swap_rate = spec.swap_long if side > 0 else spec.swap_short
    swap = max(0., -swap_rate) * holding_days
    if spec.swap_mode == 1:
        financing = swap * spec.point
    elif spec.swap_mode == 4:
        financing = swap * spec.trade_tick_size / spec.trade_tick_value
    elif swap and spec.swap_mode not in (None, 0):
        # Other swap modes require currency conversion or rate-specific valuation.
        return None
    else:
        financing = 0.
    return commission + 2 * risk.stop_slippage_points * spec.point + financing


def executable_bracket(snapshot, direction, stop, target, risk, rules, evidence, minimum_rr, *, telemetry=None):
    side = 1 if direction == "BUY" else -1
    spec = snapshot.spec
    bid, ask = snapshot.tick.bid, snapshot.tick.ask
    entry, quote = (ask, bid) if side > 0 else (bid, ask)
    entry = spec.normalize_price(entry)
    if not spec.allows(direction):
        return entry, 0., "Broker prohibits this entry direction"
    if snapshot.is_stale or not snapshot.market_open:
        return entry, 0., "Stale market data or market closed"
    vol = evidence["entry_atr"]
    spread = ask - bid
    if telemetry is not None:
        try:
            threshold = rules.spread_atr_fraction * vol
            spread_check_passed = (isfinite(bid) and isfinite(ask) and bid > 0 and ask > 0
                                   and vol > 0 and 0 <= spread <= threshold)
            outcome = ("negative_spread" if spread < 0 else "zero_spread" if spread == 0
                       else "above_threshold" if spread > threshold else "pass")
            event = {
                "event": "strategy_spread_check", "evaluation_id": telemetry.get("evaluation_id"),
                "scan_id": telemetry.get("scan_id"), "canonical_symbol": snapshot.canonical_symbol,
                "broker_symbol": snapshot.broker_symbol, "strategy": telemetry.get("strategy"),
                "direction": direction, "strategy_timeframe": telemetry.get("strategy_timeframe"),
                "bid": bid, "ask": ask, "raw_spread_price": spread,
                "snapshot_spread_price": snapshot.spread_price,
                "quote_timestamp": snapshot.tick.time.isoformat(),
                "evaluation_timestamp": telemetry.get("evaluation_timestamp"),
                "quote_age_seconds": snapshot.tick_age_seconds, "quote_fresh": not snapshot.is_stale,
                "entry_atr_price": vol, "atr_timeframe": evidence.get("entry_atr_timeframe"),
                "atr_source_timestamp": evidence.get("entry_atr_source_timestamp"),
                "atr_closed_candle_offset": evidence.get("entry_atr_closed_candle_offset"),
                "atr_provenance_present": bool(evidence.get("entry_atr_timeframe")
                                                 and evidence.get("entry_atr_source_timestamp") is not None
                                                 and evidence.get("entry_atr_closed_candle_offset") is not None),
                "fraction": rules.spread_atr_fraction, "threshold_price": threshold,
                "spread_to_atr": spread / vol if vol else None, "outcome": outcome,
                "spread_check_passed": spread_check_passed,
                "market_session": telemetry.get("market_session"),
                "prior_checks": telemetry.get("prior_checks", {}),
            }
            logger.info("Spread check %s", json.dumps(event, separators=(",", ":"), sort_keys=True))
        except Exception:
            # Diagnostics must never change a bracket result or prevent its evaluation.
            pass
    if not (isfinite(bid) and isfinite(ask) and bid > 0 and ask > 0
            and vol > 0
            and 0 <= spread <= rules.spread_atr_fraction * vol):
        return entry, 0., "Spread exceeds strategy volatility allowance"
    try:
        if not stop or not target or not isfinite(stop) or not isfinite(target):
            return entry, 0., "Missing strategy protection or objective"
        if not entry_reward_to_risk(side, entry, quote, stop, target, spec):
            return entry, 0., "Strategy bracket violates broker distance"
        minimum = max(spec.trade_stops_level, spec.trade_freeze_level) * spec.point
        if min(side * (quote - stop), side * (target - quote)) <= minimum:
            return entry, 0., "Strategy bracket violates broker freeze or stop distance"
        non_spread = quote_cost(spec, risk, side, evidence["holding_days"])
        if non_spread is None or not isfinite(non_spread):
            return entry, 0., "Broker financing cost cannot be verified for this holding period"
        reward = side * (target - entry)
        net_rr = (reward - non_spread) / (side * (entry - stop) + non_spread)
        if reward < (spread + non_spread) * rules.min_reward_cost_multiple:
            return entry, net_rr, "Projected reward is too small relative to execution costs"
        if net_rr + 1e-6 < minimum_rr:
            return entry, net_rr, f"Expected net reward-to-risk {net_rr:.2f} below {minimum_rr:.2f}"
        return entry, net_rr, ""
    except (ValueError, ZeroDivisionError, OverflowError):
        return entry, 0., "Invalid broker cost or bracket"


def native_scores(result, mtf, fundamental, strength, gold, weights, net_rr, floor):
    """Score one strategy and independent context. Strategy agreement earns no bonus."""
    side = 1 if result.direction == "BUY" else -1
    expected = "BULLISH" if side > 0 else "BEARISH"
    ref = mtf.timeframes.get(result.timeframe)
    horizon = result.timeframe in ("H4", "D1", "W1")
    context = mtf.htf_bias if horizon else mtf.primary_bias
    condition = mtf.overall_condition.value
    preferences = {
        "compression": {"BREAKING_OUT"},
        "rsi_reversion": {"SIDEWAYS", "CONSOLIDATING"},
        "ma_trend": {"STRONGLY_BULLISH", "STRONGLY_BEARISH", "BREAKING_OUT"},
        "opening_range": {"BREAKING_OUT"},
        "mean_reversion": {"SIDEWAYS", "CONSOLIDATING"},
        "fibonacci_trend": {"BULLISH", "BEARISH", "STRONGLY_BULLISH", "STRONGLY_BEARISH"},
        "donchian_turtle": {"BREAKING_OUT", "STRONGLY_BULLISH", "STRONGLY_BEARISH"},
        "time_series_momentum": {"BULLISH", "BEARISH", "STRONGLY_BULLISH", "STRONGLY_BEARISH"},
        "currency_momentum": {"BULLISH", "BEARISH", "STRONGLY_BULLISH", "STRONGLY_BEARISH"},
    }
    directional_regimes = {"BULLISH", "BEARISH", "STRONGLY_BULLISH", "STRONGLY_BEARISH"}
    preferred = condition in preferences[result.strategy_name] and (
        condition not in directional_regimes or condition in (expected, "STRONGLY_" + expected)
    )
    reversal = result.strategy_name in ("rsi_reversion", "mean_reversion")
    regime_fit = 1. if preferred else .9
    alignment = 1. if context == expected else (.92 if reversal or context == "NEUTRAL" else .8)
    structure = 1. if ref and ref.structure.trend == expected else .9
    if not fundamental.has_data:
        fund, news = 0., 0.
    elif fundamental.outlook == expected:
        fund, news = .7 + .3 * abs(fundamental.bias_score), max(.4, fundamental.news_quality_score)
    elif fundamental.outlook == "NEUTRAL":
        fund, news = .55, max(.4, fundamental.news_quality_score)
    else:
        fund, news = .1, .2
    if fundamental.news_quality_score <= 0:
        news = 0.
    if result.strategy_name == "currency_momentum":
        currency = .5  # Relative divergence already qualifies the strategy.
    elif gold:
        currency = .85 if gold.macro_bias == expected else (.5 if gold.macro_bias == "NEUTRAL" else .2)
    else:
        currency = .9 if side * strength > .1 else (.5 if abs(strength) <= .1 else .15)
    factors = {
        "higher_timeframe_alignment": alignment,
        "market_structure": structure,
        "strategy_confirmation": result.confidence,
        "entry_confirmation": 1.,
        "momentum_volatility": regime_fit,
        "fundamental_alignment": fund,
        "news_quality_impact": news,
        "currency_strength": currency,
        "risk_reward_quality": min(1., max(0., .8 + (net_rr - floor) * .2)),
    }
    return {name: round(factor * getattr(weights, name), 2) for name, factor in factors.items()}


def strategy_prices(result, spec):
    side = 1 if result.direction == "BUY" else -1
    return tuple(round_behind_level(value, side, spec) if value else None
                 for value in (result.proposed_sl, result.proposed_tp1, result.proposed_tp2))
