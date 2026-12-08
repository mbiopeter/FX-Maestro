"""Generates dark-theme annotated TradingView-style candlestick charts and saves to SQLite."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import mplfinance as mpf
import pandas as pd

from fx_trading_platform.database.repository import TradingRepository
from fx_trading_platform.signals.signal_engine import UnifiedSignal
from fx_trading_platform.technical_analysis.mtf_analyzer import TimeframeAnalysis

logger = logging.getLogger("fx_trading_platform.charting")


class ChartScreenshotGenerator:
    """Renders local annotated candlestick charts for signals and trade lifecycle stages."""

    def __init__(self, screenshots_dir: Path, repository: TradingRepository) -> None:
        self.screenshots_dir = screenshots_dir
        self._repo = repository

    def generate(
        self,
        df: pd.DataFrame,
        tf_analysis: TimeframeAnalysis,
        signal: UnifiedSignal,
        stage: str = "SIGNAL_DETECTION",
        trade_id: str | None = None,
        fundamental_summary: str = "",
        news_headlines: list[str] | None = None,
        current_price: float | None = None,
        now_utc: datetime | None = None,
    ) -> Path:
        """Render and persist an annotated dark-theme chart, returning the PNG path."""
        dt = now_utc or datetime.now(timezone.utc)
        target_dir = self.screenshots_dir / signal.canonical_symbol / dt.strftime("%Y") / dt.strftime("%m")
        target_dir.mkdir(parents=True, exist_ok=True)
        fname = f"{signal.signal_id}_{stage.lower()}_{dt.strftime('%Y%m%d_%H%M%S')}.png"
        out_path = target_dir / fname

        plot_df = df.tail(90).copy()
        if "timestamp" in plot_df.columns:
            plot_df["timestamp"] = pd.to_datetime(plot_df["timestamp"], utc=True)
            plot_df = plot_df.set_index("timestamp")
        plot_df = plot_df[["open", "high", "low", "close", "tick_volume"]].rename(
            columns={"open": "Open", "high": "High", "low": "Low", "close": "Close", "tick_volume": "Volume"}
        )

        # Compute EMA overlays on plot slice
        close_s = plot_df["Close"]
        ema20 = close_s.ewm(span=20, adjust=False).mean()
        ema50 = close_s.ewm(span=50, adjust=False).mean()
        ema200 = close_s.ewm(span=200, adjust=False).mean()

        addplots = [
            mpf.make_addplot(ema20, color="#38bdf8", width=1.1),
            mpf.make_addplot(ema50, color="#f59e0b", width=1.1),
            mpf.make_addplot(ema200, color="#a855f7", width=1.3),
        ]

        mc = mpf.make_marketcolors(
            up="#10b981",
            down="#ef4444",
            edge="inherit",
            wick={"up": "#10b981", "down": "#ef4444"},
            volume={"up": "#10b981", "down": "#ef4444"},
        )
        style = mpf.make_mpf_style(
            base_mpf_style="nightclouds",
            marketcolors=mc,
            facecolor="#0b111e",
            figcolor="#0b111e",
            gridcolor="#1e293b",
            gridstyle="--",
            rc={"axes.edgecolor": "#334155", "xtick.color": "#94a3b8", "ytick.color": "#94a3b8"},
        )

        fig, axes = mpf.plot(
            plot_df,
            type="candle",
            style=style,
            addplot=addplots,
            volume=True,
            figsize=(14, 8.5),
            returnfig=True,
            datetime_format="%m-%d %H:%M",
            tight_layout=False,
        )
        ax = axes[0]
        n_bars = len(plot_df)

        # Draw Supply / Demand & FVG rectangles
        for dz in tf_analysis.supply_demand.demand_zones[:2]:
            ax.axhspan(dz.bottom, dz.top, color="#10b981", alpha=0.14)
        for sz in tf_analysis.supply_demand.supply_zones[:2]:
            ax.axhspan(sz.bottom, sz.top, color="#ef4444", alpha=0.14)
        for fvg in tf_analysis.smc.bullish_fvgs[-2:]:
            ax.axhspan(fvg.bottom, fvg.top, color="#38bdf8", alpha=0.12)
        for fvg in tf_analysis.smc.bearish_fvgs[-2:]:
            ax.axhspan(fvg.bottom, fvg.top, color="#f43f5e", alpha=0.12)

        # Support & Resistance lines
        if tf_analysis.structure.last_swing_high:
            ax.axhline(tf_analysis.structure.last_swing_high, color="#64748b", linestyle=":", linewidth=0.9, label="Swing High / Resistance")
        if tf_analysis.structure.last_swing_low:
            ax.axhline(tf_analysis.structure.last_swing_low, color="#64748b", linestyle=":", linewidth=0.9, label="Swing Low / Support")

        # Entry, SL, TP1, TP2 levels
        px_now = current_price if current_price is not None else float(plot_df["Close"].iloc[-1])
        ax.axhline(px_now, color="#e2e8f0", linestyle="-.", linewidth=0.9)
        if signal.entry_price:
            ax.axhline(signal.entry_price, color="#3b82f6", linestyle="-", linewidth=1.3)
            ax.text(max(0, n_bars - 12), signal.entry_price, f" ENTRY {signal.entry_price}", color="#93c5fd", fontsize=8, va="bottom")
        if signal.sl_price:
            ax.axhline(signal.sl_price, color="#ef4444", linestyle="--", linewidth=1.3)
            ax.text(max(0, n_bars - 12), signal.sl_price, f" SL {signal.sl_price}", color="#fca5a5", fontsize=8, va="top")
        if signal.tp1_price:
            ax.axhline(signal.tp1_price, color="#10b981", linestyle="--", linewidth=1.3)
            ax.text(max(0, n_bars - 12), signal.tp1_price, f" TP1 {signal.tp1_price}", color="#6ee7b7", fontsize=8, va="bottom")
        if signal.tp2_price:
            ax.axhline(signal.tp2_price, color="#22d3ee", linestyle="--", linewidth=1.0)
            ax.text(max(0, n_bars - 12), signal.tp2_price, f" TP2 {signal.tp2_price}", color="#67e8f9", fontsize=8, va="bottom")

        # Mark Liquidity sweep / Structure event
        sw = tf_analysis.liquidity.recent_sweep
        if sw:
            ax.annotate(
                f"Sweep ({sw.direction})",
                xy=(max(0, n_bars - 2), sw.extreme_price),
                xytext=(max(0, n_bars - 18), sw.extreme_price),
                color="#facc15",
                fontsize=8,
                arrowprops=dict(arrowstyle="->", color="#facc15", lw=0.9),
            )

        # Header & analytical side banner
        rr_txt = f"{signal.risk_reward:.2f}" if signal.risk_reward else "N/A"
        title_txt = (
            f"{signal.canonical_symbol} ({signal.broker_symbol}) | {signal.timeframe} | {signal.decision.value} "
            f"| Price: {px_now:.5g} | Score: {signal.score:.1f}/100 | R:R 1:{rr_txt} | Stage: {stage}"
        )
        fig.suptitle(title_txt, color="#f8fafc", fontsize=11, fontweight="bold", y=0.97)

        news_text = " | ".join((news_headlines or ["No active headlines"])[:2])
        info_box = (
            f"Strategy: {signal.strategy_name} ({', '.join(signal.agreeing_strategies) or 'none'})  |  "
            f"Structure: {tf_analysis.structure.structure_event}  |  Condition: {tf_analysis.condition.value}\n"
            f"EMA20/50/200: {tf_analysis.indicators.ema_20:.5g} / {tf_analysis.indicators.ema_50:.5g} / {tf_analysis.indicators.ema_200:.5g}  |  "
            f"RSI: {tf_analysis.indicators.rsi_14:.1f}  ADX: {tf_analysis.indicators.adx_14:.1f}\n"
            f"Fundamental: {fundamental_summary[:110]}\n"
            f"News: {news_text[:130]}  |  Timestamp: {signal.created_at}"
        )
        fig.text(
            0.015,
            0.015,
            info_box,
            color="#cbd5e1",
            fontsize=8,
            family="monospace",
            bbox=dict(boxstyle="round,pad=0.4", facecolor="#111827", edgecolor="#334155", alpha=0.95),
        )

        # Legend
        patches = [
            mpatches.Patch(color="#38bdf8", label="EMA 20"),
            mpatches.Patch(color="#f59e0b", label="EMA 50"),
            mpatches.Patch(color="#a855f7", label="EMA 200"),
            mpatches.Patch(color="#10b981", alpha=0.4, label="Demand / TP"),
            mpatches.Patch(color="#ef4444", alpha=0.4, label="Supply / SL"),
        ]
        ax.legend(handles=patches, loc="upper left", fontsize=7.5, facecolor="#0f172a", edgecolor="#334155", labelcolor="#e2e8f0")

        fig.subplots_adjust(left=0.06, right=0.93, top=0.92, bottom=0.17)
        fig.savefig(out_path, dpi=130, facecolor="#0b111e")
        plt.close(fig)

        self._repo.insert_screenshot(
            {
                "signal_id": signal.signal_id,
                "trade_id": trade_id,
                "symbol": signal.canonical_symbol,
                "stage": stage,
                "timeframe": signal.timeframe,
                "file_path": str(out_path),
                "created_at": dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "metadata": {
                    "score": signal.score,
                    "decision": signal.decision.value,
                    "entry_analysis": {
                        "timeframe": tf_analysis.timeframe,
                        "candles": plot_df.rename(columns=str.lower).reset_index(names="timestamp").to_dict("records"),
                        "observations": {
                            "Market condition": tf_analysis.condition.value,
                            "Structure event": tf_analysis.structure.structure_event,
                            "RSI (14)": round(tf_analysis.indicators.rsi_14, 2),
                            "ADX (14)": round(tf_analysis.indicators.adx_14, 2),
                            "Liquidity sweep": sw.direction if sw else None,
                        },
                        "zones": [
                            {"bottom": zone.bottom, "top": zone.top, "fill": color}
                            for zones, color in (
                                (tf_analysis.supply_demand.demand_zones[:2], "rgba(16,185,129,.14)"),
                                (tf_analysis.supply_demand.supply_zones[:2], "rgba(239,68,68,.14)"),
                                (tf_analysis.smc.bullish_fvgs[-2:], "rgba(56,189,248,.12)"),
                                (tf_analysis.smc.bearish_fvgs[-2:], "rgba(244,63,94,.12)"),
                            )
                            for zone in zones
                        ],
                        "levels": [
                            {"title": title, "price": price, "color": color}
                            for title, price, color in (
                                ("Resistance", tf_analysis.structure.last_swing_high, "#7d8795"),
                                ("Support", tf_analysis.structure.last_swing_low, "#7d8795"),
                                ("Liquidity sweep", sw.extreme_price if sw else None, "#facc15"),
                                ("Signal entry", signal.entry_price, "#73a9e2"),
                            )
                            if price
                        ],
                    },
                },
            }
        )
        logger.debug("Saved chart screenshot: %s", out_path)
        return out_path
