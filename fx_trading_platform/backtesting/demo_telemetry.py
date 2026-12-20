"""Export a private, read-only DEMO snapshot. No broker or strategy imports."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

import numpy as np
import pandas as pd


def behavior(row, bars, now):
    start = row.at.ceil("5min")
    end = start + pd.Timedelta(hours=4)
    if end > now or row.symbol not in bars:
        return {}
    frame = bars[row.symbol].reindex(pd.date_range(start, periods=48, freq="5min"))
    if (not np.isfinite(frame.to_numpy()).all() or (frame <= 0).any().any()
            or (frame.high <= frame.low).any()
            or (frame.high < frame[["open", "close"]].max(axis=1)).any()
            or (frame.low > frame[["open", "close"]].min(axis=1)).any()):
        return {}
    side = 1 if row.direction == "BUY" else -1
    price = frame.open.iloc[0]
    distance = side*(price-row.sl_price)
    if not distance > 0 or not side*(row.tp1_price-price) > 0:
        return {}
    good, bad = (frame.high, frame.low) if side > 0 else (frame.low, frame.high)
    return dict(move=side*(frame.close.iloc[-1]-price)/distance,
                favorable=(side*(good-price)).max()/distance, adverse=(side*(bad-price)).min()/distance,
                touched=float((side*(good-row.tp1_price) >= 0).any()))


def components(sample):
    """Descriptive scores on unique setups with a complete bid path."""
    for name, group in sample.dropna(subset=["move", "components"]).groupby("strategy_name"):
        values = pd.json_normalize(group.components.map(json.loads))
        move = group.move.reset_index(drop=True)
        for key, series in values.items():
            levels = series.nunique()
            yield dict(strategy=name, component=key, n=series.count(), levels=levels,
                       minimum=series.min(), maximum=series.max(),
                       movement_corr=series.corr(move) if levels > 1 and move.nunique() > 1 else None)


def export(source, dest):
    dest.mkdir(mode=0o700, parents=True, exist_ok=False)
    now = pd.Timestamp.now(tz="UTC")
    with closing(sqlite3.connect(source.resolve().as_uri()+"?mode=ro", uri=True, timeout=.1)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        if db.execute("SELECT mode FROM account_snapshots ORDER BY id DESC LIMIT 1").fetchone() != ("DEMO",):
            raise ValueError("DEMO source required")
        signals = pd.read_sql_query("""SELECT s.signal_id, s.symbol, strategy_name, s.direction, decision,
            score, confidence, entry_price, sl_price, tp1_price, risk_reward, created_at,
            EXISTS(SELECT 1 FROM trade_executions t WHERE t.signal_id=s.signal_id
                AND action_type='OPEN_DEAL' AND status='FILLED') AS filled,
            json_extract(evidence_json,'$.strategy_setup.setup_key') AS setup,
            json_extract(evidence_json,'$.candidate_filters') AS candidate_filters,
            json_extract(evidence_json,'$.strategy_dispositions') AS dispositions,
            json_extract(evidence_json,'$.score_breakdown') AS components,
            json_extract(evidence_json,'$.market_condition') AS regime,
            json_extract(evidence_json,'$.safety_failures') AS failures,
            json_extract(evidence_json,'$.approval_threshold') AS threshold,
            json_extract(evidence_json,'$.fundamental_conflict') AS conflict
            FROM signals s WHERE mode='DEMO' ORDER BY created_at,s.rowid""", db)
        shadow = pd.read_sql_query("SELECT * FROM shadow_setups WHERE mode='DEMO'", db)
        m5 = pd.read_sql_query("""SELECT symbol,timestamp,open,high,low,close
                               FROM market_data WHERE timeframe='M5'""", db)
    shadow.to_csv(dest/"hypothetical.csv", index=False)
    signals["at"] = pd.to_datetime(signals.created_at, utc=True)
    signals["first"] = signals.setup.notna() & ~signals.duplicated(["symbol", "strategy_name", "direction", "setup"])
    signals.to_csv(dest/"decisions.csv", index=False)
    m5.index = pd.to_datetime(m5.pop("timestamp"), utc=True)
    bars = {k: v.drop(columns="symbol") for k, v in m5.groupby("symbol") if v.index.is_unique}
    sample = signals[signals["first"]].copy()
    results = [behavior(row, bars, now) for row in sample.itertuples()]
    for key in ("move", "adverse", "favorable", "touched"):
        sample[key] = [result.get(key, np.nan) for result in results]
    sample["band"] = (sample.score//5)*5
    sample.to_csv(dest/"bid_behavior.csv", index=False)
    pd.DataFrame(components(sample)).to_csv(dest/"components.csv", index=False)
    sample.groupby(["strategy_name", "decision", "band"]).agg(
        setups=("score", "size"), complete=("move", "count"), move=("move", "mean"),
        adverse=("adverse", "mean"), favorable=("favorable", "mean"), touched=("touched", "mean")
    ).to_csv(dest/"bands.csv")
    print(json.dumps(dict(at=str(now), decisions=len(signals), fills=int(signals.filled.sum()),
                          shadow=len(shadow), first=len(sample), complete=int(sample.move.count()))))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    export(args.source, args.dest)
