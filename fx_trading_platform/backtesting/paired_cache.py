"""Incremental offline ingestion. No terminal, ledger or network dependencies."""
import argparse
import hashlib
import json
from pathlib import Path
import re

import numpy as np
import pandas as pd


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read_side(path):
    data = pd.read_csv(path)
    stamp = data.pop("timestamp").to_numpy()
    if (not np.issubdtype(stamp.dtype, np.integer) or (stamp % 300000).any()
            or (np.diff(stamp) <= 0).any() or not len(stamp)):
        raise ValueError(f"Invalid UTC M5 chronology: {path.name}")
    prices = data[["open", "high", "low", "close"]].to_numpy(float)
    o, h, l, c = prices.T
    if (not np.isfinite(prices).all() or (prices <= 0).any() or
            (h < np.maximum(o, c)).any() or (l > np.minimum(o, c)).any()):
        raise ValueError(f"Invalid OHLC: {path.name}")
    return stamp, prices


def ingest(folder, cache):
    cache.mkdir(parents=True, exist_ok=True)
    inventory = {}
    for file in sorted(folder.glob("*-m5-bid-*.csv")):
        symbol, _, _, first, last = re.fullmatch(
            r"([a-z]{6})-(m5)-(bid)-(\d{4}-\d\d-\d\d)-(\d{4}-\d\d-\d\d)\.csv", file.name).groups()
        symbol = symbol.upper()
        if symbol in inventory:
            raise ValueError("One non-overlapping file pair per symbol required")
        ask_file = file.with_name(file.name.replace("-bid-", "-ask-"))
        source = [digest(file), digest(ask_file)]
        dest = cache/f"{symbol}.npz"
        meta = dest.with_suffix(".json")
        if meta.exists() and dest.exists():
            old = json.loads(meta.read_text())
            if old["source"] == source and old["digest"] == digest(dest):
                inventory[symbol] = old
                continue
        stamp, bid = read_side(file)
        other, ask = read_side(ask_file)
        if not np.array_equal(stamp, other):
            raise ValueError(f"Unpaired timestamps for {symbol}")
        utc = pd.to_datetime(stamp, unit="ms", utc=True)
        if utc[0] < pd.Timestamp(first, tz="UTC") or utc[-1] >= pd.Timestamp(last, tz="UTC"):
            raise ValueError("Timestamp outside file bounds")
        active = (bid[:, 1] > bid[:, 2]) | (ask[:, 1] > ask[:, 2])
        positive = (ask[:, 0] > bid[:, 0]) & (ask[:, 3] > bid[:, 3])
        temporary = dest.with_suffix(".part.npz")
        np.savez_compressed(temporary, stamp=stamp, bid=bid, ask=ask, active=active, positive=positive)
        temporary.replace(dest)
        record = dict(source=source, digest=digest(dest), start=str(utc[0]), end=str(utc[-1]),
                      bars=len(stamp), gaps=int((np.diff(stamp) != 300000).sum()),
                      flat=int((~active).sum()), nonpositive=int((~positive).sum()),
                      weekend_active=int(((utc.day_of_week >= 5) & active).sum()),
                      median_price=float(np.median(bid[:, 3])))
        meta.write_text(json.dumps(record))
        inventory[symbol] = record
    if not inventory:
        raise ValueError("No paired M5 sources")
    (cache/"inventory.json").write_text(json.dumps(inventory, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("cache", type=Path)
    args = parser.parse_args()
    ingest(args.folder, args.cache)
