"""Exploratory M5 opening-range replay on paired bid and ask OHLC. No account access."""
import argparse
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from fx_trading_platform.backtesting.eligibility import entry_check
from fx_trading_platform.backtesting.walk_forward import closed
from fx_trading_platform.strategies.market import StrategyContext, atr
from fx_trading_platform.strategies.production import OpeningRange


def load_pair(path):
    def read(file):
        frame = pd.read_csv(file)
        frame.index = pd.to_datetime(frame.pop("timestamp"), unit="ms", utc=True)
        if frame.index.has_duplicates or not frame.index.is_monotonic_increasing:
            raise ValueError("Non-chronological prices")
        return frame
    bid = read(path)
    ask = read(path.with_name(path.name.replace("-bid-", "-ask-")))
    if not bid.index.equals(ask.index):
        raise ValueError("Unsynchronized sides")
    # Vendor files include flat weekend placeholders.
    active = (bid.high > bid.low) | (ask.high > ask.low)
    # Keep every raw next opening. The eventual range of a future bar must
    # never decide which quote is available at its opening.
    bid["active"] = active
    history = bid.loc[active].copy()
    data = {}
    for tf, minutes in (("H1", 60), ("M15", 15)):
        grouped = history.resample(f"{minutes}min")
        bars = grouped.agg(dict(open="first", high="max", low="min", close="last"))
        bars = bars.loc[grouped.size() == minutes//5].copy()
        bars["timestamp"] = bars.index
        data[tf] = bars
    history["timestamp"] = history.index
    return dict(data, M5=history), bid, ask


def decisions(data, bid, ask):
    rule = OpeningRange()
    m = data["M5"]
    vol = atr(m).shift().to_numpy()
    o, h, l, c = (m[k].to_numpy() for k in ("open", "high", "low", "close"))
    asks, bids = ask.open.to_numpy(), bid.open.to_numpy()
    for day in pd.bdate_range(m.index[0].normalize(), m.index[-1].normalize()):
        for session, opening in rule.openings(day+pd.Timedelta(hours=12)):
            i = m.index.searchsorted(opening)
            if i < 220 or i >= len(m) or m.index[i] != opening or opening not in data["M15"].index:
                continue
            top, bottom = h[i:i+3].max(), l[i:i+3].min()
            span = top-bottom
            if not 0 < span <= rule.rules.opening_max_atr*vol[i]:
                continue
            end = m.index.searchsorted(opening+pd.Timedelta(minutes=rule.rules.opening_window_minutes))
            shortlist = set()
            for sign, level in ((1, top), (-1, bottom)):
                crossed = np.flatnonzero(sign*(c[i+3:end]-level) > .05*vol[i])
                if not len(crossed):
                    continue
                j = i+3+crossed[0]
                if sign*(c[j]-o[j]) < rule.rules.displacement_atr*vol[i] or h[j]-l[j] < rule.rules.opening_min_expansion*vol[i]:
                    continue
                edge = l if sign > 0 else h
                for k in range(j+2, end):
                    if sign*(c[k]-o[k]) <= 0 or sign*(c[k]-(h[k-1] if sign > 0 else l[k-1])) <= 0:
                        continue
                    if min(sign*(c[j+1:k]-level)) < -.15*vol[i]:
                        break
                    if not 0 < sign*(c[k]-level) <= .85*span:
                        continue
                    visits = sign*(edge[j+1:k]-level) <= .20*vol[i]
                    if visits.any() and int(visits[0])+np.count_nonzero(visits[1:] & ~visits[:-1]) == 1:
                        shortlist.add(k)
            for k in sorted(shortlist):
                at = m.index[k]+pd.Timedelta(minutes=5)
                frames = closed(data, at)
                mtf = SimpleNamespace(closed_candles=frames)
                signal = rule.evaluate(mtf, c[k], StrategyContext(at))
                if signal.direction == "NONE":
                    continue
                # Freeze the first setup even if the next quote or future window is absent.
                idx = bid.index.searchsorted(at)
                valid = idx < len(bid) and bid.index[idx] == at and asks[idx] > bids[idx]
                live = rule.evaluate(mtf, (asks[idx]+bids[idx])/2, StrategyContext(at)) if valid else None
                if live and (live.direction != signal.direction or live.evidence.get("setup_key") != signal.evidence["setup_key"]):
                    live = None
                yield session, at, idx, signal, live
                break


def simulate(signal, bid, ask, at, spec, scale):
    side = 1 if signal.direction == "BUY" else -1
    tick = (at.timestamp()*1000, bid.open.iloc[0], ask.open.iloc[0])
    stop, target, _, failure = entry_check(signal, tick, spec, scale)
    if failure:
        return {"reason": failure}
    unit = spec["trade_contract_size"]
    slip, fee = 2*spec["point"]*scale, 7*scale/unit
    extra = (tick[2]-tick[1])*(scale-1)/2
    entry = (tick[2] if side == 1 else tick[1])+side*(extra+slip)
    risk = side*(entry-stop)+fee+slip
    step = spec["volume_step"]
    lots = min(spec["volume_max"], np.floor(50/(risk*unit*step))*step)
    if lots < spec["volume_min"] or lots*entry*unit/spec["leverage"] > 5000:
        return {"reason": "size_or_margin"}
    if len(bid) != 48 or not bid.active.all() or not (bid.index == pd.date_range(at, periods=48, freq="5min")).all():
        return {"reason": "gap"}
    if not np.isfinite(bid.iloc[:, :4].to_numpy()).all() or not np.isfinite(ask.to_numpy()).all():
        return {"reason": "invalid_bar"}
    if (ask.open <= bid.open).any() or (ask.close <= bid.close).any():
        return {"reason": "invalid_spread"}
    # Stress widens the exit side by half each bar's opening spread increment.
    quotes = bid if side == 1 else ask
    offset = (ask.open-bid.open)*(scale-1)/2
    bad = side*(quotes.low if side == 1 else quotes.high)-offset
    good = side*(quotes.high if side == 1 else quotes.low)-offset
    hits = np.flatnonzero((bad <= side*stop) | (good >= side*target))
    j = int(hits[0]) if len(hits) else len(bid)-1
    stopped = bad.iloc[j] <= side*stop
    if stopped:
        fill = min(side*stop, side*quotes.open.iloc[j]-offset.iloc[j])-slip
    elif len(hits):
        fill = side*target
    else:
        fill = side*quotes.close.iloc[j]-offset.iloc[j]-slip
    pnl = fill-side*entry-fee
    return dict(r=float(pnl/risk), net=float(pnl*unit*lots), stopped=bool(stopped),
                later=bool(stopped and (good.iloc[j+1:] >= side*target).any()),
                ambiguous=bool(stopped and good.iloc[j] >= side*target),
                exit_ms=int((bid.index[j]+pd.Timedelta(minutes=5)).timestamp()*1000))


def study(folder, specs, leverage):
    jpy, _, _ = load_pair(next(folder.glob("usdjpy-m5-bid-*.csv")))
    conversion = jpy["M5"].close.shift(freq="5min")
    for file in sorted(folder.glob("*-m5-bid-*.csv")):
        symbol = file.name.split("-")[0].upper()
        data, bid, ask = load_pair(file)
        print(json.dumps(dict(symbol=symbol, active_bars=len(data["M5"]))), flush=True)
        for session, at, i, signal, live in decisions(data, bid, ask):
            row = dict(symbol=symbol, session=session, at=at.isoformat(), side=signal.direction,
                       phase="development" if at.year < 2022 else str(at.year))
            if not live:
                row["status"] = "quote_or_setup"
            else:
                spec = dict(specs[symbol], leverage=leverage)
                if symbol.endswith("JPY"):
                    if at not in conversion or pd.isna(conversion.at[at]) or conversion.at[at] <= 0:
                        print(json.dumps(dict(row, status="conversion")))
                        continue
                    spec["trade_contract_size"] /= conversion.at[at]
                elif not symbol.endswith("USD"):
                    spec["trade_contract_size"] /= bid.close.iloc[i-1]
                for key, scale in (("baseline", 1.), ("stress", 1.5)):
                    result = simulate(live, bid.iloc[i:i+48], ask.iloc[i:i+48], at, spec, scale)
                    if key == "baseline":
                        row["status"] = result.get("reason", "bar_proxy")
                    if "r" in result:
                        row[key] = result
                    elif key == "baseline":
                        break
            print(json.dumps(row), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("specs", type=Path)
    parser.add_argument("--leverage", type=int, required=True)
    args = parser.parse_args()
    study(args.folder, json.loads(args.specs.read_text()), args.leverage)
