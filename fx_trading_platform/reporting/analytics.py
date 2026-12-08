"""Performance reporting across strategies, instruments, asset classes, and time periods."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from fx_trading_platform.config.instruments import get_instrument_definition
from fx_trading_platform.database.repository import TradingRepository


@dataclass(frozen=True)
class PortfolioMetrics:
    mode: str
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate: float
    profit_factor: float
    net_profit: float
    expectancy: float
    avg_r_multiple: float
    max_drawdown_pct: float
    sharpe_ratio: float
    by_strategy: dict[str, dict[str, Any]] = field(default_factory=dict)
    by_instrument: dict[str, dict[str, Any]] = field(default_factory=dict)
    forex_vs_gold: dict[str, dict[str, Any]] = field(default_factory=dict)
    periodic_pnl: dict[str, float] = field(default_factory=dict)


class PerformanceAnalytics:
    """Computes empirical performance reports from SQLite trades without mixing modes."""

    def __init__(self, repository: TradingRepository) -> None:
        self._repo = repository

    def compute(self, mode: str = "DEMO", base_equity: float = 10_000.0) -> PortfolioMetrics:
        all_trades = self._repo.get_trades(limit=2000, mode=mode)
        closed = [t for t in all_trades if t["status"] == "CLOSED"]
        if not closed:
            return PortfolioMetrics(mode, 0, 0, 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

        closed_sorted = sorted(closed, key=lambda x: x.get("closed_at") or x.get("opened_at") or "")
        net_pnls = [float(t["profit"]) + float(t.get("commission") or 0.0) + float(t.get("swap") or 0.0) for t in closed_sorted]
        wins = [p for p in net_pnls if p > 0]
        losses = [p for p in net_pnls if p <= 0]
        gross_win = sum(wins)
        gross_loss = abs(sum(losses))
        net_total = sum(net_pnls)
        total = len(closed_sorted)

        win_rate = len(wins) / total * 100.0
        pf = (gross_win / gross_loss) if gross_loss > 0 else (gross_win if gross_win > 0 else 0.0)
        expectancy = net_total / total
        r_vals = [float(t["r_multiple"]) for t in closed_sorted if t.get("r_multiple") is not None]
        avg_r = sum(r_vals) / len(r_vals) if r_vals else 0.0

        # Drawdown & Sharpe
        eq = base_equity
        peak = base_equity
        max_dd = 0.0
        for p in net_pnls:
            eq += p
            peak = max(peak, eq)
            max_dd = max(max_dd, (peak - eq) / peak * 100.0 if peak > 0 else 0.0)

        ret_arr = np.array([p / max(base_equity, 1.0) for p in net_pnls], dtype=float)
        sharpe = float(np.mean(ret_arr) / np.std(ret_arr) * math.sqrt(len(ret_arr))) if len(ret_arr) >= 2 and np.std(ret_arr) > 0 else 0.0

        by_strategy: dict[str, dict[str, Any]] = {}
        by_instrument: dict[str, dict[str, Any]] = {}
        asset_buckets: dict[str, dict[str, Any]] = {
            "FOREX": {"trades": 0, "wins": 0, "net_profit": 0.0},
            "GOLD": {"trades": 0, "wins": 0, "net_profit": 0.0},
            "SILVER": {"trades": 0, "wins": 0, "net_profit": 0.0},
        }

        for t, p in zip(closed_sorted, net_pnls):
            strat = t["strategy_name"]
            sym = t["symbol"]
            for bucket_map, key in ((by_strategy, strat), (by_instrument, sym)):
                b = bucket_map.setdefault(key, {"trades": 0, "wins": 0, "net_profit": 0.0})
                b["trades"] += 1
                if p > 0:
                    b["wins"] += 1
                b["net_profit"] = round(b["net_profit"] + p, 2)

            defn = get_instrument_definition(sym)
            cls_key = "GOLD" if (defn and defn.is_gold) else ("SILVER" if (defn and defn.is_metal) else "FOREX")
            ab = asset_buckets[cls_key]
            ab["trades"] += 1
            if p > 0:
                ab["wins"] += 1
            ab["net_profit"] = round(ab["net_profit"] + p, 2)

        for b_map in (by_strategy, by_instrument, asset_buckets):
            for b in b_map.values():
                b["win_rate"] = round(b["wins"] / b["trades"] * 100.0, 2) if b["trades"] else 0.0

        # Daily / Weekly / Monthly realized summary
        df_t = pd.DataFrame(
            [{"ts": t.get("closed_at") or t.get("opened_at"), "pnl": p} for t, p in zip(closed_sorted, net_pnls)]
        )
        df_t["ts"] = pd.to_datetime(df_t["ts"], utc=True, errors="coerce")
        now_ts = pd.Timestamp.now(tz="UTC")
        periodic = {
            "today_pnl": round(float(df_t[df_t["ts"] >= now_ts.normalize()]["pnl"].sum()), 2),
            "week_pnl": round(float(df_t[df_t["ts"] >= (now_ts - pd.Timedelta(days=7))]["pnl"].sum()), 2),
            "month_pnl": round(float(df_t[df_t["ts"] >= (now_ts - pd.Timedelta(days=30))]["pnl"].sum()), 2),
        }

        return PortfolioMetrics(
            mode=mode,
            total_trades=total,
            winning_trades=len(wins),
            losing_trades=len(losses),
            win_rate=round(win_rate, 2),
            profit_factor=round(pf, 2),
            net_profit=round(net_total, 2),
            expectancy=round(expectancy, 2),
            avg_r_multiple=round(avg_r, 2),
            max_drawdown_pct=round(max_dd, 2),
            sharpe_ratio=round(sharpe, 2),
            by_strategy=by_strategy,
            by_instrument=by_instrument,
            forex_vs_gold=asset_buckets,
            periodic_pnl=periodic,
        )
