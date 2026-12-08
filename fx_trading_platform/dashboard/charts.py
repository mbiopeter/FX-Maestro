"""Local TradingView charts backed exclusively by MT5 and recorded trade data."""

from functools import lru_cache
from pathlib import Path

import pandas as pd

from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS

BUY = "#50d49a"
SELL = "#ff6b76"
AMBER = "#ffc261"


def live_candles(orch, mapped, timeframe: str, fallback=None) -> tuple[pd.DataFrame, str]:
    """Read the broker's forming bar without writing it to the analysis cache."""
    if orch.mt5_client.is_connected:
        bars = orch.mt5_client.get_rates(mapped.broker_symbol, timeframe, count=260)
        tick = orch.mt5_client.get_tick(mapped.broker_symbol)
        if not bars.empty:
            if tick is not None:
                last_open = bars["timestamp"].iloc[-1]
                seconds = (tick.time - last_open).total_seconds()
                if 0 <= seconds < TIMEFRAME_SECONDS[timeframe]:
                    last = bars.index[-1]
                    bars.loc[last, "close"] = tick.bid
                    bars.loc[last, "high"] = max(bars.loc[last, "high"], tick.bid)
                    bars.loc[last, "low"] = min(bars.loc[last, "low"], tick.bid)
                if (pd.Timestamp.now(tz="UTC") - tick.time).total_seconds() <= orch.settings.mt5.max_tick_age_seconds:
                    return bars, "Live MT5 | Bid candles"
            return bars, "MT5 | Last available prices"
    if fallback is None:
        fallback = orch.repository.get_market_data(mapped.definition.canonical, timeframe, limit=260)
        fallback = orch.market_data.drop_unclosed_bar(fallback, timeframe)
    return fallback, "Cached candles | Live feed unavailable"


def chart_data(
    bars: pd.DataFrame, *, height: int, dark: bool,
    trade: dict | None = None, plan: dict | None = None,
    analysis: dict | None = None,
) -> dict:
    ordered = bars.dropna(subset=["timestamp", "open", "high", "low", "close"]).sort_values("timestamp")
    ordered = ordered.drop_duplicates("timestamp", keep="last")
    candles = [
        {"time": int(row.timestamp.timestamp()), "open": row.open, "high": row.high,
         "low": row.low, "close": row.close}
        for row in ordered.itertuples()
    ]
    overlays = analysis or {}
    emas = []
    if analysis is not None:
        for span, color in ((20, "#73a9e2"), (50, AMBER), (200, "#ad9ad4")):
            values = ordered["close"].ewm(span=span, adjust=False).mean()
            emas.append({
                "title": f"EMA {span}", "color": color,
                "points": [{"time": candle["time"], "value": value} for candle, value in zip(candles, values)],
            })
    levels = list(overlays.get("levels", []))
    markers = []
    if trade is not None and trade.get("entry_price"):
        color = BUY if trade["direction"] == "BUY" else SELL
        label = "LONG / BUY" if trade["direction"] == "BUY" else "SHORT / SELL"
        levels.append({"title": f"{label} fill", "price": float(trade["entry_price"]), "color": color})
        opened = pd.to_datetime(trade.get("opened_at"), utc=True, errors="coerce")
        if candles and pd.notna(opened) and opened.timestamp() >= candles[0]["time"]:
            index = ordered["timestamp"].searchsorted(opened, side="right") - 1
            markers.append({
                "time": candles[index]["time"], "position": "belowBar" if color == BUY else "aboveBar",
                "shape": "arrowUp" if color == BUY else "arrowDown", "color": color, "text": label,
            })
        if plan is not None:
            for title, planned, recorded, shade in (
                ("Stop", "sl_price", "sl_price", SELL),
                ("Target", "tp1_price", "tp_price", BUY),
                ("Target 2", "tp2_price", "tp2_price", BUY),
            ):
                planned_price = plan.get(planned)
                price = planned_price or trade.get(recorded)
                if price:
                    levels.append({
                        "title": f'{"Planned" if planned_price else "Recorded"} {title.lower()}',
                        "price": float(price), "color": shade,
                    })
    volume_column = "volume" if "volume" in ordered else "tick_volume"
    volumes = []
    if analysis is not None and volume_column in ordered:
        volumes = [
            {"time": candle["time"], "value": value, "color": "#325345" if candle["close"] >= candle["open"] else "#673e47"}
            for candle, value in zip(candles, ordered[volume_column].fillna(0))
        ]
    prices = [candle[field] for candle in candles for field in ("open", "high", "low", "close")]
    precision = max((len(f"{price:.8f}".rstrip("0").split(".")[-1]) for price in prices), default=2)
    return {
        "candles": candles, "height": height, "dark": dark, "levels": levels,
        "markers": markers, "emas": emas, "zones": overlays.get("zones", []), "volumes": volumes,
        "precision": max(2, precision),
    }


@lru_cache(maxsize=1)
def _chart_component():
    import streamlit as st

    directory = Path(__file__).resolve().parent
    library = (directory / "vendor" / "lightweight-charts.standalone.production.js").read_text(encoding="utf-8")
    module = (directory / "trade_chart.js").read_text(encoding="utf-8")
    return st.components.v2.component(
        "fx_lightweight_chart",
        html='<div class="price-chart" aria-label="Financial candlestick chart"></div>',
        css=".price-chart { width: 100%; position: relative; }",
        js=library + "\n" + module,
    )


def render_price_chart(bars: pd.DataFrame, *, key: str, height: int, dark: bool,
                       trade: dict | None = None, plan: dict | None = None,
                       analysis: dict | None = None) -> None:
    data = chart_data(bars, height=height, dark=dark, trade=trade, plan=plan, analysis=analysis)
    _chart_component()(data=data, key=key, height="content")
