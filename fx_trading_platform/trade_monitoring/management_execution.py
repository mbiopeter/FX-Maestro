"""Durable broker mutations for open positions, with positive confirmation before ledger success."""

import json
from datetime import datetime, timedelta
from math import isclose
from typing import Callable
from uuid import uuid4

from fx_trading_platform.config.settings import TradingMode
from fx_trading_platform.database.repository import TradingRepository
from fx_trading_platform.market_data.data_service import MarketSnapshot
from fx_trading_platform.mt5.client import MT5Client
from fx_trading_platform.mt5.models import PositionInfoData
from fx_trading_platform.risk_management.risk_manager import PortfolioRiskManager
from fx_trading_platform.trade_monitoring.management import ManagementDecision

MODIFICATIONS = frozenset({"BREAKEVEN", "TRAIL_STOP", "ADJUST_TARGET", "EXPAND_TARGET"})
FINAL_REJECTIONS = frozenset({10006, 10007, 10013, 10014, 10015, 10016, 10017, 10018, 10019, 10021,
                             10022, 10027, 10029, 10030, 10035, 10036, 10038})


def management_spread_ok(snapshot: MarketSnapshot, limit: float) -> bool:
    # Tick.spread_price clamps crossed quotes to zero. Verify both sides directly.
    bid, ask = snapshot.tick.bid, snapshot.tick.ask
    spread = snapshot.spread_pips_or_points
    return (0 < bid <= ask < float("inf") and 0 <= spread <= limit
            and (spread == 0) == (bid == ask))


def _equal(a: float, b: float) -> bool:
    return isclose(a, b, abs_tol=1e-8, rel_tol=0)


class ManagementExecutor:
    def __init__(
        self, mt5: MT5Client, repository: TradingRepository,
        can_manage: Callable[[], bool], order_mode: Callable[[], TradingMode],
    ) -> None:
        self.mt5 = mt5
        self.repo = repository
        self.can_manage = can_manage
        self.order_mode = order_mode

    def recover(self, trade: dict, position: PositionInfoData | None, now: datetime) -> str | None:
        pending = self.repo.pending_management_intent(trade["trade_id"])
        if pending is None:
            return None
        account = self.mt5.get_account_info()
        data = json.loads(pending["request_json"])
        if not account or [account.login, account.server] != data["account"]:
            return None
        broker = json.loads(pending["broker_json"])
        return self._confirm(trade, pending, position, now, broker)

    def submit(
        self, trade: dict, position: PositionInfoData, decision: ManagementDecision, bar: str, now: datetime,
        snapshot_at_send: Callable[[], MarketSnapshot | None], max_spread: float,
    ) -> str | None:
        if decision.action == "HOLD" or not self.can_manage():
            return None
        if self.repo.pending_management_intent(trade["trade_id"]) is not None:
            return None
        snapshot = snapshot_at_send()
        if snapshot is None or snapshot.is_stale or not snapshot.market_open or snapshot.broker_symbol != position.symbol:
            return None
        account = self.mt5.get_account_info()
        if not account or not account.trade_allowed or TradingMode.for_account(account.is_real) != self.order_mode():
            return None
        buy = position.direction == "BUY"
        quote = snapshot.tick.bid if buy else snapshot.tick.ask
        modifies = decision.action in MODIFICATIONS
        close_volume = (0.0 if modifies else decision.close_volume if decision.action == "PARTIAL_TP" else position.volume)
        block = PortfolioRiskManager.validate_management(
            direction=position.direction, quote=quote, current_stop=position.sl, current_target=position.tp,
            position_volume=position.volume, spec=snapshot.spec, proposed_stop=decision.stop,
            proposed_target=decision.target, close_volume=close_volume, emergency=not self.can_manage(),
            spread_ok=management_spread_ok(snapshot, max_spread),
            entry_price=position.price_open,
        )
        intent_id = uuid4().hex
        request = {"position": position.ticket, "symbol": position.symbol, "magic": position.magic}
        if modifies:
            request.update(action=6, sl=position.sl if decision.stop is None else decision.stop,
                           tp=position.tp if decision.target is None else decision.target)
        else:
            if snapshot.spec.immediate_fill is None:
                block = block or "No verified immediate filling policy"
            request.update(action=1, type=1 if buy else 0, volume=close_volume, deviation=20,
                           price=snapshot.spec.normalize_price(quote), comment=f"FXM:{intent_id[:20]}",
                           type_time=0, type_filling=snapshot.spec.immediate_fill)
        request_data = {
            "request": request, "quote": quote, "volume_before": position.volume,
            "sl_before": position.sl, "tp_before": position.tp, "reason": decision.reason,
            "evidence": decision.evidence.weights, "confidence": decision.evidence.confidence,
            "achieved_r": decision.current_r, "confirmation_bars": decision.confirmations, "bar": bar,
            "account": [account.login, account.server],
        }
        minute = now.replace(minute=now.minute // 5 * 5, second=0, microsecond=0).isoformat()
        intent = {
            "id": intent_id, "trade_id": trade["trade_id"], "opportunity": f"{decision.action}:{bar or minute}",
            "action": decision.action, "at": now.isoformat(), "request": request_data,
        }
        if not self.repo.reserve_management_intent(intent):
            return None
        pending = self.repo.pending_management_intent(trade["trade_id"])
        if pending is None or pending["intent_id"] != intent_id:
            return None
        if block:
            return self._reject(trade, pending, {"retcode": -1, "comment": block}, now)

        try:
            ok, code, reason = self.mt5.order_check(request)
            actual = self._same_position(position) if ok else None
            current_account = self.mt5.get_account_info() if actual else None
            fresh = snapshot_at_send() if current_account else None
        except Exception as exc:
            # No send was attempted.
            return self._reject(trade, pending, {"retcode": -1, "comment": str(exc)}, now)
        if not ok:
            return self._reject(trade, pending, {"retcode": code, "comment": reason}, now)
        if (not actual or not current_account or [current_account.login, current_account.server] != request_data["account"]
                or not current_account.trade_allowed or TradingMode.for_account(current_account.is_real) != self.order_mode()
                or not self.can_manage()):
            return self._reject(trade, pending, {"retcode": -1, "comment": "Position or emergency state changed"}, now)
        if not (_equal(actual.sl, position.sl) and _equal(actual.tp, position.tp) and _equal(actual.volume, position.volume)):
            return self._reject(trade, pending, {"retcode": -1, "comment": "Broker protection or volume changed before send"}, now)
        if fresh is None or fresh.is_stale or not fresh.market_open or fresh.broker_symbol != position.symbol:
            return self._reject(trade, pending, {"retcode": -1, "comment": "Executable quote is unavailable"}, now)
        fresh_quote = fresh.tick.bid if buy else fresh.tick.ask
        block = PortfolioRiskManager.validate_management(
            direction=position.direction, quote=fresh_quote, current_stop=position.sl, current_target=position.tp,
            position_volume=position.volume, spec=fresh.spec, proposed_stop=decision.stop,
            proposed_target=decision.target, close_volume=close_volume, emergency=not self.can_manage(),
            spread_ok=management_spread_ok(fresh, max_spread),
            entry_price=position.price_open,
        )
        if block or (not modifies and abs(fresh_quote - request["price"]) > request["deviation"] * fresh.spec.point):
            return self._reject(trade, pending, {"retcode": -1, "comment": block or "Quote moved beyond closing deviation"}, now)
        try:
            result = self.mt5.order_send(request)
        except Exception as exc:
            self.repo.finish_management_intent(intent_id, "UNCERTAIN", {"comment": str(exc), "retcode": -1})
            return None
        broker = {"retcode": result.retcode, "comment": result.comment, "deal": result.deal, "order": result.order}
        if result.retcode in FINAL_REJECTIONS:
            return self._reject(trade, pending, broker, now)
        # Write the broker correlation identifiers even if subsequent verification is interrupted.
        self.repo.finish_management_intent(intent_id, "UNCERTAIN", broker)
        try:
            current = self._broker_position(position)
        except ConnectionError:
            return None
        current_account = self.mt5.get_account_info()
        if not current_account or [current_account.login, current_account.server] != request_data["account"]:
            return None
        return self._confirm(trade, pending, current, now, broker)

    def _broker_position(self, position: PositionInfoData) -> PositionInfoData | None:
        return next((p for p in self.mt5.get_positions(symbol=position.symbol, magic=position.magic, require_available=True)
                     if p.ticket == position.ticket and p.direction == position.direction), None)

    def _same_position(self, position: PositionInfoData) -> PositionInfoData | None:
        current = self._broker_position(position)
        if current and all(_equal(getattr(current, key), getattr(position, key)) for key in ("sl", "tp", "volume", "price_open")):
            return current
        return None

    def _confirm(self, trade: dict, pending: dict, position: PositionInfoData | None, now: datetime, broker: dict) -> str | None:
        data = json.loads(pending["request_json"])
        request = data["request"]
        if pending["action"] in MODIFICATIONS:
            if position is None or not (_equal(position.sl, request["sl"]) and _equal(position.tp, request["tp"])):
                return None
            volume, price, partial = 0.0, None, False
            broker = {**broker, "verified_sl": position.sl, "verified_tp": position.tp,
                      "remaining_volume": position.volume}
        else:
            since = datetime.fromisoformat(pending["created_at"])
            deals = self.mt5.get_history_deals(since - timedelta(seconds=2), now + timedelta(seconds=2),
                                               position_id=request["position"])
            linked = {d.ticket: d for d in deals
                      if d.symbol == request["symbol"] and d.position_id == request["position"]
                      and d.entry in (1, 3) and d.type == request["type"] and d.volume > 0
                      and (d.ticket == broker.get("deal") or (
                          d.comment == request["comment"] and d.time >= since - timedelta(seconds=2)
                      ))}
            volume = sum(d.volume for d in linked.values())
            if not linked or volume > request["volume"] + 1e-8:
                return None
            remaining = position.volume if position else 0.0
            if remaining > data["volume_before"] - volume + 1e-8:
                return None
            price = sum(d.price * d.volume for d in linked.values()) / volume
            partial = volume < request["volume"] - 1e-8
            broker = {**broker, "verified_deal_ids": sorted(linked), "remaining_volume": remaining}
        status = "PARTIAL" if partial else "CONFIRMED"
        execution = self._execution(trade, pending, broker, now, "PARTIAL" if partial else "FILLED", volume, price)
        return pending["action"] if self.repo.finish_management_intent(pending["intent_id"], status, broker, execution) else None

    def _reject(self, trade: dict, pending: dict, broker: dict, now: datetime) -> None:
        execution = self._execution(trade, pending, broker, now, "REJECTED", 0.0, None)
        self.repo.finish_management_intent(pending["intent_id"], "REJECTED", broker, execution)

    @staticmethod
    def _execution(trade, pending, broker, now, status, volume, price):
        data = json.loads(pending["request_json"])
        request = data["request"]
        return {
            "trade_id": trade["trade_id"], "signal_id": trade.get("signal_id"), "ticket": request["position"],
            "order_id": broker.get("order"), "deal_id": broker.get("deal"),
            "action_type": pending["action"], "symbol": trade["symbol"], "direction": trade["direction"],
            "requested_price": data["quote"], "requested_volume": request.get("volume", 0.0),
            "filled_volume": volume, "executed_price": price, "sl_price": request.get("sl"), "tp_price": request.get("tp"),
            "retcode": broker.get("retcode", -1), "comment": broker.get("comment"), "status": status,
            "executed_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "raw": {**data, "intent_id": pending["intent_id"], "broker_confirmation": broker},
        }
