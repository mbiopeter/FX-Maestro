"""Research-only runner. Observations advance on M5 closes, proposals on executable quotes."""
from dataclasses import replace

from fx_trading_platform.signals.sl_tp_calculator import round_behind_level
from fx_trading_platform.trade_monitoring.management import ManagementDecision, ReversalEvidence


def assess_runner(settings, state, position, context, spec, baseline, *, side, healthy, eligible,
                  new_bar, consecutive, bar_key, directional, continuation, atr, structural_stop,
                  levels, buffer, retention):
    r = baseline.current_r
    risk = abs(position.entry - position.initial_sl)
    remaining = side * (position.target - position.quote)
    clearance = side * (position.quote - position.current_sl)
    minimum = max(spec.min_stop_distance(), spec.trade_freeze_level * spec.point)
    move = directional.get("m5_move_atr", 0)
    body = abs(directional.get("ha_body_atr") or 0)
    wicks = sum(directional.get(k) or 0 for k in ("ha_extension_wick_atr", "ha_retracement_wick_atr"))
    efficiency = body / max(body + wicks, 1e-9)
    momentum = directional.get("momentum")
    aligned = "BULLISH" if side > 0 else "BEARISH"
    htf = context.mtf and context.mtf.htf_bias == aligned
    strong = bool(continuation and healthy and htf and move > .1 and efficiency >= .45
                  and "directional_momentum" in continuation and "heikin_ashi_follow_through" in continuation)
    if new_bar:
        state.runner_bars = (state.runner_bars if consecutive else 0) + 1 if strong else 0
        state.impulses = ((state.impulses if consecutive else []) + [max(0., move * atr)])[-3:]
    if not directional:
        condition = "Unavailable"
    elif state.confirmed_opposition_bars >= settings.confirmation_bars:
        condition = "Confirmed reversal"
    elif directional["heikin_ashi_strength"] == "Exhausting":
        condition = "Exhaustion"
    elif momentum == "Diverging":
        condition = "Divergence"
    elif strong:
        condition = "Accelerating" if momentum == "Accelerating" else "Sustained"
    elif healthy and htf and -.65 <= move < -.1 and directional["directional_di"] > 0:
        condition = "Healthy pullback"
    elif abs(move) <= .1 and healthy:
        condition = "Consolidation"
    else:
        condition = "Weakening"
    ready = (eligible and atr > 0 and r > 0 and clearance > minimum and position.target > 0
             and remaining > minimum and not context.blackout)
    # An adverse quote shock suspends expansion without voting for a candle reversal.
    retracement = side * (directional.get("closed_price", position.quote) - position.quote)
    active = bool(ready and strong and retracement <= atr and state.runner_bars >= settings.confirmation_bars)
    state.runner_active = active
    state.momentum_condition = condition
    velocity = max(0., move) * atr / 300
    quality = (efficiency + min(1., directional.get("adx", 0) / 40)
               + min(1., max(0., move)) + float(momentum == "Accelerating")) / 4
    strength = round(sum(continuation.values()) * (.6 + .4 * quality), 1)
    approach = max(minimum + spec.trade_tick_size, atr * (settings.expansion_approach_atr + strength / 200)
                   + velocity * (settings.runner_latency_seconds + settings.position_poll_seconds))
    protected = (side * (position.current_sl - position.entry) - position.cost_distance) / risk
    refs = dict(condition=condition, active=active, strength=strength, evidence=list(continuation),
                confirmations=state.runner_bars, efficiency=efficiency, remaining=remaining, clearance=clearance,
                approach=approach, objectives=levels, protected_r=protected, peak_r=state.highest_r,
                giveback_r=state.highest_r - r, capture_pct=100 * r / state.highest_r if state.highest_r else None)
    if baseline.action in {"BREAKEVEN", "THESIS_EXIT", "REVERSAL", "TIME_EXIT"}:
        return baseline, refs
    hold = ManagementDecision("HOLD", r, ReversalEvidence(continuation), state.runner_bars,
                              reason=f"{condition} momentum. Maintain protection pending stronger evidence")
    fallback = hold if baseline.action in {"EXPAND_TARGET", "HOLD"} else baseline
    if not ready:
        if baseline.action == "HOLD":
            return baseline, refs
        return fallback, refs

    stop = None
    if settings.progressive_stop_enabled and state.highest_r >= settings.runner_start_r:
        stress = condition in {"Weakening", "Divergence", "Exhaustion", "Confirmed reversal"}
        # Giveback as a fraction of peak falls as the move matures. Keep an ATR floor.
        room = settings.runner_room_atr * (0.75 if stress else 1)
        floor = max(minimum + spec.trade_tick_size, room * atr)
        allowance = floor if retention == "atr" else max(floor, risk * state.highest_r ** .5 * settings.runner_giveback)
        gap = max(floor, allowance - refs["giveback_r"] * risk)
        if structural_stop is not None:
            swing_gap = side * (position.quote - structural_stop)
            if floor <= swing_gap <= gap:
                gap = swing_gap
                refs["stop_source"] = "Confirmed swing"
        candidate = round_behind_level(position.quote - side * gap, side, spec)
        if (candidate > 0 and side * (candidate - position.entry) > position.cost_distance
                and side * (candidate - position.current_sl) >= max(spec.trade_tick_size, settings.stop_improvement_atr * atr) - 1e-10
                and side * (position.quote - candidate) > minimum):
            stop = candidate
            refs.setdefault("stop_source", "Volatility trail")
    if baseline.action in {"TRAIL_STOP", "EXPAND_TARGET"} and baseline.stop is not None:
        if stop is None or side * (baseline.stop - stop) > 0:
            stop = baseline.stop
            refs["stop_source"] = "Confirmed swing"
    if (active and settings.dynamic_tp_enabled and bar_key != state.last_extension_bar
            and remaining <= approach and side * ((stop or position.current_sl) - position.entry) > position.cost_distance):
        step = max(settings.expansion_step_atr * atr, spec.trade_tick_size)
        for level in levels:
            target = round_behind_level(level - side * buffer, side, spec)
            if side * (target - position.target) >= step - 1e-10:
                refs.update(objective_type="Observed", level=level)
                break
        else:
            impulse = min(2 * atr, sum(state.impulses))
            expansion = min(1.25, max(1., directional["atr_ratio"]))
            projection = max(step, atr * expansion + impulse * strength / 200)
            target = round_behind_level(position.target + side * projection, side, spec)
            refs.update(objective_type="Projected", projection=target)
        if target > 0 and side * (target - position.target) >= step - 1e-10:
            return replace(hold, action="EXPAND_TARGET", stop=stop, target=target,
                           reason=f"{condition} continuation toward {refs['objective_type'].lower()} objective"), refs
    if stop is not None:
        return replace(hold, action="TRAIL_STOP", stop=stop, reason=f"{condition}. {refs['stop_source']} protects profit"), refs
    if active:
        return replace(hold, reason="Confirmed continuation. Defer partial profit and retain the protected position"), refs
    return fallback, refs
