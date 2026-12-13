"""15-step automated MT5 order execution engine with DEMO/LIVE guardrails and duplicate prevention."""

from __future__ import annotations

import json
import os
import logging
import uuid
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta, timezone
from time import perf_counter
from typing import Callable

from fx_trading_platform.config.instruments import InstrumentDefinition
from fx_trading_platform.config.settings import AppSettings, TradingMode
from fx_trading_platform.database.repository import TradingRepository
from fx_trading_platform.financial_engineering.execution_quality import measure_execution
from fx_trading_platform.market_data.data_service import MarketDataService
from fx_trading_platform.mt5.client import MT5Client
from fx_trading_platform.mt5.symbol_mapper import MappedSymbol
from fx_trading_platform.risk_management.risk_manager import PortfolioRiskManager, RiskValidationResult
from fx_trading_platform.signals.entry_confirmation import excessive_drift, pullback_still_confirmed
from fx_trading_platform.signals.sl_tp_calculator import entry_reward_to_risk
from fx_trading_platform.signals.signal_engine import SignalDecision, UnifiedSignal

logger = logging.getLogger("fx_trading_platform.execution")

# MT5 Constants
TRADE_ACTION_DEAL = 1
ORDER_TYPE_BUY = 0
ORDER_TYPE_SELL = 1
ORDER_TIME_GTC = 0
TRADE_RETCODE_DONE = 10009
TRADE_RETCODE_DONE_PARTIAL = 10010


@dataclass(frozen=True)
class ExecutionOutcome:
    executed: bool
    trade_id: str | None
    ticket: int | None
    filled_volume: float
    executed_price: float | None
    retcode: int
    message: str


class OrderExecutor:
    """Executes risk-approved signals through MT5 with strict DEMO-by-default safety checks."""

    def __init__(
        self,
        settings: AppSettings,
        mt5_client: MT5Client,
        market_data: MarketDataService,
        risk_manager: PortfolioRiskManager,
        repository: TradingRepository,
        on_execution_screenshot: Callable[[UnifiedSignal, str | None, str], None] | None = None,
    ) -> None:
        self.settings = settings
        self._mt5 = mt5_client
        self._md = market_data
        self._risk = risk_manager
        self._repo = repository
        self._on_screenshot = on_execution_screenshot
        self.entry_allowed = lambda: True
        self.calendar_allowed = lambda mapped, at: True

    def _reserve(self, signal, trade_id, request):
        with self._repo.connection() as conn:
            return conn.execute(
                """INSERT OR IGNORE INTO entry_intents
                   (mode,opportunity,trade_id,signal_id,request_json,state)
                   VALUES (?,?,?,?,?,'SENDING')""",
                (signal.mode, signal.opportunity_key, trade_id, signal.signal_id, json.dumps(request)),
            ).rowcount == 1

    def _state(self, trade_id, state, result=None):
        with self._repo.connection() as conn:
            conn.execute(
                """UPDATE entry_intents SET state=?, broker_order=?, broker_deal=?, details=?
                   WHERE trade_id=?""",
                (state, result.order if result else None, result.deal if result else None,
                 result.comment if result else None, trade_id),
            )

    def reconcile_entry(self, account):
        """Only recover one uniquely tagged open fill with its original protection intact."""
        mode = TradingMode.for_account(account.is_real).value
        with self._repo.connection() as conn:
            intent = conn.execute(
                """SELECT * FROM entry_intents WHERE mode=? AND state IN
                   ('SENDING','UNCERTAIN','UNPROTECTED')""", (mode,),
            ).fetchone()
            if not intent:
                return
            trade_id = intent["trade_id"]
            recorded = conn.execute("SELECT ticket FROM trades WHERE trade_id=?", (trade_id,)).fetchone()
        req = json.loads(intent["request_json"])
        signal = self._repo.get_signal(intent["signal_id"])
        if not signal or signal["mode"] != mode or account.equity <= 0:
            return
        matches = [p for p in self._mt5.get_positions(symbol=req["symbol"], magic=req["magic"])
                   if p.comment == req["comment"] and p.type == req["type"]]
        if len(matches) != 1:
            return
        pos = matches[0]
        if (not 0 < pos.volume <= req["volume"] or pos.price_open <= 0
                or (pos.sl, pos.tp) != (req["sl"], req["tp"])
                or (recorded and recorded["ticket"] != pos.ticket)):
            return
        if not recorded:
            with self._repo.connection() as conn:
                if conn.execute("SELECT 1 FROM trades WHERE ticket=?", (pos.ticket,)).fetchone():
                    # A reconciliation pass already adopted this ticket. Never overwrite that history.
                    return
            spec = self._mt5.get_symbol_spec(pos.symbol)
            if not spec or not spec.is_valid():
                return
            risk = abs(pos.price_open - pos.sl) / spec.trade_tick_size * spec.trade_tick_value * pos.volume
            self._repo.insert_trade(dict(
                trade_id=trade_id, signal_id=intent["signal_id"], ticket=pos.ticket, magic_number=pos.magic,
                symbol=signal["symbol"], broker_symbol=pos.symbol, direction=pos.direction, volume=pos.volume,
                entry_price=pos.price_open, sl_price=pos.sl, tp_price=pos.tp, tp2_price=signal["tp2_price"],
                open_risk_amount=risk, open_risk_pct=100*risk/account.equity, mode=mode,
                opened_at=pos.time.strftime("%Y-%m-%dT%H:%M:%SZ"), strategy_name=signal["strategy_name"],
                metadata={"initial_sl": pos.sl, "initial_tp": pos.tp, "initial_risk": risk,
                          "opportunity_key": intent["opportunity"], "recovered": True},
            ))
        with self._repo.connection() as conn:
            conn.execute("UPDATE entry_intents SET state=? WHERE trade_id=?",
                         ("RECOVERED_PARTIAL" if pos.volume < req["volume"] else "RECOVERED", trade_id))

    def execute_signal(
        self,
        signal: UnifiedSignal,
        mapped: MappedSymbol,
        emergency_stop: bool = False,
        now_utc: datetime | None = None,
    ) -> ExecutionOutcome:
        """Run the full 15-step execution & verification pipeline."""
        if emergency_stop:
            return ExecutionOutcome(False, None, None, 0.0, None, -1, "Emergency stop is active; new entries halted")

        if signal.decision not in (SignalDecision.BUY, SignalDecision.SELL):
            return ExecutionOutcome(False, None, None, 0.0, None, -1, f"Non-actionable signal decision: {signal.decision.value}")

        # 1. Confirm MT5 connection & account safety
        if not self._mt5.ensure_connected():
            return ExecutionOutcome(False, None, None, 0.0, None, -1, "MT5 unavailable; halting new entries")

        account = self._mt5.get_account_info()
        if account is None:
            return ExecutionOutcome(False, None, None, 0.0, None, -1, "Unable to read MT5 account_info")

        account_mode = TradingMode.for_account(account.is_real)
        if account_mode != self.settings.trading_mode or account_mode != signal.mode:
            msg = f"SAFETY BLOCK: MT5 account type {account_mode.value} differs from the selected mode or signal ledger."
            self._repo.insert_risk_event("ACCOUNT_MODE_MISMATCH", "CRITICAL", msg, "BLOCK_ORDER", mapped.definition.canonical)
            logger.warning(msg)
            return ExecutionOutcome(False, None, None, 0.0, None, -100, msg)

        if account.is_real and os.getenv("FX_MAESTRO_LIVE_ACCOUNT") != f"{account.server}/{account.login}":
            return ExecutionOutcome(False, None, None, 0., None, -100, "LIVE account authorization required")
        if not account.trade_allowed:
            return ExecutionOutcome(False, None, None, 0.0, None, -1, "MT5 account trade_allowed is False")

        # 2-4. Confirm instrument availability, live tick & spread
        snapshot = self._md.get_live_snapshot(mapped, now_utc=now_utc)
        if snapshot is None or snapshot.is_stale or not snapshot.market_open:
            return ExecutionOutcome(False, None, None, 0.0, None, -1, "Stale market price or market closed")

        defn: InstrumentDefinition = mapped.definition
        if snapshot.spread_pips_or_points > defn.max_spread_pips_or_points:
            return ExecutionOutcome(
                False, None, None, 0.0, None, -1,
                f"Live spread {snapshot.spread_pips_or_points:.3f} exceeds max {defn.max_spread_pips_or_points:.3f}",
            )

        spec = snapshot.spec
        if (not spec.is_valid() or not 0 < snapshot.tick.bid <= snapshot.tick.ask
                or not account.equity > 0 or account.trade_mode not in (0, 2)
                or signal.direction != signal.decision.value or signal.broker_symbol != mapped.broker_symbol
                or signal.canonical_symbol != defn.canonical):
            return ExecutionOutcome(False, None, None, 0., None, -1, "Invalid account, symbol or quote")
        reclaim_level = signal.evidence.get("m5_pullback_reclaim_level")
        if reclaim_level is not None:
            confirmed_at = datetime.fromisoformat(signal.evidence["m5_pullback_confirmation_bar"])
            quote_time = max(snapshot.tick.time, now_utc or datetime.now(timezone.utc))
            if (quote_time >= confirmed_at + timedelta(minutes=10)
                    or not pullback_still_confirmed(signal.direction, snapshot.tick.bid, reclaim_level)):
                return ExecutionOutcome(False, None, None, 0.0, None, -1,
                                        "M5 reclaim expired or failed at the current bid")
        intended_entry = signal.entry_price
        live_entry = spec.normalize_price(snapshot.tick.ask if signal.direction == "BUY" else snapshot.tick.bid)
        deviation = 20
        if excessive_drift(signal, live_entry, spec.point, deviation):
            return ExecutionOutcome(False, None, None, 0., None, -1, "WAIT for a fresh entry after adverse price drift")
        if signal.sl_price is None or signal.tp1_price is None:
            return ExecutionOutcome(False, None, None, 0.0, None, -1, "Missing structural stop or target")
        sl_price = spec.normalize_price(signal.sl_price)
        side = 1 if signal.direction == "BUY" else -1
        quote = snapshot.tick.bid if side == 1 else snapshot.tick.ask
        minimum = max(self.settings.risk.min_risk_reward,
                      float((signal.evidence.get("gold_report") or {}).get("min_rr_required", 0)))
        tp_price = spec.normalize_price(signal.tp1_price)
        ratio = entry_reward_to_risk(side, live_entry, quote, sl_price, tp_price, spec)
        if ratio + 1e-6 < minimum:
            return ExecutionOutcome(False, None, None, 0.0, None, -1,
                                    "Structural bracket fails broker distance or minimum reward-to-risk at the current quote")
        signal = replace(signal, entry_price=live_entry, sl_price=sl_price, tp1_price=tp_price,
                         risk_reward=ratio)

        # 5-8. Position sizing, SL/TP validation, margin & portfolio exposure
        try:
            open_positions = self._mt5.get_positions()
        except ConnectionError as exc:
            return ExecutionOutcome(False, None, None, 0., None, -1, str(exc))
        if account.margin_mode in (0, 1) and any(
            p.symbol == mapped.broker_symbol and p.magic != self.settings.mt5.magic_number
            for p in open_positions
        ):
            return ExecutionOutcome(False, None, None, 0.0, None, -1, "Unrelated position on a netting account")
        risk_res: RiskValidationResult = self._risk.validate_trade(
            signal=signal,
            defn=defn,
            spec=snapshot.spec,
            account=account,
            open_positions=open_positions, broker=self._mt5,
            now_utc=now_utc,
        )
        if not risk_res.approved:
            return ExecutionOutcome(False, None, None, 0.0, None, -1, "; ".join(risk_res.reasons))

        # 9. Duplicate prevention
        dedup_key = signal.opportunity_key
        if (
            self._repo.has_filled_opportunity(
                dedup_key, signal.mode, self.settings.mt5.magic_number, defn.canonical
            )
        ):
            return ExecutionOutcome(False, None, None, 0.0, None, -1, "Duplicate execution prevented")

        # Pre-execution screenshot (linked to signal_id; trade row created upon verified execution)
        trade_id = f"trd-{defn.canonical}-{uuid.uuid4().hex[:10]}"
        if self._on_screenshot:
            try:
                self._on_screenshot(signal, None, "PRE_EXECUTION")
            except Exception as exc:
                logger.warning("Pre-execution screenshot failed: %s", exc)

        if spec.immediate_fill is None:
            return ExecutionOutcome(False, None, None, 0., None, -1, "No verified IOC or FOK policy")
        order_type = ORDER_TYPE_BUY if signal.direction == "BUY" else ORDER_TYPE_SELL
        request = {
            "action": TRADE_ACTION_DEAL,
            "symbol": mapped.broker_symbol,
            "volume": risk_res.volume,
            "type": order_type,
            "price": live_entry,
            "sl": sl_price,
            "tp": tp_price,
            "deviation": deviation,
            "magic": self.settings.mt5.magic_number,
            "comment": f"FXAI:{trade_id}",
            "type_time": ORDER_TIME_GTC,
            "type_filling": spec.immediate_fill,
        }

        # 10. order_check()
        before_check = perf_counter()
        ok_check, check_code, check_msg = self._mt5.order_check(
            request, min_projected_margin_level=self.settings.risk.min_margin_level_pct,
        )
        preflight_ms = (perf_counter() - before_check) * 1000

        def execution_quality(fill=None, volume=risk_res.volume, send_ms=None, verified=False):
            report = measure_execution(
                snapshot, buy=side == 1, desired_entry=intended_entry, request_price=live_entry, actual_fill=fill,
                stop=sl_price, volume=volume, preflight_ms=preflight_ms, send_ms=send_ms,
                deviation_points=request["deviation"], fill_verified=verified,
            )
            return asdict(report)

        if not ok_check:
            self._repo.insert_trade_execution(
                {
                    "trade_id": None,
                    "signal_id": signal.signal_id,
                    "action_type": "ORDER_CHECK",
                    "symbol": defn.canonical,
                    "direction": signal.direction,
                    "requested_volume": risk_res.volume,
                    "requested_price": live_entry,
                    "sl_price": sl_price,
                    "tp_price": tp_price,
                    "retcode": check_code,
                    "comment": check_msg,
                    "status": "CHECK_FAILED",
                    "raw": {**request, "execution_quality": execution_quality()},
                }
            )
            return ExecutionOutcome(False, None, None, 0.0, None, check_code, f"order_check failed ({check_code}): {check_msg}")

        if not self._reserve(signal, trade_id, request):
            return ExecutionOutcome(False, None, None, 0., None, -1, "Duplicate or unresolved entry intent")
        try:
            fresh = self._md.get_live_snapshot(mapped, now_utc=now_utc)
            positions = self._mt5.get_positions()
            current = self._mt5.get_account_info()
            if (not fresh or fresh.is_stale or not fresh.market_open or fresh.spec != spec
                    or (fresh.tick.ask, fresh.tick.bid) != (snapshot.tick.ask, snapshot.tick.bid)
                    or positions != open_positions or current != account or not self.entry_allowed()
                    or not self.calendar_allowed(mapped, now_utc or datetime.now(timezone.utc))
                    or self._mt5.get_symbol_spec(mapped.broker_symbol, defn.canonical) != spec):
                raise ConnectionError("Account, portfolio, controls or quote changed during preflight")
        except ConnectionError as exc:
            with self._repo.connection() as conn:
                conn.execute("DELETE FROM entry_intents WHERE trade_id=?", (trade_id,))
            return ExecutionOutcome(False, None, None, 0., None, -1, str(exc))

        # 11. order_send()
        before_send = perf_counter()
        try:
            result = self._mt5.order_send(request)
        except Exception as exc:
            self._state(trade_id, "UNCERTAIN")
            return ExecutionOutcome(False, None, None, 0., None, -1, f"Order status uncertain: {exc}")
        send_ms = (perf_counter() - before_send) * 1000
        exec_ok = result.retcode in (TRADE_RETCODE_DONE, TRADE_RETCODE_DONE_PARTIAL) and result.order > 0

        definitive_rejection = result.retcode in {10004, 10006, 10013, 10014, 10015, 10016, 10017,
                                                 10018, 10019, 10020, 10021, 10030}
        self._state(trade_id, "REJECTED" if definitive_rejection else "UNCERTAIN", result)
        # 12. Verify actual broker execution
        verified_pos = None
        if exec_ok:
            try:
                positions = self._mt5.get_positions(symbol=mapped.broker_symbol, magic=self.settings.mt5.magic_number)
            except ConnectionError:
                return ExecutionOutcome(False, None, None, 0., None, result.retcode, "Fill verification unavailable")
            tickets = {result.order}
            if result.deal and not any(p.ticket == result.order for p in positions):
                now = now_utc or datetime.now(timezone.utc)
                deals = self._mt5.get_history_deals(now - timedelta(minutes=5), now + timedelta(minutes=1))
                tickets.update(
                    d.position_id for d in deals
                    if d.ticket == result.deal and d.symbol == mapped.broker_symbol
                    and d.magic == self.settings.mt5.magic_number and d.entry == 0
                )
            verified_pos = next((p for p in positions if p.ticket in tickets and p.direction == signal.direction), None)

        slippage_pts = abs((result.price or live_entry) - live_entry) / snapshot.spec.point if result.price else 0.0

        if not exec_ok:
            self._repo.insert_trade_execution(
                {
                    "trade_id": None,
                    "signal_id": signal.signal_id,
                    "ticket": result.order or None,
                    "order_id": result.order,
                    "deal_id": result.deal,
                    "action_type": "OPEN_DEAL",
                    "symbol": defn.canonical,
                    "direction": signal.direction,
                    "requested_volume": risk_res.volume,
                    "filled_volume": result.volume,
                    "requested_price": live_entry,
                    "executed_price": result.price or live_entry,
                    "sl_price": sl_price,
                    "tp_price": tp_price,
                    "slippage_points": round(slippage_pts, 2),
                    "retcode": result.retcode,
                    "comment": result.comment,
                    "status": "REJECTED" if definitive_rejection else "UNCERTAIN",
                    "raw": {**result.raw, "execution_quality": execution_quality(send_ms=send_ms)},
                }
            )
            return ExecutionOutcome(
                False, None, None, 0.0, None, result.retcode,
                f"order_send {result.retcode}: {result.comment}",
            )

        # 13. Record trade in SQLite before execution audit row (satisfies FK)
        if (not verified_pos or verified_pos.volume <= 0 or verified_pos.price_open <= 0
                or verified_pos.volume > risk_res.volume + 1e-8
                or any(p.ticket == verified_pos.ticket for p in open_positions)):
            return ExecutionOutcome(False, None, None, 0., None, result.retcode,
                                    "Unverified fill, further entries locked pending reconciliation")
        actual_ticket = verified_pos.ticket
        actual_price = verified_pos.price_open
        actual_volume = verified_pos.volume
        protected = (verified_pos.sl, verified_pos.tp) == (sl_price, tp_price)
        if not protected:
            self._state(trade_id, "UNPROTECTED", result)
            self._repo.insert_risk_event(
                "FILL_BRACKET_MISMATCH", "CRITICAL", "Broker bracket differs from the requested structural levels",
                "BLOCK_NEW_ENTRIES", defn.canonical,
                {"ticket": actual_ticket, "requested_sl": sl_price, "requested_tp": tp_price,
                 "verified_sl": verified_pos.sl, "verified_tp": verified_pos.tp},
            )
            sl_price, tp_price = verified_pos.sl, verified_pos.tp

        risk_stop = sl_price or signal.sl_price
        actual_risk = abs(actual_price - risk_stop) / spec.trade_tick_size * spec.trade_tick_value * actual_volume
        self._repo.insert_trade(
            {
                "trade_id": trade_id,
                "signal_id": signal.signal_id,
                "ticket": actual_ticket,
                "magic_number": self.settings.mt5.magic_number,
                "symbol": defn.canonical,
                "broker_symbol": mapped.broker_symbol,
                "direction": signal.direction,
                "volume": actual_volume,
                "entry_price": actual_price,
                "sl_price": sl_price,
                "tp_price": tp_price,
                "tp2_price": signal.tp2_price,
                "open_risk_amount": actual_risk,
                "open_risk_pct": actual_risk / account.equity * 100,
                "status": "OPEN",
                "mode": signal.mode,
                "strategy_name": signal.strategy_name,
                "metadata": {
                    "score": signal.score, "structural_target_basis": signal.evidence.get("structural_target_basis"),
                    "initial_sl": risk_stop, "initial_tp": tp_price, "initial_volume": actual_volume, "initial_risk": actual_risk,
                    "management_policy": (
                        "legacy" if not self.settings.trade_management.adaptive_management_enabled else
                        "dynamic" if self.settings.trade_management.dynamic_management_enabled else "adaptive"
                    ),
                    "original_thesis": signal.evidence.get("position_thesis"),
                    "agreeing_strategies": signal.agreeing_strategies,
                    "opportunity_key": signal.opportunity_key,
                },
            }
        )

        self._repo.insert_trade_execution(
            {
                "trade_id": trade_id,
                "signal_id": signal.signal_id,
                "ticket": actual_ticket,
                "order_id": result.order,
                "deal_id": result.deal,
                "action_type": "OPEN_DEAL",
                "symbol": defn.canonical,
                "direction": signal.direction,
                "requested_volume": risk_res.volume,
                "filled_volume": actual_volume,
                "requested_price": live_entry,
                "executed_price": actual_price,
                "sl_price": sl_price,
                "tp_price": tp_price,
                "slippage_points": round(slippage_pts, 2),
                "retcode": result.retcode,
                "comment": result.comment,
                "status": "PARTIAL" if actual_volume < risk_res.volume else "FILLED",
                "raw": {**result.raw, "execution_quality": execution_quality(
                    actual_price if verified_pos or result.price else None, actual_volume, send_ms, verified_pos is not None,
                )},
            }
        )

        if protected:
            self._state(trade_id, "PARTIAL" if actual_volume < risk_res.volume else "FILLED", result)

        # 14. Post-execution screenshot
        if self._on_screenshot:
            try:
                self._on_screenshot(signal, trade_id, "POST_EXECUTION")
            except Exception as exc:
                logger.warning("Post-execution screenshot failed: %s", exc)

        logger.info(
            "Executed %s %s %.2f lots @ %.5f (ticket=%s, SL=%.5f, TP=%.5f)",
            defn.canonical, signal.direction, actual_volume, actual_price, actual_ticket, sl_price, tp_price,
        )
        return ExecutionOutcome(
            executed=True,
            trade_id=trade_id,
            ticket=actual_ticket,
            filled_volume=actual_volume,
            executed_price=actual_price,
            retcode=result.retcode,
            message=(f"Executed ticket {actual_ticket}" if protected else
                     f"CRITICAL ticket {actual_ticket} bracket mismatch, entries locked"),
        )
