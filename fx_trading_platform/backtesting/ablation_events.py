"""Principle-level research events. Timestamps on features always denote bar CLOSE."""
import json

import numpy as np
import pandas as pd

from fx_trading_platform.backtesting.paired_cache import digest
from fx_trading_platform.strategies.market import atr, ema, rsi
from fx_trading_platform.technical_analysis.indicators import compute_indicator_series

GATES = ("regime", "direction", "structure", "momentum", "volatility", "lower")
STEP = pd.Timedelta(minutes=5)


def load(cache, symbol, record):
    path = cache/f"{symbol}.npz"
    if digest(path) != record["digest"]:
        raise ValueError(f"Cache integrity failure: {symbol}")
    with np.load(path, allow_pickle=False) as data:
        idx = pd.to_datetime(data["stamp"], unit="ms", utc=True)
        columns = ["open", "high", "low", "close"]
        bid, ask = (pd.DataFrame(data[key], index=idx, columns=columns) for key in ("bid", "ask"))
        valid = data["positive"] & data["active"]
    return bid, ask, valid


def aggregate(bid, minutes):
    # Input times are opens. Require all constituent active bars.
    active = bid.loc[bid.high > bid.low]
    grouped = active.resample(f"{minutes}min", label="right", closed="left")
    frame = grouped.agg(dict(open="first", high="max", low="min", close="last"))
    return frame.loc[grouped.size() == minutes//5]


def ranks(cache, inventory):
    series = {}
    for sym, meta in inventory.items():
        if "USD" not in sym or sym.startswith("X"):
            continue
        bid, _, _ = load(cache, sym, meta)
        close = aggregate(bid, 60).close
        log = np.log(close)
        score = log.diff(6)/log.diff().rolling(6).std().replace(0, np.nan)
        series[sym] = score if sym.endswith("USD") else -score
    if len(series) < 3:
        raise ValueError("Insufficient USD peers")
    frame = pd.DataFrame(series).dropna()
    k = max(1, len(series)//3)
    order = frame.rank(axis=1, method="average")
    band = (order > len(series)-k).astype(int) - (order <= k).astype(int)
    for sym in series:
        if sym.startswith("USD"):
            band[sym] *= -1
    return band


def sessions(index):
    def local(zone):
        dt = index.tz_convert(zone)
        return dt.hour*60 + dt.minute - 480
    london, ny = local("Europe/London"), local("America/New_York")
    ldn, usa = (london >= 0) & (london < 480), (ny >= 0) & (ny < 480)
    return np.select([ldn & usa, ldn, usa], ["overlap", "London", "NY"], default="other"), london, ny


def opening_events(five):
    _, london, ny = sessions(five.index)
    for elapsed in (london, ny):
        bars = five.loc[(elapsed > 0) & (elapsed <= 120)]
        day = bars.index.normalize()
        head = bars.loc[elapsed[(elapsed > 0) & (elapsed <= 120)] <= 15]
        opening = head.groupby(head.index.normalize()).agg(top=("high", "max"), low=("low", "min"),
                                                           count=("close", "size"))
        levels = opening.reindex(day).set_axis(bars.index)
        side = (bars.close > levels.top).astype(int)-(bars.close < levels.low).astype(int)
        # No opening candle can cross its own extreme. Do not emit before completion.
        side = side.where((levels["count"] == 3) & (bars.index.minute % 5 == 0), 0)
        keep = (side != 0) & ((side != 0).groupby(day).cumsum() == 1)
        target = levels.top.where(side > 0, levels.low) + side*(levels.top-levels.low)
        yield bars.index[keep], side[keep], target[keep]


def events(symbol, bid, band):
    five = aggregate(bid, 5)
    m = aggregate(bid, 15)
    h = aggregate(bid, 60)
    mvol, fvol = atr(m), atr(five)
    htf = pd.DataFrame(dict(line=ema(h.close, 50)-ema(h.close, 200),
                            adx=compute_indicator_series(h).adx_14), index=h.index)
    madx = compute_indicator_series(m).adx_14
    osc, line, mean = rsi(m.close), ema(m.close, 20), m.close.rolling(20).mean()
    width = 2*m.close.rolling(20).std(ddof=0)
    top, base = m.high.rolling(20).max().shift(), m.low.rolling(20).min().shift()
    squeezed = ((mean-line).abs()+width < 1.5*mvol).rolling(4).sum().shift() == 4
    rank = band[symbol].reindex(m.index, method="ffill", tolerance=pd.Timedelta(minutes=59)) if symbol in band else None
    labels, _, _ = sessions(five.index)
    session = pd.Series(labels, index=five.index)
    trigger = (five.close > five.high.shift()).astype(int) - (five.close < five.low.shift()).astype(int)
    trigger = trigger.where(trigger*(five.close-five.open) > 0, 0)
    parts = []

    def add(name, idx, side, stop, target, volatility):
        if not len(idx):
            return
        frame = pd.DataFrame(dict(side=side, stop=stop, objective=target, atr=volatility), index=idx)
        frame["strategy"] = name
        parts.append(frame)

    for idx, side, target in opening_events(five):
        stop = five.low.loc[idx].where(side > 0, five.high.loc[idx])-.15*side*fvol.loc[idx]
        add("opening_range", idx, side, stop, target, fvol.loc[idx])

    for side in (1, -1):
        high, low = (m.high, m.low) if side > 0 else (m.low, m.high)
        default_stop = side*(side*low).rolling(6).min()-.15*side*mvol
        limit = top if side > 0 else base
        depth = side*(limit-m.close)/(top-base).replace(0, np.nan)
        band_edge = mean-side*width
        tests = {
            "ma_trend": (side*(m.close-line) > 0) & (side*(m.close-line).shift() <= 0) & (side*line.diff() > 0),
            "time_series_momentum": side*m.close.diff(12) > mvol.shift(),
            "donchian_turtle": side*(m.close-limit) > 0,
            "fibonacci_trend": depth.between(.382, .618) & (side*m.close.diff(20).shift() > 0),
            "mean_reversion": (side*(m.close-band_edge) > 0) & (side*(m.close-band_edge).shift() < 0),
            "rsi_reversion": (side*(osc-50) > -18) & (side*(osc.shift()-50) <= -18),
            "compression": squeezed & (side*m.close > (side*high).rolling(12).max().shift()),
        }
        if rank is not None:
            tests["currency_momentum"] = rank == side
        for name, condition in tests.items():
            idx = m.index[condition & ~condition.shift(fill_value=False)]
            stop, objective = default_stop, None
            if name == "donchian_turtle":
                stop = m.close-side*2*mvol
            elif name == "fibonacci_trend":
                stop, objective = (base if side > 0 else top)-side*.15*mvol, limit
            elif name == "compression":
                stop = side*(side*low).rolling(12).min().shift()-side*.15*mvol
            elif name in ("mean_reversion", "rsi_reversion"):
                objective = mean
            if objective is None:
                objective = m.close+3*(m.close-stop)
            add(name, idx, side, stop.loc[idx], objective.loc[idx], mvol.loc[idx])

    rows = pd.concat(parts).sort_index()
    rows["session"] = session.reindex(rows.index)
    rows = rows.loc[(rows.session != "other") & (rows.index.day_of_week < 5)].copy()
    context = pd.DataFrame(dict(adx=madx, move=m.close.diff(3), median=mvol.rolling(30).median(),
                                upper=m.high.shift(), lower=m.low.shift(), close=m.close, vol=mvol))
    ctx = context.reindex(rows.index, method="ffill", tolerance=pd.Timedelta(minutes=14))
    hour = htf.reindex(rows.index, method="ffill", tolerance=pd.Timedelta(minutes=59))
    side = rows.side
    fade = rows.strategy.isin(["mean_reversion", "rsi_reversion"])
    rows["regime"] = np.where(fade, ctx.adx < 23, ctx.adx >= 19)
    rows["direction"] = np.where(fade, hour.adx < 23, side*hour.line > 0)
    rows["structure"] = side*(ctx.close-ctx.upper.where(side > 0, ctx.lower)) > 0
    rows["momentum"] = side*ctx.move > 0
    rows["volatility"] = (ctx.vol/ctx["median"]).between(.75, 1.35)
    rows["lower"] = trigger.reindex(rows.index) == side
    rows["context"] = ctx.notna().all(axis=1) & hour.notna().all(axis=1)
    rows["symbol"] = symbol
    rows["close"] = five.close.reindex(rows.index)
    return rows, trigger, fvol
