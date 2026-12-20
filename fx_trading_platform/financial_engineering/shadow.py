"""Separate, quote-sampled research ledger. Never submits orders or trains calibration."""

from math import isfinite


def observe(repo, signal, tick, now, atr, regime, minimum):
    at = tick.time.timestamp()
    if not 0 < tick.bid < tick.ask or not isfinite(tick.ask) or at > now.timestamp():
        return
    symbol, mode = signal.canonical_symbol, signal.mode
    key = f"{signal.opportunity_key}:{signal.strategy_name}:{signal.direction}"
    decision = signal.decision.value
    with repo.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        observe_exits(db, mode, symbol, tick)
        rows = db.execute(
            """SELECT * FROM shadow_setups WHERE mode=? AND symbol=?
               AND state IN ('WATCH','CONFIRMED','REJECTED_PROBE','OPEN') AND last_tick < ?""", (mode, symbol, at),
        ).fetchall()
        for row in rows:
            side = row["side"]
            buy = side == 1
            quote = tick.bid if buy else tick.ask
            price = tick.ask if buy else tick.bid
            stop, target = row["stop"], row["target"]
            age = at - row["detected"]
            state, entry = row["state"], row["entry"]
            mfe, mae, result = row["mfe"], row["mae"], None
            reason = row["last_reason"]
            if state == "OPEN":
                current = side * (quote - entry) / abs(entry - stop)
                mfe, mae = max(mfe, current), min(mae, current)
                if side * (quote - stop) <= 0 or side * (quote - target) >= 0 or age >= 86400:
                    state, result = "CLOSED", min(current, abs(target - entry) / abs(entry - stop))
            elif age >= 3600:
                state = "EXPIRED"
            elif side * (quote - stop) <= 0 or side * (target - price) <= 0:
                state = "INVALIDATED"
            elif state in ("CONFIRMED", "REJECTED_PROBE"):
                # Next observed quote only, no same-sample fills. This ATR band is experimental.
                rr = side * (target - price) / abs(price - stop)
                if abs(price - row["anchor"]) <= .25 * row["atr"] and rr >= minimum:
                    state, entry = "OPEN", price
            elif key == row["setup"] and decision in ("BUY", "SELL"):
                state, reason = "CONFIRMED", signal.reason
            db.execute(
                """UPDATE shadow_setups SET state=?,last_tick=?,entry=?,mfe=?,mae=?,gross_r=?,last_reason=?
                   WHERE mode=? AND setup=?""", (state, at, entry, mfe, mae, result, reason, mode, row["setup"]),
            )
        if signal.direction not in ("BUY", "SELL"):
            return
        side = 1 if signal.direction == "BUY" else -1
        levels = (signal.entry_price, signal.sl_price, signal.tp1_price, atr)
        if not all(x and isfinite(x) and x > 0 for x in levels):
            return
        anchor, stop, target, _ = levels
        if min(side * (anchor - stop), side * (target - anchor)) <= 0:
            return
        state = {"WAIT": "WATCH", "REJECT": "REJECTED_PROBE"}.get(decision, "CONFIRMED")
        db.execute(
            """INSERT OR IGNORE INTO shadow_setups
               (mode,setup,symbol,strategy,origin,regime,side,detected,last_tick,state,anchor,atr,stop,target,last_reason)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (mode, key, symbol, signal.strategy_name, decision, regime, side, now.timestamp(), now.timestamp(),
             state, anchor, atr, stop, target, signal.reason),
        )


def observe_exits(db, mode, symbol, tick):
    """Quote-sampled continuation of the final tranche. Unobserved paths stay unknown."""
    at = tick.time.timestamp()
    db.execute("""UPDATE financial_exit_observations SET state='UNRESOLVED'
                  WHERE mode=? AND symbol=? AND state='WATCH' AND deadline<?""", (mode, symbol, at))
    for row in db.execute(
        """SELECT * FROM financial_exit_observations WHERE mode=? AND symbol=? AND state='WATCH'
           AND coalesce(last_tick,closed) < ? AND deadline >= ?""", (mode, symbol, at, at),
    ).fetchall():
        side = row["side"]
        quote = tick.bid if side > 0 else tick.ask
        if side * (quote - row["original_stop"]) <= 0:
            state = "STOP"
        elif side * (quote - row["original_target"]) >= 0:
            quote, state = row["original_target"], "TARGET"
        else:
            state = "WATCH"
        delta = side * (quote - row["actual_exit"]) / row["distance"] if state != "WATCH" else None
        db.execute("""UPDATE financial_exit_observations SET state=?,last_tick=?,quote=?,difference_r=?,
                      samples=samples+1 WHERE trade_id=?""", (state, at, quote, delta, row["trade_id"]))


def record_dispositions(repo, analyses, signals, version):
    """Preserve the actual gate reason without rewriting the shadow setup's origin."""
    with repo.connection() as db:
        for symbol, report in analyses.items():
            signal = signals.get(symbol)
            if not signal or signal.signal_id != report.signal_id or signal.direction not in ("BUY", "SELL"):
                continue
            key = f"{signal.opportunity_key}:{signal.strategy_name}:{signal.direction}"
            db.execute(
                """INSERT OR IGNORE INTO financial_shadow_decisions
                   SELECT ?,mode,setup,?,?,? FROM shadow_setups WHERE mode=? AND setup=? AND state!='EXECUTED'""",
                (signal.signal_id, report.as_of.isoformat(), report.execution_outcome or signal.reason,
                 version, signal.mode, key),
            )
