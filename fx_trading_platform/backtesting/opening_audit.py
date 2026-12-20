"""Reconstruct original ORB decisions and measure outcomes conditional on archived first veto."""
from types import SimpleNamespace
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from fx_trading_platform.backtesting.ablation import price_batch
from fx_trading_platform.backtesting.paired_sessions import decisions, load_pair
from fx_trading_platform.signals.sl_tp_calculator import round_behind_level


def audit(folder, specs, archive):
    records = [json.loads(line) for line in archive.read_text().splitlines() if line.strip()]
    expected = {(r["symbol"], r["at"], r["session"]): r for r in records if "at" in r}
    conversion = load_pair(next(folder.glob("usdjpy-m5-bid-*.csv")))[0]["M5"].close.shift(freq="5min")
    frames = []
    for file in sorted(folder.glob("*-m5-bid-*.csv")):
        symbol = file.name.split("-")[0].upper()
        spec = specs[symbol]
        data, bid, ask = load_pair(file)
        rows = []
        for session, at, i, signal, live in decisions(data, bid, ask):
            original = expected.pop((symbol, at.isoformat(), session))
            if original["side"] != signal.direction:
                raise ValueError("Direction changed")
            side = 1 if signal.direction == "BUY" else -1
            rate = 1.
            if symbol.endswith("JPY"):
                rate /= conversion.get(at, np.nan)
            elif not symbol.endswith("USD"):
                rate /= bid.close.iloc[i-1]
            rows.append(dict(at=at, side=side, status=original["status"], rate=rate,
                             archived=original.get("baseline", {}).get("r", np.nan),
                             context=bool(live), atr=signal.evidence["entry_atr"],
                             stop=round_behind_level((live or signal).proposed_sl, side, SimpleNamespace(digits=round(-np.log10(spec["point"])), **spec)),
                             objective=round_behind_level((live or signal).proposed_tp1, side, SimpleNamespace(digits=round(-np.log10(spec["point"])), **spec))))
        if not rows:
            continue
        sample = pd.DataFrame(rows).set_index("at")
        valid = (bid.active & (ask.open > bid.open) & (ask.close > bid.close)).to_numpy()
        result = price_batch(sample, bid, ask, valid, spec, sample.rate.to_numpy(), pd.Series(dtype=float))
        frames.append(sample.assign(**result))
    if expected:
        raise ValueError("Missing archived decisions")
    all_rows = pd.concat(frames)
    accepted = all_rows.dropna(subset=["archived"])
    np.testing.assert_allclose(accepted.fixed, accepted.archived)
    return all_rows.groupby("status").agg(candidates=("side", "size"), priced=("fixed", "count"),
        wins=("fixed", lambda x: (x > 0).sum()), mean_r=("fixed", "mean"), target=("hit", "sum"),
        mfe=("mfe", "mean"), mae=("mae", "mean"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("folder", "specs", "archive", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    audit(args.folder, json.loads(args.specs.read_text()), args.archive).to_csv(args.output)
