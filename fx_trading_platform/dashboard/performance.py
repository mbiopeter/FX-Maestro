"""Interactive performance dashboard backed by the recorded DEMO and LIVE ledgers."""

from calendar import monthrange
from datetime import date, datetime, time, timedelta, timezone
from html import escape
from math import isinf
from statistics import mean

import plotly.graph_objects as go
from plotly.subplots import make_subplots

from fx_trading_platform.dashboard.design_tokens import PALETTES, style_plot
from fx_trading_platform.dashboard.presentation import ZONE, local_time, record, table, text
from fx_trading_platform.reporting.analytics import (
    SESSIONS, PerformanceAnalytics, PerformanceFilters, management_breakdown, periodic_returns,
    signal_breakdown, signal_summary, trade_breakdown, trade_curve, trade_summary,
)

UTC = timezone.utc
POSITIVE = PALETTES["dark"]["mint"]
NEGATIVE = PALETTES["dark"]["rose"]
ACCENT = PALETTES["dark"]["accent"]
SECONDARY = PALETTES["dark"]["muted"]
EMPTY = "—"
SESSION_NAMES = {"LONDON_NY_OVERLAP": "London / New York overlap", "NEW_YORK": "New York"}


def _percent(value):
    return f"{value:.1f}%" if value is not None else EMPTY


def _amount(value, currency, *, signed=False):
    if value is None:
        return EMPTY
    formatted = f"{value:+,.2f}" if signed else f"{value:,.2f}"
    return f"{formatted} {currency}" if currency else formatted


def _factor(value):
    return EMPTY if value is None else "∞" if isinf(value) else f"{value:.2f}"


def _label(value):
    return SESSION_NAMES.get(value, value.replace("_", " ").title())


def _metric_grid(st, metrics):
    with st.container(border=True, gap="small"):
        st.markdown("#### Performance metrics")
        with st.container(key="performance_metrics", horizontal=True, gap="small"):
            for label, value, help_text in metrics:
                with st.container(border=False, gap=None, width="stretch"):
                    st.metric(label, value, help=help_text)


def _plot(st, figure, key, alt, *, height=305, money_axis=None):
    figure.update_layout(
        height=height, margin=dict(l=8, r=8, t=12, b=12), hovermode="closest",
        legend=dict(orientation="h", y=1.05, x=0), uirevision=key,
    )
    if money_axis:
        figure.update_yaxes(title_text=money_axis, automargin=True)
    figure.update_xaxes(automargin=True)
    style_plot(figure, st)
    st.plotly_chart(
        figure, key=f"performance_chart_{key}", width="stretch", alt=alt,
        config={"displaylogo": False, "responsive": True, "modeBarButtonsToRemove": ["lasso2d", "select2d"]},
    )


def _table(st, rows):
    if not rows:
        return
    formatted = [{**row, "Profit factor": _factor(row["Profit factor"])} if "Profit factor" in row
                 else row for row in rows]
    labels = set(rows[0])
    numeric = {name: st.column_config.NumberColumn(format="%.2f") for name in (
        "Net P&L", "Expectancy", "Commission", "Swap", "Win rate %", "Accuracy %", "Mean realized R",
        "Spread points", "Slippage points", "Send ms", "Order check ms", "Quote age (s)",
        "Spread cost estimate", "Signed slippage cost",
    ) if name in labels}
    table(st, formatted, hide_index=True, width="stretch", column_config=numeric)


def _filters(st, analytics, active_mode):
    now = datetime.now(UTC)
    today = now.date()
    with st.container(border=True, horizontal=True, gap="small", key="performance_filters"):
        mode = st.selectbox("Account mode", ("DEMO", "LIVE"), index=int(active_mode == "LIVE"),
                            key="performance_mode", width=170)
        span = st.selectbox("Date range (UTC)", ("All history", "Last 30 days", "Last 90 days", "Custom"),
                            key="performance_range", width=190)
        symbols, strategies = analytics.options(mode)
        symbol = st.selectbox("Instrument", (None, *symbols), format_func=lambda key: key or "All instruments",
                              key=f"performance_instrument_{mode}", width=180)
        strategy = st.selectbox("Strategy", (None, *strategies), format_func=lambda key: _label(key) if key else "All strategies",
                                key=f"performance_strategy_{mode}", width=210)
        session = st.selectbox("Session", (None, *SESSIONS), format_func=lambda key: _label(key) if key else "All sessions",
                               key="performance_session", width=200)
        direction = st.selectbox("Direction", (None, "BUY", "SELL"), format_func=lambda key: key or "Both directions",
                                 key="performance_direction", width=175)
    start = end = None
    if span == "Custom":
        days = st.date_input("Start and end date (UTC)", (today - timedelta(days=29), today),
                             max_value=today, key="performance_dates")
        if len(days) != 2:
            st.info("Select both dates to apply the custom range.")
            return None
        start, end = days[0], days[1] + timedelta(days=1)
    elif span != "All history":
        start = today - timedelta(days=29 if span == "Last 30 days" else 89)
        end = today + timedelta(days=1)
    return PerformanceFilters(
        mode, datetime.combine(start, time.min, UTC) if start else None,
        datetime.combine(end, time.min, UTC) if end else None, symbol, strategy, session, direction,
    )


def render_performance(st, orch):
    st.subheader("Performance Analytics")
    analytics = PerformanceAnalytics(orch.repository)
    filters = _filters(st, analytics, orch.settings.trading_mode.value)
    if filters is None:
        return
    currency = analytics.currency(filters.mode)
    tabs = st.tabs(
        ["Executed trades", "Signal accuracy", "Execution quality", "SL / TP management"],
        key="performance_sections", on_change="rerun",
    )
    for tab, render in zip(tabs, (_trades, _signals, _executions, _management)):
        if tab.open:
            with tab:
                render(st, analytics, filters, currency)


def render_trade_calendar(st, orch):
    """Render the standalone Trades navigation page from the active ledger."""
    analytics = PerformanceAnalytics(orch.repository)
    mode = orch.settings.trading_mode.value
    _monthly_trade_calendar(st, analytics.trades(PerformanceFilters(mode)), analytics.currency(mode))


def _trades(st, analytics, filters, currency):
    trades = analytics.trades(filters)
    axis = currency or "Account currency"
    st.caption(f"Close date · Entry session · {currency or 'Amounts in account currency'}")
    if not trades:
        st.info("No closed positions match these filters.")
    else:
        curve = trade_curve(trades)
        summary = trade_summary(trades, curve)
        _metric_grid(st, [
            ("Total trades", str(summary["Trades"]), "Closed positions, including breakeven trades."),
            ("Win rate", _percent(summary["Win rate %"]), f'{summary["Wins"]} wins · {summary["Losses"]} losses · {summary["Breakeven"]} breakeven'),
            ("Net P&L", _amount(summary["Net P&L"], currency, signed=True), "Recorded profit plus signed commission and swap."),
            ("Profit factor", _factor(summary["Profit factor"]), "Total positive net P&L divided by absolute negative net P&L."),
            ("Expectancy", _amount(summary["Expectancy"], currency, signed=True), "Average net P&L per closed position."),
            ("Maximum drawdown", _amount(summary["Maximum drawdown"], currency), "Largest decline from a peak in cumulative realized P&L, starting from zero."),
            ("Average risk : reward", f'1 : {summary["Mean reward / risk"]:.2f}' if summary["Mean reward / risk"] is not None else EMPTY,
             f'{summary["Bracket coverage"]} positions with a recorded initial stop and target.'),
            ("Commission", _amount(summary["Commission"], currency, signed=True), "Signed broker commission recorded on closed positions."),
            ("Swap", _amount(summary["Swap"], currency, signed=True), "Signed overnight financing recorded on closed positions."),
        ])
        with st.container(border=True):
            st.markdown("#### Cumulative P&L and drawdown")
            time_values = [curve[0]["Time"], *(row["Time"] for row in curve)]
            fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[.64, .36], vertical_spacing=.12)
            for index, (name, color) in enumerate((("Cumulative P&L", POSITIVE), ("Drawdown", NEGATIVE)), start=1):
                fig.add_trace(go.Scatter(
                    x=[local_time(value) for value in time_values], y=[0.0, *(row[name] for row in curve)], name=name,
                    line=dict(color=color, shape="hv"), fill="tozeroy", mode="lines",
                    hovertemplate="%{x|%Y-%m-%d %H:%M EAT}<br>%{y:,.2f}<extra>%{fullData.name}</extra>",
                ), row=index, col=1)
                fig.update_yaxes(title_text=axis, automargin=True, row=index, col=1)
            _plot(st, fig, "realized", "Cumulative realized profit and peak-to-trough drawdowns by close time", height=390)
        with st.container(border=True):
            st.markdown("#### Periodic returns")
            period = st.segmented_control("Period", ("Daily", "Weekly", "Monthly"), default="Weekly",
                                          label_visibility="collapsed", key="performance_period") or "Weekly"
            periods = periodic_returns(trades, period)
            fig = make_subplots(specs=[[{"secondary_y": True}]])
            fig.add_trace(go.Bar(x=[p["Period"] for p in periods], y=[p["Net P&L"] for p in periods],
                                 name="Net P&L", marker_color=[POSITIVE if p["Net P&L"] >= 0 else NEGATIVE for p in periods],
                                 customdata=[p["Trades"] for p in periods],
                                 hovertemplate="%{y:+,.2f} · %{customdata} trades<extra>Net P&L</extra>"))
            fig.add_trace(go.Scatter(x=[p["Period"] for p in periods], y=[p["Win rate %"] for p in periods],
                                     mode="lines+markers", name="Win rate", line_color=ACCENT,
                                     hovertemplate="%{y:.1f}%<extra>Win rate</extra>"), secondary_y=True)
            fig.update_yaxes(title_text=axis, secondary_y=False)
            fig.update_yaxes(title_text="Win rate", ticksuffix="%", range=[0, 105], secondary_y=True)
            _plot(st, fig, "periodic", "Realized net returns in account currency and win rate by selected period")
        _trade_breakdowns(st, trades, axis)

    with st.container(border=True):
        st.markdown("#### Recorded account equity")
        st.caption("Account-wide equity and balance by mode and date. Equity includes floating P&L. Transfers can move both lines.")
        snapshots = analytics.equity(filters)
        if not snapshots:
            st.caption("No account snapshots in this date range.")
        else:
            fig = go.Figure()
            for name, color in (("equity", ACCENT), ("balance", SECONDARY)):
                fig.add_scatter(x=[local_time(row["at"]) for row in snapshots], y=[row[name] for row in snapshots],
                                name=name.title(), line_color=color, mode="lines+markers" if len(snapshots) == 1 else "lines",
                                hovertemplate="%{x|%Y-%m-%d %H:%M EAT}<br>%{y:,.2f}<extra>%{fullData.name}</extra>")
            _plot(st, fig, "equity", "Recorded full-account balance and equity over time", money_axis=axis)


def _trade_breakdowns(st, trades, currency):
    with st.container(border=True):
        st.markdown("#### Profitability breakdown")
        dimensions = {"Instrument": "symbol", "Strategy": "strategy_name", "Session": "session",
                      "Direction": "direction"}
        name = st.segmented_control("Breakdown", tuple(dimensions), default="Instrument",
                                    label_visibility="collapsed", key="performance_breakdown") or "Instrument"
        if name == "Strategy":
            st.caption("Trades are attributed to the recorded lead strategy.")
        key = dimensions[name]
        data = _breakdown_labels(trade_breakdown(trades, key), key, name)
        display = list(reversed(data[:10] + data[-10:])) if len(data) > 20 else list(reversed(data))
        fig = go.Figure(go.Bar(
            x=[row["Net P&L"] for row in display], y=[text(row[name]) for row in display], orientation="h",
            marker_color=[POSITIVE if row["Net P&L"] >= 0 else NEGATIVE for row in display],
            customdata=[[row["Trades"], row["Win rate %"]] for row in display],
            hovertemplate="%{y}<br>%{x:+,.2f}<br>%{customdata[0]} trades · %{customdata[1]:.1f}% wins<extra></extra>",
        ))
        if len(data) > 20:
            st.caption("Chart shows the 10 highest and 10 lowest categories by net P&L.")
        fig.update_xaxes(title_text=f"Net P&L ({currency})")
        _plot(st, fig, "breakdown", f"Net profit or loss by {name.lower()}", height=max(220, 30 * len(display) + 60))
        _table(st, data)


def _monthly_trade_calendar(st, trades, currency):
    """Show closed trades on their local close date with the report's net P&L rule."""
    local_rows = []
    for trade in trades:
        closed = local_time(trade["at"])
        if closed is not None:
            local_rows.append((closed, trade))

    month_key = "performance_calendar_month"
    current = st.session_state.get(month_key)
    if not isinstance(current, date):
        current = datetime.now(ZONE).date().replace(day=1)
    elif current.day != 1:
        current = current.replace(day=1)
    st.session_state[month_key] = current

    previous = (current.replace(day=1) - timedelta(days=1)).replace(day=1)
    following = (current.replace(day=monthrange(current.year, current.month)[1]) + timedelta(days=1)).replace(day=1)
    with st.container(key="trade_calendar_header", horizontal=True, horizontal_alignment="distribute",
                      vertical_alignment="center", gap="xsmall"):
        st.markdown("<h2>Trade Calendar</h2>", unsafe_allow_html=True, width="content")
        with st.container(horizontal=True, width="content", vertical_alignment="center", gap="xsmall"):
            st.button("‹", key="performance_calendar_previous", help="Previous month", width=34,
                      on_click=st.session_state.__setitem__, args=(month_key, previous))
            st.markdown(f"**{current:%B %Y}**", width="content")
            st.button("›", key="performance_calendar_next", help="Next month", width=34,
                      on_click=st.session_state.__setitem__, args=(month_key, following))

    month_rows = [(closed, row) for closed, row in local_rows
                  if closed.year == current.year and closed.month == current.month]
    summary = trade_summary([row for _, row in month_rows], trade_curve([row for _, row in month_rows]))
    _metric_grid(st, [
        ("Monthly net P/L", _amount(summary["Net P&L"], currency, signed=True),
         "Profit plus signed commission and swap."),
        ("Win rate", _percent(summary["Win rate %"]), "Profitable closed trades ÷ all closed trades."),
        ("Trade count", str(summary["Trades"]), "Closed trades in this month."),
        ("Profit factor", _factor(summary["Profit factor"]), "Total positive net P&L ÷ absolute negative net P&L."),
    ])

    by_day = {}
    for closed, row in month_rows:
        by_day.setdefault(closed.day, []).append((closed, row))
    offset, day_count = date(current.year, current.month, 1).weekday(), monthrange(current.year, current.month)[1]
    # Python weekdays start Monday; the calendar starts Sunday.
    offset = (offset + 1) % 7
    week_count = (offset + day_count + 6) // 7
    weekdays = "".join(f"<div class='fxcal-weekday'>{name}</div>" for name in
                       ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"))
    cells = []
    for index in range(week_count * 7):
        day = index - offset + 1
        if not 1 <= day <= day_count:
            cells.append("<div class='fxcal-day fxcal-empty' aria-hidden='true'></div>")
            continue
        cards = []
        for closed, row in sorted(by_day.get(day, []), key=lambda item: item[0]):
            net = float(row["net"] or 0)
            tone = "win" if net > 0 else "loss" if net < 0 else "flat"
            sign = "+" if net > 0 else "−" if net < 0 else ""
            outcome = "Profit" if net > 0 else "Loss" if net < 0 else "Breakeven"
            cards.append(
                f"<div class='fxcal-trade fxcal-{tone}' aria-label='{outcome}: {escape(str(row['symbol']))}, "
                f"{closed:%H:%M}, {sign}{abs(net):,.2f} {escape(currency or '')}'>"
                f"<strong>{escape(str(row['symbol']))}</strong><time>{closed:%H:%M}</time>"
                f"<b>{sign}{abs(net):,.2f}{(' ' + escape(currency)) if currency else ''}</b></div>"
            )
        cells.append(f"<div class='fxcal-day'><span class='fxcal-date'>{day}</span>{''.join(cards)}</div>")
    css = """
    <style>
    .fxcal-grid{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));border:1px solid var(--line);background:var(--panel);}
    .fxcal-weekday{padding:.55rem .25rem;text-align:center;font-weight:700;background:var(--header);border:1px solid var(--line);}
    .fxcal-day{min-height:7rem;padding:.35rem;border:1px solid var(--line);min-width:0;}
    .fxcal-empty{background:var(--bg);opacity:.55}.fxcal-date{display:block;font-weight:700;margin-bottom:.35rem;color:var(--ink);}
    .fxcal-trade{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:.1rem .3rem;padding:.28rem .35rem;margin:.2rem 0;
      border:1px solid var(--line);border-left-width:3px;font-size:.76rem;line-height:1.25;overflow-wrap:anywhere;}
    .fxcal-trade strong{min-width:0}.fxcal-trade time{grid-column:1;opacity:.85;font-variant-numeric:tabular-nums;}
    .fxcal-trade b{grid-column:2;grid-row:1 / span 2;text-align:right;align-self:center;font-variant-numeric:tabular-nums;}
    .fxcal-win{color:var(--mint);border-left-color:var(--mint);background:color-mix(in srgb,var(--mint) 10%,var(--card));}
    .fxcal-loss{color:var(--rose);border-left-color:var(--rose);background:color-mix(in srgb,var(--rose) 10%,var(--card));}
    .fxcal-flat{color:var(--ink);border-left-color:var(--muted);background:var(--card);}
    .fxcal-legend{display:flex;flex-wrap:wrap;gap:.6rem 1.2rem;padding:.65rem .1rem;color:var(--ink);font-size:.85rem;}
    .fxcal-legend span{display:inline-flex;align-items:center;gap:.4rem}.fxcal-swatch{width:.8rem;height:.8rem;border:2px solid currentColor;}
    .fxcal-swatch.win{color:var(--mint)}.fxcal-swatch.loss{color:var(--rose)}.fxcal-swatch.flat{color:var(--muted)}
    @media(max-width:700px){.fxcal-weekday{font-size:.68rem;padding:.4rem .05rem}.fxcal-day{min-height:5.2rem;padding:.18rem .12rem;}
      .fxcal-trade{display:block;padding:.2rem;font-size:.68rem}.fxcal-trade strong,.fxcal-trade time,.fxcal-trade b{display:block;text-align:left;}
      .fxcal-trade b{white-space:nowrap}.fxcal-date{font-size:.8rem;margin-bottom:.2rem}}
    </style>"""
    st.markdown(css + f"<div class='fxcal-grid'>{weekdays}{''.join(cells)}</div>"
                "<div class='fxcal-legend'><b>Legend:</b>"
                "<span><i class='fxcal-swatch win'></i>Profit (+)</span>"
                "<span><i class='fxcal-swatch loss'></i>Loss (−)</span>"
                "<span><i class='fxcal-swatch flat'></i>Breakeven (0)</span></div>", unsafe_allow_html=True)
    if not month_rows:
        st.caption("No closed trades in this month.")


def _breakdown_labels(rows, key, name):
    display = []
    for row in rows:
        value = row.pop(key)
        display.append({name: _label(value) if name in ("Strategy", "Session") else value, **row})
    return display


def _signals(st, analytics, filters, currency):
    st.caption("Approved BUY and SELL decisions by issuance date and session. Accuracy uses an hour of recorded M5 closes, starting at the last completed close at issuance. Flat and missing outcomes are excluded from directional accuracy.")
    signals = analytics.signals(filters)
    if not signals:
        st.info("No approved directional signals match these filters.")
        return
    summary = signal_summary(signals)
    _metric_grid(st, [
        ("Approved signals", str(summary["Signals"]), "Stored BUY and SELL decisions."),
        ("Directional accuracy", _percent(summary["Accuracy %"]), "Correct ÷ (correct + incorrect)."),
        ("Correct / incorrect", f'{summary["Correct"]} / {summary["Incorrect"]}', "Up for BUY and down for SELL count as correct."),
        ("Flat / unscored", f'{summary["Flat"]} / {summary["Unscored"]}', "Unscored signals lack a complete hour of recorded closed candles by the report cutoff."),
        ("Signals with a position", str(summary["Linked positions"]), "Distinct signals linked to a same-mode position with a recorded broker ticket by the report cutoff."),
    ])
    st.markdown("#### Signal outcomes by month")
    monthly = signal_breakdown(signals, "month")
    fig = go.Figure()
    for label, color in (("Correct", POSITIVE), ("Incorrect", NEGATIVE), ("Flat", ACCENT), ("Unscored", SECONDARY)):
        fig.add_bar(x=[row["month"] for row in monthly], y=[row[label] for row in monthly], name=label,
                    marker_color=color, hovertemplate="%{y} signals<extra>%{fullData.name}</extra>")
    fig.update_layout(barmode="stack")
    fig.update_xaxes(type="category")
    _plot(st, fig, "signals", "Actual recorded signal outcomes and unscored signal counts by month")
    dimensions = {"Instrument": "symbol", "Strategy": "strategy_name", "Session": "session", "Direction": "direction"}
    name = st.segmented_control("Signal breakdown", tuple(dimensions), default="Instrument",
                                key="performance_signal_breakdown") or "Instrument"
    key = dimensions[name]
    _table(st, _breakdown_labels(signal_breakdown(signals, key), key, name))


def _executions(st, analytics, filters, currency):
    st.caption("Recorded entry submissions by execution date. Retries count as separate submissions. Slippage is signed, with positive points indicating adverse execution.")
    executions = analytics.executions(filters)
    if not executions:
        st.info("No recorded broker entry submissions match these filters.")
        return
    rows = []
    for event in executions:
        quality = record(event["quality"])
        rows.append({
            "At (EAT)": local_time(event["at"]), "Instrument": event["symbol"], "Status": event["status"],
            "Broker code": event["retcode"], "Spread points": quality.get("spread_points"),
            "Slippage points": quality.get("adverse_slippage_points"),
            "Spread cost estimate": quality.get("spread_cost_estimate"),
            "Signed slippage cost": quality.get("adverse_slippage_cost"),
            "Order check ms": quality.get("preflight_ms"), "Send ms": quality.get("send_ms"),
            "Quote age (s)": quality.get("quote_age_seconds"), "Fill verified": quality.get("fill_verified"),
        })
    fills = [row for row in rows if row["Status"] in ("FILLED", "PARTIAL")]
    slip = [row["Slippage points"] for row in fills if row["Slippage points"] is not None]
    latency = [row["Send ms"] for row in rows if row["Send ms"] is not None]
    _metric_grid(st, [
        ("Entry submissions", str(len(rows)), "Includes rejected and uncertain recorded broker responses."),
        ("Recorded fill rate", _percent(len(fills) / len(rows) * 100), "Full and partial fills divided by recorded entry submissions."),
        ("Mean signed slippage", f"{mean(slip):+.2f} pts" if slip else EMPTY, f"{len(slip)} fills with signed-slippage telemetry."),
        ("Mean send latency", f"{mean(latency):.0f} ms" if latency else EMPTY, f"{len(latency)} submissions with timing data."),
    ])
    if slip:
        observed = [row for row in fills if row["Slippage points"] is not None]
        fig = go.Figure(go.Scatter(
            x=[row["At (EAT)"] for row in observed], y=[row["Slippage points"] for row in observed],
            text=[row["Instrument"] for row in observed], mode="markers", marker_color=ACCENT,
            hovertemplate="%{text}<br>%{x|%Y-%m-%d %H:%M EAT}<br>%{y:+.2f} pts<extra></extra>",
        ))
        fig.add_hline(y=0, line_color=SECONDARY)
        st.markdown("#### Fill slippage over time")
        _plot(st, fig, "slippage", "Signed slippage on recorded fills", money_axis="Points")
    st.markdown("#### Entry submissions")
    st.caption(f"Costs in {currency or 'account currency'}.")
    page_size = 100
    pages = (len(rows) + page_size - 1) // page_size
    page = (st.number_input("Page", min_value=1, max_value=pages, step=1, key="performance_execution_page")
            if pages > 1 else 1)
    end = len(rows) - (page - 1) * page_size
    _table(st, list(reversed(rows[max(0, end - page_size):end])))


def _management(st, analytics, filters, currency):
    st.caption("Closed positions by close date and entry session. Action results use broker-confirmed SL/TP changes and partial take-profits. Cohort results are descriptive.")
    trades = analytics.trades(filters)
    if not trades:
        st.info("No closed positions match these filters.")
        return
    cohorts, actions = management_breakdown(trades, analytics.management(filters))
    st.markdown("#### Closed-position outcomes")
    _table(st, cohorts)
    if not actions:
        st.info("No broker-confirmed SL/TP actions were recorded for these positions.")
        return
    st.markdown("#### Confirmed actions and outcomes")
    st.caption("Positions can appear under multiple actions. Protection counts verified stops moved to entry or better. Extensions count final closes beyond the prior target after a verified extension.")
    fig = go.Figure(go.Bar(
        x=[_label(row["Action"]) for row in actions], y=[row["Trades"] for row in actions],
        marker_color=ACCENT, name="Affected closed trades",
    ))
    _plot(st, fig, "management", "Closed positions with a broker-confirmed stop or target action")
    _table(st, [{**row, "Action": _label(row["Action"])} for row in actions])
