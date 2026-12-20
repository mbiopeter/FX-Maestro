"""Opt-in one-way DEMO snapshots. Never waits for a consumer or for filesystem writes."""
from datetime import datetime
from functools import lru_cache
import hmac
import json
import os
from pathlib import Path
import socket


@lru_cache(maxsize=1)
def channel():
    if not os.getenv("FX_MAESTRO_STOP_FILE"):
        return None
    try:
        secret = Path(".forward-key").read_bytes()
        if len(secret) == 32:
            sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sender.setblocking(False)
            return sender, secret
    except OSError:
        return None


def snapshot(signal, market, mtf, fundamental, blackout, strength):
    spec, tick = market.spec, market.tick
    bars = mtf.closed_candles.get("M15")
    five = mtf.closed_candles.get("M5")
    data = []
    if bars is not None:
        data = [[t.timestamp(), float(o), float(h), float(l), float(c)]
                for t, o, h, l, c in zip(*(bars[k].values[-48:] if k != "timestamp" else
                                           bars[k].array[-48:] for k in ("timestamp","open","high","low","close")))]
    last = [0, 0.]
    if five is not None and len(five):
        last = [five.timestamp.iloc[-1].timestamp()+300, float(five.close.iloc[-1])]
    rank = strength.get("intraday") or {}
    native = None
    if signal.decision.value in ("BUY", "SELL"):
        setup = signal.evidence["strategy_setup"]
        native = dict(name=signal.strategy_name, side=1 if signal.direction == "BUY" else -1,
                      key=signal.opportunity_key, anchor=signal.entry_price, invalid=setup["invalidation"],
                      stop=signal.sl_price, goal=signal.tp1_price, volatility=setup["entry_atr"],
                      expiry=datetime.fromisoformat(setup["expires_at"]).timestamp(),
                      floor=signal.evidence["minimum_target_rr"], heuristic=signal.confidence)
    return dict(mode=signal.mode, symbol=signal.canonical_symbol, at=tick.time.timestamp(),
                bid=tick.bid, ask=tick.ask, native=native, decision=signal.decision.value,
                bars=data, five=last, rank=int(rank.get("direction", 0)), gap=float(rank.get("gap", 0.)),
                macro={"BULLISH": 1, "BEARISH": -1, "NEUTRAL": 0}.get(fundamental.outlook)
                if fundamental.has_data and fundamental.news_quality_score > 0 else None,
                blackout=bool(blackout[0]), regime=mtf.overall_condition.value,
                contract=[spec.trade_tick_size, spec.point, spec.trade_tick_value, spec.volume_step,
                          spec.volume_min, spec.volume_max, max(spec.trade_stops_level, spec.trade_freeze_level),
                          spec.trade_mode])


def publish(signal, market, mtf, fundamental, blackout, strength):
    try:
        if signal.mode != "DEMO" or market.is_stale or not market.market_open:
            return
        link = channel()
        if link:
            sender, secret = link
            payload = json.dumps(snapshot(signal, market, mtf, fundamental, blackout, strength),
                                 allow_nan=False, default=float, separators=(",", ":")).encode()
            sender.sendto(hmac.digest(secret, payload, "sha256")+payload, ("127.0.0.1", 37942))
    except Exception:
        # Lost observations are preferable to delaying or changing an operational decision.
        return


def publish_path(rows):
    """Distinct authenticated envelope. Path samples never drive strategy evaluation."""
    try:
        link = channel()
        if link:
            sender, secret = link
            data = b"PATH1"+json.dumps(rows, allow_nan=False, separators=(",",":")).encode()
            sender.sendto(hmac.digest(secret, data, "sha256")+data, ("127.0.0.1",37942))
    except (OSError, ValueError, TypeError):
        return
