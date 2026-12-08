"""Data-loading and rendering logic for all 10 Streamlit dashboard pages."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go

from fx_trading_platform.application.orchestrator import TradingOrchestrator
from fx_trading_platform.backtesting import BacktestConfig, BacktestEngine
from fx_trading_platform.config.instruments import get_instrument_definition
from fx_trading_platform.reporting import PerformanceAnalytics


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
            "Tick Time (UTC)": tick.time.strftime("%H:%M:%S") if tick else None,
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

    from fx_trading_platform.dashboard.theme import TERMINAL_CSS

    st.set_page_config(page_title="FX & Gold Terminal", page_icon="??", layout="wide")
    if orch.settings.dashboard.dark_theme:
        st.markdown(TERMINAL_CSS, unsafe_allow_html=True)

    st.markdown('<div class="terminal-brand"><i></i><span>FX &amp; GOLD</span> TERMINAL</div>', unsafe_allow_html=True)
    pages = {
        "Overview": _page_overview,
        "Markets": _page_market_monitor,
        "Signals": _page_signals,
        "Intelligence": _page_news_fundamental,
        "Positions": _page_open_positions,
        "Performance": _page_performance,
        "Journal": _page_trade_journal,
        "Strategies": _page_strategies,
        "Settings": _page_configuration,
        "Controls": _page_system_health,
    }
    page = st.segmented_control(
        "Terminal navigation", list(pages), default="Overview", key="terminal_navigation", wrap=True,
        selection_mode="single", required=True, label_visibility="collapsed",
    )
    refresh_seconds = max(1, orch.settings.dashboard.refresh_interval_seconds)

    @st.fragment(run_every=refresh_seconds)
    def market_header() -> None:
        status_col, action_col = st.columns([5, 1], vertical_alignment="center")
        with status_col:
            connected = orch.mt5_client.is_connected
            mode = orch.settings.trading_mode.value
            st.markdown(
                '<div class="terminal-status">'
                f'<span class="status-{"up" if connected else "down"}">? MT5 {"CONNECTED" if connected else "OFFLINE"}</span>'
                f'<span class="status-{"down" if mode == "LIVE" else "demo"}">{mode}</span>'
                f'<span>ENGINE {orch.status.value.replace("_", " ")}</span>'
                f'<span>{datetime.now(timezone.utc):%H:%M:%S} UTC</span>'
                '</div>',
                unsafe_allow_html=True,
            )
        with action_col:
            if st.button("Scan now", width="stretch", help="Run a full trading cycle, including eligible orders."):
                with st.spinner("Scanning markets?"):
                    cycle = orch.run_cycle()
                if cycle.errors:
                    st.warning(" ? ".join(cycle.errors))
                else:
                    st.success(f"{cycle.instruments_scanned} scanned ? {cycle.actionable_signals} signals ? {cycle.trades_executed} orders")
        _render_ticker(st, orch)

    market_header()
    render = pages[page or "Overview"]

    if page in (None, "Overview", "Markets", "Positions"):
        @st.fragment(run_every=refresh_seconds)
        def live_page() -> None:
            if render is _page_overview:
                render(st, orch, build_overview_metrics(orch))
            else:
                render(st, orch)

        live_page()
    else:
        render(st, orch)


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
        f'<span><b>{escape(str(event["currency"]))} ? {pd.to_datetime(event["scheduled_at"], utc=True):%d %b %H:%M} UTC</b> '
        f'{escape(str(event["title"]))}</span>'
        for event in upcoming
    ] or ['<span><b>CALENDAR</b> No upcoming events in the feed</span>']
    items = "".join(headlines + agenda)
    st.markdown(
        f'<div class="terminal-ticker" tabindex="0" role="region" aria-label="News and economic calendar">'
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
        st.info("Currency-strength rankings appear after a scan.")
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
    st.caption(f'Combined technical and fundamental score ? {rows[0]["calculated_at"]}')


def _quote_table(st: Any, quotes: pd.DataFrame) -> None:
    if quotes.empty:
        st.info("No mapped broker quotes available.")
        return
    def tint_signal(value: str) -> str:
        return {"BUY": "color: #35b88b; font-weight: 700", "SELL": "color: #e86475; font-weight: 700"}.get(value, "")

    table = quotes.style.map(tint_signal, subset=["Latest Signal"])
    st.dataframe(
        table,
        hide_index=True,
        width="stretch",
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
        st.info("XAUUSD is unavailable on the connected broker.")
        return
    quote = metals.loc[metals["Instrument"] == "XAUUSD"].iloc[0]
    bid, move = quote["Bid"], quote["Move (%)"]
    price = f"${bid:,.2f}" if pd.notna(bid) else "?"
    move_text = f"{move:+.2f}%" if pd.notna(move) else "?"
    mood = "up" if pd.notna(move) and move > 0 else "down" if pd.notna(move) and move < 0 else "flat"
    st.markdown(
        f'<div class="gold-price">{price}<span class="status-{mood}">{move_text}</span></div>',
        unsafe_allow_html=True,
    )
    session, _ = orch.gold_engine.classify_session()
    st.caption(f'{quote["Quote"]} ? {session.replace("_", " ").title()} ? {quote["Latest Signal"]}')
    bars = orch._latest_dfs.get("XAUUSD", {}).get("H1")
    if bars is None:
        bars = orch.repository.get_market_data("XAUUSD", "H1", limit=50)
        bars = orch.market_data.drop_unclosed_bar(bars, "H1")
    if not bars.empty:
        bars = bars.tail(48)
        fig = go.Figure(go.Scatter(
            x=bars["timestamp"], y=bars["close"], mode="lines",
            line={"color": "#e4b869", "width": 2}, fill="tozeroy",
            fillcolor="rgba(228, 184, 105, .10)", hovertemplate="%{x|%d %b %H:%M}<br>$%{y:,.2f}<extra></extra>",
        ))
        fig.update_layout(
            height=164, margin=dict(l=0, r=0, t=6, b=20),
            paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
            font={"color": "#91a5b8"},
            xaxis={"showgrid": False, "nticks": 4},
            yaxis={"range": [bars["close"].min() * .999, bars["close"].max() * 1.001], "side": "right", "gridcolor": "#203445", "nticks": 4},
        )
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    else:
        st.caption("Hourly chart history appears after a scan.")
    c1, c2 = st.columns(2)
    for column, label, key in ((c1, "Spread", "Spread"), (c2, "H1 ATR", "H1 ATR")):
        value = quote[key]
        column.metric(label, f"${value:.2f}" if pd.notna(value) else "?")


def _page_overview(st: Any, orch: TradingOrchestrator, ov: dict[str, Any]) -> None:
    st.title("Market Overview")
    _render_sessions(st, datetime.now(timezone.utc))

    currency = (ov["account_currency"] + " ") if ov["account_currency"] else ""
    cards = (
        ("Equity", currency + f"{ov['equity']:,.2f}", "Account value", "flat"),
        ("Balance", currency + f"{ov['balance']:,.2f}", "Cash balance", "flat"),
        ("Floating P/L", currency + f"{ov['floating_pl']:+,.2f}", "Unrealized", "up" if ov["floating_pl"] >= 0 else "down"),
        ("Realized Today", currency + f"{ov['today_realized_pl']:+,.2f}", "Closed trades", "up" if ov["today_realized_pl"] >= 0 else "down"),
        ("Open Risk", f"{ov['open_risk_pct']:.2f}%", f"{ov['active_positions']} bot positions", "flat"),
        ("Win Rate", f"{ov['win_rate']:.1f}%" if ov["closed_trades"] else "?", f"{ov['closed_trades']} closed trades", "flat"),
    )
    cards_html = "".join(
        f'<div><small>{label}</small><strong class="status-{tone}">'
        f'{escape(value) if ov["account_available"] or label not in ("Equity", "Balance", "Floating P/L") else "—"}'
        f'</strong><span>{hint}</span></div>' for label, value, hint, tone in cards
    )
    st.markdown(f'<div class="account-grid">{cards_html}</div>', unsafe_allow_html=True)
    if not ov["account_available"]:
        st.caption("MT5 account data unavailable.")
    st.caption(
        f'Free margin {currency}{ov["free_margin"]:,.2f} ? Margin level {ov["margin_level"]:.1f}% ? '
        f'Daily drawdown {ov["daily_drawdown_pct"]:.2f}% ? Profit factor {ov["profit_factor"]:.2f}'
    )
    forex, metals = build_market_monitor_rows(orch)
    market, macro = st.columns([2, 1], gap="medium")
    with market:
        with st.container(border=True):
            st.subheader("Forex Watchlist")
            st.caption(f"{ov['monitored_instruments']} mapped instruments ? Move versus last closed D1 candle")
            columns = ["Instrument", "Bid", "Ask", "Move (%)", "Spread", "H1 ATR", "Latest Signal", "Quote"]
            _quote_table(st, forex[columns] if not forex.empty else forex)
        with st.container(border=True):
            _page_open_positions(st, orch)
    with macro:
        with st.container(border=True, key="gold_panel"):
            _render_gold(st, orch, metals)
        with st.container(border=True):
            _render_strength(st, orch)
        with st.container(border=True):
            st.subheader("Portfolio Exposure")
            exposure = sorted(ov["exposure"].items(), key=lambda item: (-item[1], item[0]))
            if exposure:
                st.dataframe(
                    pd.DataFrame(exposure, columns=["Currency / asset", "Open risk (%)"]),
                    column_config={"Open risk (%)": st.column_config.NumberColumn(format="%.2f%%")},
                    hide_index=True, width="stretch",
                )
                st.caption("Recorded bot risk by currency leg, with Gold shown separately.")
            else:
                st.caption("No recorded exposure in this execution ledger.")

    signals_col, risk_col = st.columns(2, gap="medium")
    with signals_col, st.container(border=True):
        st.subheader("Recent Signals")
        sigs = orch.repository.get_signals(limit=10)
        if sigs:
            df = pd.DataFrame(sigs)[["symbol", "decision", "score", "strategy_name", "created_at"]]
            st.dataframe(df, hide_index=True, width="stretch")
        else:
            st.caption("No signals recorded yet.")
    with risk_col, st.container(border=True):
        st.subheader("Risk Events")
        events = orch.repository.get_risk_events(limit=10)
        if events:
            df = pd.DataFrame(events)[["event_type", "severity", "symbol", "message", "created_at"]]
            st.dataframe(df, hide_index=True, width="stretch")
        else:
            st.caption("No risk events recorded.")


def _page_market_monitor(st: Any, orch: TradingOrchestrator) -> None:
    st.subheader("Live Market Monitor")
    fx_df, metal_df = build_market_monitor_rows(orch)
    st.markdown("#### Precious Metals (XAUUSD / XAGUSD)")
    _quote_table(st, metal_df)
    st.markdown("#### Forex Pairs")
    _quote_table(st, fx_df)


def _page_signals(st: Any, orch: TradingOrchestrator) -> None:
    st.subheader("Trading Signals")
    filter_dec = st.selectbox("Filter Decision", ["ALL", "BUY", "SELL", "WAIT", "REJECT"])
    sigs = orch.repository.get_signals(limit=100, decision=None if filter_dec == "ALL" else filter_dec)
    if not sigs:
        st.info("No signals recorded yet.")
        return
    df = pd.DataFrame(sigs)
    st.dataframe(
        df[["signal_id", "symbol", "direction", "decision", "score", "strategy_name", "entry_price", "sl_price", "tp1_price", "risk_reward", "created_at"]],
        use_container_width=True,
    )
    selected_id = st.selectbox("Inspect Signal Details & Screenshot", [s["signal_id"] for s in sigs])
    sel = next(s for s in sigs if s["signal_id"] == selected_id)
    st.write("**Reason:**", sel["reason"])
    st.json(json.loads(sel["evidence_json"]) if sel.get("evidence_json") else {})
    shots = orch.repository.get_screenshots(signal_id=selected_id)
    for sh in shots:
        if Path(sh["file_path"]).exists():
            st.image(sh["file_path"], caption=f"{sh['stage']} | {sh['created_at']}", use_container_width=True)


def _page_news_fundamental(st: Any, orch: TradingOrchestrator) -> None:
    st.subheader("News and Fundamental Intelligence")
    if st.button("Refresh News & Economic Calendar"):
        orch.refresh_intelligence()
        st.success("Refreshed public news & economic calendar feeds.")

    col1, col2 = st.columns(2)
    with col1:
        st.markdown("#### Currency Strength Rankings (FX)")
        cs = orch.repository.get_latest_currency_strength()
        if cs:
            cs_df = pd.DataFrame(cs)[["rank", "currency", "technical_score", "fundamental_score", "combined_score", "momentum_delta"]]
            st.dataframe(cs_df, use_container_width=True)
        else:
            st.info("No currency strength snapshot yet.")
    with col2:
        st.markdown("#### Upcoming & Released Economic Events")
        ev = orch.repository.get_economic_events(limit=30)
        st.dataframe(pd.DataFrame(ev)[["scheduled_at", "currency", "importance", "title", "actual", "forecast", "previous", "impact_direction"]] if ev else pd.DataFrame(), use_container_width=True)

    st.markdown("#### Financial News Feed")
    news = orch.repository.get_recent_news(limit=30)
    st.dataframe(
        pd.DataFrame(news)[["published_at", "source", "importance", "sentiment", "expected_impact", "title", "currencies_json"]] if news else pd.DataFrame(),
        use_container_width=True,
    )


def _page_open_positions(st: Any, orch: TradingOrchestrator) -> None:
    st.subheader("Open Positions (Bot Managed)")
    open_trades = orch.repository.get_open_trades(mode=orch.settings.trading_mode.value)
    account = orch.mt5_client.get_account_info() if orch.mt5_client.is_connected else None
    if account and account.is_demo == (orch.settings.trading_mode.value == "DEMO"):
        broker_positions = {
            p.ticket: p for p in orch.mt5_client.get_positions(magic=orch.settings.mt5.magic_number)
        }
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
        st.info("No open bot positions.")
        return
    st.dataframe(
        pd.DataFrame(open_trades)[["ticket", "symbol", "direction", "volume", "entry_price", "current_price", "sl_price", "tp_price", "profit", "open_risk_pct", "opened_at"]],
        hide_index=True, width="stretch",
    )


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

    col_a, col_b = st.columns(2)
    with col_a:
        st.markdown("#### Performance by Strategy")
        st.dataframe(pd.DataFrame.from_dict(metrics.by_strategy, orient="index") if metrics.by_strategy else pd.DataFrame(), use_container_width=True)
    with col_b:
        st.markdown("#### Forex vs Gold Performance")
        st.dataframe(pd.DataFrame.from_dict(metrics.forex_vs_gold, orient="index") if metrics.forex_vs_gold else pd.DataFrame(), use_container_width=True)

    st.markdown("---")
    st.markdown("#### Empirical Backtest Runner (Strictly Separated BACKTEST Results)")
    bt_sym = st.selectbox("Backtest Instrument", list(orch.symbol_mapper.mapped_symbols.keys()) or ["EURUSD", "XAUUSD"])
    if st.button("Run Causal Historical Backtest"):
        mapped = orch.symbol_mapper.get(bt_sym)
        if mapped:
            df_hist = orch.market_data.sync_ohlcv(mapped, "H1", bars=500, closed_only=True)
            res = BacktestEngine().run(df_hist, mapped.definition, mapped.spec, BacktestConfig())
            st.write("**BACKTEST Results (Historical Simulation Only):**", res.metrics.__dict__)
            fig = go.Figure(go.Scatter(y=res.equity_curve, mode="lines", name="Backtest Equity"))
            fig.update_layout(template="plotly_dark", height=280, margin=dict(l=20, r=20, t=30, b=20))
            st.plotly_chart(fig, use_container_width=True)


def _page_strategies(st: Any, orch: TradingOrchestrator) -> None:
    st.subheader("Strategy Management")
    for strat_name, enabled in list(orch.settings.signals.enabled_strategies.items()):
        new_val = st.checkbox(f"Enable {strat_name}", value=enabled, key=f"strat_{strat_name}")
        orch.settings.signals.enabled_strategies[strat_name] = new_val
    orch.settings.signals.min_signal_score = st.slider("Minimum Signal Score", 50.0, 95.0, float(orch.settings.signals.min_signal_score), 1.0)


def _page_configuration(st: Any, orch: TradingOrchestrator) -> None:
    st.subheader("System Configuration")
    st.info(f"Active Mode: **{orch.settings.trading_mode.value}** | LIVE Explicitly Confirmed: **{orch.settings.is_live_explicitly_confirmed()}**")
    orch.settings.risk.risk_per_trade_pct = st.number_input("Risk per Trade (%)", 0.1, 3.0, float(orch.settings.risk.risk_per_trade_pct), 0.1)
    orch.settings.risk.max_aggregate_open_risk_pct = st.number_input("Max Aggregate Open Risk (%)", 0.5, 10.0, float(orch.settings.risk.max_aggregate_open_risk_pct), 0.5)
    orch.settings.risk.max_simultaneous_positions = int(st.number_input("Max Simultaneous Positions", 1, 20, int(orch.settings.risk.max_simultaneous_positions), 1))
    orch.settings.risk.daily_loss_limit_pct = st.number_input("Daily Loss Limit (%)", 0.5, 15.0, float(orch.settings.risk.daily_loss_limit_pct), 0.5)
    orch.settings.risk.max_drawdown_pct = st.number_input("Max Drawdown Limit (%)", 1.0, 30.0, float(orch.settings.risk.max_drawdown_pct), 0.5)
    orch.settings.news.blackout_before_high_impact_minutes = int(st.number_input("News Blackout Before (min)", 0, 120, int(orch.settings.news.blackout_before_high_impact_minutes), 5))
    if st.button("Persist Configuration Snapshot"):
        orch.repository.set_config("risk_settings", orch.settings.risk.model_dump(), updated_by="dashboard")
        st.success("Risk configuration saved to SQLite.")


def _page_trade_journal(st: Any, orch: TradingOrchestrator) -> None:
    st.subheader("Trade Journal")
    search = st.text_input("Search by symbol or strategy")
    trades = orch.repository.get_trades(limit=250)
    if search:
        q = search.upper()
        trades = [t for t in trades if q in t["symbol"].upper() or q in t["strategy_name"].upper()]
    if not trades:
        st.info("No trades in journal yet.")
        return
    st.dataframe(
        pd.DataFrame(trades)[["trade_id", "ticket", "symbol", "direction", "volume", "entry_price", "close_price", "profit", "r_multiple", "status", "mode", "strategy_name", "opened_at"]],
        use_container_width=True,
    )
    sel_tid = st.selectbox("View Trade Screenshots", [t["trade_id"] for t in trades])
    shots = orch.repository.get_screenshots(trade_id=sel_tid)
    for sh in shots:
        if Path(sh["file_path"]).exists():
            st.image(sh["file_path"], caption=f"{sh['stage']} | {sh['created_at']}", use_container_width=True)


def _page_system_health(st: Any, orch: TradingOrchestrator) -> None:
    st.subheader("System Health & Operator Controls")
    health = orch.get_health_status()
    st.json(health)

    c1, c2, c3, c4, c5 = st.columns(5)
    if c1.button("Start Bot"):
        if not orch.start():
            st.error(orch.start_error or "The trading engine failed to start.")
    if c2.button("Pause"):
        orch.pause()
    if c3.button("Resume"):
        orch.resume()
    if c4.button("Stop"):
        orch.stop()
    if c5.button("EMERGENCY STOP", type="primary"):
        orch.emergency_stop()

    st.markdown("---")
    st.warning("Emergency Stop halts new entries immediately. Closing open positions requires separate explicit confirmation below.")
    confirm_close = st.text_input("Type CONFIRM_CLOSE_ALL_BOT_POSITIONS to close all bot-managed open positions:")
    if st.button("Close All Bot Positions") and confirm_close == "CONFIRM_CLOSE_ALL_BOT_POSITIONS":
        res = orch.close_all_bot_positions(confirm_close)
        st.write(res)
