"""Evidence-bound review of completed trades."""

import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PostTradeReview:
    trade_id: str
    symbol: str
    mode: str
    strategy: str
    direction: str
    closed_at: str
    outcome: str
    net_pnl: float
    realized_r: float | None
    exit_reason: str
    entry_thesis: str | None
    entry_regime: str | None
    entry_signal_score: float | None
    entry_evidence: tuple[str, ...]
    execution_quality: dict[str, Any] | None
    commission: float
    swap: float
    thesis_state: str | None
    management_actions: tuple[dict[str, Any], ...]
    notes: tuple[str, ...]
    version: str = "review-v2"
    experience: dict | None = None


def review_trade(trade: dict, entry: dict | None, executions: list[dict], thesis_state: str | None,
                 *, snapshot=None, events=()) -> PostTradeReview:
    entry = (snapshot or {}).get("entry", {}).get("entry_analysis") or entry or {}
    opening = next((row for row in executions if row["action_type"] == "OPEN_DEAL" and row["status"] == "FILLED"), None)
    quality = json.loads(opening["raw_json"] or "{}").get("execution_quality") if opening else None
    management = tuple(
        {"action": row["action_type"], "status": row["status"], "at": row["executed_at"],
         "stop": row.get("sl_price"), "target": row.get("tp_price"), "volume": row.get("filled_volume"),
         "reason": json.loads(row["raw_json"] or "{}").get("reason") or row["comment"], "evidence": json.loads(row["raw_json"] or "{}").get("evidence", {})}
        for row in executions if row["action_type"] in (
            "BREAKEVEN", "PARTIAL_TP", "REVERSAL", "TRAIL_STOP", "ADJUST_TARGET", "EXPAND_TARGET", "THESIS_EXIT", "TIME_EXIT"
        )
    )
    commission, swap = float(trade["commission"] or 0), float(trade["swap"] or 0)
    net = round(float(trade["profit"]) + commission + swap, 2)
    exit_reason = trade["close_reason"] or "Unavailable"
    notes = []
    if not entry:
        notes.append("No entry-time financial analysis was recorded.")
    if quality is None:
        notes.append("Entry transaction telemetry was unavailable.")
    if thesis_state is None:
        notes.append("No thesis transition was observed before closure.")
    if exit_reason.lower().startswith(("[sl", "sl", "stop loss")):
        notes.append("Broker stop condition closed the position. Net P&L determines gain, loss, or break-even.")
    elif exit_reason.lower().startswith(("[tp", "tp", "take profit")):
        notes.append("Broker target condition closed the position.")
    if any(row["action"] == "REVERSAL" and row["status"] == "FILLED" for row in management):
        notes.append("A confirmed reversal exit was recorded in the management audit.")
    return PostTradeReview(
        trade["trade_id"], trade["symbol"], trade["mode"], trade["strategy_name"], trade["direction"],
        trade["closed_at"], "WIN" if net > 0 else "LOSS" if net < 0 else "BREAK_EVEN", net, trade["r_multiple"],
        exit_reason, entry.get("narrative", {}).get("summary"), entry.get("regime", {}).get("primary"),
        entry.get("score"), tuple(entry.get("execution", {}).get("entry_evidence", ())),
        quality, commission, swap, thesis_state, management, tuple(notes),
        experience=experience_record(trade, entry, snapshot, events, quality, management, trade["r_multiple"], thesis_state),
    )


def experience_record(trade, analysis, snapshot, events, quality, actions, realized, thesis):
    """Audit observable facts separately from the sign of the outcome."""
    original = (snapshot or {}).get("entry", {})
    state = (snapshot or {}).get("state", {})
    metadata = json.loads(trade.get("metadata_json") or "{}")
    evidence = original.get("signal_evidence") or json.loads(trade.get("signal_json") or "{}")
    decision = evidence.get("decision_context", {})
    initial_sl = metadata.get("initial_sl", original.get("initial_sl"))
    initial_tp = metadata.get("initial_tp")
    if initial_tp is None and original.get("provenance") == "entry-time inputs":
        initial_tp = original.get("recorded_tp")
    price = trade.get("entry_price")
    side = 1 if trade["direction"] == "BUY" else -1
    risk = side * (price - initial_sl) if price and initial_sl else None
    high, low = state.get("highest_r"), state.get("lowest_r")
    setup = evidence.get("position_thesis") or {}
    findings = []

    def note(area, category, reason):
        findings.append(dict(area=area, category=category, reason=reason))

    if thesis == "INVALIDATED":
        note("Thesis", "Observed outcome", "Confirmed thesis invalidation")
        if setup.get("strategy") == "breakout_retest":
            note("Entry", "Potential mistake", "Breakout failed its recorded reclaim condition")
    elif high is not None and high >= 1:
        note("Thesis", "Successful decision", "Direction supported by at least 1R of observed progress")
    else:
        note("Thesis", "Insufficient evidence", "Direction unresolved by sampled quotes")
    if not risk or risk <= 0:
        note("Stop", "Insufficient evidence", "Original protective distance unavailable")
    elif setup.get("level") and side * (price - setup["level"]) > 0:
        covered = side * (setup["level"] - initial_sl) >= 0
        note("Stop", "Successful decision" if covered else "Potential mistake",
             "Stop covers thesis boundary" if covered else "Stop inside thesis boundary")
    else:
        note("Stop", "Insufficient evidence", "No comparable thesis boundary")
    if risk and risk > 0 and initial_tp and evidence.get("minimum_target_rr"):
        if side * (initial_tp - price) / risk < evidence["minimum_target_rr"] - 1e-6:
            note("Entry", "Potential mistake", "Filled reward to risk below recorded floor")
    if quality and (quality.get("adverse_slippage_points") or 0) > 0:
        note("Execution", "Execution problem", "Adverse fill slippage")
    if quality and (quality.get("decision_to_request_points") or 0) > 0:
        note("Entry", "Potential mistake", "Price advanced between decision and request")
    elif low is not None and low <= -.75 and high is not None and high < .25:
        note("Entry", "Potential mistake", "Deep adverse excursion with little favorable progress")
    else:
        note("Entry", "Insufficient evidence", "No validated alternative entry time")
    if any(a["status"] == "REJECTED" for a in actions):
        note("Management", "Execution problem", "Rejected management request")
    if high and high > 0 and realized is not None:
        if high >= 2 and realized < high * .5:
            note("Management", "Potential mistake", "Retained less than half of sampled move above 2R")
        elif realized >= .75 * high:
            note("Management", "Successful decision", "Retained at least 75% of sampled excursion")
    else:
        note("Management", "Insufficient evidence", "No comparable positive excursion")
    observed = [json.loads(e["evidence_json"]) for e in reversed(events)]
    runner = [e for e in observed if e.get("references", {}).get("runner_shadow", {}).get("active")]
    earlier = next((e for e in observed if e.get("management", {}).get("action") in
                    {"THESIS_EXIT", "REVERSAL", "TIME_EXIT"} and e.get("quote")), None)
    if earlier and risk and risk > 0 and trade.get("close_price"):
        delta = side * (earlier["quote"] - trade["close_price"]) / risk
    else:
        delta = None
    if delta is not None and delta > .25:
        note("Exit", "Potential mistake", "Earlier recorded exit quote exceeded final fill by over 0.25R")
    else:
        note("Exit", "Insufficient evidence", "Exit optimality cannot be inferred from peak price")
    if realized is not None and realized < 0 and quality and quality.get("fill_verified") and setup and not any(
            f["category"] in ("Potential mistake", "Execution problem") for f in findings):
        note("Outcome", "Market uncertainty", "Verified loss without observed process error")
    return dict(
        decision=decision, thesis=setup, entry_price=price, initial_sl=initial_sl, initial_tp=initial_tp,
        risk_amount=metadata.get("initial_risk", trade.get("open_risk_amount")), close_price=trade.get("close_price"),
        policy=decision.get("policy"), management_policy=metadata.get("management_policy"),
        supporting=analysis.get("supporting"), opposing=analysis.get("contradictory"),
        volatility=(analysis.get("regime") or {}).get("volatility"),
        fundamentals=(analysis.get("macro") or {}).get("outlook"),
        mfe_r=high, mae_r=low, capture=realized / high if high and high > 0 and realized is not None else None,
        excursion_band=next((r for r in (10, 8, 5, 3) if high is not None and high >= r), None),
        winner_band=next((r for r in (10, 8, 5, 3) if realized is not None and realized >= r), None),
        runner_observations=len(runner), earlier_exit_quote_delta_r=delta,
        findings=findings, event_count=len(events),
    )
