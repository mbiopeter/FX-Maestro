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
    version: str = "review-v1"


def review_trade(trade: dict, entry: dict | None, executions: list[dict], thesis_state: str | None) -> PostTradeReview:
    entry = entry or {}
    opening = next((row for row in executions if row["action_type"] == "OPEN_DEAL" and row["status"] == "FILLED"), None)
    quality = json.loads(opening["raw_json"] or "{}").get("execution_quality") if opening else None
    management = tuple(
        {"action": row["action_type"], "status": row["status"], "at": row["executed_at"],
         "reason": row["comment"], "evidence": json.loads(row["raw_json"] or "{}").get("evidence", {})}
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
    )
