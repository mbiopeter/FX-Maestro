"""Local broker charts and the hosted TradingView overview workspace."""

from contextlib import contextmanager
from functools import lru_cache
from datetime import timedelta
from pathlib import Path
import json

from fx_trading_platform.dashboard.design_tokens import PALETTES, FONT, TOKEN_CSS, OVERLAY_TOKENS

import pandas as pd

from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS

BUY = PALETTES["dark"]["mint"]
SELL = PALETTES["dark"]["rose"]
ACCENT = PALETTES["dark"]["accent"]
PRICE_HISTORY = timedelta(days=90)


@lru_cache(maxsize=10)
def _broker_history(client, symbol, timeframe, end):
    return client.get_rates_range(symbol, timeframe, end - PRICE_HISTORY, end)


@lru_cache(maxsize=10)
def _cached_history(repository, symbol, timeframe, count, end):
    return repository.get_market_data(symbol, timeframe, limit=count, through=end)


def historical_candles(orch, mapped, symbol, timeframe, end, *, refresh=False):
    start = end - PRICE_HISTORY
    count = int(PRICE_HISTORY.total_seconds() / TIMEFRAME_SECONDS[timeframe]) + 2
    snapshot = end.floor("5min") if refresh else end
    cached = _cached_history(orch.repository, symbol, timeframe, count, snapshot)
    frames = [cached]
    if mapped and orch.mt5_client.is_connected:
        frames.append(_broker_history(orch.mt5_client, mapped.broker_symbol, timeframe, snapshot))
        if refresh:
            frames.append(orch.mt5_client.get_rates(mapped.broker_symbol, timeframe, count=32))
    bars = pd.concat([frame for frame in frames if not frame.empty], ignore_index=True) if any(
        not frame.empty for frame in frames
    ) else cached
    bars = bars.loc[bars["timestamp"].between(start, end)]
    return bars.drop_duplicates("timestamp", keep="last").sort_values("timestamp").reset_index(drop=True)


def live_candles(orch, mapped, timeframe: str, fallback=None) -> tuple[pd.DataFrame, str]:
    """Read the broker's forming bar without writing it to the analysis cache."""
    if orch.mt5_client.is_connected:
        bars = historical_candles(orch, mapped, mapped.definition.canonical, timeframe, pd.Timestamp.now(tz="UTC"), refresh=True)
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
        fallback = historical_candles(orch, None, mapped.definition.canonical, timeframe, pd.Timestamp.now(tz="UTC"))
        fallback = orch.market_data.drop_unclosed_bar(fallback, timeframe)
    return fallback, "Cached candles | Live feed unavailable"


def chart_data(
    bars: pd.DataFrame, *, height: int, dark: bool | None = None,
    trade: dict | None = None, plan: dict | None = None,
    analysis: dict | None = None, show_layers: bool = False,
) -> dict:
    ordered = bars.dropna(subset=["timestamp", "open", "high", "low", "close"]).sort_values("timestamp")
    ordered = ordered.drop_duplicates("timestamp", keep="last")
    candles = [
        {"time": int(row.timestamp.timestamp()), "open": row.open, "high": row.high,
         "low": row.low, "close": row.close}
        for row in ordered.itertuples()
    ]
    overlays = analysis or {}
    start = pd.to_datetime(overlays.get("first_timestamp"), utc=True, errors="coerce")
    analyzed = ordered if pd.isna(start) else ordered.loc[ordered["timestamp"] >= start]
    emas = []
    if analysis is not None:
        for span, color in ((20, PALETTES["dark"]["cyan"]), (50, ACCENT), (200, PALETTES["dark"]["sell"])):
            values = analyzed["close"].ewm(span=span, adjust=False).mean()
            emas.append({
                "title": f"EMA {span}", "color": color,
                "points": [{"time": int(timestamp.timestamp()), "value": value}
                           for timestamp, value in zip(analyzed["timestamp"], values)],
            })
    levels = list(overlays.get("levels", []))
    markers = []
    position = None
    if trade is not None and trade.get("entry_price"):
        color = BUY if trade["direction"] == "BUY" else SELL
        label = "LONG / BUY" if trade["direction"] == "BUY" else "SHORT / SELL"
        entry = float(trade["entry_price"])
        levels.append({"title": f"{label} fill", "price": entry, "color": color, "layer": "position"})
        opened = pd.to_datetime(trade.get("opened_at"), utc=True, errors="coerce")
        if candles and pd.notna(opened):
            index = int(ordered["timestamp"].searchsorted(opened, side="right")) - 1
            if index >= 0:
                markers.append({
                    "time": candles[index]["time"], "position": "belowBar" if color == BUY else "aboveBar",
                    "shape": "arrowUp" if color == BUY else "arrowDown", "color": color, "text": label,
                })
            begin = max(0, index)
            position = {"entry": entry, "start": begin, "end": max(begin + 6, len(candles) - 1)}
        for name, planned, recorded, shade in (
            ("stop", "sl_price", "sl_price", SELL),
            ("target", "tp1_price", "tp_price", BUY),
            ("target 2", "tp2_price", "tp2_price", BUY),
        ):
            planned_price = (plan or {}).get(planned)
            price = planned_price or trade.get(recorded)
            if price:
                prefix = "Planned" if planned_price else "Recorded" if plan is not None else "Current"
                levels.append({"title": f"{prefix} {name}", "price": float(price), "color": shade, "layer": "position"})
                if position is not None and name != "target 2":
                    position[name] = float(price)
    volume_column = "volume" if "volume" in ordered else "tick_volume"
    volumes = []
    if analysis is not None and volume_column in ordered:
        volumes = [
            {"time": candle["time"], "value": value, "color": BUY if candle["close"] >= candle["open"] else SELL}
            for candle, value in zip(candles, ordered[volume_column].fillna(0))
        ]
    prices = [candle[field] for candle in candles for field in ("open", "high", "low", "close")]
    precision = max((len(f"{price:.8f}".rstrip("0").split(".")[-1]) for price in prices), default=2)
    return {
        "candles": candles, "height": height, "dark": dark, "levels": levels,
        "markers": markers, "emas": emas, "zones": overlays.get("zones", []), "volumes": volumes,
        "precision": max(2, precision), "position": position, "showLayers": show_layers,
        "zoneStart": None if pd.isna(start) else int(start.timestamp()),
    }


@lru_cache(maxsize=1)
def _chart_component():
    import streamlit as st

    directory = Path(__file__).resolve().parent
    library = (directory / "vendor" / "lightweight-charts.standalone.production.js").read_text(encoding="utf-8")
    module = (directory / "trade_chart.js").read_text(encoding="utf-8")
    return st.components.v2.component(
        "fx_lightweight_chart",
        html='<div class="chart-layers" role="group" aria-label="Chart layers and zoom" hidden></div>'
             '<div class="price-chart" aria-label="Financial candlestick chart"></div>',
        css=TOKEN_CSS.replace(":root", ":host") + """
            :host { color-scheme: inherit; }
            .price-chart { width: 100%; position: relative; }
            .chart-layers:not([hidden]) { display: flex; flex-wrap: wrap; gap: .35rem; padding-block: .25rem .55rem; }
            .chart-layers button {
                background: transparent; color: var(--ink);
                border: 1px solid var(--line); border-radius: 0; padding: .3rem .6rem;
                font: 600 .75rem var(--mono); cursor: pointer;
            }
            .chart-layers button[aria-pressed="true"] { border-color: var(--layer-color); }
            .chart-layers button[aria-pressed]::before {
                content: ""; display: inline-block; width: .7rem; height: .14rem;
                background: var(--layer-color); margin-right: .38rem; vertical-align: middle;
            }
            .chart-layers button[aria-pressed="false"]::before { opacity: .3; }
        """,
        js=library + "\nconst terminalPalettes = " + json.dumps(PALETTES) + ";\nconst terminalFont = " + json.dumps(FONT) + ";\nconst terminalOverlayTokens = " + json.dumps(OVERLAY_TOKENS) + ";\n" + module,
    )


def render_price_chart(bars: pd.DataFrame, *, key: str, height: int, dark: bool | None = None,
                       trade: dict | None = None, plan: dict | None = None,
                       analysis: dict | None = None, show_layers: bool = False,
                       panel: bool = True) -> None:
    data = chart_data(bars, height=height, dark=dark, trade=trade, plan=plan,
                      analysis=analysis, show_layers=show_layers)
    import streamlit as st

    data["theme"] = st.context.theme.type
    if panel:
        with chart_panel(st, key):
            _chart_component()(data=data, key=key, height="content")
    else:
        _chart_component()(data=data, key=key, height="content")


@lru_cache(maxsize=1)
def _tradingview_component():
    """Hosted advanced chart, with TradingView's own tools and market feed."""
    import streamlit as st

    return st.components.v2.component(
        "fx_tradingview_advanced_chart",
        isolate_styles=False,
        html='<div class="fx-chart-viewport"></div>'
             '<div class="fx-tradingview-error" role="status" hidden>TradingView could not load. Check your internet connection or open '
             '<a href="https://www.tradingview.com/chart/" target="_blank" rel="noopener noreferrer">TradingView</a>.</div>',
        css="""
            /* TradingView sets its own container to 100% on load. Give it a definite parent height. */
            .fx-chart-viewport { height: 100cqh; width: 100%; }
            .tradingview-widget-container,
            .tradingview-widget-container__widget { height: 100%; width: 100%; }
            .fx-tradingview-error { padding: .75rem; }
        """,
        js="""
            export default function render({ parentElement, data }) {
                const viewport = parentElement.querySelector('.fx-chart-viewport');
                const error = parentElement.querySelector('.fx-tradingview-error');
                const preference = window.matchMedia('(prefers-color-scheme: dark)');
                function syncTheme() {
                    const theme = data.theme ?? (preference.matches ? 'dark' : 'light');
                    const signature = JSON.stringify([data, theme]);
                    if (viewport.dataset.signature === signature) return;
                    viewport.dataset.signature = signature;
                    viewport.hidden = false;
                    error.hidden = true;
                    const container = document.createElement('div');
                    container.className = 'tradingview-widget-container';
                    viewport.replaceChildren(container);
                    const target = document.createElement('div');
                    target.className = 'tradingview-widget-container__widget';
                    container.append(target);
                    const script = document.createElement('script');
                    script.async = true;
                    script.src = 'https://s3.tradingview.com/external-embedding/embed-widget-advanced-chart.js';
                    script.textContent = JSON.stringify({
                        autosize: true, symbol: data.symbol, interval: data.interval,
                        timezone: 'Africa/Nairobi', theme, style: '1', locale: 'en',
                        allow_symbol_change: true, hide_side_toolbar: false,
                        save_image: true, calendar: false, support_host: 'https://www.tradingview.com'
                    });
                    script.onerror = () => {
                        if (container.parentElement !== viewport) return;
                        viewport.hidden = true;
                        error.hidden = false;
                    };
                    container.append(script);
                }
                syncTheme();
                preference.addEventListener('change', syncTheme);
                return () => preference.removeEventListener('change', syncTheme);
            }
        """,
    )


def render_tradingview_chart(symbol: str, timeframe: str) -> None:
    intervals = {"M1": "1", "M5": "5", "M15": "15", "M30": "30",
                 "H1": "60", "H4": "240", "D1": "D"}
    import streamlit as st

    _tradingview_component()(
        data={"symbol": f"FX_IDC:{symbol}", "interval": intervals[timeframe], "theme": st.context.theme.type},
        key="workspace_tradingview", height="content",
    )


@contextmanager
def chart_panel(st, key):
    """Expand a chart inside the terminal viewport, below the sticky header."""
    state_key = "expanded_chart_key"
    expanded = st.session_state.get(state_key) == key

    def toggle():
        st.session_state[state_key] = None if expanded else key

    with st.container(key="expanded_chart" if expanded else f"chart_panel_{key}", gap="xsmall"):
        st.button(
            "Exit full screen" if expanded else "Full screen",
            icon=":material/fullscreen_exit:" if expanded else ":material/fullscreen:",
            key=f"expand_chart_{key}", on_click=toggle, type="tertiary",
        )
        yield expanded
