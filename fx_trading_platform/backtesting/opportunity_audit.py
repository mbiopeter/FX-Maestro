"""Exploratory accounting of room, costs and overlap on the frozen ablation ledger."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from fx_trading_platform.backtesting.ablation_events import aggregate, load


def occupancy(rows):
    busy = {}
    keep = []
    for row in rows[["symbol"]].itertuples():
        keys = row.symbol[:3], row.symbol[3:]
        free = all(busy.get(key, row.Index) <= row.Index for key in keys)
        if free:
            for key in keys:
                busy[key] = row.Index + pd.Timedelta(hours=4)
        keep.append(free)
    return rows[keep]


def phases(bid, rows):
    """Apply the frozen forward phase definition to completed M15 observations only."""
    bars = aggregate(bid, 15)
    close = bars.close
    width = bars.high-bars.low
    context = pd.DataFrame(dict(
        vol=width.shift().rolling(20).mean(), trend=close.shift()-close.shift(21),
        impulse=close.diff(3), rising=close.diff().rolling(3).min(),
        falling=close.diff().rolling(3).max(),
        contiguous=bars.index-bars.index.to_series().shift(21) == pd.Timedelta(minutes=315)))
    ctx = context.reindex(rows.index.floor("15min"))
    ctx.index = rows.index
    side = rows.side
    run = np.where(side > 0, ctx.rising > 0, ctx.falling < 0)
    impulse = side*ctx.impulse
    trend = side*ctx.trend > 0
    return np.select([~ctx.contiguous.eq(True) | ctx.vol.isna() | (ctx.vol <= 0),
                      run & (impulse > 2*ctx.vol), trend & (impulse < 0), trend],
                     ["unknown", "exhausted", "correction", "continuation"], default="emerging")


def audit(folder, dest):
    cache = folder/"cache"
    meta = json.loads((cache/"inventory.json").read_text())
    specs = json.loads((folder/"additional.json").read_text())
    yen = load(cache, "USDJPY", meta["USDJPY"])[0].close.shift(freq="5min")
    frames = []
    for symbol, record in meta.items():
        bid, ask, _ = load(cache, symbol, record)
        spec = specs[symbol]
        raw = pd.read_csv(folder/"results"/f"{symbol}.csv.gz")
        raw.index = pd.to_datetime(raw.pop("at"), utc=True)
        rows = raw.loc[raw.priced & raw.execution].copy()
        if symbol == "EURUSD":
            bad = pd.to_datetime(pd.read_csv(dest/"exceptions.csv")["at"], utc=True)
            excluded = pd.DatetimeIndex([t-pd.Timedelta(minutes=i*5) for t in bad for i in range(48)])
            rows = rows[~rows.index.isin(excluded)]
        spread = (ask.open-bid.open).reindex(rows.index)
        rate = (yen.reindex(rows.index) if symbol.endswith("JPY") else
                rows.close if symbol.startswith("USD") else 1.)
        fee = 7*rate/spec["trade_contract_size"]
        slip = 2*spec["point"]
        risk = rows.distance*rows.atr+fee+slip
        # Signed change of the exit-side price relative to that same side at entry.
        # Limit targets in the source replay incur no exit slip.
        rows["drag"] = (spread+fee+slip*(2-rows.hit))/risk
        rows["movement"] = rows.fixed+rows.drag
        rows["room"] = pd.cut(rows.rr, [-np.inf, 1., 1.5, 2., np.inf], right=False,
                              labels=["under1", "1to1.5", "1.5to2", "2plus"])
        rows["phase"] = phases(bid, rows)
        frames.append(rows)
    data = pd.concat(frames).sort_values(["at", "symbol", "strategy"])
    records, contexts = [], []
    for strategy, group in data.groupby("strategy"):
        for floor in (0., 1., 1.5, 2.):
            sample = group[group.rr >= floor]
            for name, part in (("all", sample), ("reserved", occupancy(sample) if len(sample) else sample)):
                if floor == 0 and name == "reserved":
                    for phase, cell in part.groupby("phase"):
                        contexts.append(dict(strategy=strategy, phase=phase, mfe=cell.mfe.mean(),
                                             mae=cell.mae.mean(), **summary(cell)))
                records.append(dict(strategy=strategy, floor=floor, portfolio=name, candidates=len(sample),
                                    **summary(part)))
    pd.DataFrame(contexts).to_csv(dest/"phases.csv", index=False)
    pd.DataFrame(records).to_csv(dest/"floors.csv", index=False)
    pd.DataFrame([dict(strategy=k, band=b, **summary(part))
                  for (k,b), part in data.groupby(["strategy","room"], observed=True)]).to_csv(
                      dest/"payoffs.csv", index=False)


def summary(rows):
    if rows.empty:
        return dict(n=0)
    r = rows.fixed
    return dict(n=len(r), win=(r > 0).mean(), target=rows.hit.mean(), movement=rows.movement.mean(),
                friction=rows.drag.mean(), mean_r=r.mean(), total=r.sum(), stress=rows.stress.mean(),
                stress_n=rows.stress.count(), avg_win=r[r > 0].mean(), avg_loss=r[r < 0].mean(),
                pf=r[r > 0].sum()/-r[r < 0].sum() if (r < 0).any() else None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    audit(args.folder, args.dest)
