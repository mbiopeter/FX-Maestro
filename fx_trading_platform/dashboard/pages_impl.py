"""Data-loading and rendering logic for all 10 Streamlit dashboard pages."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import plotly.graph_objects as go

from fx_trading_platform.application.orchestrator import TradingOrchestrator
from fx_trading_platform.backtesting import BacktestConfig, BacktestEngine
from fx_trading_platform.config.instruments import get_instrument_definition
from fx_trading_platform.reporting import PerformanceAnalytics


def build_overview_metrics(orch: TradingOrchestrator) -> dict[str, Any]:
    """Assemble top-level account & bot status metrics from MT5 or latest SQLite snapshot."""
    snap = orch.repository.get_latest_account_snapshot()
    acct = orch.mt5_client.get_account_info() if orch.mt5_client.is_connected else None
    analytics = PerformanceAnalytics(orch.repository).compute(mode=orch.settings.trading_mode.value)

    balance = acct.balance if acct else (snap["balance"] if snap else 0.0)
    equity = acct.equity if acct else (snap["equity"] if snap else 0.0)
    floating = acct.profit if acct else (snap["floating_pl"] if snap else 0.0)
    free_margin = acct.margin_free if acct else (snap["free_margin"] if snap else 0.0)
    margin_level = acct.margin_level if acct else (snap["margin_level"] if snap else 0.0)
    daily_dd = snap["daily_drawdown_pct"] if snap else 0.0
    open_positions = orch.repository.get_open_trades(mode=orch.settings.trading_mode.value)

    return {
        "balance": balance,
        "equity": equity,
        "floating_pl": floating,
        "today_realized_pl": analytics.periodic_pnl.get("today_pnl", 0.0),
        "free_margin": free_margin,
        "margin_level": margin_level,
        "daily_drawdown_pct": daily_dd,
        "bot_status": orch.status.value,
        "mt5_connected": orch.mt5_client.is_connected,
        "trading_mode": orch.settings.trading_mode.value,
        "monitored_instruments": len(orch.symbol_mapper.mapped_symbols),
        "active_positions": len(open_positions),
    }


def build_market_monitor_rows(orch: TradingOrchestrator) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return separate DataFrames for Forex pairs and Precious Metals."""
    forex_rows: list[dict[str, Any]] = []
    metal_rows: list[dict[str, Any]] = []

    strength_rows = {r["currency"]: r for r in orch.repository.get_latest_currency_strength()}
    for sym, mapped in orch.symbol_mapper.mapped_symbols.items():
        snap = orch._latest_snapshots.get(sym)
        mtf = orch._latest_mtf.get(sym)
        sig = orch._latest_signals.get(sym)
        defn = mapped.definition

        d1_h4 = mtf.htf_bias if mtf else "N/A"
        h1_m15 = mtf.primary_bias if mtf else "N/A"
        cond = mtf.overall_condition.value if mtf else "N/A"

        base_cs = strength_rows.get(defn.base_currency, {}).get("combined_score", 0.0)
        quote_cs = strength_rows.get(defn.quote_currency, {}).get("combined_score", 0.0)
        cs_str = "Gold Macro" if defn.is_metal else f"{base_cs - quote_cs:+.2f}"

        row = {
            "Instrument": sym,
            "Broker Symbol": mapped.broker_symbol,
            "Bid": snap.tick.bid if snap else None,
            "Ask": snap.tick.ask if snap else None,
            "Spread": round(snap.spread_pips_or_points, 3) if snap else None,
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
    """Render the full 10-page Streamlit financial trading terminal."""
    import streamlit as st

    from fx_trading_platform.dashboard.theme import TERMINAL_CSS

    st.set_page_config(page_title="FX & Gold AI Trading Desk", layout="wide", initial_sidebar_state="expanded")
    st.markdown(TERMINAL_CSS, unsafe_allow_html=True)

    overview = build_overview_metrics(orch)

    # Sidebar Navigation
    st.sidebar.markdown("### FX & GOLD DESK")
    mode_badge = "badge-live" if overview["trading_mode"] == "LIVE" else "badge-demo"
    st.sidebar.markdown(
        f'<span class="{mode_badge}">{overview["trading_mode"]} MODE</span> &nbsp; '
        f'Status: **{overview["bot_status"]}**',
        unsafe_allow_html=True,
    )

    page = st.sidebar.radio(
        "Navigation",
        [
            "A. Trading Overview",
            "B. Live Market Monitor",
            "C. Trading Signals",
            "D. News & Fundamental",
            "E. Open Positions",
            "F. Performance Analytics",
            "G. Strategy Management",
            "H. System Configuration",
            "I. Trade Journal",
            "J. System Health & Controls",
        ],
    )

    if st.sidebar.button("Run Analysis Cycle Now", use_container_width=True):
        with st.spinner("Scanning markets and running unified intelligence..."):
            cycle = orch.run_cycle()
        st.sidebar.success(f"Scanned {cycle.instruments_scanned} instruments | Signals: {cycle.actionable_signals} | Executed: {cycle.trades_executed}")

    # Top-level Account & Status Strip
    st.markdown(
        f'<div class="status-banner">'
        f'MT5: <b>{"CONNECTED" if overview["mt5_connected"] else "DISCONNECTED"}</b> | '
        f'Mode: <b>{overview["trading_mode"]}</b> | '
        f'Bot: <b>{overview["bot_status"]}</b> | '
        f'Balance: <b>${overview["balance"]:,.2f}</b> | '
        f'Equity: <b>${overview["equity"]:,.2f}</b> | '
        f'Floating P/L: <b>${overview["floating_pl"]:+,.2f}</b> | '
        f'Active Pos: <b>{overview["active_positions"]}</b>'
        f"</div>",
        unsafe_allow_html=True,
    )

    if page.startswith("A."):
        _page_overview(st, orch, overview)
    elif page.startswith("B."):
        _page_market_monitor(st, orch)
    elif page.startswith("C."):
        _page_signals(st, orch)
    elif page.startswith("D."):
        _page_news_fundamental(st, orch)
    elif page.startswith("E."):
        _page_open_positions(st, orch)
    elif page.startswith("F."):
        _page_performance(st, orch)
    elif page.startswith("G."):
        _page_strategies(st, orch)
    elif page.startswith("H."):
        _page_configuration(st, orch)
    elif page.startswith("I."):
        _page_trade_journal(st, orch)
    elif page.startswith("J."):
        _page_system_health(st, orch)


def _page_overview(st: Any, orch: TradingOrchestrator, ov: dict[str, Any]) -> None:
    st.subheader("Trading Overview")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Account Balance", f"${ov['balance']:,.2f}")
    c2.metric("Equity", f"${ov['equity']:,.2f}", f"${ov['floating_pl']:+,.2f}")
    c3.metric("Today's Realized P/L", f"${ov['today_realized_pl']:+,.2f}")
    c4.metric("Daily Drawdown", f"{ov['daily_drawdown_pct']:.2f}%")

    c5, c6, c7, c8 = st.columns(4)
    c5.metric("Free Margin", f"${ov['free_margin']:,.2f}")
    c6.metric("Margin Level", f"{ov['margin_level']:.1f}%")
    c7.metric("Monitored Instruments", str(ov["monitored_instruments"]))
    c8.metric("Active Positions", str(ov["active_positions"]))

    st.markdown("#### Recent Signals & Risk Events")
    col_l, col_r = st.columns(2)
    with col_l:
        sigs = orch.repository.get_signals(limit=10)
        st.dataframe(pd.DataFrame(sigs)[["symbol", "decision", "score", "strategy_name", "created_at"]] if sigs else pd.DataFrame(), use_container_width=True)
    with col_r:
        revs = orch.repository.get_risk_events(limit=10)
        st.dataframe(pd.DataFrame(revs)[["event_type", "severity", "symbol", "message", "created_at"]] if revs else pd.DataFrame(), use_container_width=True)


def _page_market_monitor(st: Any, orch: TradingOrchestrator) -> None:
    st.subheader("Live Market Monitor")
    fx_df, metal_df = build_market_monitor_rows(orch)
    st.markdown("#### Precious Metals (XAUUSD / XAGUSD)")
    st.dataframe(metal_df if not metal_df.empty else pd.DataFrame({"Status": ["Run a scan cycle to populate metals"]}), use_container_width=True)
    st.markdown("#### Forex Pairs")
    st.dataframe(fx_df if not fx_df.empty else pd.DataFrame({"Status": ["Run a scan cycle to populate Forex pairs"]}), use_container_width=True)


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
    if not open_trades:
        st.info("No open bot positions.")
        return
    st.dataframe(
        pd.DataFrame(open_trades)[["ticket", "symbol", "direction", "volume", "entry_price", "current_price", "sl_price", "tp_price", "profit", "open_risk_pct", "opened_at"]],
        use_container_width=True,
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
        orch.start()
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
