"""Export closed broker bars to a new research directory without changing symbol selection."""
from datetime import datetime, timezone
from pathlib import Path
import argparse
import json

import numpy as np


def collect(mt5, folder, pairs, bars):
    folder.mkdir(parents=True, exist_ok=False, mode=0o700)
    terminal, account = mt5.terminal_info(), mt5.account_info()
    if not terminal or not terminal.connected or not account:
        raise RuntimeError("Signed-in terminal required")
    catalogue = mt5.symbols_get()
    manifest = dict(max_bars=terminal.maxbars, captured=datetime.now(timezone.utc).isoformat(),
                    currency=account.currency, leverage=account.leverage, instruments={})
    for pair in pairs:
        matches = [s for s in catalogue if s.currency_base + s.currency_profit == pair and s.visible
                   and s.trade_mode == 4 and s.trade_tick_size > 0]
        if len(matches) != 1:
            print(pair, "no unique visible contract", len(matches))
            continue
        spec = matches[0]
        item = manifest["instruments"][pair] = {k: getattr(spec, k) for k in (
            "point", "trade_tick_size", "trade_contract_size", "volume_min", "volume_step",
            "volume_max", "trade_stops_level", "trade_freeze_level", "trade_mode", "swap_mode", "swap_long", "swap_short")}
        for tf in ("M5", "H1", "M15", "M1"):
            count = min(bars, terminal.maxbars - 1)
            for size in (min(count, 20000) if tf == "H1" else count, min(count, 10000)):
                rates = mt5.copy_rates_from_pos(spec.name, getattr(mt5, "TIMEFRAME_" + tf), 1, size)
                if rates is not None and len(rates):
                    break
            if rates is None or not len(rates):
                print(pair, tf, mt5.last_error()[0])
                continue
            if not (np.diff(rates["time"]) > 0).all():
                raise ValueError("Unordered broker bars")
            current = mt5.account_info()
            if not current or (current.login, current.server) != (account.login, account.server):
                raise RuntimeError("Broker identity changed during export")
            np.save(folder / (pair + "-" + tf), rates, allow_pickle=False)
            item[tf] = [len(rates), int(rates["time"][0]), int(rates["time"][-1])]
            print(pair, tf, len(rates), flush=True)
        (folder / "coverage.json").write_text(json.dumps(manifest, indent=2))


def collect_ticks(mt5, rows, folder):
    """Collect a hold window for each already identified technical setup."""
    from datetime import timedelta
    folder.mkdir(exist_ok=True, mode=0o700)
    catalogue = mt5.symbols_get()
    for row in rows:
        if "at" not in row:
            continue
        at = datetime.fromisoformat(row["at"])
        pair = row["symbol"]
        matches = [s for s in catalogue if s.currency_base+s.currency_profit == pair and s.visible
                   and s.trade_mode == 4 and s.trade_tick_size > 0]
        if len(matches) != 1:
            continue
        file = folder / f"{pair}-{int(at.timestamp())}.npy"
        if file.exists():
            continue
        ticks = mt5.copy_ticks_range(matches[0].name, at, at+timedelta(hours=4), mt5.COPY_TICKS_ALL)
        if ticks is not None and len(ticks):
            np.save(file, np.array([ticks["time_msc"], ticks["bid"], ticks["ask"]]).T, allow_pickle=False)


if __name__ == "__main__":
    import MetaTrader5 as mt5
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("pairs", nargs="*")
    parser.add_argument("--bars", type=int, default=99999)
    parser.add_argument("--signals", type=Path)
    options = parser.parse_args()
    if not mt5.initialize():
        raise SystemExit("MT5 unavailable")
    try:
        if options.signals:
            collect_ticks(mt5, map(json.loads, options.signals.read_text().splitlines()), options.directory)
        else:
            collect(mt5, options.directory, options.pairs, options.bars)
    finally:
        mt5.shutdown()
