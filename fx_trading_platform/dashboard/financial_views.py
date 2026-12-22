"""Financial engineering panels rendered inside the existing terminal routes."""

from dataclasses import asdict, replace
from datetime import datetime, timezone
from typing import Any

from fx_trading_platform.dashboard.presentation import details, local_time, record, table, text, timestamp, metric_section
from fx_trading_platform.reporting import PerformanceAnalytics
from fx_trading_platform.application.orchestrator import TradingOrchestrator
from fx_trading_platform.financial_engineering.experience import EXECUTION_MODES, learn_setups, policy_version
from fx_trading_platform.financial_engineering.reviews import review_patterns


def render_financial_section(st: Any, orch: TradingOrchestrator, page: str) -> None:
    panels = {
        "Intelligence": render_market_intelligence,
        "Positions": render_thesis_health,
        "Journal": render_post_trade_reviews,
    }
    panel = panels.get(page)
    if panel is not None:
        panel(st, orch)
    if page == "Intelligence":
        render_quantitative_research(st, orch)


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
        st.markdown("#### Market assessment")
        columns = st.columns(4)
        for column, label, value in zip(
            columns, ("Regime", "Advisory recommendation", "Signal decision", "Signal score"),
            (regime["primary"].title(), report["recommendation"], report["authoritative_decision"], f'{report["score"]:.1f}/100'),
        ):
            column.metric(label, value)
        st.caption(f'{mode} · Analyzed at {timestamp(report["as_of"])} · {report["version"]}')
        st.write(text(report["reason"]))
        st.caption("Signal score is heuristic. Research strategy selection · " + text(report.get("research_strategy", "Unavailable")))
        if report.get("execution_outcome"):
            st.caption(text(report["execution_outcome"]))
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
            st.caption(text(item))
        _evidence_columns(st, "Supporting evidence", report["supporting"], "Contradictory evidence", report["contradictory"])
        edges = report.get("strategy_edges", {})
        if edges:
            table(st, [{"Strategy": key, "Enabled": key in report.get("enabled_strategies", ()), "Trades": value["trades"],
                           "Net expectancy": f'{value["expectancy"]:+.2f}', "Win rate": f'{value["win_rate"]:.1%}'}
                          for key, value in edges.items()], hide_index=True, width="stretch")
        else:
            st.caption("No closed observations for this instrument and regime.")
    with narrative_tab:
        st.write(text(narrative["summary"]))
        st.caption(text(narrative["continuation"]))
        st.caption(text(narrative["reversal"]))
        _evidence_columns(st, "Bullish evidence", narrative["bullish"], "Bearish evidence", narrative["bearish"])
    with macro_tab:
        st.write(text(macro["summary"]))
        if macro["blackout"]:
            st.warning(text(macro["blackout"]))
        for item in macro["gold_drivers"]:
            st.caption(text(item))
        if macro["observations"]:
            table(st, [{"Observation": item["title"], "Source": item["source"], "Available at": str(item["available_at"]),
                           "Topics": " · ".join(item["topics"]), "Actual": item["actual"], "Forecast": item["forecast"],
                           "Direction": item["direction"], "Credibility": item.get("source_credibility"),
                           "Freshness weight": item.get("freshness"),
                           "Surprise": item.get("surprise") or "Unavailable"}
                          for item in macro["observations"]],
                         hide_index=True, width="stretch")
        if macro["missing_topics"]:
            st.caption("Topics without current observations · " + ", ".join(macro["missing_topics"]))
    with scenarios_tab:
        for scenario in report["scenarios"]:
            with st.container(border=True, gap="xsmall"):
                st.markdown(f'#### {scenario["role"].title()} · {scenario["bias"].title()}')
                st.caption(f'{scenario["state"].title()} · {scenario["confidence"].title()} evidence confidence')
                st.write(text(scenario["activation"]))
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
                st.caption(text(item))
            if not items:
                st.caption("No evidence recorded.")


def render_quantitative_research(st: Any, orch: TradingOrchestrator) -> None:
    archive = st.expander("Historical learning and calibration", key="financial_learning", on_change="rerun")
    if not archive.open:
        return
    with archive:
        mode = st.selectbox("Learning ledger", ["DEMO", "LIVE"], key="financial_research_mode")
        now = datetime.now(timezone.utc)
        version = policy_version(orch.settings)
        st.caption(f"Current decision configuration · {version} · {mode} ledger")
        observations = orch.repository.get_quantitative_observations(mode, now, policy=version)
        analyst = orch.financial_director.quantitative
        cohorts = analyst.edge.cohorts(observations, now, mode)
        if cohorts:
            table(st, [{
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
                table(st, [dict(row) for row in gates], hide_index=True)
            if shadow:
                st.caption("Hypothetical missed setups · sampled quotes · gross R excludes fees, swap and slippage")
                table(st, [dict(row) for row in shadow], hide_index=True)
        lessons = learn_setups(observations, now, mode)
        if lessons:
            table(st, [{
                "Strategy": strategy, "Symbol": symbol, "Regime": regime,
                "Experience": lesson.assessment, "Trades": lesson.trades,
                "Decision days": lesson.decision_days, "Mean daily R": round(lesson.mean_daily_r, 3),
            } for (strategy, symbol, regime), lesson in sorted(lessons.items())], hide_index=True)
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
                table(st, [asdict(fold) for fold in model.folds], hide_index=True, width="stretch")
                if model.brier_improvement_95 is not None:
                    lower, upper = model.brier_improvement_95
                    st.caption(f"95% daily-block bootstrap interval for Brier improvement · {lower:+.4f} to {upper:+.4f}")
                if model.validated and model.score_range[0] < model.score_range[1]:
                    score = st.slider("Evaluate score within training range", model.score_range[0], model.score_range[1],
                                      key=f"financial_score_{model_id}")
                    probability = model.probability(score, now)
                    if probability is not None:
                        st.caption(f"Calibrated estimate of positive net P&L at this score · {probability:.1%}")


def render_thesis_health(st: Any, orch: TradingOrchestrator) -> None:
    positions = orch.repository.get_open_theses(orch.settings.trading_mode.value)
    if not positions:
        return
    with st.expander("Open position thesis and management"):
        st.caption("Adaptive management enabled" if orch.settings.trade_management.adaptive_management_enabled
                   else "Existing management rules active · Adaptive actions disabled")
        table(st, [{"Ticket": p["ticket"], "Symbol": p["symbol"], "Direction": p["direction"],
                       "Last recorded thesis": p["thesis_state"] or "Awaiting assessment"}
                      for p in positions], hide_index=True, width="stretch")
        indexed = {p["trade_id"]: p for p in positions}
        trade_id = st.selectbox("Inspect open position", tuple(indexed), key="position_intelligence_trade",
                                format_func=lambda key: f'{indexed[key]["symbol"]} · {indexed[key]["ticket"]}')
        position = orch.repository.get_position_intelligence(trade_id)
        if position is None:
            st.caption("Entry evidence and management assessment appear after the position is processed.")
            return
        entry = record(position.get("entry"))
        assessment = dict(record(position.get("assessment")))
        # Keep the offset for elapsed-time checks while displaying terminal-local time.
        observed = local_time(position.get("observed_at"))
        position = {**position, "observed_at": observed.isoformat(sep=" ") if observed else "Unavailable"}
        if assessment.get("quote_at"):
            assessment["quote_at"] = timestamp(assessment["quote_at"])
        entry_experience = record(entry.get("signal_evidence")).get("historical_learning")
        if entry_experience:
            _similar_cases(st, entry_experience)
            st.caption(f'Historical setup evidence at entry · {entry_experience["assessment"].title()} · '
                       f'{entry_experience["trades"]} comparable closed trades')
        thesis = record(assessment.get("thesis"))
        decision = record(assessment.get("management"))
        shadow = record(assessment.get("references")).get("setup_thesis_shadow")
        if shadow:
            st.caption(
                f'Shadow thesis · {shadow["timeframe"]} at {shadow["level"]:g} · '
                f'current policy {text(shadow["baseline"]["action"])} · candidate {text(shadow["candidate"]["action"])}. '
                f'{text(shadow["expectation"])}. {text(shadow["candidate"]["reason"])}.'
            )
        metric_section(st, "Position assessment", [
            ("Health", thesis.get("state", "Unavailable").title()),
            ("Evidence confidence", f'{thesis["confidence"]}/100' if thesis.get("confidence") is not None else "—"),
            ("Proposed action", decision.get("action", "Awaiting assessment").replace("_", " ").title()),
        ])
        if decision and observed:
            observed_at = datetime.fromisoformat(position["observed_at"])
            age = max(0, int((datetime.now(timezone.utc) - observed_at).total_seconds()))
            if age > 2 * orch.settings.trade_management.position_poll_seconds:
                st.warning("Position assessment is stale.")
            quote_at = assessment.get("quote_at")
            observation = f'Last observation · {position["observed_at"]}'
            st.caption(f'{observation} · Broker quote · {quote_at}' if quote_at else observation)
            st.write(text(decision.get("reason")))
            st.markdown(details({"Current R": text(decision.get("current_r"), "current_r"),
                                 "Stop loss": assessment.get("stop"), "Target": assessment.get("target")}),
                        unsafe_allow_html=True)
        else:
            st.caption("Awaiting the first live assessment.")
        reference = record(assessment.get("references"))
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
            st.write(f'Shadow only · {text(proposal["action"])} · {text(proposal["reason"])}')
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
        if thesis:
            st.markdown(details({"Thesis assessment": {
                "Structural invalidation" if key == "level" else key: value for key, value in thesis.items()
            }}), unsafe_allow_html=True)
        if decision:
            with st.expander("Management decision and protection"):
                st.markdown(details(decision), unsafe_allow_html=True)
        if assessment.get("stagnating"):
            st.caption("No material progress on closed candles during the last hour.")

        entry_tab, market_tab, history_tab = st.tabs(["Original thesis", "Current market", "Management history"])
        with entry_tab:
            st.caption(text(entry.get("provenance", "Entry source unavailable")))
            with st.container(border=True, gap="xsmall"):
                st.markdown("#### Entry justification")
                st.write(text(entry.get("entry_reason") or "Original signal reason unavailable."))
            st.markdown(details({"Entry": entry.get("entry_price"), "Original stop": entry.get("initial_sl"),
                                 "Recorded target": entry.get("recorded_tp")}), unsafe_allow_html=True)
            if entry.get("thesis_level") is not None:
                st.caption(f'Original scenario boundary {entry["thesis_level"]:g}')
            evidence = record(entry.get("signal_evidence"))
            if evidence:
                with st.expander("Entry evidence and invalidation"):
                    st.markdown(details(evidence), unsafe_allow_html=True)
            analysis = record(entry.get("entry_analysis"))
            if analysis:
                _evidence_columns(st, "Supporting evidence", analysis.get("supporting") or (),
                                  "Contradictory evidence", analysis.get("contradictory") or ())
            st.markdown("#### Market structure at entry")
            _position_market_context(st, entry.get("entry_market"))
        with market_tab:
            st.markdown("#### Latest market structure")
            _position_market_context(st, assessment.get("market"))
        with history_tab:
            events, orders = orch.repository.get_position_management_history(trade_id)
            if orders:
                rows = []
                for row in orders:
                    recorded = record(row["request_json"])
                    request = record(recorded.get("request"))
                    broker = record(row["broker_json"])
                    rows.append({
                        "Time": row["created_at"], "Action": row["action"], "Broker status": row["status"],
                        "Prior SL": recorded.get("sl_before"), "Requested SL": request.get("sl"),
                        "Prior TP": recorded.get("tp_before"), "Requested TP": request.get("tp"),
                        "Verified SL": broker.get("verified_sl"), "Verified TP": broker.get("verified_tp"),
                        "Confidence": recorded.get("confidence"),
                        "Close lots": request.get("volume"), "Remaining lots": broker.get("remaining_volume"),
                        "Reason": recorded.get("reason"), "Broker response": broker.get("comment"),
                    })
                if any(row["status"] in ("PENDING", "UNCERTAIN") for row in orders):
                    st.warning("A broker result is awaiting verification. Additional changes for this position are held.")
                table(st, rows, hide_index=True, width="stretch")
            else:
                st.caption("No broker management requests recorded.")
            if events:
                table(st, [{
                    "Observed": event["observed_at"], "Health": event["state"], "Decision": event["action"],
                    "Explanation": record(record(event["evidence_json"]).get("management")).get("reason", "Unavailable"),
                } for event in events], hide_index=True, width="stretch")


def _position_market_context(st: Any, market: dict | None) -> None:
    if not market:
        st.caption("Market context unavailable for this observation.")
        return
    if market.get("macro_summary"):
        st.write(text(market["macro_summary"]))
    if market.get("calendar_blackout"):
        st.caption("High-impact calendar blackout active at this observation.")
    context = {key: value for key, value in market.items()
               if key not in ("timeframes", "macro_summary", "calendar_blackout", "headlines")}
    if context:
        st.markdown(details(context), unsafe_allow_html=True)
    frames = market.get("timeframes", {})
    if frames:
        columns = {"closed_bar": "Closed bar", "bias": "Bias", "structure": "Structure",
                   "price_action": "Price action", "rsi": "RSI", "macd_histogram": "MACD histogram",
                   "atr": "ATR", "atr_ratio": "ATR ratio", "swing_low": "Support", "swing_high": "Resistance",
                   "sell_side_liquidity": "Sell-side liquidity", "buy_side_liquidity": "Buy-side liquidity",
                   "demand": "Demand", "supply": "Supply", "sweep": "Liquidity sweep"}
        table(st, [{"Frame": tf, **{name: row.get(key) for key, name in columns.items()}}
                   for tf, row in frames.items()], hide_index=True)
    for headline in market.get("headlines", ()):
        st.caption(text(headline))


def render_post_trade_reviews(st: Any, orch: TradingOrchestrator) -> None:
    with st.expander("Post-trade reviews"):
        mode = st.selectbox("Review ledger", ["DEMO", "LIVE"], key="financial_review_mode")
        rows = orch.repository.get_trade_reviews(mode)
        if not rows:
            st.caption("Reviews appear when closed trades have been reconciled.")
            return
        keyed = {review["trade_id"]: review for review in rows}
        trade_id = st.selectbox("Reviewed trade", tuple(keyed), key="financial_review_trade",
                                format_func=lambda key: f'{keyed[key]["symbol"]} · {timestamp(keyed[key]["closed_at"])} · {keyed[key]["outcome"]}')
        review = keyed[trade_id]
        currency = PerformanceAnalytics(orch.repository).currency(mode)
        if currency:
            st.caption(f"Amounts in {currency}")
        st.write(f'{review["direction"]} via {text(review["strategy"])} · Net P&L {review["net_pnl"]:+.2f}'
                 f' · Exit {text(review["exit_reason"])}')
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
            table(st, memory["findings"], hide_index=True, width="stretch")
            if memory.get("broker_deals"):
                st.caption("Reconciled broker fills, including partial exits")
                table(st, memory["broker_deals"], hide_index=True, width="stretch",
                             column_order=["time", "ticket", "entry", "volume", "price", "profit", "commission", "swap"])
            earlier = memory.get("earlier_exit_quote_delta_r")
            if earlier is not None:
                st.caption(f'First proposed exit quote minus final fill in trade direction · {earlier:+.2f}R before costs')
        if review["entry_thesis"]:
            st.write(text(review["entry_thesis"]))
        if review["thesis_state"]:
            st.caption(f'Last observed thesis state · {text(review["thesis_state"])}')
        for item in (*review["notes"], *review["entry_evidence"]):
            st.caption(text(item))
        if review["execution_quality"]:
            quality = review["execution_quality"]
            st.markdown(details({"Entry spread (points)": quality.get("spread_points"),
                                 "Estimated spread cost": quality.get("spread_cost_estimate")}),
                        unsafe_allow_html=True)
        if review["management_actions"]:
            table(st, review["management_actions"], hide_index=True, width="stretch",
                         column_order=["at", "action", "status", "stop", "target", "volume", "reason", "evidence"])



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
        currency = guard["currency"] if guard else None
        if currency:
            st.caption(f"Margin amounts in {currency}")
        st.markdown(details(exposure), unsafe_allow_html=True)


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
        table(st, lessons, hide_index=True, width="stretch")
    if actions:
        st.caption("Confirmed actions and shadow eligibility · each trade counted once per action")
        table(st, actions, hide_index=True, width="stretch")
    if moves:
        st.caption("Exceptional moves · sampled MFE and net realized outcomes have separate bands at 3, 5, 8 and 10R.")
        table(st, moves, hide_index=True, width="stretch")
    if exits:
        st.caption("Hypothetical post-exit holds · first observed barrier on sampled quotes for the final tranche. "
                   "Differences exclude incremental costs. Unseen intrabar touches are unknown.")
        table(st, exits, column_order=["trade_id", "symbol", "strategy_name", "state", "samples",
                                         "actual_exit", "quote", "difference_r"], hide_index=True, width="stretch")
