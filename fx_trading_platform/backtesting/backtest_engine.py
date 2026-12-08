"""Event-driven bar-by-bar backtester with spread, commission, slippage, swap, and walk-forward validation."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

from fx_trading_platform.config.instruments import InstrumentDefinition
from fx_trading_platform.mt5.models import SymbolSpec
from fx_trading_platform.strategies import ALL_STRATEGIES, BaseStrategy
from fx_trading_platform.technical_analysis.mtf_analyzer import MultiTimeframeAnalyzer


@dataclass(frozen=True)
class BacktestConfig:
    initial_balance: float = 10_000.0
    risk_per_trade_pct: float = 0.5
    min_risk_reward: float = 2.0
    commission_per_lot: float = 7.0
    slippage_points: float = 2.0
    swap_per_lot_per_day: float = -1.5
    warmup_bars: int = 120
    min_confidence: float = 0.62


@dataclass(frozen=True)
class BacktestTrade:
    symbol: str
    strategy_name: str
    direction: str
    entry_time: str
    exit_time: str
    entry_price: float
    exit_price: float
    sl_price: float
    tp_price: float
    volume: float
    gross_profit: float
    commission: float
    swap: float
    net_profit: float
    r_multiple: float
    exit_reason: str


@dataclass(frozen=True)
class BacktestMetrics:
    mode: str  # Strictly "BACKTEST"
    symbol: str
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate: float
    profit_factor: float
    expectancy: float
    net_profit: float
    max_drawdown_pct: float
    sharpe_ratio: float
    sortino_ratio: float
    avg_r_multiple: float
    max_consecutive_losses: int
    final_balance: float
    by_strategy: dict[str, dict[str, Any]] = field(default_factory=dict)


@dataclass(frozen=True)
class BacktestResult:
    metrics: BacktestMetrics
    trades: list[BacktestTrade]
    equity_curve: list[float]


@dataclass(frozen=True)
class WalkForwardReport:
    symbol: str
    train_metrics: BacktestMetrics
    validation_metrics: BacktestMetrics
    test_metrics: BacktestMetrics


class BacktestEngine:
    """Strictly causal bar-by-bar simulator ensuring zero future-candle leakage."""

    def __init__(self, strategies: list[BaseStrategy] | None = None) -> None:
        self._strategies = strategies or [cls() for cls in ALL_STRATEGIES]
        self._mtf = MultiTimeframeAnalyzer()

    def run(
        self,
        df: pd.DataFrame,
        defn: InstrumentDefinition,
        spec: SymbolSpec,
        config: BacktestConfig | None = None,
        news_blackout_windows: list[tuple[datetime, datetime]] | None = None,
    ) -> BacktestResult:
        """Simulate trading strictly bar-by-bar using only historical bars <= index i."""
        cfg = config or BacktestConfig()
        if len(df) <= cfg.warmup_bars + 5:
            empty_metrics = self._compute_metrics(defn.canonical, [], [cfg.initial_balance], cfg.initial_balance)
            return BacktestResult(empty_metrics, [], [cfg.initial_balance])

        work = df.sort_values("timestamp").reset_index(drop=True)
        balance = cfg.initial_balance
        equity_curve = [balance]
        trades: list[BacktestTrade] = []

        open_pos: dict[str, Any] | None = None
        half_spread = (spec.spread * spec.point) / 2.0
        slippage_px = cfg.slippage_points * spec.point

        for i in range(cfg.warmup_bars, len(work)):
            bar = work.iloc[i]
            bar_high = float(bar["high"])
            bar_low = float(bar["low"])
            bar_open = float(bar["open"])
            bar_close = float(bar["close"])
            bar_ts = pd.to_datetime(bar["timestamp"], utc=True).to_pydatetime()

            # 1. Check exits on currently open simulated trade using bar OHLC
            if open_pos is not None:
                exit_px = None
                exit_reason = ""
                if open_pos["direction"] == "BUY":
                    if bar_low <= open_pos["sl"]:
                        exit_px = open_pos["sl"] - slippage_px
                        exit_reason = "SL"
                    elif bar_high >= open_pos["tp"]:
                        exit_px = open_pos["tp"]
                        exit_reason = "TP"
                else:
                    if bar_high >= open_pos["sl"]:
                        exit_px = open_pos["sl"] + slippage_px
                        exit_reason = "SL"
                    elif bar_low <= open_pos["tp"]:
                        exit_px = open_pos["tp"]
                        exit_reason = "TP"

                if exit_px is not None:
                    days_held = max(0.0, (bar_ts - open_pos["entry_dt"]).total_seconds() / 86400.0)
                    diff = (exit_px - open_pos["entry"]) if open_pos["direction"] == "BUY" else (open_pos["entry"] - exit_px)
                    gross = (diff / spec.trade_tick_size) * spec.trade_tick_value * open_pos["volume"]
                    comm = -cfg.commission_per_lot * open_pos["volume"]
                    swap = cfg.swap_per_lot_per_day * open_pos["volume"] * days_held
                    net = gross + comm + swap
                    balance += net
                    r_mult = net / open_pos["risk_amt"] if open_pos["risk_amt"] > 0 else 0.0

                    trades.append(
                        BacktestTrade(
                            symbol=defn.canonical,
                            strategy_name=open_pos["strategy"],
                            direction=open_pos["direction"],
                            entry_time=open_pos["entry_dt"].strftime("%Y-%m-%dT%H:%M:%SZ"),
                            exit_time=bar_ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                            entry_price=round(open_pos["entry"], spec.digits),
                            exit_price=round(exit_px, spec.digits),
                            sl_price=round(open_pos["sl"], spec.digits),
                            tp_price=round(open_pos["tp"], spec.digits),
                            volume=open_pos["volume"],
                            gross_profit=round(gross, 2),
                            commission=round(comm, 2),
                            swap=round(swap, 2),
                            net_profit=round(net, 2),
                            r_multiple=round(r_mult, 2),
                            exit_reason=exit_reason,
                        )
                    )
                    open_pos = None
                    equity_curve.append(round(balance, 2))
                    continue

            equity_curve.append(round(balance, 2))
            if open_pos is not None:
                continue

            # News blackout filter if historical windows supplied
            if news_blackout_windows and any(s <= bar_ts <= e for s, e in news_blackout_windows):
                continue

            # 2. Strictly causal slice up to bar i-1 (closed candles before current bar open)
            hist_slice = work.iloc[max(0, i - 220) : i]
            if len(hist_slice) < 60:
                continue
            tf_analysis = self._mtf.analyze_timeframe("H1", hist_slice)
            # Construct causal MTF wrapper from historical slice only (no future candles!)
            mtf_causal = self._mtf.analyze_all(defn.canonical, {"H1": hist_slice})
            eval_results = [s.evaluate(mtf_causal, bar_open) for s in self._strategies]
            candidates = [r for r in eval_results if r.direction in ("BUY", "SELL") and r.confidence >= cfg.min_confidence]
            if not candidates:
                continue

            lead = max(candidates, key=lambda r: r.confidence)
            if lead.proposed_sl is None or lead.proposed_tp1 is None:
                continue

            entry_px = bar_open + (half_spread + slippage_px if lead.direction == "BUY" else -(half_spread + slippage_px))
            entry_px = spec.normalize_price(entry_px)
            sl_px = spec.normalize_price(lead.proposed_sl)
            risk_dist = (entry_px - sl_px) if lead.direction == "BUY" else (sl_px - entry_px)
            if risk_dist <= spec.trade_tick_size * 5:
                continue

            tp_px = spec.normalize_price(
                entry_px + risk_dist * cfg.min_risk_reward
                if lead.direction == "BUY"
                else entry_px - risk_dist * cfg.min_risk_reward
            )

            # Position sizing from current simulated balance & broker tick specs
            risk_amt = balance * (cfg.risk_per_trade_pct / 100.0)
            loss_per_lot = (risk_dist / spec.trade_tick_size) * spec.trade_tick_value
            if loss_per_lot <= 0:
                continue
            raw_vol = risk_amt / loss_per_lot
            vol = math.floor(raw_vol / spec.volume_step + 1e-9) * spec.volume_step
            vol = round(min(max(0.0, vol), spec.volume_max), 2)
            if vol < spec.volume_min:
                continue

            open_pos = {
                "strategy": lead.strategy_name,
                "direction": lead.direction,
                "entry": entry_px,
                "sl": sl_px,
                "tp": tp_px,
                "volume": vol,
                "risk_amt": round(vol * loss_per_lot, 2),
                "entry_dt": bar_ts,
            }

        metrics = self._compute_metrics(defn.canonical, trades, equity_curve, cfg.initial_balance)
        return BacktestResult(metrics=metrics, trades=trades, equity_curve=equity_curve)

    def walk_forward(
        self,
        df: pd.DataFrame,
        defn: InstrumentDefinition,
        spec: SymbolSpec,
        config: BacktestConfig | None = None,
    ) -> WalkForwardReport:
        """Chronological 60% train / 20% validation / 20% out-of-sample test split."""
        work = df.sort_values("timestamp").reset_index(drop=True)
        n = len(work)
        i_train = int(n * 0.6)
        i_val = int(n * 0.8)

        train_res = self.run(work.iloc[:i_train], defn, spec, config)
        val_res = self.run(work.iloc[i_train:i_val], defn, spec, config)
        test_res = self.run(work.iloc[i_val:], defn, spec, config)
        return WalkForwardReport(
            symbol=defn.canonical,
            train_metrics=train_res.metrics,
            validation_metrics=val_res.metrics,
            test_metrics=test_res.metrics,
        )

    @staticmethod
    def _compute_metrics(
        symbol: str,
        trades: list[BacktestTrade],
        equity_curve: list[float],
        initial_balance: float,
    ) -> BacktestMetrics:
        total = len(trades)
        wins = [t for t in trades if t.net_profit > 0]
        losses = [t for t in trades if t.net_profit <= 0]
        gross_win = sum(t.net_profit for t in wins)
        gross_loss = abs(sum(t.net_profit for t in losses))
        net_profit = sum(t.net_profit for t in trades)
        win_rate = (len(wins) / total * 100.0) if total > 0 else 0.0
        profit_factor = (gross_win / gross_loss) if gross_loss > 0 else (gross_win if gross_win > 0 else 0.0)
        expectancy = (net_profit / total) if total > 0 else 0.0
        avg_r = (sum(t.r_multiple for t in trades) / total) if total > 0 else 0.0

        # Max drawdown %
        peak = initial_balance
        max_dd = 0.0
        for eq in equity_curve:
            if eq > peak:
                peak = eq
            dd = (peak - eq) / peak * 100.0 if peak > 0 else 0.0
            max_dd = max(max_dd, dd)

        # Max consecutive losses
        cur_consec = 0
        max_consec = 0
        for t in trades:
            if t.net_profit <= 0:
                cur_consec += 1
                max_consec = max(max_consec, cur_consec)
            else:
                cur_consec = 0

        # Sharpe & Sortino from per-trade returns
        returns = np.array([t.net_profit / initial_balance for t in trades], dtype=float)
        if len(returns) >= 2 and np.std(returns) > 0:
            sharpe = float(np.mean(returns) / np.std(returns) * math.sqrt(len(returns)))
            downside = returns[returns < 0]
            downside_std = float(np.std(downside)) if len(downside) >= 1 else 0.0
            sortino = float(np.mean(returns) / downside_std * math.sqrt(len(returns))) if downside_std > 0 else sharpe
        else:
            sharpe = 0.0
            sortino = 0.0

        by_strat: dict[str, dict[str, Any]] = {}
        for t in trades:
            bucket = by_strat.setdefault(t.strategy_name, {"trades": 0, "wins": 0, "net_profit": 0.0})
            bucket["trades"] += 1
            if t.net_profit > 0:
                bucket["wins"] += 1
            bucket["net_profit"] = round(bucket["net_profit"] + t.net_profit, 2)
        for s_name, b in by_strat.items():
            b["win_rate"] = round(b["wins"] / b["trades"] * 100.0, 2) if b["trades"] else 0.0

        return BacktestMetrics(
            mode="BACKTEST",
            symbol=symbol,
            total_trades=total,
            winning_trades=len(wins),
            losing_trades=len(losses),
            win_rate=round(win_rate, 2),
            profit_factor=round(profit_factor, 2),
            expectancy=round(expectancy, 2),
            net_profit=round(net_profit, 2),
            max_drawdown_pct=round(max_dd, 2),
            sharpe_ratio=round(sharpe, 2),
            sortino_ratio=round(sortino, 2),
            avg_r_multiple=round(avg_r, 2),
            max_consecutive_losses=max_consec,
            final_balance=round(initial_balance + net_profit, 2),
            by_strategy=by_strat,
        )
