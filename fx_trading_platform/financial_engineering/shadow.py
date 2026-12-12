"""Separate, quote-sampled research ledger. Never submits orders or trains calibration."""

from math import isfinite


def observe(repo, signal, tick, now, atr, regime, minimum):
    at = tick.time.timestamp()
    if not 0 < tick.bid <= tick.ask or at > now.timestamp():
        return
    symbol, mode = signal.canonical_symbol, signal.mode
    key = f"{signal.opportunity_key}:{signal.strategy_name}:{signal.direction}"
    decision = signal.decision.value
    with repo.connection() as db:
        db.execute("BEGIN IMMEDIATE")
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
