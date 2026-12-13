"""Financial engineering panels rendered inside the existing terminal routes."""

import json
from dataclasses import asdict, replace
from datetime import datetime, timezone
from typing import Any

from fx_trading_platform.application.orchestrator import TradingOrchestrator
from fx_trading_platform.backtesting.backtest_engine import BacktestResult
from fx_trading_platform.financial_engineering.experience import EXECUTION_MODES, learn_setups, summarize_exit_lessons, policy_version
from fx_trading_platform.financial_engineering.reviews import review_patterns
from fx_trading_platform.strategies.additional import ADDITIONAL_STRATEGIES


def render_financial_section(st: Any, orch: TradingOrchestrator, page: str) -> None:
    panels = {
        "Intelligence": render_market_intelligence,
        "Performance": render_quantitative_research,
        "Positions": render_thesis_health,
        "Journal": render_post_trade_reviews,
    }
    panel = panels.get(page)
    if panel is not None:
        panel(st, orch)


def render_market_intelligence(st: Any, orch: TradingOrchestrator) -> None:
    st.markdown("### Financial engineering intelligence")
    mode = orch.settings.trading_mode.value
    if hasattr(orch, "calendar_service"):
        _render_account_health(st, orch, mode)
    reports = orch.repository.get_latest_financial_analyses(mode)
    reports.update({symbol: asdict(report) for symbol, report in orch.latest_financial_analyses.items()})
    if not reports:
        st.caption("Financial analysis appears after a market scan.")
        return
    symbol = st.selectbox("Analyzed instrument", sorted(reports), key="financial_intelligence_symbol")
    report = reports[symbol]
    regime, narrative, macro = (report[key] for key in ("regime", "narrative", "macro"))
    with st.container(border=True, gap="small"):
        columns = st.columns(4)
        for column, label, value in zip(
            columns, ("Regime", "Advisory recommendation", "SignalEngine decision", "Signal score"),
            (regime["primary"].title(), report["recommendation"], report["authoritative_decision"], f'{report["score"]:.1f}/100'),
        ):
            column.metric(label, value)
        st.caption(f'{mode} · Analyzed at {report["as_of"]} · {report["version"]}')
        st.write(report["reason"])
        st.caption("Signal score is heuristic. Research strategy selection · " + report.get("research_strategy", "Unavailable"))
        if report.get("execution_outcome"):
            st.caption(report["execution_outcome"])
        experience = report.get("experience")
        if experience:
            st.caption(f'Historical setup evidence · {experience["assessment"].title()} · '
                       f'{experience["trades"]} closed trades across {experience["decision_days"]} UTC days')
            _similar_cases(st, experience)
            if experience.get("supported_mean_daily_r") is not None:
                st.caption(f"Same-ledger mean R per active day · {experience['supported_mean_daily_r']:+.2f}")
            if experience.get("estimated_win_probability") is not None:
                st.caption(f'Calibrated estimate of positive net P&L · {experience["estimated_win_probability"]:.1%}')
    regime_tab, narrative_tab, macro_tab, scenarios_tab = st.tabs(
        ["Regime analysis", "Market narrative", "Macro research", "Scenarios"]
    )
    with regime_tab:
        st.write(f'{regime["direction"].title()} direction · {regime["volatility"].title()} volatility')
        for item in regime["evidence"]:
            st.caption(item)
        _evidence_columns(st, "Supporting evidence", report["supporting"], "Contradictory evidence", report["contradictory"])
        edges = report.get("strategy_edges", {})
        if edges:
            st.dataframe([{"Strategy": key, "Enabled": key in report.get("enabled_strategies", ()), "Trades": value["trades"],
                           "Net expectancy": f'{value["expectancy"]:+.2f}', "Win rate": f'{value["win_rate"]:.1%}'}
                          for key, value in edges.items()], hide_index=True, width="stretch")
        else:
            st.caption("No closed observations for this instrument and regime.")
    with narrative_tab:
        st.write(narrative["summary"])
        st.caption(narrative["continuation"])
        st.caption(narrative["reversal"])
        _evidence_columns(st, "Bullish evidence", narrative["bullish"], "Bearish evidence", narrative["bearish"])
    with macro_tab:
        st.write(macro["summary"])
        if macro["blackout"]:
            st.warning(macro["blackout"])
        for item in macro["gold_drivers"]:
            st.caption(item)
        if macro["observations"]:
            st.dataframe([{"Observation": item["title"], "Source": item["source"], "Available at": str(item["available_at"]),
                           "Topics": " · ".join(item["topics"]), "Actual": item["actual"], "Forecast": item["forecast"],
                           "Direction": item["direction"], "Credibility": item.get("source_credibility"),
                           "Freshness weight": item.get("freshness"),
                           "Surprise": " ".join(map(str, item.get("surprise") or ())) or "Unavailable"}
                          for item in macro["observations"]],
                         hide_index=True, width="stretch")
        if macro["missing_topics"]:
            st.caption("Topics without current observations · " + ", ".join(macro["missing_topics"]))
    with scenarios_tab:
        for scenario in report["scenarios"]:
            with st.container(border=True, gap="xsmall"):
                st.markdown(f'#### {scenario["role"].title()} · {scenario["bias"].title()}')
                st.caption(f'{scenario["state"].title()} · {scenario["confidence"].title()} evidence confidence')
                st.write(scenario["activation"])
                if scenario.get("range_bounds") is not None:
                    low, high = scenario["range_bounds"]
                    st.caption(f'Range {low:g}–{high:g} · Midpoint objective {scenario["objective"]:g}')
                elif scenario["objective"] is not None:
                    st.caption(f'Trigger {scenario["trigger"]:g} · Measured objective {scenario["objective"]:g}'
                               f' · Invalidation {scenario["invalidation"]:g}')


def _evidence_columns(st: Any, left_label: str, left_items, right_label: str, right_items) -> None:
    for column, title, items in zip(st.columns(2), (left_label, right_label), (left_items, right_items)):
        with column.container(border=True, gap="xsmall"):
            st.markdown(f"#### {title}")
            for item in items:
                st.caption(item)
            if not items:
                st.caption("No evidence recorded.")


def render_quantitative_research(st: Any, orch: TradingOrchestrator) -> None:
    with st.expander("Quantitative research and execution quality", expanded=False):
        research_tab, execution_tab, proposal_tab = st.tabs(["Historical edge", "Execution quality", "Controlled optimization"])
        mode = st.selectbox("Research ledger", ["DEMO", "LIVE", "BACKTEST"], key="financial_research_mode")
        now = datetime.now(timezone.utc)
        with research_tab:
            version = None
            if mode == "BACKTEST":
                cached = st.session_state.get("backtest_result")
                replay = cached[1] if cached and isinstance(cached[1], BacktestResult) else None
                if replay:
                    observations = replay.quantitative_observations()
                else:
                    stored_replay = orch.repository.get_latest_replay_research()
                    observations = stored_replay[1] if stored_replay else []
                    if stored_replay:
                        st.caption(f"Latest archived replay · {stored_replay[0]}")
            else:
                version = policy_version(orch.settings)
                st.caption(f"Current decision configuration · {version} · {mode} ledger")
                observations = orch.repository.get_quantitative_observations(mode, now, policy=version)
            analyst = orch.financial_director.quantitative
            cohorts = analyst.edge.cohorts(observations, now, mode)
            if cohorts:
                st.dataframe([{
                    "Group": dimension.title(), "Cohort": name, "Trades": edge.trades,
                    "Win rate": f"{edge.win_rate:.1%}",
                    "95% win interval": f"{edge.win_interval_95[0]:.1%}–{edge.win_interval_95[1]:.1%}",
                    "Approx. 95% expectancy interval": (
                        " to ".join(f"{value:+.2f}" for value in edge.expectancy_interval_95)
                        if edge.expectancy_interval_95 else "Insufficient dates"
                    ),
                    "Decision days": edge.decision_days, "Avg winner": edge.mean_winner,
                    "Avg loser": edge.mean_loser, "Total R": edge.total_r, "Mean capture": edge.mean_capture,
                    "Net expectancy": edge.expectancy, "Profit factor": edge.profit_factor,
                    "Realized drawdown": edge.max_realized_drawdown, "Mean R": edge.mean_r,
                    "Sharpe per trade": edge.sharpe_per_trade, "Sortino per trade": edge.sortino_per_trade,
                } for (dimension, name), edge in sorted(cohorts.items())], width="stretch", hide_index=True)
            else:
                st.caption("No closed trades with usable decision-time evidence for this ledger.")
            if mode in EXECUTION_MODES:
                _review_lessons(st, orch.repository, mode, now)
                with orch.repository.connection() as conn:
                    shadow = conn.execute(
                        """SELECT strategy,regime,origin,state,count(*) AS setups,avg(gross_r) AS mean_gross_r,
                                  avg(CASE WHEN gross_r IS NOT NULL THEN mfe END) AS mean_mfe,
                                  avg(CASE WHEN gross_r IS NOT NULL THEN mae END) AS mean_mae
                           FROM shadow_setups WHERE mode=? AND state!='EXECUTED'
                           GROUP BY strategy,regime,origin,state""", (mode,),
                    ).fetchall()
                    gates = conn.execute(
                        """SELECT d.observed_at, s.symbol,s.strategy,s.origin,s.state,d.reason,d.policy
                           FROM financial_shadow_decisions d JOIN shadow_setups s USING(mode,setup)
                           WHERE d.mode=? ORDER BY d.observed_at DESC LIMIT 100""", (mode,),
                    ).fetchall()
                if gates:
                    st.caption("Recent skipped decisions and recorded reasons. A later signal can still execute.")
                    st.dataframe([dict(row) for row in gates], hide_index=True)
                if shadow:
                    st.caption("Hypothetical missed setups · sampled quotes · gross R excludes fees, swap and slippage")
                    st.dataframe([dict(row) for row in shadow], hide_index=True)
            lessons = learn_setups(observations, now, mode)
            if lessons:
                st.dataframe([{
                    "Strategy": strategy, "Symbol": symbol, "Regime": regime,
                    "Experience": lesson.assessment, "Trades": lesson.trades,
                    "Decision days": lesson.decision_days, "Mean daily R": round(lesson.mean_daily_r, 3),
                } for (strategy, symbol, regime), lesson in sorted(lessons.items())], hide_index=True)
            if mode == "BACKTEST":
                exit_lessons = summarize_exit_lessons(orch.repository.latest_replay_thesis_comparisons())
                if exit_lessons:
                    st.caption("Exit lessons use the most recent archived replay per instrument.")
                    st.dataframe(exit_lessons, hide_index=True)
            st.caption("Calibration uses four chronological test windows and compares Brier error with the training win rate.")
            if st.button("Run walk-forward calibration", key="financial_calibration", disabled=not observations):
                model = analyst.calibrate(observations, now, mode)
                if model:
                    model = replace(model, policy_version=version)
                model_id = orch.repository.save_calibration(model) if model else None
                st.session_state["financial_calibration_result"] = (mode, model_id, model)
            saved = st.session_state.get("financial_calibration_result")
            if not saved or saved[0] != mode or (saved[2] and saved[2].policy_version != version):
                saved = None
                persisted = orch.repository.latest_calibration(mode, now, version)
                if persisted:
                    saved = (mode, *persisted)
            if saved and saved[0] == mode:
                _, model_id, model = saved
                if model is None:
                    st.info("There is insufficient chronological evidence for calibration.")
                else:
                    st.caption(f'Model {model_id[:12]} · {model.version} · {"Passed" if model.validated else "Failed"} Brier acceptance criteria')
                    st.dataframe([asdict(fold) for fold in model.folds], hide_index=True, width="stretch")
                    if model.brier_improvement_95 is not None:
                        lower, upper = model.brier_improvement_95
                        st.caption(f"95% daily-block bootstrap interval for Brier improvement · {lower:+.4f} to {upper:+.4f}")
                    if model.validated and model.score_range[0] < model.score_range[1]:
                        score = st.slider("Evaluate score within training range", model.score_range[0], model.score_range[1],
                                          key=f"financial_score_{model_id}")
                        probability = model.probability(score, now)
                        if probability is not None:
                            st.caption(f"Calibrated estimate of positive net P&L at this score · {probability:.1%}")
        with execution_tab:
            rows = []
            for execution in orch.repository.get_trade_executions(mode):
                quality = json.loads(execution["raw_json"] or "{}").get("execution_quality")
                if quality:
                    rows.append({
                        "At": execution["executed_at"], "Symbol": execution["symbol"], "Status": execution["status"],
                        "Spread points": quality["spread_points"], "Estimated spread cost": quality["spread_cost_estimate"],
                        "Signed slippage points": quality["adverse_slippage_points"], "Slippage cost": quality["adverse_slippage_cost"],
                        "Quote age (s)": quality["quote_age_seconds"], "Check (ms)": quality["preflight_ms"],
                        "Send (ms)": quality["send_ms"], "Position verified": quality["fill_verified"],
                    })
            if rows:
                st.dataframe(rows, hide_index=True, width="stretch")
            else:
                st.caption("Execution telemetry appears after broker order checks and sends.")
        with proposal_tab:
            _render_proposals(st, orch)


def _render_proposals(st: Any, orch: TradingOrchestrator) -> None:
    st.caption("Research compares the current configuration with a 2.5-point score increase or a two-bar lookback increase.")
    symbols = sorted(orch.symbol_mapper.mapped_symbols)
    if symbols:
        with st.form("financial_research_proposal"):
            symbol = st.selectbox("Research instrument", symbols)
            parameters = {None: "Standard signal score", **{
                cls.name: f"{cls.title} lookback" for cls in ADDITIONAL_STRATEGIES
                if orch.settings.signals.enabled_strategies.get(cls.name)
            }}
            strategy = st.selectbox("Research parameter", list(parameters), format_func=parameters.__getitem__)
            bars = st.number_input("M5 lookback bars", 500, 60000, 3500, 500)
            st.caption("The final 20% can be tested only once per instrument. Validation and test each need "
                       "30 active dates. Short samples cannot support promotion.")
            submit = st.form_submit_button("Research configuration proposal")
        if submit:
            try:
                orch.research_configuration(symbol, bars, strategy=strategy, background=True)
                st.info("Research queued. Refresh Performance for the recorded proposal.")
            except ValueError as exc:
                st.error(str(exc))
    proposals = orch.repository.get_configuration_proposals()
    if not proposals:
        st.caption("No research proposals have been recorded.")
        return
    indexed = {row["proposal_id"]: row for row in proposals}
    key = st.selectbox("Recorded proposals", tuple(indexed), key="financial_proposal_choice",
                       format_func=lambda item: f'{indexed[item]["symbol"]} · {indexed[item]["status"]} · {item[:8]}')
    proposal = indexed[key]
    st.write(proposal["reason"])
    previous = proposal["settings_before"]["signals"]["min_signal_score"]
    period = proposal.get("strategy_period_change")
    change = (f'{period["strategy"]} lookback {period["current"]} → {period["proposed"]} bars' if period
              else f'Standard score threshold {previous:g} → {proposal["proposed_minimum_score"]:g}')
    st.caption(f'{change} · {proposal["tested_from"]} to {proposal["tested_until"]}')
    st.dataframe([{"Window": row["window"], "Baseline trades": row["baseline"]["total_trades"],
                   "Candidate trades": row["candidate"]["total_trades"], "Baseline expectancy": row["baseline"]["expectancy"],
                   "Candidate expectancy": row["candidate"]["expectancy"],
                   "Baseline drawdown %": row["baseline"]["max_drawdown_pct"],
                   "Candidate drawdown %": row["candidate"]["max_drawdown_pct"],
                   "Paired dates": row.get("paired", {}).get("days"),
                   "95% daily P&L change interval": row.get("paired", {}).get("interval")} for row in proposal["evidence"]],
                 hide_index=True, width="stretch")
    if proposal["status"] == "PENDING":
        with st.form(f"approve_financial_{key}"):
            confirm = st.checkbox("I approve this change for the shared DEMO and LIVE signal configuration")
            apply = st.form_submit_button("Approve and apply proposal")
        if apply:
            try:
                orch.approve_research_proposal(key, confirmed=confirm)
            except ValueError as exc:
                st.error(str(exc))
            else:
                st.rerun()


def render_thesis_health(st: Any, orch: TradingOrchestrator) -> None:
    positions = orch.repository.get_open_theses(orch.settings.trading_mode.value)
    if not positions:
        return
    with st.expander("Open position thesis and management"):
        st.caption("Adaptive management enabled" if orch.settings.trade_management.adaptive_management_enabled
                   else "Existing management rules active · Adaptive actions disabled")
        st.dataframe([{"Ticket": p["ticket"], "Symbol": p["symbol"], "Direction": p["direction"],
                       "Thesis state": p["thesis_state"] or "Awaiting assessment"}
                      for p in positions], hide_index=True, width="stretch")
        indexed = {p["trade_id"]: p for p in positions}
        trade_id = st.selectbox("Inspect open position", tuple(indexed), key="position_intelligence_trade",
                                format_func=lambda key: f'{indexed[key]["symbol"]} · {indexed[key]["ticket"]}')
        position = orch.repository.get_position_intelligence(trade_id)
        if position is None:
            st.caption("Entry evidence and management assessment appear after the position is processed.")
            return
        entry, assessment = position["entry"], position["assessment"]
        entry_experience = entry.get("signal_evidence", {}).get("historical_learning")
        if entry_experience:
            _similar_cases(st, entry_experience)
            st.caption(f'Historical setup evidence at entry · {entry_experience["assessment"].title()} · '
                       f'{entry_experience["trades"]} comparable closed trades')
        thesis = assessment.get("thesis") or {}
        decision = assessment.get("management", {})
        shadow = assessment.get("references", {}).get("setup_thesis_shadow")
        if shadow:
            st.caption(
                f'Shadow thesis · {shadow["timeframe"]} at {shadow["level"]:g} · '
                f'current policy {shadow["baseline"]["action"]} · candidate {shadow["candidate"]["action"]}. '
                f'{shadow["expectation"]}. {shadow["candidate"]["reason"]}.'
            )
        summary = st.columns(3)
        summary[0].metric("Health", thesis.get("state", "Unavailable").title())
        summary[1].metric("Evidence confidence", f'{thesis["confidence"]}/100' if thesis else "—")
        summary[2].metric("Proposed action", decision.get("action", "Awaiting assessment").replace("_", " ").title())
        st.caption(f'Last observation · {position["observed_at"]}')
        if decision:
            st.write(decision["reason"])
            st.caption(f'Current result {decision["current_r"]:+.2f}R · SL {assessment["stop"]:g} · TP {assessment["target"]:g}')
        reference = assessment.get("references", {})
        runner = reference.get("runner_shadow")
        if runner:
            proposal = runner["proposal"]
            capture = runner["capture_pct"]
            label = "Active" if runner["active"] else "Inactive"
            st.markdown(f'**Runner research · {label} · {runner["condition"]}**')
            st.caption(f'Initial SL {entry["initial_sl"]:g} · Initial recorded TP {entry["recorded_tp"]:g} · '
                       f'Peak {runner["peak_r"]:.2f}R · Giveback {runner["giveback_r"]:.2f}R · '
                       f'Protected after negative swap {runner["protected_r"]:+.2f}R')
            if capture is not None:
                st.caption(f'Current price move retains {capture:.1f}% of observed peak before fees.')
            votes = ", ".join(v.replace("_", " ") for v in runner["evidence"]) or "no aligned signals"
            st.caption(f'Continuation {runner["strength"]}/100 · {runner["confirmations"]} confirming bars · {votes}')
            st.write(f'Shadow only · {proposal["action"]} · {proposal["reason"]}')
            if proposal["stop"] or proposal["target"]:
                st.caption(f'Proposed SL {proposal["stop"] or assessment["stop"]:g} · '
                           f'{runner.get("objective_type", "Existing")} TP {proposal["target"] or assessment["target"]:g}')
        if "protected_r" in reference:
            st.caption(f'Highest {reference["highest_r"]:+.2f}R | Lowest {reference["lowest_r"]:+.2f}R | '
                       f'Current stop {reference["protected_r"]:+.2f}R relative to entry')
            st.caption(f'{position["target_extensions"]} confirmed TP expansions | '
                       f'{position["stop_advancements"]} confirmed SL advancements')
            st.caption(f'Heikin-Ashi {reference.get("heikin_ashi", "Unavailable")} | '
                       f'Momentum {reference.get("momentum", "Unavailable")} | '
                       f'{reference["reversal_assessment"]} ({reference["reversal_confidence"]}/100)')
        for item in thesis.get("evidence", ()):
            st.caption(item.replace("_", " ").capitalize())
        if assessment.get("stagnating"):
            st.caption("No material progress on closed candles during the last hour.")

        entry_tab, market_tab, history_tab = st.tabs(["Original thesis", "Current market", "Management history"])
        with entry_tab:
            st.caption(entry["provenance"].capitalize())
            st.write(entry.get("entry_reason") or "Original signal reason unavailable.")
            st.caption(f'Entry {entry["entry_price"]:g} · Original stop {entry["initial_sl"]:g} · Recorded target {entry["recorded_tp"]:g}')
            if entry.get("thesis_level") is not None:
                st.caption(f'Original scenario boundary {entry["thesis_level"]:g}')
            _position_market_context(st, entry.get("entry_market"))
        with market_tab:
            _position_market_context(st, assessment.get("market"))
        with history_tab:
            events, orders = orch.repository.get_position_management_history(trade_id)
            if orders:
                rows = []
                for row in orders:
                    recorded = json.loads(row["request_json"])
                    request = recorded["request"]
                    broker = json.loads(row["broker_json"])
                    rows.append({
                        "Time": row["created_at"], "Action": row["action"], "Broker status": row["status"],
                        "Prior SL": recorded["sl_before"], "Requested SL": request.get("sl"),
                        "Prior TP": recorded["tp_before"], "Requested TP": request.get("tp"),
                        "Verified SL": broker.get("verified_sl"), "Verified TP": broker.get("verified_tp"),
                        "Confidence": recorded.get("confidence"),
                        "Close lots": request.get("volume"), "Remaining lots": broker.get("remaining_volume"),
                        "Reason": recorded["reason"], "Broker response": broker.get("comment"),
                    })
                if any(row["status"] in ("PENDING", "UNCERTAIN") for row in orders):
                    st.warning("A broker result is awaiting verification. Additional changes for this position are held.")
                st.dataframe(rows, hide_index=True, width="stretch")
            else:
                st.caption("No broker management requests recorded.")
            if events:
                st.dataframe([{
                    "Observed": event["observed_at"], "Health": event["state"], "Decision": event["action"],
                    "Explanation": json.loads(event["evidence_json"])["management"]["reason"],
                } for event in events], hide_index=True, width="stretch")


def _position_market_context(st: Any, market: dict | None) -> None:
    if not market:
        st.caption("Market context unavailable for this observation.")
        return
    if market.get("macro_summary"):
        st.write(market["macro_summary"])
    if market.get("calendar_blackout"):
        st.caption("High-impact calendar blackout active at this observation.")
    frames = market.get("timeframes", {})
    if frames:
        st.dataframe([{
            "Frame": tf, "Closed bar": row["closed_bar"], "Bias": row["bias"], "Structure": row["structure"],
            "Price action": row["price_action"], "RSI": row["rsi"], "MACD histogram": row["macd_histogram"],
            "ATR ratio": row["atr_ratio"], "Support": row["swing_low"], "Resistance": row["swing_high"],
            "Sell-side liquidity": row["sell_side_liquidity"], "Buy-side liquidity": row["buy_side_liquidity"],
            "Demand": str(row["demand"] or ""), "Supply": str(row["supply"] or ""),
        } for tf, row in frames.items()], hide_index=True, width="stretch")
    for headline in market.get("headlines", ()):
        st.caption(headline)


def render_post_trade_reviews(st: Any, orch: TradingOrchestrator) -> None:
    with st.expander("Post-trade reviews"):
        mode = st.selectbox("Review ledger", ["DEMO", "LIVE"], key="financial_review_mode")
        rows = orch.repository.get_trade_reviews(mode)
        if not rows:
            st.caption("Reviews appear when closed trades have been reconciled.")
            return
        keyed = {review["trade_id"]: review for review in rows}
        trade_id = st.selectbox("Reviewed trade", tuple(keyed), key="financial_review_trade",
                                format_func=lambda key: f'{keyed[key]["symbol"]} · {keyed[key]["closed_at"]} · {keyed[key]["outcome"]}')
        review = keyed[trade_id]
        st.write(f'{review["direction"]} via {review["strategy"].replace("_", " ")} · Net P&L {review["net_pnl"]:+.2f}'
                 f' · Exit {review["exit_reason"]}')
        if review["realized_r"] is not None:
            st.caption(f'Realized R {review["realized_r"]:+.2f} · Commission {review["commission"]:+.2f} · Swap {review["swap"]:+.2f}')
        intelligence = orch.repository.get_position_intelligence(trade_id)
        state = intelligence["state"] if intelligence else {}
        high, low = state.get("highest_r"), state.get("lowest_r")
        if high is not None and low is not None:
            st.caption(f"Observed MFE {high:+.2f}R · MAE {low:+.2f}R")
            if high > 0 and review["realized_r"] is not None:
                st.caption(f"Net realized R / sampled MFE · {review['realized_r']/high:.1%}")
        memory = review.get("experience")
        if memory:
            st.caption(f'Policy {memory.get("policy") or "unversioned"} · {memory.get("event_count", 0)} management events')
            st.dataframe(memory["findings"], hide_index=True, width="stretch")
            if memory.get("broker_deals"):
                st.caption("Reconciled broker fills, including partial exits")
                st.dataframe(memory["broker_deals"], hide_index=True, width="stretch",
                             column_order=["time", "ticket", "entry", "volume", "price", "profit", "commission", "swap"])
            earlier = memory.get("earlier_exit_quote_delta_r")
            if earlier is not None:
                st.caption(f'First proposed exit quote minus final fill in trade direction · {earlier:+.2f}R before costs')
        if review["entry_thesis"]:
            st.write(review["entry_thesis"])
        if review["thesis_state"]:
            st.caption(f'Last observed thesis state · {review["thesis_state"]}')
        for item in (*review["notes"], *review["entry_evidence"]):
            st.caption(item)
        if review["execution_quality"]:
            quality = review["execution_quality"]
            st.caption(f'Entry spread {quality["spread_points"]:g} points · Estimated spread cost {quality["spread_cost_estimate"]:.2f}')
        if review["management_actions"]:
            st.dataframe(review["management_actions"], hide_index=True, width="stretch",
                         column_order=["at", "action", "status", "stop", "target", "volume", "reason"])



def _render_account_health(st, orch, mode):
    st.caption(f"Weekly calendar · {orch.calendar_service.health(datetime.now(timezone.utc))}")
    with orch.repository.connection() as conn:
        guard = conn.execute("SELECT * FROM account_guard WHERE mode=?", (mode,)).fetchone()
        blocked = conn.execute(
            """SELECT state,opportunity FROM entry_intents WHERE mode=?
               AND state IN ('SENDING','UNCERTAIN','UNPROTECTED')""", (mode,),
        ).fetchone()
    if blocked:
        st.warning(f"Entries locked · {blocked['opportunity']} · {blocked['state']} · verify broker history")
    if guard:
        st.caption(f"Peak equity {guard['peak']:,.2f} · UTC baseline {guard['baseline']:,.2f} {guard['currency']}")
        if guard["daily_locked"] or guard["drawdown_locked"]:
            st.warning("Drawdown lock active" if guard["drawdown_locked"] else "Daily loss lock active")
    exposure = getattr(orch.risk_manager, "last_exposure", None)
    if exposure:
        st.caption("Last entry risk check · percentages of equity · signed legs exclude the proposed order")
        st.json(exposure)


def _similar_cases(st, experience):
    match = experience.get("similar")
    if not match:
        return
    st.caption(f'Entry policy {experience["policy_version"]} · Similar cases {match["status"]} · '
               f'{match["trades"]} trades across {match["days"]} UTC decision days')
    if match["days"]:
        interval = match["interval"]
        bounds = f'{interval[0]:+.2f} to {interval[1]:+.2f}' if interval else "insufficient dates"
        st.caption(f'Same strategy and regime · {match["scope"]} · Decayed daily R {match["weighted_daily_r"]:+.2f} · '
                   f'95% net expectancy interval {bounds} · {match["exceptional_moves"]} moves ≥3R')
        st.caption("Recent examples · " + ", ".join(filter(None, match["examples"])))
    if experience.get("defer"):
        st.write(f'Entry deferred under the existing caution rule below {experience["review_score"]:g} points.')
    st.caption("Broader matches and drift estimates are advisory.")


def _review_lessons(st, repo, mode, now):
    reviews = repo.get_trade_reviews(mode, limit=-1)
    if not reviews:
        return
    exits = repo.get_exit_observations(mode, now)
    lessons, actions, moves = review_patterns(reviews, exits)
    st.markdown("#### Lessons from closed positions")
    st.caption("All recorded versions in this ledger. These are descriptive associations. "
               "One trade can contribute to multiple rows. Sparse observations cannot justify policy changes.")
    if lessons:
        st.dataframe(lessons, hide_index=True, width="stretch")
    if actions:
        st.caption("Confirmed actions and shadow eligibility · each trade counted once per action")
        st.dataframe(actions, hide_index=True, width="stretch")
    if moves:
        st.caption("Exceptional moves · sampled MFE and net realized outcomes have separate bands at 3, 5, 8 and 10R.")
        st.dataframe(moves, hide_index=True, width="stretch")
    if exits:
        st.caption("Hypothetical post-exit holds · first observed barrier on sampled quotes for the final tranche. "
                   "Differences exclude incremental costs. Unseen intrabar touches are unknown.")
        st.dataframe(exits, column_order=["trade_id", "symbol", "strategy_name", "state", "samples",
                                         "actual_exit", "quote", "difference_r"], hide_index=True, width="stretch")
