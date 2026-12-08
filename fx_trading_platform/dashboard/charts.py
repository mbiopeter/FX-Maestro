"""Interactive views of broker candles and recorded trade levels."""

from datetime import timedelta

import pandas as pd
import plotly.graph_objects as go

from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS

BUY = "#50d49a"
SELL = "#ff6b76"
AMBER = "#ffc261"


def price_chart(
    bars: pd.DataFrame, symbol: str, timeframe: str, *, height: int,
    analysis=None, trade: dict | None = None, plan: dict | None = None,
    dark: bool = True,
) -> go.Figure:
    """Draw OHLC and EMA overlays without changing the engine's analysis."""
    candle_view = bars.tail(105)
    times = candle_view["timestamp"]
    fig = go.Figure(go.Candlestick(
        x=times, open=candle_view["open"], high=candle_view["high"],
        low=candle_view["low"], close=candle_view["close"], name=symbol,
        increasing_line_color=BUY, decreasing_line_color=SELL,
    ))
    for period, color in ((20, "#73a9e2"), (50, AMBER), (200, "#ad9ad4")):
        ema = bars["close"].ewm(span=period, adjust=False).mean().tail(len(candle_view))
        fig.add_scatter(x=times, y=ema, name=f"EMA {period}", mode="lines", line={"color": color, "width": 1})

    if analysis is not None:
        for zones, color in (
            (analysis.supply_demand.demand_zones[:2], BUY),
            (analysis.supply_demand.supply_zones[:2], SELL),
        ):
            for zone in zones:
                fig.add_hrect(y0=zone.bottom, y1=zone.top, fillcolor=color, opacity=.12, line_width=1, layer="below")
        for level in (analysis.structure.last_swing_high, analysis.structure.last_swing_low):
            if level:
                fig.add_hline(y=level, line_dash="dot", line_color="#7d8795", line_width=1)

    if trade is not None:
        _entry_overlay(fig, trade, plan or {}, timeframe)

    fig.update_layout(
        template="plotly_dark" if dark else "plotly_white",
        height=height, margin={"l": 5, "r": 8, "t": 28, "b": 6},
        paper_bgcolor="#14171b" if dark else "#ffffff",
        plot_bgcolor="#101215" if dark else "#ffffff",
        legend={"orientation": "h", "y": 1.02, "font": {"size": 10}},
        font={"family": "Consolas, monospace", "size": 10},
        dragmode="pan",
        uirevision=f'{symbol}:{timeframe}:{trade["trade_id"] if trade else "market"}',
        xaxis={"rangeslider_visible": False, "showspikes": True, "nticks": 7},
        yaxis={"side": "right", "showspikes": True, "nticks": 8},
    )
    fig.update_xaxes(gridcolor="#252a31" if dark else "#e2e7eb")
    fig.update_yaxes(gridcolor="#252a31" if dark else "#e2e7eb")
    return fig


def _entry_overlay(fig: go.Figure, trade: dict, plan: dict, timeframe: str) -> None:
    opened = pd.to_datetime(trade["opened_at"], utc=True, errors="coerce")
    entry = trade.get("entry_price")
    if pd.isna(opened) or entry is None:
        return
    is_long = trade["direction"] == "BUY"
    color = BUY if is_long else SELL
    name = "LONG / BUY" if is_long else "SHORT / SELL"
    end = opened + timedelta(seconds=TIMEFRAME_SECONDS[timeframe] * 6)
    for label, level, zone_color in (
        ("Planned stop" if plan.get("sl_price") else "Recorded stop", plan.get("sl_price") or trade.get("sl_price"), SELL),
        ("Planned target" if plan.get("tp1_price") else "Recorded target", plan.get("tp1_price") or trade.get("tp_price"), BUY),
    ):
        if level:
            fig.add_shape(
                type="rect", x0=opened, x1=end, y0=min(entry, level), y1=max(entry, level),
                fillcolor=zone_color, opacity=.22, line={"color": zone_color, "width": 1}, layer="below",
            )
            fig.add_annotation(x=end, y=level, text=label, showarrow=False, xanchor="right",
                               yshift=8, font={"color": zone_color, "size": 10})
    fig.add_scatter(
        x=[opened, end], y=[entry, entry], mode="lines", name="Entry level",
        line={"color": color, "dash": "dot", "width": 1},
    )
    fig.add_scatter(
        x=[opened], y=[entry], name=name, mode="markers+text", text=[name],
        textposition="bottom left" if is_long else "top left", textfont={"color": color},
        marker={"color": color, "size": 13, "symbol": "triangle-up" if is_long else "triangle-down"},
        hovertemplate=f"{name}<br>%{{x}}<br>Entry %{{y}}<extra></extra>",
    )
