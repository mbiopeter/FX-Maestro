"""Offline matched M5 counterfactuals. Never a production order or account simulation."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from fx_trading_platform.backtesting.ablation_events import STEP, events, load, ranks

POLICIES = ("fixed", "atr2", "delayed", "swing", "extend")


def manage(high, low, opened, close, entry, stop, target, cost, slip, policy, starts=None):
    """All prices signed in trade direction. Prior protection wins ambiguous bars."""
    n, width = high.shape
    risk = entry-stop+cost+slip
    live_stop, goal = stop.copy(), target.copy()
    starts = np.zeros(n, dtype=int) if starts is None else starts
    done = np.zeros(n, dtype=bool)
    pnl, mfe, mae = (np.zeros(n) for _ in range(3))
    reached = np.zeros(n, dtype=bool)
    extended = np.zeros(n, dtype=bool)
    tr = high-low
    tr[:, 1:] = np.maximum(high[:, 1:], close[:, :-1])-np.minimum(low[:, 1:], close[:, :-1])
    for i in range(width):
        active = ~done & (starts <= i)
        loss = active & (low[:, i] <= live_stop)
        win = active & ~loss & (high[:, i] >= goal)
        # Never count a possible post-stop spike as a captured excursion.
        best = np.where(loss, opened[:, i], np.minimum(high[:, i], goal))
        mfe = np.where(active, np.maximum(mfe, best-entry-cost), mfe)
        worst = np.where(loss, np.minimum(opened[:, i], live_stop), low[:, i])
        mae = np.where(active, np.minimum(mae, worst-entry-cost), mae)
        pnl[loss] = np.minimum(opened[loss, i], live_stop[loss])-slip[loss]-entry[loss]-cost[loss]
        pnl[win] = goal[win]-entry[win]-cost[win]
        reached |= win
        done |= loss | win
        if policy == "fixed" or i < 5 or i == width-1:
            continue
        eligible = ~done & (i-starts >= (11 if policy == "delayed" else 5))
        vol = tr[:, max(i-13, 0):i+1].mean(axis=1)
        if policy in ("swing", "extend"):
            next_stop = low[:, i-3:i+1].min(axis=1)-.25*vol
        else:
            next_stop = high[:, :i+1].max(axis=1)-2*vol
        improve = eligible & (next_stop > live_stop) & (next_stop > entry+cost+slip) & (next_stop < close[:, i])
        live_stop[improve] = next_stop[improve]
        if policy == "extend":
            extend = (improve & (goal-close[:, i] < 1.5*vol) &
                      (close[:, i] > high[:, i-4:i].max(axis=1)) &
                      (close[:, i]-close[:, i-3] > vol))
            goal[extend] += 2*vol[extend]
            extended |= extend
    pnl[~done] = close[~done, -1]-entry[~done]-cost[~done]-slip[~done]
    return dict(r=pnl/risk, hit=reached, mfe=mfe/risk, mae=mae/risk, extended=extended)


def price_batch(rows, bid, ask, valid, spec, rates, trigger, scale=1.):
    """A fixed USD 50 loss budget for size tests. Continuous R also for size rejections."""
    index = bid.index.get_indexer(rows.index)
    j = index[:, None]+np.arange(48)
    complete = (index >= 0) & (j[:, -1] < len(bid))
    j = j.clip(0, len(bid)-1)
    complete &= (bid.index[j[:, -1]]-rows.index == 47*STEP) & valid[j].all(axis=1)
    s = rows.side.to_numpy(float)
    unit = spec["trade_contract_size"]*rates
    slip = np.full(len(rows), 2*spec["point"]*scale)
    fee = 7*scale/unit
    delta = (ask.open-bid.open).to_numpy()[j]
    widen = (scale-1)*delta/2

    def quote(a, b):
        return np.where(s[:, None] > 0, bid[a].to_numpy()[j], -ask[b].to_numpy()[j])-widen

    op, high, low, close = (quote(*keys) for keys in (("open", "open"), ("high", "low"),
                                                     ("low", "high"), ("close", "close")))
    entry = op[:, 0]+scale*delta[:, 0]+slip
    stop, target = rows.stop.to_numpy()*s, rows.objective.to_numpy()*s
    risk = entry-stop+fee+slip
    minimum = spec["point"]*max(spec["trade_stops_level"], spec["trade_freeze_level"])
    aligned = (op[:, 0]-stop > minimum) & (target-entry > minimum)
    usable = complete & np.isfinite(risk) & (risk > 0) & aligned & rows.context.to_numpy()
    safe_risk = np.where(usable, risk, np.nan)
    rr = (target-entry-fee)/safe_risk
    step = spec["volume_step"]
    lots = np.minimum(spec["volume_max"], np.floor(50/(safe_risk*unit*step))*step)
    sized = (lots >= spec["volume_min"]) & (lots*np.abs(entry)*unit/400 <= 5000)
    execution = (sized & (scale*delta[:, 0] <= .20*rows.atr.to_numpy()) &
                 (target-entry >= 4*(scale*delta[:, 0]+fee+2*slip)))
    out = dict(path=complete, priced=usable, execution=execution, rr=rr,
               distance=(entry-stop)/rows.atr.to_numpy())
    args = high, low, op, close, entry, stop, target, fee, slip
    for policy in POLICIES if scale == 1 else ("fixed",):
        result = manage(*args, policy)
        out[policy] = np.where(usable, result["r"], np.nan)
        if policy == "fixed":
            for key in ("hit", "mfe", "mae"):
                out[key] = np.where(usable, result[key], np.nan)
        if policy == "extend":
            out["extensions"] = usable & result["extended"]
    if scale != 1:
        return out

    # A level touched before confirmation consumes the opportunity, even if it later recovers.
    delay = np.full(len(rows), -1, dtype=int)
    alive = usable.copy()
    for k in range(1, 4):
        alive &= (low[:, k-1] > stop) & (high[:, k-1] < target)
        confirmed = trigger.reindex(rows.index+k*STEP).to_numpy() == s
        delay[(delay < 0) & alive & confirmed] = k
    starts = delay.clip(0)
    ix = np.arange(len(rows)), starts
    later_entry = op[ix]+delta[ix]+slip
    accepted = (delay > 0) & (op[ix]-stop > minimum) & (later_entry < target-minimum)
    later = manage(high, low, op, close, later_entry, stop, target, fee, slip, "fixed", starts)
    out.update(delay=np.where(accepted, delay*5, np.nan),
               waited=np.where(accepted, later["r"], np.nan),
               remaining=np.where(accepted, (target-later_entry)/np.where(usable, target-entry, np.nan), np.nan),
               wait_mfe=np.where(accepted, later["mfe"], np.nan), wait_mae=np.where(accepted, later["mae"], np.nan))
    return out


def run(cache, specs, output):
    inventory = json.loads((cache/"inventory.json").read_text())
    band = ranks(cache, inventory)
    jpy, _, _ = load(cache, "USDJPY", inventory["USDJPY"])
    yen = jpy.close.shift(freq="5min")
    output.mkdir(exist_ok=True, parents=True)
    for symbol, meta in inventory.items():
        bid, ask, valid = load(cache, symbol, meta)
        rows, trigger, _ = events(symbol, bid, band)
        if symbol.endswith("JPY"):
            rates = 1/yen.reindex(rows.index).to_numpy()
        elif symbol.endswith("USD"):
            rates = np.ones(len(rows))
        elif symbol.startswith("USD"):
            rates = 1/rows.close.to_numpy()
        else:
            raise ValueError(f"No USD conversion for {symbol}")
        pieces = []
        for start in range(0, len(rows), 4096):
            chunk = rows.iloc[start:start+4096]
            args = chunk, bid, ask, valid, specs[symbol], rates[start:start+len(chunk)], trigger
            normal, stress = price_batch(*args), price_batch(*args, scale=1.5)
            pieces.append(chunk.assign(**normal, stress=stress["fixed"], stress_execution=stress["execution"],
                                       stress_rr=stress["rr"]))
        frame = pd.concat(pieces)
        frame.index.name = "at"
        frame.to_csv(output/f"{symbol}.csv.gz", compression={"method": "gzip", "compresslevel": 1, "mtime": 0})
        print(symbol, len(frame), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("specs", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run(args.cache, json.loads(args.specs.read_text()), args.output)
