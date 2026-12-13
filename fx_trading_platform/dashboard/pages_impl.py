"""Data-loading and rendering logic for the Streamlit trading terminal."""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone
import calendar
from html import escape
from itertools import zip_longest
from math import ceil
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go

from fx_trading_platform.application.orchestrator import TradingOrchestrator
from fx_trading_platform.config.instruments import get_instrument_definition
from fx_trading_platform.strategies import ALL_STRATEGIES, DEFAULT_SELECTION, LEGACY_DETAILS
from fx_trading_platform.strategies.additional import CandleStrategy
from fx_trading_platform.dashboard.charts import (
    BUY, PRICE_HISTORY, SELL, chart_panel, historical_candles, live_candles, render_price_chart,
)
from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS
from fx_trading_platform.reporting import PerformanceAnalytics

logger = logging.getLogger(__name__)
NAIROBI = ZoneInfo("Africa/Nairobi")


def _nairobi_time(value: Any, format_string: str = "%Y-%m-%d %H:%M:%S EAT") -> str:
    timestamp = pd.to_datetime(value, utc=True, errors="coerce")
    return "" if pd.isna(timestamp) else timestamp.tz_convert(NAIROBI).strftime(format_string)


def build_overview_metrics(orch: TradingOrchestrator) -> dict[str, Any]:
    """Assemble top-level account & bot status metrics from MT5 or latest SQLite snapshot."""
    snap = orch.repository.get_latest_account_snapshot()
    connected = orch.mt5_client.is_connected
    acct = orch.mt5_client.get_account_info() if connected else None
    analytics = PerformanceAnalytics(orch.repository).compute(mode=orch.settings.trading_mode.value)

    balance = acct.balance if acct else (snap["balance"] if snap else 0.0)
    equity = acct.equity if acct else (snap["equity"] if snap else 0.0)
    floating = acct.profit if acct else (snap["floating_pl"] if snap else 0.0)
    free_margin = acct.margin_free if acct else (snap["free_margin"] if snap else 0.0)
    margin_level = acct.margin_level if acct else (snap["margin_level"] if snap else 0.0)
    daily_dd = snap["daily_drawdown_pct"] if snap else 0.0
    open_positions = orch.repository.get_open_trades(mode=orch.settings.trading_mode.value)
    exposure: dict[str, float] = {}
    for position in open_positions:
        instrument = get_instrument_definition(position["symbol"])
        if instrument:
            risk = float(position.get("open_risk_pct") or 0)
            currencies = ("Gold",) if instrument.is_gold else (instrument.base_currency, instrument.quote_currency)
            for currency in currencies:
                exposure[currency] = exposure.get(currency, 0.0) + risk

    return {
        "balance": balance,
        "equity": equity,
        "floating_pl": floating,
        "today_realized_pl": analytics.periodic_pnl.get("today_pnl", 0.0),
        "free_margin": free_margin,
        "margin_level": margin_level,
        "daily_drawdown_pct": daily_dd,
        "bot_status": orch.status.value,
        "mt5_connected": connected,
        "trading_mode": orch.settings.trading_mode.value,
        "monitored_instruments": len(orch.symbol_mapper.mapped_symbols),
        "active_positions": len(open_positions),
        "open_risk_pct": sum(float(t.get("open_risk_pct") or 0) for t in open_positions),
        "win_rate": analytics.win_rate,
        "profit_factor": analytics.profit_factor,
        "closed_trades": analytics.total_trades,
        "account_currency": acct.currency if acct else "",
        "account_available": acct is not None or snap is not None,
        "exposure": exposure,
    }


def build_market_monitor_rows(orch: TradingOrchestrator) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return separate DataFrames for Forex pairs and Precious Metals."""
    forex_rows: list[dict[str, Any]] = []
    metal_rows: list[dict[str, Any]] = []

    strength_rows = {r["currency"]: r for r in orch.repository.get_latest_currency_strength()}
    now = datetime.now(timezone.utc)
    connected = orch.mt5_client.is_connected
    for sym, mapped in orch.symbol_mapper.mapped_symbols.items():
        tick = orch.mt5_client.get_tick(mapped.broker_symbol) if connected else None
        live_tick = tick is not None
        if tick is None and (snap := orch._latest_snapshots.get(sym)):
            tick = snap.tick
        mtf = orch._latest_mtf.get(sym)
        sig = orch._latest_signals.get(sym)
        defn = mapped.definition

        d1_h4 = mtf.htf_bias if mtf else "N/A"
        h1_m15 = mtf.primary_bias if mtf else "N/A"
        cond = mtf.overall_condition.value if mtf else "N/A"

        base_cs = strength_rows.get(defn.base_currency, {}).get("combined_score", 0.0)
        quote_cs = strength_rows.get(defn.quote_currency, {}).get("combined_score", 0.0)
        cs_str = "Gold Macro" if defn.is_metal else f"{base_cs - quote_cs:+.2f}"
        h1 = mtf.timeframes.get("H1") if mtf else None
        daily = orch._latest_dfs.get(sym, {}).get("D1")
        baseline = float(daily.iloc[-1]["close"]) if daily is not None and not daily.empty else None
        stale = tick is not None and (
            not live_tick or (now - tick.time).total_seconds() > orch.settings.mt5.max_tick_age_seconds
        )
        spread = tick.spread_price if tick else None
        if spread is not None and not defn.is_metal:
            spread /= 0.01 if mapped.spec.digits in (2, 3) else 0.0001

        row = {
            "Instrument": sym,
            "Broker Symbol": mapped.broker_symbol,
            "Bid": tick.bid if tick else None,
            "Ask": tick.ask if tick else None,
            "Move (%)": round((tick.bid / baseline - 1) * 100, 2) if tick and baseline else None,
            "Spread": round(spread, 3) if spread is not None else None,
            "H1 ATR": h1.indicators.atr_14 if h1 and h1.indicators else None,
            "Quote": "Stale" if stale else "Live" if tick else "Unavailable",
            "Tick Time (EAT)": _nairobi_time(tick.time, "%H:%M:%S") if tick else None,
            "D1/H4 Trend": d1_h4,
            "H1/M30/M15": h1_m15,
            "Fundamental": orch._latest_fund_summaries.get(sym, "UNAVAILABLE")[:45],
            "Currency Strength": cs_str,
            "Condition": cond,
            "Latest Signal": sig.decision.value if sig else "WAIT",
            "Confidence": f"{sig.score:.1f}/100" if sig else "0.0",
        }
        if defn.is_metal:
            metal_rows.append(row)
        else:
            forex_rows.append(row)

    return pd.DataFrame(forex_rows), pd.DataFrame(metal_rows)


def render_dashboard(orch: TradingOrchestrator) -> None:
    """Render the terminal and keep read-only market panels current."""
    import streamlit as st

    from fx_trading_platform.dashboard.financial_views import render_financial_section
    from fx_trading_platform.dashboard.stream import render_stream
    from fx_trading_platform.dashboard.theme import SHELL_CSS, TERMINAL_CSS, brand_markup, brand_path

    st.set_page_config(page_title="FX-Maestro", page_icon=str(brand_path), layout="wide")
    st.markdown(SHELL_CSS, unsafe_allow_html=True)
    st.markdown(TERMINAL_CSS, unsafe_allow_html=True)

    pages = {
        "Overview": _page_overview,
        "Markets": _page_market_monitor,
        "Signals": _page_signals,
        "Intelligence": _page_news_fundamental,
        "Positions": _page_open_positions,
        "Performance": _page_performance,
        "Journal": _page_trade_journal,
        "Settings": _page_configuration,
        "Controls": _page_system_health,
    }
    refresh_seconds = max(1, orch.settings.dashboard.refresh_interval_seconds)

    @st.fragment(run_every=refresh_seconds)
    def ticker() -> None:
        _render_ticker(st, orch)

    def close_mobile_menu() -> None:
        st.session_state.terminal_mobile_menu = False

    def select_mobile_page(destination: str) -> None:
        st.session_state.terminal_navigation = destination
        close_mobile_menu()

    with st.container(key="terminal_chrome", gap=None):
        with st.container(
            key="terminal_nav", horizontal=True, horizontal_alignment="distribute",
            vertical_alignment="center", gap="xsmall",
        ):
            st.markdown(brand_markup(), unsafe_allow_html=True)
            with st.container(key="terminal_desktop_nav", width="content"):
                page = st.segmented_control(
                    "Terminal navigation", list(pages), default="Overview", key="terminal_navigation",
                    wrap=True, selection_mode="single", required=True, label_visibility="collapsed",
                    on_change=close_mobile_menu,
                )
            with st.container(key="terminal_mobile_nav", width="content"):
                menu = st.popover(
                    "Menu", icon=":material/menu:", key="terminal_mobile_menu", on_change="rerun",
                )
                if menu.open:
                    with menu, st.container(key="terminal_mobile_routes", gap="xxsmall"):
                        for destination in pages:
                            active = destination == page
                            st.button(
                                destination, key=f"terminal_route_{destination.lower()}", width="stretch",
                                type="primary" if active else "tertiary",
                                icon=":material/check:" if active else None,
                                on_click=select_mobile_page, args=(destination,),
                            )
        ticker()
    render_stream(st, orch.stream)
    render = pages[page or "Overview"]

    if page in (None, "Overview", "Markets", "Positions"):
        @st.fragment(run_every=refresh_seconds)
        def live_page() -> None:
            if render is _page_overview:
                render(st, orch, build_overview_metrics(orch))
            else:
                render(st, orch)
                render_financial_section(st, orch, page)

        live_page()
    else:
        render(st, orch)
        render_financial_section(st, orch, page)

    @st.fragment(run_every=1)
    def status_bar() -> None:
        now = datetime.now(timezone.utc)
        sample_at, connected = st.session_state.get("_footer_connection", (None, False))
        if sample_at is None or (now - sample_at).total_seconds() >= refresh_seconds:
            connected = orch.mt5_client.is_connected
            st.session_state["_footer_connection"] = (now, connected)
        news = orch.news_service.last_fetch_summary
        news_ok = news is not None and news.has_coverage
        calendar_ok = orch.calendar_service.last_refresh_ok
        next_scan = orch.next_scan_at
        countdown = "Idle"
        if next_scan:
            remaining = max(0, ceil((next_scan - now).total_seconds()))
            minutes, seconds = divmod(remaining, 60)
            countdown = f"{minutes:02}:{seconds:02}"
        st.markdown(
            '<div class="workstation-footer" role="region" aria-label="Workstation status">'
            f'<span class="status-{"up" if connected else "down"}">MT5 {"ONLINE" if connected else "OFFLINE"}</span>'
            f'<span>{orch.settings.trading_mode.value} | {orch.status.value.replace("_", " ")}</span>'
            f'<span class="status-{"up" if news_ok else "muted"}">NEWS {"OK" if news_ok else "LIMITED"}</span>'
            f'<span class="status-{"up" if calendar_ok else "muted"}">CALENDAR {"OK" if calendar_ok else "LIMITED"}</span>'
            f'<span>Nairobi {now.astimezone(NAIROBI):%H:%M:%S} EAT</span>'
            f'<strong>{"SCANNING | " if orch.scan_in_progress else ""}NEXT SCAN {countdown}</strong></div>',
            unsafe_allow_html=True,
        )

    status_bar()


def _render_ticker(st: Any, orch: TradingOrchestrator) -> None:
    news = orch.repository.get_recent_news(limit=5)
    now = datetime.now(timezone.utc)
    events = orch.repository.get_economic_events(limit=100)
    upcoming = sorted(
        (event for event in events if pd.to_datetime(event["scheduled_at"], utc=True, errors="coerce") >= now),
        key=lambda event: event["scheduled_at"],
    )[:5]
    headlines = [
        f'<span><b>NEWS</b> {escape(str(item["title"]))}</span>' for item in news
    ] or ['<span><b>NEWS</b> No stored headlines</span>']
    agenda = [
        f'<span><b>{escape(str(event["currency"]))} | {_nairobi_time(event["scheduled_at"], "%d %b %H:%M EAT")}</b> '
        f'{escape(str(event["title"]))}</span>'
        for event in upcoming
    ] or ['<span><b>CALENDAR</b> No upcoming events in the feed</span>']
    strength = []
    for row in orch.repository.get_latest_currency_strength():
        score = float(row["combined_score"])
        tone = "up" if score > 0 else "down" if score < 0 else "flat"
        strength.append(
            f'<span class="ticker-strength"><b>FX {int(row["rank"])} &middot; {escape(str(row["currency"]))}</b>'
            f'<strong class="status-{tone}">{score:+.2f}</strong></span>'
        )
    if not strength:
        strength = ['<span class="ticker-strength"><b>FX STRENGTH</b> Awaiting ranking</span>']
    items = "".join("".join(group) for group in zip_longest(strength, headlines, agenda, fillvalue=""))
    st.markdown(
        f'<div class="terminal-ticker" tabindex="0" role="region" aria-label="Currency strength, news and economic calendar">'
        f'<div class="ticker-track"><div>{items}</div><div aria-hidden="true">{items}</div></div></div>',
        unsafe_allow_html=True,
    )


def _render_sessions(st: Any, now: datetime) -> None:
    sessions = (
        ("Sydney", "Australia/Sydney", 8, 17),
        ("Tokyo", "Asia/Tokyo", 9, 18),
        ("London", "Europe/London", 8, 17),
        ("New York", "America/New_York", 8, 17),
    )
    items = []
    for name, zone, start, end in sessions:
        local = now.astimezone(ZoneInfo(zone))
        is_open = local.weekday() < 5 and start <= local.hour < end
        state = "active" if is_open else "quiet"
        items.append(f'<span class="{state}"><i></i>{name}<small>{"Open" if is_open else "Closed"}</small></span>')
    st.markdown(
        '<div class="session-strip" aria-label="Indicative market sessions">' + "".join(items) + "</div>",
        unsafe_allow_html=True,
    )


def _render_strength(st: Any, orch: TradingOrchestrator) -> None:
    st.subheader("Currency Strength")
    rows = orch.repository.get_latest_currency_strength()
    if not rows:
        st.caption("Currency-strength rankings appear after a scan.")
        return
    scores = [float(row["combined_score"]) for row in rows]
    scale = max(max(abs(score) for score in scores), 1)
    items = []
    for row, score in zip(rows, scores):
        state = "up" if score > 0 else "down" if score < 0 else "flat"
        items.append(
            f'<div class="strength-row"><small>{int(row["rank"]):02}</small>'
            f'<strong>{escape(str(row["currency"]))}</strong>'
            f'<div class="strength-track"><i class="{state}" style="width:{abs(score) / scale:.0%}"></i></div>'
            f'<b class="status-{state}">{score:+.2f}</b></div>'
        )
    st.markdown('<div class="strength-panel">' + "".join(items) + "</div>", unsafe_allow_html=True)
    st.caption(f'Combined technical and fundamental score | {rows[0]["calculated_at"]}')


def _paged_table(
    st: Any, frame: pd.DataFrame, key: str, *, page_size: int = 14,
    column_config: dict | None = None,
) -> None:
    pages = max(1, (len(frame) + page_size - 1) // page_size)
    state = f"{key}_page"
    page = max(0, min(st.session_state.get(state, 0), pages - 1))
    st.session_state[state] = page
    start = page * page_size
    visible = frame.iloc[start:start + page_size].copy()
    for column in ("created_at", "opened_at", "closed_at"):
        if column in visible:
            visible[column] = visible[column].map(_nairobi_time)
    table = visible.style

    def decision_style(value: str) -> str:
        color = {"BUY": BUY, "SELL": SELL, "REJECT": SELL, "WAIT": "#ff2e93"}.get(value)
        return f"color: {color}; font-weight: 700" if color else ""

    def signed_style(value: float) -> str:
        if pd.isna(value) or value == 0:
            return ""
        return f"color: {BUY if value > 0 else SELL}; font-weight: 650"

    for column in ("Latest Signal", "decision", "direction"):
        if column in frame:
            table = table.map(decision_style, subset=[column])
    for column in ("Move (%)", "profit", "r_multiple"):
        if column in frame:
            table = table.map(signed_style, subset=[column])

    st.dataframe(
        table, width="stretch", height=min(len(table.data), page_size) * 24 + 30,
        row_height=24, hide_index=True, column_config=column_config,
    )
    if pages > 1:
        with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center", gap="xsmall"):
            st.caption(f"{start + 1}?{min(start + page_size, len(frame))} of {len(frame)} | Page {page + 1}/{pages}")
            with st.container(horizontal=True, gap="xsmall", width="content"):
                st.button("Prev", key=f"{key}_prev", disabled=page == 0, on_click=st.session_state.__setitem__, args=(state, page - 1))
                st.button("Next", key=f"{key}_next", disabled=page == pages - 1, on_click=st.session_state.__setitem__, args=(state, page + 1))


def _quote_table(st: Any, quotes: pd.DataFrame, key: str, *, page_size: int = 14) -> None:
    if quotes.empty:
        st.caption("No mapped broker quotes available.")
        return
    _paged_table(
        st, quotes, key, page_size=page_size,
        column_config={
            "Bid": st.column_config.NumberColumn(format="%.5f"),
            "Ask": st.column_config.NumberColumn(format="%.5f"),
            "Move (%)": st.column_config.NumberColumn(format="%+.2f%%", help="Bid versus last closed daily candle"),
            "Spread": st.column_config.NumberColumn(format="%.2f", help="Pips for forex, quote-currency units for metals"),
            "H1 ATR": st.column_config.NumberColumn(format="%.5f", help="14-period hourly ATR in price units"),
        },
    )


def _render_gold(st: Any, orch: TradingOrchestrator, metals: pd.DataFrame) -> None:
    st.markdown('<div class="gold-label">XAUUSD <span>SPOT GOLD</span></div>', unsafe_allow_html=True)
    if metals.empty or "XAUUSD" not in metals["Instrument"].values:
        st.caption("XAUUSD is unavailable on the connected broker.")
        return
    quote = metals.loc[metals["Instrument"] == "XAUUSD"].iloc[0]
    bid, move = quote["Bid"], quote["Move (%)"]
    price = f"${bid:,.2f}" if pd.notna(bid) else "—"
    move_text = f"{move:+.2f}%" if pd.notna(move) else "—"
    mood = "up" if pd.notna(move) and move > 0 else "down" if pd.notna(move) and move < 0 else "flat"
    st.markdown(
        f'<div class="gold-price">{price}<span class="status-{mood}">{move_text}</span></div>',
        unsafe_allow_html=True,
    )
    session, _ = orch.gold_engine.classify_session()
    st.caption(f'{quote["Quote"]} | {session.replace("_", " ").title()} | {quote["Latest Signal"]}')
    bars, _ = live_candles(orch, orch.symbol_mapper.get("XAUUSD"), "H1")
    if not bars.empty:
        fig = go.Figure(go.Scatter(
            x=bars["timestamp"], y=bars["close"], mode="lines",
            line={"color": "#ff2e93", "width": 2}, fill="tozeroy",
            fillcolor="rgba(255, 46, 147, .10)", hovertemplate="%{x|%d %b %H:%M}<br>$%{y:,.2f}<extra></extra>",
        ))
        fig.update_layout(
            height=110, margin=dict(l=0, r=0, t=6, b=20),
            paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
            xaxis={"showgrid": False, "nticks": 4},
            yaxis={"range": [bars["close"].min() * .999, bars["close"].max() * 1.001], "side": "right", "nticks": 4},
        )
        with chart_panel(st, "gold_overview") as expanded:
            st.plotly_chart(fig, width="stretch", height="stretch" if expanded else "content",
                            config={"displayModeBar": False})
    else:
        st.caption("Hourly chart history appears after a scan.")
    c1, c2 = st.columns(2)
    for column, label, key in ((c1, "Spread", "Spread"), (c2, "H1 ATR", "H1 ATR")):
        value = quote[key]
        column.metric(label, f"${value:.2f}" if pd.notna(value) else "—")


def _market_chart(st: Any, orch: TradingOrchestrator, height: int) -> None:
    st.subheader("Price Chart")
    symbols = list(orch.symbol_mapper.mapped_symbols)
    if not symbols:
        st.caption("Broker instruments are unavailable.")
        return
    with st.container(horizontal=True, gap="xsmall", vertical_alignment="center"):
        symbol = st.selectbox("Chart instrument", symbols, key="workspace_symbol", label_visibility="collapsed", width=140)
        timeframe = st.segmented_control(
            "Chart timeframe", list(TIMEFRAME_SECONDS), default="H1", required=True,
            label_visibility="collapsed", key="workspace_tf",
        )
    mapped = orch.symbol_mapper.get(symbol)
    if mapped is None:
        st.caption("The selected instrument is unavailable.")
        return
    bars, source = live_candles(orch, mapped, timeframe)
    st.caption(f"{source} | Up to 90 days")
    if bars.empty:
        st.caption("No broker candles available for this chart.")
        return
    render_price_chart(
        bars, key=f"workspace:{symbol}:{timeframe}", height=height,
    )


def _page_overview(st: Any, orch: TradingOrchestrator, ov: dict[str, Any]) -> None:
    _render_sessions(st, datetime.now(timezone.utc))

    currency = (ov["account_currency"] + " ") if ov["account_currency"] else ""
    cards = (
        ("Equity", currency + f"{ov['equity']:,.2f}", "Account value", "flat"),
        ("Balance", currency + f"{ov['balance']:,.2f}", "Cash balance", "flat"),
        ("Floating P/L", currency + f"{ov['floating_pl']:+,.2f}", "Unrealized", "up" if ov["floating_pl"] >= 0 else "down"),
        ("Realized Today", currency + f"{ov['today_realized_pl']:+,.2f}", "Closed trades", "up" if ov["today_realized_pl"] >= 0 else "down"),
        ("Open Risk", f"{ov['open_risk_pct']:.2f}%", f"{ov['active_positions']} bot positions", "flat"),
        ("Win Rate", f"{ov['win_rate']:.1f}%" if ov["closed_trades"] else "—", f"{ov['closed_trades']} closed trades", "flat"),
    )
    cards_html = "".join(
        f'<div><small>{label}</small><strong class="status-{tone}">'
        f'{escape(value) if ov["account_available"] or label not in ("Equity", "Balance", "Floating P/L") else "—"}'
        f'</strong><span>{hint}</span></div>' for label, value, hint, tone in cards
    )
    st.markdown(f'<div class="account-grid">{cards_html}</div>', unsafe_allow_html=True)
    if not ov["account_available"]:
        st.caption("MT5 account data unavailable.")
    forex, metals = build_market_monitor_rows(orch)
    with st.container(key="overview_grid", gap="small"):
        with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center", gap="xsmall"):
            st.caption("MARKET WORKSPACE")
            with st.popover("Workspace layout", icon=":material/view_column:", key="workspace_layout"):
                layout = st.radio("Panel layout", ["Market Watch left", "Market Watch right", "Chart first"])
                chart_height = st.slider("Chart height (px)", 230, 590, 330, step=20)
        if layout == "Chart first":
            workspace = st.container(border=True)
            market, gold = st.columns([2, 1], gap="xsmall", border=True)
        elif layout == "Market Watch right":
            gold, workspace, market = st.columns([1, 2.4, 1.15], gap="xsmall", border=True)
        else:
            market, workspace, gold = st.columns([1.15, 2.4, 1], gap="xsmall", border=True)

        with market:
            st.subheader("Market Watch")
            columns = ["Instrument", "Bid", "Move (%)", "Spread", "Latest Signal"]
            _quote_table(st, forex[columns] if not forex.empty else forex, "overview_watch", page_size=10)
            st.caption("Bid vs last closed D1 | Full quotes under Markets")
        with workspace, st.container(key="price_workspace", gap="xsmall"):
            _market_chart(st, orch, chart_height)
        with gold:
            _render_gold(st, orch, metals)
            _render_strength(st, orch)

        positions, exposure_panel = st.columns([2, 1], gap="xsmall", border=True)
        with positions:
            _page_open_positions(st, orch, show_chart=False)
        with exposure_panel:
            st.subheader("Portfolio Exposure")
            exposure = sorted(ov["exposure"].items(), key=lambda item: (-item[1], item[0]))
            if exposure:
                st.markdown(
                    '<div class="session-strip">' + "".join(
                        f'<span>{escape(currency)} <strong>{risk:.2f}%</strong></span>'
                        for currency, risk in exposure
                    ) + '</div>',
                    unsafe_allow_html=True,
                )
                st.caption("Recorded bot risk by currency leg. Gold is shown separately.")
            else:
                st.caption("No recorded exposure in this execution ledger.")
        signals_col, risk_col = st.columns(2, gap="small", border=True)
        with signals_col:
            st.subheader("Recent Signals")
            signals = orch.repository.get_signals(limit=5)
            for signal in signals:
                decision = str(signal["decision"])
                tone = {"BUY": "up", "SELL": "down"}.get(decision, "flat")
                _compact_row(
                    st, f'{signal["symbol"]} {decision}', str(signal["strategy_name"]),
                    f'{signal["score"]:.1f}/100 | {_nairobi_time(signal["created_at"])}', tone=tone,
                )
            if not signals:
                st.caption("No signals recorded yet.")
        with risk_col:
            st.subheader("Risk Events")
            events = orch.repository.get_risk_events(limit=5)
            for event in events:
                _compact_row(
                    st, f'{event["severity"]} {event["event_type"]}', str(event["message"]),
                    f'{event["symbol"] or ""} {_nairobi_time(event["created_at"])}'.strip(),
                )
            if not events:
                st.caption("No risk events recorded.")


def _compact_row(st: Any, title: str, detail: str, metadata: str, *, tone: str = "flat") -> None:
    st.markdown(
        f'<div class="compact-row"><strong class="status-{tone}">{escape(title)}</strong>'
        f'<span>{escape(detail)}</span><small>{escape(metadata)}</small></div>',
        unsafe_allow_html=True,
    )


def _detail_fields(value: Any) -> str:
    if isinstance(value, dict) and value:
        fields = "".join(
            f'<div><dt>{escape(str(key).replace("_", " ").capitalize())}</dt>'
            f'<dd class="status-{_detail_tone(item)}">{_detail_fields(item)}</dd></div>'
            for key, item in value.items()
        )
        return f'<dl class="detail-fields">{fields}</dl>'
    if isinstance(value, (list, tuple)) and value:
        items = "".join(f"<li>{_detail_fields(item)}</li>" for item in value)
        return f"<ul>{items}</ul>"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if value is None or value == {} or value == [] or value == ():
        return "—"
    return escape(str(value))


def _detail_tone(value: Any) -> str:
    if isinstance(value, str):
        if value in ("BUY", "LONG / BUY"):
            return "up"
        if value in ("SELL", "SHORT / SELL", "REJECT"):
            return "down"
        if value == "WAIT":
            return "demo"
    return "flat"


def _stored_details(raw: str | None) -> Any:
    if raw:
        try:
            return json.loads(raw)
        except (TypeError, ValueError):
            return "Stored details unavailable."
    return None


def _page_market_monitor(st: Any, orch: TradingOrchestrator) -> None:
    st.subheader("Live Market Monitor")
    fx_df, metal_df = build_market_monitor_rows(orch)
    st.markdown("#### Precious Metals (XAUUSD / XAGUSD)")
    _quote_table(st, metal_df, "metals")
    st.markdown("#### Forex Pairs")
    _quote_table(st, fx_df, "forex")


def _page_signals(st: Any, orch: TradingOrchestrator) -> None:
    st.subheader("Trading Signals")
    filter_dec = st.selectbox("Filter Decision", ["ALL", "BUY", "SELL", "WAIT", "REJECT"])
    sigs = orch.repository.get_signals(limit=100, decision=None if filter_dec == "ALL" else filter_dec)
    if not sigs:
        st.caption("No signals recorded yet.")
        return
    df = pd.DataFrame(sigs)
    _paged_table(
        st, df[["signal_id", "symbol", "direction", "decision", "score", "strategy_name", "entry_price", "sl_price", "tp1_price", "risk_reward", "created_at"]],
        f"signals_{filter_dec}",
    )
    selected_id = st.selectbox("Inspect Signal Details & Screenshot", [s["signal_id"] for s in sigs])
    sel = next(s for s in sigs if s["signal_id"] == selected_id)
    with st.container(border=True, gap="xsmall"):
        st.subheader("Signal Evidence & Scoring")
        st.markdown(_detail_fields({
            "Decision": sel["decision"], "Score": f'{sel["score"]:.1f}/100',
            "Strategy": sel["strategy_name"], "Timeframe": sel["timeframe"],
            "Entry": sel["entry_price"], "Stop Loss": sel["sl_price"], "Target": sel["tp1_price"],
        }), unsafe_allow_html=True)
        st.caption(sel["reason"])
        evidence = _stored_details(sel.get("evidence_json"))
        if isinstance(evidence, dict):
            bracket = evidence.pop("structural_bracket", None)
            if bracket:
                with st.expander("Structural SL and TP", expanded=sel["decision"] == "REJECT"):
                    st.markdown(_detail_fields(bracket), unsafe_allow_html=True)
            weights = evidence.pop("score_breakdown", None)
            if weights:
                with st.expander("Score Components", expanded=True):
                    st.markdown(_detail_fields(weights), unsafe_allow_html=True)
        with st.expander("Analysis Evidence"):
            st.markdown(_detail_fields(evidence), unsafe_allow_html=True)
    shots = orch.repository.get_screenshots(signal_id=selected_id)
    for sh in shots:
        if Path(sh["file_path"]).exists():
            with chart_panel(st, f"signal_image_{sh['file_path']}"):
                st.image(sh["file_path"], caption=f"{sh['stage']} | {_nairobi_time(sh['created_at'])}", width="stretch")


def _page_news_fundamental(st: Any, orch: TradingOrchestrator) -> None:
    with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
        st.subheader("News and Fundamental Intelligence")
        refresh = st.button("Refresh News & Economic Calendar", key="refresh_intelligence")
    if refresh:
        try:
            orch.refresh_intelligence()
        except Exception:
            logger.exception("Dashboard intelligence refresh failed")
            st.toast("Intelligence refresh failed. Check Controls for service status.", icon=":material/error:")
        else:
            summary = orch.news_service.last_fetch_summary
            if summary and summary.has_coverage and orch.calendar_service.last_refresh_ok:
                st.toast("News and economic calendar refreshed.", icon=":material/check_circle:")
            else:
                st.toast("Refresh completed with limited news or calendar coverage.", icon=":material/warning:")

    with st.expander("Currency Strength Breakdown"):
        _render_strength(st, orch)
        for row in orch.repository.get_latest_currency_strength():
            _compact_row(
                st, str(row["currency"]),
                f'Technical {row["technical_score"]:+.2f} | Fundamental {row["fundamental_score"]:+.2f}',
                f'Momentum {row["momentum_delta"]:+.2f}',
            )

    rows = orch.repository.get_economic_events(limit=30)
    news = orch.repository.get_recent_news(limit=30)
    _render_intelligence_calendar(st, rows, news)

    _render_high_impact_cards(st, rows, news)



def _calendar_items(events: list[dict], news: list[dict]) -> list[dict]:
    """Normalize the existing feeds for display in the terminal's timezone."""
    items = []
    for kind, records, time_key in (("Economic", events, "scheduled_at"), ("News", news, "published_at")):
        for index, record in enumerate(records):
            timestamp = pd.to_datetime(record.get(time_key), utc=True, errors="coerce")
            if not pd.isna(timestamp):
                items.append({"kind": kind, "time": timestamp.tz_convert(NAIROBI), "record": record, "key": f"calendar_{kind}_{index}"})
    return sorted(items, key=lambda item: item["time"])


def _calendar_event(st: Any, item: dict) -> None:
    record, kind, time = item["record"], item["kind"], item["time"]
    impact = str(record.get("importance") or "").upper()
    icon = {"HIGH": "🔴", "MEDIUM": "🟠", "LOW": "🟢"}.get(impact, "⚪")
    symbol = "📊" if kind == "Economic" else "📰"
    with st.popover(f'{symbol} {time:%H:%M} {icon} {record.get("title", "Untitled")}', use_container_width=True, key=item["key"]):
        st.markdown(f'**{escape(str(record.get("title") or "Untitled"))}**')
        st.caption(f'{kind} · {time:%d %b %Y, %H:%M} EAT · {impact or "Unspecified impact"}')
        if kind == "Economic":
            details = {"Currency": record.get("currency"), "Impact": record.get("importance"),
                       "Forecast": record.get("forecast"), "Previous": record.get("previous"),
                       "Actual": record.get("actual"), "Direction": record.get("impact_direction")}
        else:
            try:
                currencies = ", ".join(json.loads(record.get("currencies_json") or "[]"))
            except (TypeError, ValueError):
                currencies = ""
            details = {"Currency": currencies, "Impact": record.get("importance"),
                       "Source": record.get("source"), "Sentiment": record.get("sentiment"),
                       "Expected impact": record.get("expected_impact")}
        st.markdown(_detail_fields({key: value for key, value in details.items() if value is not None and value != ""}), unsafe_allow_html=True)


def _shift_calendar_date(day: date, view: str, direction: int) -> date:
    if view == "Month":
        month = day.month - 1 + direction
        year = day.year + month // 12
        month = month % 12 + 1
        return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))
    return day + timedelta(days=direction * (7 if view == "Week" else 1))


def _render_intelligence_calendar(st: Any, events: list[dict], news: list[dict]) -> None:
    st.markdown("#### Economic Calendar & Financial News")
    today = datetime.now(NAIROBI).date()
    st.session_state.setdefault("intelligence_calendar_date", today)
    controls = st.columns([1, 1, 1, 3])
    view = controls[3].segmented_control("Calendar view", ["Day", "Week", "Month"], default="Week", key="intelligence_calendar_view") or "Week"
    if controls[0].button("‹", key="calendar_previous", help="Previous period"):
        st.session_state.intelligence_calendar_date = _shift_calendar_date(st.session_state.intelligence_calendar_date, view, -1)
    if controls[1].button("Today", key="calendar_today"):
        st.session_state.intelligence_calendar_date = today
    if controls[2].button("›", key="calendar_next", help="Next period"):
        st.session_state.intelligence_calendar_date = _shift_calendar_date(st.session_state.intelligence_calendar_date, view, 1)
    selected = st.date_input("Calendar date (EAT)", key="intelligence_calendar_date")
    items = _calendar_items(events, news)
    st.caption("📊 Economic event  ·  📰 Financial news  ·  🔴 High  ·  🟠 Medium  ·  🟢 Low  ·  Times in EAT")
    if not items:
        st.caption("No economic events or headlines available.")
    if view == "Month":
        st.markdown(f"**{selected:%B %Y}**")
        for week in calendar.Calendar(firstweekday=0).monthdatescalendar(selected.year, selected.month):
            cols = st.columns(7, gap="small")
            for col, day in zip(cols, week):
                with col:
                    st.caption(f'{day:%a %d}' + (" ·" if day.month != selected.month else ""))
                    for item in items:
                        if item["time"].date() == day:
                            _calendar_event(st, item)
    else:
        start = selected if view == "Day" else selected - timedelta(days=selected.weekday())
        days = [start + timedelta(days=i) for i in range(1 if view == "Day" else 7)]
        st.markdown(f"**{start:%d %b %Y}" + (f" – {days[-1]:%d %b %Y}" if len(days) > 1 else "") + "**")
        with st.container(height=600, border=True):
            header = st.columns([1] + [3] * len(days), gap="small")
            header[0].caption("EAT")
            for col, day in zip(header[1:], days):
                col.markdown(f"**{day:%a %d %b}**")
            for hour in range(24):
                cols = st.columns([1] + [3] * len(days), gap="small")
                cols[0].caption(f"{hour:02d}:00")
                for col, day in zip(cols[1:], days):
                    with col:
                        for item in items:
                            if item["time"].date() == day and item["time"].hour == hour:
                                _calendar_event(st, item)


def _render_high_impact_cards(st: Any, events: list[dict], news: list[dict]) -> None:
    st.markdown("#### High-Impact Briefing")
    events = [event for event in events if event["importance"] == "HIGH"]
    news = [article for article in news if article["importance"] == "HIGH"]
    if not events and not news:
        st.caption("No high-impact items in the current calendar or news feed.")
        return

    calendar, headlines = st.columns(2, gap="small")
    for event in events:
        currency = str(event["currency"])
        actual, forecast = event.get("actual"), event.get("forecast")
        direction = event.get("impact_direction")
        if actual is None:
            expectation = f" The consensus forecast is {forecast}." if forecast is not None else ""
            impact = (
                f"{currency} pairs may see wider spreads and faster price moves around the release."
                f"{expectation} The actual reading and any revisions will help determine the direction."
            )
        elif direction in ("BULLISH", "BEARISH") and forecast is not None:
            bias = "support" if direction == "BULLISH" else "put pressure on"
            impact = (
                f"The release came in at {actual} against a forecast of {forecast}. "
                f"The platform's surprise model reads that as likely to {bias} {currency}. "
                "Watch the price reaction for confirmation."
            )
        elif forecast is None:
            impact = f"The reported reading was {actual}. A consensus forecast is unavailable to assess the surprise for {currency}."
        else:
            impact = f"The reported reading was {actual} against {forecast}. The platform found no clear directional surprise for {currency}."
        with calendar.container(border=True, gap="xsmall"):
            st.markdown(
                f'<strong class="high-impact-title">{escape(currency)} · {escape(str(event["title"]))}</strong>',
                unsafe_allow_html=True,
            )
            st.caption(_nairobi_time(event["scheduled_at"]))
            st.text(impact)

    for article in news:
        assets = ", ".join(dict.fromkeys(
            json.loads(article.get("currencies_json") or "[]")
            + json.loads(article.get("instruments_json") or "[]")
        ))
        direction = article.get("expected_impact")
        subject = assets or "the markets covered by the headline"
        if direction == "BULLISH":
            impact = f"The feed flags potential support for {subject}."
        elif direction == "BEARISH":
            impact = f"The feed flags potential downward pressure on {subject}."
        elif direction == "MIXED":
            impact = f"The feed indicates mixed effects for {subject}. Price swings may increase as traders react."
        else:
            impact = f"The feed provides no directional bias for {subject}. Watch for a price or volatility reaction."
        with headlines.container(border=True, gap="xsmall"):
            st.markdown(
                f'<strong class="high-impact-title">{escape(str(article["title"]))}</strong>',
                unsafe_allow_html=True,
            )
            st.caption(f'{article["source"]} · {_nairobi_time(article["published_at"])}')
            summary = str(article.get("summary") or "").strip()
            if summary and summary != article["title"]:
                st.text(summary)
            st.text(impact)


def _page_open_positions(st: Any, orch: TradingOrchestrator, *, show_chart: bool = True) -> None:
    st.subheader("Open Positions (Bot Managed)")
    open_trades = orch.repository.get_open_trades(mode=orch.settings.trading_mode.value)
    account = orch.mt5_client.get_account_info() if orch.mt5_client.is_connected else None
    if account and account.is_demo == (orch.settings.trading_mode.value == "DEMO"):
        try:
            broker_positions = {
                p.ticket: p for p in orch.mt5_client.get_positions(magic=orch.settings.mt5.magic_number)
            }
        except ConnectionError:
            st.warning("Broker positions unavailable. Current exposure cannot be verified.")
            return
        for trade in open_trades:
            if (position := broker_positions.pop(trade["ticket"], None)) is not None:
                trade.update(
                    current_price=position.price_current, profit=position.profit,
                    volume=position.volume, sl_price=position.sl, tp_price=position.tp,
                )
        canonical = {mapped.broker_symbol: sym for sym, mapped in orch.symbol_mapper.mapped_symbols.items()}
        for position in broker_positions.values():
            open_trades.append({
                "ticket": position.ticket, "symbol": canonical.get(position.symbol, position.symbol),
                "direction": position.direction, "volume": position.volume,
                "entry_price": position.price_open, "current_price": position.price_current,
                "sl_price": position.sl, "tp_price": position.tp, "profit": position.profit,
                "open_risk_pct": None, "opened_at": position.time.isoformat(),
            })
    if not open_trades:
        st.caption("No open bot positions.")
        return
    _paged_table(
        st, pd.DataFrame(open_trades)[["ticket", "symbol", "direction", "volume", "entry_price", "current_price", "sl_price", "tp_price", "profit", "open_risk_pct", "opened_at"]],
        "open_positions", page_size=8,
    )

    if show_chart:
        positions = {str(position["ticket"] or position.get("trade_id", position["symbol"])): position for position in open_trades}
        with st.container(horizontal=True, gap="small", vertical_alignment="center"):
            st.markdown("**Position**")
            selected = st.selectbox(
                "Position chart", list(positions), key="position_chart_selection",
                format_func=lambda key: f'{positions[key]["symbol"]} | {positions[key]["direction"]} | #{key}',
                width=240, label_visibility="collapsed",
            )
            st.markdown("**Timeframe**")
            timeframe = st.selectbox(
                "Chart timeframe", ["H1", "M15", "M5", "M1", "H4", "D1"],
                width=125, label_visibility="collapsed",
            )
        trade = positions[selected]
        mapped = orch.symbol_mapper.get(trade["symbol"])
        if mapped is None:
            st.caption("Live broker mapping is unavailable for this position.")
            return
        bars, source = live_candles(orch, mapped, timeframe)
        st.caption(f"{source} | Up to 90 days")
        if bars.empty:
            st.caption("No position candles are available.")
            return
        render_price_chart(
            bars, key=f"position:{selected}:{timeframe}", height=420,
            trade=trade,
        )


def _management_outcome(trade):
    events = trade.management_history
    initial = events[0] if events else {}
    actions = [e["decision"] for e in events if e.get("status") == "SIMULATED"]
    stop = next((a["stop"] for a in reversed(actions) if a.get("stop")), trade.sl_price)
    return {
        "Entry": trade.entry_time, "Initial SL": trade.sl_price, "Final SL": stop,
        "Initial TP": initial.get("initial_target"), "Final TP": trade.tp_price,
        "Final stop R (gross)": round((stop - trade.entry_price) / (trade.entry_price - trade.sl_price), 2)
        if trade.entry_price != trade.sl_price else None,
        "Shadow runner eligible": events[-1].get("runner_eligible") if events else None,
        "Continuation bars": events[-1].get("continuation_bars") if events else None,
        "Realized R": trade.r_multiple, "Peak R": round(trade.highest_r, 2),
        "Captured (%)": round(100 * trade.r_multiple / trade.highest_r, 1) if trade.highest_r else None,
        "Giveback R": round(max(0., trade.highest_r - trade.r_multiple), 2),
        "Simulated extensions": sum(a["action"] == "EXPAND_TARGET" for a in actions),
        "Last momentum": events[-1].get("condition") if events else None, "Exit": trade.exit_reason,
        "Last action reason": actions[-1].get("reason") if actions else None,
    }


def _page_performance(st: Any, orch: TradingOrchestrator) -> None:
    st.subheader("Performance Analytics")
    mode_sel = st.selectbox("Execution Ledger", ["DEMO", "LIVE"])
    metrics = PerformanceAnalytics(orch.repository).compute(mode=mode_sel)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total Trades", str(metrics.total_trades))
    c2.metric("Win Rate", f"{metrics.win_rate:.1f}%")
    c3.metric("Profit Factor", f"{metrics.profit_factor:.2f}")
    c4.metric("Net Profit", f"${metrics.net_profit:+,.2f}")

    c5, c6, c7, c8 = st.columns(4)
    c5.metric("Expectancy", f"${metrics.expectancy:+,.2f}")
    c6.metric("Avg R-Multiple", f"{metrics.avg_r_multiple:.2f}R")
    c7.metric("Max Drawdown", f"{metrics.max_drawdown_pct:.2f}%")
    c8.metric("Sharpe Ratio", f"{metrics.sharpe_ratio:.2f}")

    col_a, col_b = st.columns(2, gap="small", border=True)
    for column, title, groups in (
        (col_a, "Performance by Strategy", metrics.by_strategy),
        (col_b, "Forex vs Gold Performance", metrics.forex_vs_gold),
    ):
        with column:
            st.markdown(f"#### {title}")
            for name, totals in groups.items():
                pnl = totals["net_profit"]
                _compact_row(
                    st, name.replace("_", " "), f'{totals["wins"]}/{totals["trades"]} wins | {totals["win_rate"]:.1f}%',
                    f"${pnl:+,.2f}", tone="up" if pnl > 0 else "down" if pnl < 0 else "flat",
                )
            if not groups:
                st.caption("No closed trades in this ledger.")

    st.markdown("---")
    st.markdown("#### Empirical Backtest Runner (Strictly Separated BACKTEST Results)")
    with st.container(key="backtest_controls", gap="xsmall"):
        instrument, action = st.columns([2, 1], vertical_alignment="center", gap="xsmall")
        bt_sym = instrument.selectbox(
            "Backtest Instrument", list(orch.symbol_mapper.mapped_symbols) or ["EURUSD", "XAUUSD"],
            label_visibility="collapsed", width="stretch",
        )
        run_backtest = action.button("Run Causal Historical Backtest", width="stretch")
        compare_management = action.button("Compare Management Policies", width="stretch")
        compare_entries = action.button("Compare Entry Policies", width="stretch")
    if compare_entries and orch.symbol_mapper.get(bt_sym):
        st.session_state.pop("entry_policy_comparison", None)
        with st.spinner("Replaying entry policies on the same history"):
            try:
                st.session_state["entry_policy_comparison"] = (bt_sym, orch.compare_entry_policies(bt_sym))
            except ValueError as exc:
                st.warning(str(exc))
    entries = st.session_state.get("entry_policy_comparison")
    if entries and entries[0] == bt_sym:
        with st.expander("Entry policy comparison", expanded=True):
            st.caption("All variants use the same history, costs and minimum R:R. "
                       "Opportunities are grouped by symbol and UTC hour. "
                       "A missed fill is an hour filled by the current policy and skipped by the variant.")
            st.dataframe(entries[1], hide_index=True, width="stretch")
    if compare_management and orch.symbol_mapper.get(bt_sym):
        try:
            orch.compare_position_management(bt_sym, background=True)
            st.info("Matched replay queued. Refresh Performance to check completion.")
        except ValueError as exc:
            st.warning(str(exc))
    job = getattr(orch, "_research_future", None)
    if job and not job.done():
        st.caption("Background research running. Any displayed results are from the last completed replay.")
    elif job and job.exception():
        st.warning(str(job.exception()))
    comparison = orch.repository.latest_policy_comparison(bt_sym)
    if comparison:
        with st.expander("Management policy comparison", expanded=True):
            st.caption("All policies replay identical dynamic fills and costs. Longer holds can overlap in this research comparison. "
                       "Runner proposals are shadow only. Extension success counts final fills beyond the prior TP. "
                       "Pullback stops use the last available closed candle. "
                       "A premature exit is a resolved case where holding the remaining volume to the current "
                       "broker SL or TP over the next 24 hours would have yielded more.")
            st.caption(f'BACKTEST · {comparison["policy"]} · {comparison["start"]} to {comparison["end"]}')
            st.dataframe(comparison["metrics"], hide_index=True, width="stretch")
            if comparison["groups"]:
                st.dataframe(comparison["groups"], hide_index=True, width="stretch")
                st.caption("Daily differences use UTC entry dates. End-of-history marks stay included. "
                           "Intervals require 30 active dates. These comparisons cannot approve a change.")
    if run_backtest:
        if orch.symbol_mapper.get(bt_sym):
            with st.container(key="backtest_spinner"), st.spinner("Replaying closed historical candles"):
                st.session_state["backtest_result"] = (bt_sym, orch.backtest(bt_sym))
        else:
            st.toast("Backtest instrument unavailable from MT5.", icon=":material/warning:")
    saved = st.session_state.get("backtest_result")
    if saved and saved[0] == bt_sym:
        res = saved[1]
        with st.container(border=True, gap="xsmall"):
            st.subheader("Backtest Results")
            if res.missing_timeframes:
                st.warning("Missing closed history for " + ", ".join(res.missing_timeframes))
                return
            st.caption("MT5 bid-bar replay with modeled costs. Where sufficient archived coverage exists, replay uses macro context and calendar observations available at each decision.")
            metrics_data = vars(res.metrics).copy()
            breakdown = metrics_data.pop("by_strategy")
            st.markdown(_detail_fields(metrics_data), unsafe_allow_html=True)
            if breakdown:
                with st.expander("Backtest Strategy Breakdown"):
                    st.markdown(_detail_fields(breakdown), unsafe_allow_html=True)
            if res.trades:
                with st.expander("Position management at exit"):
                    st.dataframe([_management_outcome(t) for t in res.trades], hide_index=True, width="stretch")
            if res.thesis_comparisons:
                with st.expander("Setup thesis exit comparison"):
                    st.caption("Same historical entries. Each row compares the first exit disagreement or a tightened stop "
                               "with the original stop and target over the next 24 hours.")
                    st.dataframe(res.thesis_comparisons, hide_index=True)
        fig = go.Figure(go.Scatter(y=res.equity_curve, mode="lines", name="Backtest Equity"))
        fig.update_layout(height=280, margin=dict(l=20, r=20, t=30, b=20))
        with chart_panel(st, f"backtest_equity_{bt_sym}") as expanded:
            st.plotly_chart(fig, width="stretch", height="stretch" if expanded else "content")


def _page_configuration(st: Any, orch: TradingOrchestrator) -> None:
    settings = orch.settings
    st.subheader("System Configuration")
    st.caption(
        f"Mode {settings.trading_mode.value} | Orders require a matching MT5 account type"
    )
    risk_tab, strategy_tab, management_tab, news_tab, runtime_tab = st.tabs(
        ["Portfolio Risk", "Strategies", "Trade Management", "News & Sessions", "Runtime"]
    )
    with risk_tab:
        _risk_settings(st, orch)
    with strategy_tab:
        _strategy_settings(st, orch)
    with management_tab:
        _trade_management_settings(st, orch)
    with news_tab, st.form("intelligence_configuration"):
        news = settings.news
        before = st.number_input(
            "News Blackout Before (min)", min_value=0, value=news.blackout_before_high_impact_minutes, step=5,
        )
        after = st.number_input(
            "News Blackout After (min)", min_value=0, value=news.blackout_after_high_impact_minutes, step=5,
        )
        refresh = st.number_input("News Refresh Interval (min)", min_value=1, value=news.refresh_interval_minutes)
        enforce = st.checkbox("Enforce Trading Sessions", value=settings.sessions.enforce_sessions)
        if st.form_submit_button("Apply News & Session Settings"):
            news.blackout_before_high_impact_minutes = before
            news.blackout_after_high_impact_minutes = after
            news.refresh_interval_minutes = refresh
            settings.sessions.enforce_sessions = enforce
            st.toast("News and session settings applied.", icon=":material/check_circle:")
    with runtime_tab:
        st.caption("These settings come from startup configuration.")
        st.markdown(
            " | ".join((
                f"**Scan interval** {orch.scan_interval_seconds}s",
                f"**Dashboard refresh** {settings.dashboard.refresh_interval_seconds}s",
                f"**MT5 server** {settings.mt5.server or 'Terminal account'}",
                f"**Bot magic number** {settings.mt5.magic_number}",
            ))
        )
        st.caption(f"Database: {settings.resolved_db_path}")


def _strategy_settings(st: Any, orch: TradingOrchestrator) -> None:
    signals = orch.settings.signals
    st.caption("Saved selections and settings apply to live analysis and backtesting.")
    prefix = "strategy_enabled_"

    def select(values):
        for name, enabled in values.items():
            st.session_state[prefix + name] = enabled

    with st.container(horizontal=True, horizontal_alignment="left", gap="xsmall"):
        st.button("Select all", on_click=select, args=({name: True for name in DEFAULT_SELECTION},))
        st.button("Deselect all", on_click=select, args=({name: False for name in DEFAULT_SELECTION},))
        st.button("Restore defaults", on_click=select, args=(DEFAULT_SELECTION,))

    selected = {}
    periods = dict(signals.strategy_periods)
    columns = st.columns(3, gap="small")
    for i, cls in enumerate(ALL_STRATEGIES):
        configurable = issubclass(cls, CandleStrategy)
        if configurable:
            title, abbreviation, category, conditions, body = (
                cls.title, cls.abbreviation, cls.category,
                ", ".join(regime.replace("_", " ").lower() for regime in cls.regimes), cls.description,
            )
        else:
            title, abbreviation, category, conditions, body = LEGACY_DETAILS[cls.name]
        with columns[i % 3].container(border=True, gap="xsmall"):
            st.markdown(f"**{title}** · {abbreviation}")
            st.caption(f"{category} · {conditions}")
            st.caption(body)
            saved = signals.enabled_strategies.get(cls.name, False)
            key = prefix + cls.name
            st.session_state.setdefault(key, saved)
            selected[cls.name] = st.checkbox("Enable strategy", key=key)
            st.caption("Enabled" if selected[cls.name] else "Disabled")
            if configurable:
                periods[cls.name] = st.number_input(
                    "Lookback (closed candles)", min_value=3 if cls.name == "emacross" else 2,
                    max_value=19 if cls.name == "sessionbreak" else 120,
                    value=periods.get(cls.name, cls.default_period), key=f"strategy_period_{cls.name}",
                )

    with st.expander("Signal thresholds"):
        standard = st.number_input("Minimum signal score", 0.0, 100.0, float(signals.min_signal_score), 1.0)
        counter = st.number_input("Minimum countertrend score", 50.0, 100.0, float(signals.countertrend_min_score), 1.0)
        allow = st.checkbox("Allow confirmed countertrend setups", signals.allow_countertrend)
        demo_filter = st.checkbox("Use recent setup experience to defer marginal entries",
                                  signals.demo_experience_filter)
    if st.button("Save strategy settings", type="primary"):
        updated = type(signals).model_validate({
            **signals.model_dump(), "enabled_strategies": selected, "strategy_periods": periods,
            "min_signal_score": standard, "countertrend_min_score": counter, "allow_countertrend": allow,
            "demo_experience_filter": demo_filter,
        })
        orch.repository.set_config("signal_settings", updated.model_dump(), updated_by="dashboard")
        orch.reload_analysis_settings()
        st.toast("Strategy settings saved.", icon=":material/check_circle:")


def _trade_management_settings(st: Any, orch: TradingOrchestrator) -> None:
    model = orch.settings.trade_management
    st.caption("Stop-loss and take-profit use market structure. ATR settings control spacing around structural levels.")
    with st.form("trade_management_settings"):
        left, right = st.columns(2)
        enabled = left.checkbox("Enable intelligent reversal exits", model.reversal_enabled)
        threshold = left.number_input("Minimum reversal confidence", 50, 100, model.reversal_confidence)
        minimum = right.number_input("Minimum evidence types", 2, 7, model.minimum_evidence)
        bars = right.number_input("Consecutive confirming M5 candles", 2, 5, model.confirmation_bars)
        breakeven = right.checkbox("Enable break-even protection", model.breakeven_enabled)
        adaptive = left.checkbox("Enable adaptive position management", model.adaptive_management_enabled)
        shadow = right.checkbox("Compare setup-specific exits", model.setup_thesis_shadow_enabled)
        with st.expander("Dynamic management"):
            dynamic = st.checkbox("Enable dynamic position management", model.dynamic_management_enabled,
                                  help="Requires adaptive management. The existing policy applies when this is off.")
            a, b = st.columns(2)
            expand = a.checkbox("Dynamic TP expansion", model.dynamic_tp_enabled)
            lock = b.checkbox("Progressive profit lock", model.progressive_stop_enabled)
            early_profit = a.checkbox("Enhanced profitable reversal exit", model.early_profit_exit_enabled)
            early_loss = b.checkbox("Enhanced losing thesis exit", model.early_loss_exit_enabled)
            ha = a.checkbox("Require Heikin-Ashi confirmation", model.require_heikin_ashi)
            momentum = b.checkbox("Require momentum confirmation", model.require_momentum)
            approach = b.number_input("Evaluate within this distance of TP (ATR)", .01, 5., model.expansion_approach_atr, .05)
            extension_step = a.number_input("Minimum TP expansion (ATR)", .01, 5., model.expansion_step_atr, .05)
            stop_step = b.number_input("Minimum SL improvement (ATR)", .01, 5., model.stop_improvement_atr, .05)
            buffer = a.number_input("Structure buffer (ATR)", .01, 3., model.structure_buffer_atr, .05)
        with st.expander("Monitoring and shadow runner"):
            horizon = st.number_input("Post-exit observation hours", 1, 168, model.review_horizon_hours)
            poll = st.number_input("Position poll interval in seconds after restart", 3, 60, model.position_poll_seconds)
            latency = st.number_input("Estimated execution latency in seconds", 0., 60., model.runner_latency_seconds)
            room = st.number_input("Trailing room in ATR", .5, 5., model.runner_room_atr, .1)
            start = st.number_input("Start retention at peak R", .5, 5., model.runner_start_r, .1)
            giveback = st.number_input("Giveback coefficient", .1, 1., model.runner_giveback, .05)
            st.caption("Runner settings affect research proposals and replay only.")
        if st.form_submit_button("Save trade management settings", type="primary"):
            updated = type(model)(
                reversal_enabled=enabled, reversal_confidence=threshold,
                minimum_evidence=minimum, confirmation_bars=bars, breakeven_enabled=breakeven,
                adaptive_management_enabled=adaptive,
                setup_thesis_shadow_enabled=shadow,
                dynamic_management_enabled=dynamic, dynamic_tp_enabled=expand, progressive_stop_enabled=lock,
                early_profit_exit_enabled=early_profit, early_loss_exit_enabled=early_loss,
                require_heikin_ashi=ha, require_momentum=momentum,
                expansion_approach_atr=approach, expansion_step_atr=extension_step, stop_improvement_atr=stop_step,
                structure_buffer_atr=buffer, review_horizon_hours=horizon, position_poll_seconds=poll, runner_latency_seconds=latency,
                runner_room_atr=room, runner_start_r=start, runner_giveback=giveback,
            )
            orch.repository.set_config("trade_management", updated.model_dump(), updated_by="dashboard")
            orch.reload_analysis_settings()
            st.toast("Trade management settings saved.", icon=":material/check_circle:")


def _risk_settings(st: Any, orch: TradingOrchestrator) -> None:
    risk = orch.settings.risk
    st.caption("Limits apply to new trade entries. The risk snapshot is saved to SQLite for audit.")
    fields = (
        ("max_simultaneous_positions", "Max Simultaneous Trades", 1, 50, 1),
        ("risk_per_trade_pct", "Risk per Trade (%)", 0.05, 5.0, 0.05),
        ("max_aggregate_open_risk_pct", "Max Aggregate Open Risk (%)", 0.25, 20.0, 0.25),
        ("max_currency_exposure_pct", "Max Currency Exposure (%)", 0.5, 10.0, 0.1),
        ("max_gold_exposure_pct", "Max Gold Exposure (%)", 0.25, 10.0, 0.25),
        ("min_margin_level_pct", "Minimum Margin Level (%)", 100.0, 5000.0, 10.0),
        ("daily_loss_limit_pct", "Daily Loss Limit (%)", 0.5, 25.0, 0.5),
        ("max_drawdown_pct", "Max Drawdown Limit (%)", 1.0, 50.0, 0.5),
        ("max_consecutive_losses", "Max Consecutive Losses", 1, 20, 1),
        ("min_risk_reward", "Minimum reward-to-risk for entry", 1.0, 10.0, 0.1),
        ("partial_tp_close_ratio", "Partial Take-profit Close Fraction", 0.1, 0.9, 0.05),
    )
    with st.form("portfolio_risk_configuration"):
        columns = st.columns(2, gap="small")
        values = {}
        for index, (field, label, minimum, maximum, step) in enumerate(fields):
            current = getattr(risk, field)
            values[field] = columns[index % 2].number_input(label, minimum, maximum, current, step)
        values["fixed_lot_size"] = st.number_input(
            "Fixed lot size", min_value=0.0, value=risk.fixed_lot_size, step=0.01, format="%.4f",
            help="Use 0 for automatic risk-based sizing. New trades require at least 0.01 lots and must meet broker rules and risk limits.",
        )
        values["partial_tp_enabled"] = st.checkbox("Enable Partial Take-profit", value=risk.partial_tp_enabled)
        if st.form_submit_button("Apply Risk Settings"):
            updated = type(risk).model_validate({**risk.model_dump(), **values})
            try:
                orch.repository.set_config("risk_settings", updated.model_dump(), updated_by="dashboard")
            except Exception:
                logger.exception("Dashboard risk settings could not be saved")
                st.toast("Could not save the risk settings.", icon=":material/error:")
            else:
                # Keep the shared object referenced by the risk and position services.
                for field, value in values.items():
                    setattr(risk, field, value)
                st.toast("Risk limits applied and snapshot recorded.", icon=":material/check_circle:")

    _portfolio_risk_guide(st)


def _portfolio_risk_guide(st: Any) -> None:
    st.markdown("### How Portfolio Risk settings affect trades")
    st.caption(
        "Entry limits work together. Break-even and partial take-profit settings apply while the bot monitors "
        "open positions. In these examples, 1R is the distance from the entry to the initial stop."
    )
    cards = (
        (
            "Max Simultaneous Trades",
            "Caps the number of open positions held by this bot.",
            "With a cap of 3 and 3 positions open, the bot waits for a position to close before opening another.",
        ),
        (
            "Risk per Trade (%)",
            "Sets the maximum estimated loss at the initial stop as a share of current equity. A wider stop generally reduces the automatic lot size.",
            "With USD 10,000 equity and a 0.5% limit, the bot can size a trade for up to USD 50 of estimated stop risk.",
        ),
        (
            "Fixed lot size",
            "Enter 0 for automatic sizing. A positive value requests an exact size that must meet broker rules, the 0.01-lot floor, and the per-trade risk limit.",
            "If 0.02 lots would risk USD 60 with a USD 50 budget, the bot skips the trade.",
        ),
        (
            "Max Aggregate Open Risk (%)",
            "Caps the sum of the open positions’ recorded risk and the proposed trade’s risk. A move to break-even does not reduce the recorded risk used by this check.",
            "If existing positions account for 1.8% and the new trade adds 0.4%, a 2% cap blocks it.",
        ),
        (
            "Max Currency Exposure (%)",
            "Caps the risk assigned to each currency. Both currencies in a pair count, regardless of trade direction.",
            "EURUSD at 0.6%, GBPUSD at 0.6%, and a proposed USDJPY at 0.4% add up to 1.6% USD exposure. A 1.5% cap blocks the new trade.",
        ),
        (
            "Max Gold Exposure (%)",
            "Sets an additional cap on XAUUSD risk.",
            "With USD 10,000 equity, a Gold trade with USD 120 of estimated stop risk exceeds a 1% Gold cap.",
        ),
        (
            "Minimum Margin Level (%)",
            "Checks the current MT5 margin level when the account is using margin. The account also needs positive free margin.",
            "At USD 1,800 equity and USD 1,000 used margin, the margin level is 180%. A 200% minimum blocks entry.",
        ),
        (
            "Daily Loss Limit (%)",
            "Blocks new entries when equity falls enough below the balance captured at the first check of the UTC day. Floating P&L affects equity.",
            "From a starting balance of USD 10,000, equity of USD 9,700 triggers a 3% daily limit.",
        ),
        (
            "Max Drawdown Limit (%)",
            "Blocks new entries when equity drops by this percentage from the highest equity the running bot has observed. The peak resets on restart.",
            "From an equity peak of USD 10,000, equity of USD 9,200 triggers an 8% drawdown limit.",
        ),
        (
            "Max Consecutive Losses",
            "Blocks new entries after a streak of negative recorded trade profits in the current ledger. Zero or positive profit breaks the streak.",
            "If the limit is 4 and the four most recent closed trades checked by the bot lost money, it blocks the next entry.",
        ),
        (
            "Minimum reward-to-risk for entry",
            "Rejects setups that offer too little room to the structural target for the structural stop distance.",
            "With a 2.0 minimum and a 20-pip structural stop, a target 35 pips away causes the entry to be skipped.",
        ),
        (
            "Enable Partial Take-profit",
            "Allows a one-time partial exit near a structural objective or after confirmed opposition when broker volumes permit it.",
            "A position can qualify as it approaches opposing liquidity at a swing level.",
        ),
        (
            "Partial Take-profit Close Fraction",
            "Sets the fraction to close. The bot rounds down to the broker’s lot step and checks the minimum size for both the exit and the remainder.",
            "A fraction of 0.50 closes 0.02 lots of a 0.04-lot position. A 0.01-lot position cannot be split at a broker with a 0.01-lot minimum and step.",
        ),
    )
    for start in range(0, len(cards), 2):
        columns = st.columns(2, gap="small")
        for column, (title, description, example) in zip(columns, cards[start:start + 2]):
            with column.container(border=True, gap="xsmall"):
                st.markdown(f"#### {title}")
                st.markdown(description)
                st.caption(example)


def _page_trade_journal(st: Any, orch: TradingOrchestrator) -> None:
    st.subheader("Trade Journal")
    search = st.text_input("Search by symbol or strategy")
    trades = orch.repository.get_trades(limit=250)
    if search:
        q = search.upper()
        trades = [t for t in trades if q in t["symbol"].upper() or q in t["strategy_name"].upper()]
    if not trades:
        st.caption("No trades in journal yet.")
        return
    _paged_table(
        st, pd.DataFrame(trades)[["trade_id", "ticket", "symbol", "direction", "volume", "entry_price", "close_price", "profit", "r_multiple", "status", "mode", "strategy_name", "opened_at"]],
        "journal",
    )
    trade_labels = {
        trade["trade_id"]: f'{trade["symbol"]} | {trade["direction"]} | {trade["trade_id"]}'
        for trade in trades
    }
    selected = st.selectbox(
        "Trade to review", [trade["trade_id"] for trade in trades],
        format_func=lambda trade_id: trade_labels[trade_id],
    )
    trade = next(trade for trade in trades if trade["trade_id"] == selected)
    _journal_chart(st, orch, trade)


def _journal_chart(st: Any, orch: TradingOrchestrator, trade: dict) -> None:
    signal_id = trade.get("signal_id")
    signal = orch.repository.get_signal(signal_id) if signal_id else None
    shots = orch.repository.get_screenshots(trade_id=trade["trade_id"])
    if signal_id:
        known = {shot["file_path"] for shot in shots}
        shots.extend(shot for shot in orch.repository.get_screenshots(signal_id=signal_id) if shot["file_path"] not in known)

    review_order = {"SIGNAL_DETECTION": 0, "PRE_EXECUTION": 1, "POST_EXECUTION": 2, "POSITION_CLOSURE": 3}
    shots.sort(key=lambda shot: review_order.get(shot["stage"], 4))
    entry_shots = [shot for shot in shots if review_order.get(shot["stage"], 4) <= 2]
    entry_shot = entry_shots[0] if entry_shots else None
    recorded = None
    for shot in entry_shots:
        archive = _stored_details(shot.get("metadata_json"))
        if isinstance(archive, dict) and archive.get("entry_analysis", {}).get("candles"):
            recorded = archive["entry_analysis"]
            break
    shot_file = next((shot for shot in shots if Path(shot["file_path"]).is_file()), None)
    anchor_time = pd.to_datetime(trade.get("opened_at"), utc=True, errors="coerce")
    timeframe = (recorded or entry_shot or signal or {}).get("timeframe", "H1")

    st.subheader(f'{trade["symbol"]} | Entry Analysis')
    if recorded and recorded.get("candles"):
        bars = pd.DataFrame(recorded["candles"])
        bars["timestamp"] = pd.to_datetime(bars["timestamp"], utc=True)
        first = bars["timestamp"].min()
        end = anchor_time if pd.notna(anchor_time) else bars["timestamp"].max()
        context = historical_candles(orch, orch.symbol_mapper.get(trade["symbol"]), trade["symbol"], timeframe, end)
        earlier = context.loc[context["timestamp"] < first]
        if not earlier.empty:
            bars = pd.concat([earlier, bars], ignore_index=True)
        bars = bars.loc[bars["timestamp"].between(end - PRICE_HISTORY, end)]
        st.caption(f"Recorded {timeframe} analysis | Up to 90 days before entry")
        render_price_chart(
            bars, key=f'journal:{trade["trade_id"]}', height=475,
            trade=trade, plan=signal or {}, analysis={**recorded, "first_timestamp": first}, show_layers=True,
        )
    elif shot_file:
        # Older trades may have only the original image. Prefer it to recreating missing analysis.
        with chart_panel(st, f'journal_image_{trade["trade_id"]}'):
            st.image(shot_file["file_path"], caption=f'{shot_file["stage"]} | {_nairobi_time(shot_file["created_at"])}', width="stretch")
    elif timeframe in TIMEFRAME_SECONDS and pd.notna(anchor_time):
        bars = historical_candles(
            orch, orch.symbol_mapper.get(trade["symbol"]), trade["symbol"], timeframe, anchor_time,
        )
        bars = orch.market_data.drop_unclosed_bar(bars, timeframe, now_utc=anchor_time.to_pydatetime())
        if bars.empty:
            st.caption("No archived chart or historical candles are available for this trade.")
        else:
            st.caption("Historical candles and recorded levels | Original analysis overlays unavailable")
            render_price_chart(
                bars, key=f'journal:{trade["trade_id"]}', height=475,
                trade=trade, plan=signal or {}, show_layers=True,
            )
    else:
        st.caption("No recorded chart is available for this trade.")

    _journal_rationale(st, trade, signal, recorded.get("observations") if recorded else None)


def _journal_rationale(st: Any, trade: dict, signal: dict | None, observations: dict | None) -> None:
    with st.container(border=True, gap="xsmall"):
        st.subheader("Why This Position Was Opened")
        evidence = _stored_details(signal.get("evidence_json")) if signal else None
        points = []
        if signal and signal.get("reason"):
            points.append(signal["reason"])
        if isinstance(evidence, dict):
            if evidence.get("agreeing_strategies"):
                points.append("Agreeing strategies: " + ", ".join(evidence["agreeing_strategies"]))
            points.extend(evidence.get("entry_reasons") or [])
            if evidence.get("fundamental_summary"):
                points.append(evidence["fundamental_summary"])
        if points:
            st.markdown("<ul>" + "".join(f"<li>{escape(str(point))}</li>" for point in dict.fromkeys(points)) + "</ul>",
                        unsafe_allow_html=True)
        else:
            st.caption("No signal rationale was recorded for this position.")
        st.markdown(_detail_fields({
            "Strategy": trade["strategy_name"], "Direction": trade["direction"], "Fill": trade["entry_price"],
            "Risk Reward": signal.get("risk_reward") if signal else None,
            "Signal Score": signal.get("score") if signal else None,
        }), unsafe_allow_html=True)
        if observations:
            st.markdown(_detail_fields(observations), unsafe_allow_html=True)
        if isinstance(evidence, dict) and evidence:
            with st.expander("Recorded Analysis Details"):
                st.markdown(_detail_fields(evidence), unsafe_allow_html=True)


def _page_system_health(st: Any, orch: TradingOrchestrator) -> None:
    st.subheader("System Health & Operator Controls")
    with st.container(key="operator_toolbar", horizontal=True, vertical_alignment="center", gap="xsmall", border=True):
        start = st.button("Start Bot", icon=":material/play_arrow:")
        pause = st.button("Pause", icon=":material/pause:")
        resume = st.button("Resume", icon=":material/fast_forward:")
        stop = st.button("Stop", icon=":material/stop:")
        emergency = st.button("EMERGENCY STOP", icon=":material/emergency_home:", type="primary")
    if start:
        if orch.start():
            st.toast("Trading engine started.", icon=":material/check_circle:")
        else:
            st.toast(orch.start_error or "The trading engine failed to start.", icon=":material/error:")
    if pause:
        orch.pause()
        st.toast("New entries paused.", icon=":material/pause:")
    if resume:
        orch.resume()
        st.toast("Trading engine resumed.", icon=":material/play_arrow:")
    if stop:
        orch.stop()
        st.toast("Scheduled scans stopped.", icon=":material/stop:")
    if emergency:
        orch.emergency_stop()
        st.toast("Emergency stop is active. New entries are blocked.", icon=":material/warning:")

    with st.container(key="position_close_panel", border=True, gap="xsmall"):
        st.subheader("Close Positions")
        st.caption("Emergency Stop blocks new entries. Closing positions requires a separate confirmation.")
        with st.container(horizontal=True, vertical_alignment="bottom", gap="xsmall"):
            confirm_close = st.text_input("Type CONFIRM_CLOSE_ALL_BOT_POSITIONS to close all bot-managed open positions:")
            close = st.button("Close All Bot Positions", icon=":material/close:")
    if close:
        if confirm_close != "CONFIRM_CLOSE_ALL_BOT_POSITIONS":
            st.toast("Enter the confirmation phrase before closing positions.", icon=":material/warning:")
        else:
            results = orch.close_all_bot_positions(confirm_close)
            if not results:
                st.toast("No position close requests sent.", icon=":material/info:")
            for result in results:
                st.toast(
                    f'{result["symbol"]} | Ticket {result["ticket"]} | {result["comment"]} ({result["retcode"]})',
                    icon=":material/info:",
                )
    health = orch.get_health_status()
    last_cycle = health.pop("last_cycle")
    errors = health.pop("recent_errors")
    with st.expander("Service Diagnostics", expanded=True):
        st.markdown(_detail_fields(health), unsafe_allow_html=True)
    with st.expander("Last Scan"):
        if last_cycle:
            st.markdown(_detail_fields(last_cycle), unsafe_allow_html=True)
        else:
            st.caption("No scans completed yet.")
    with st.expander("Recent Errors"):
        for error in errors:
            _compact_row(st, str(error["module"]), str(error["message"]), _nairobi_time(error["created_at"]), tone="down")
            details = _stored_details(error.get("details_json"))
            if details:
                st.markdown(_detail_fields(details), unsafe_allow_html=True)
        if not errors:
            st.caption("No recent errors.")
