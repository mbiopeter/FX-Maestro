"""15-step automated MT5 order execution engine with DEMO/LIVE guardrails and duplicate prevention."""

from __future__ import annotations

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
from fx_trading_platform.signals.sl_tp_calculator import graded_target, target_price
from fx_trading_platform.signals.signal_engine import SignalDecision, UnifiedSignal

logger = logging.getLogger("fx_trading_platform.execution")

# MT5 Constants
TRADE_ACTION_DEAL = 1
ORDER_TYPE_BUY = 0
ORDER_TYPE_SELL = 1
ORDER_TIME_GTC = 0
ORDER_FILLING_IOC = 1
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
        self._recent_signal_keys: set[str] = set()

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

        # CRITICAL SAFETY GUARD: Never send real-money orders unless BOTH settings & explicit token confirm LIVE
        if account.is_real:
            if self.settings.trading_mode != TradingMode.LIVE or not self.settings.is_live_explicitly_confirmed():
                msg = (
                    "SAFETY BLOCK: Connected MT5 account is REAL/LIVE, while bot is in DEMO mode "
                    "or lacks explicit LIVE_TRADING_CONFIRMATION='I_CONFIRM_LIVE_TRADING'."
                )
                self._repo.insert_risk_event("LIVE_EXECUTION_BLOCKED", "CRITICAL", msg, "BLOCK_ORDER", mapped.definition.canonical)
                logger.warning(msg)
                return ExecutionOutcome(False, None, None, 0.0, None, -100, msg)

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
        intended_entry = signal.entry_price
        live_entry = spec.normalize_price(snapshot.tick.ask if signal.direction == "BUY" else snapshot.tick.bid)
        if signal.sl_price is None:
            return ExecutionOutcome(False, None, None, 0.0, None, -1, "Missing stop-loss")
        sl_price = spec.normalize_price(signal.sl_price)
        side = 1 if signal.direction == "BUY" else -1
        quote = snapshot.tick.bid if side == 1 else snapshot.tick.ask
        if sl_price <= 0 or side * (quote - sl_price) <= spec.min_stop_distance():
            return ExecutionOutcome(False, None, None, 0.0, None, -1, "Stop violates broker distance")
        minimum = max(self.settings.trade_management.target_rr, self.settings.risk.min_risk_reward,
                      float((signal.evidence.get("gold_report") or {}).get("min_rr_required", 0)))
        maximum = self.settings.trade_management.max_target_rr
        if minimum > maximum:
            return ExecutionOutcome(False, None, None, 0.0, None, -1, "Required minimum target exceeds configured maximum")
        grade, ratio = graded_target(signal.score, minimum, maximum)
        tp_price = target_price(signal.direction, live_entry, sl_price, ratio, spec, maximum=maximum)
        if side * (tp_price - live_entry) + 1e-10 < abs(live_entry - sl_price) * minimum:
            return ExecutionOutcome(False, None, None, 0.0, None, -1, "No broker tick fits the configured target range")
        signal = replace(signal, entry_price=live_entry, sl_price=sl_price, tp1_price=tp_price,
                         risk_reward=round(abs(tp_price - live_entry) / abs(live_entry - sl_price), 6))

        # 5-8. Position sizing, SL/TP validation, margin & portfolio exposure
        open_positions = self._mt5.get_positions()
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
            open_positions=open_positions,
            now_utc=now_utc,
        )
        if not risk_res.approved:
            return ExecutionOutcome(False, None, None, 0.0, None, -1, "; ".join(risk_res.reasons))

        # 9. Duplicate prevention
        dedup_key = signal.opportunity_key
        if (
            signal.signal_id in self._recent_signal_keys or dedup_key in self._recent_signal_keys
            or self._repo.has_filled_opportunity(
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

        order_type = ORDER_TYPE_BUY if signal.direction == "BUY" else ORDER_TYPE_SELL
        request = {
            "action": TRADE_ACTION_DEAL,
            "symbol": mapped.broker_symbol,
            "volume": risk_res.volume,
            "type": order_type,
            "price": live_entry,
            "sl": sl_price,
            "tp": tp_price,
            "deviation": 20,
            "magic": self.settings.mt5.magic_number,
            "comment": f"FXAI:{signal.strategy_name[:16]}",
            "type_time": ORDER_TIME_GTC,
            "type_filling": ORDER_FILLING_IOC,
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

        # 11. order_send()
        before_send = perf_counter()
        result = self._mt5.order_send(request)
        send_ms = (perf_counter() - before_send) * 1000
        exec_ok = result.retcode in (TRADE_RETCODE_DONE, TRADE_RETCODE_DONE_PARTIAL) and result.order > 0

        # 12. Verify actual broker execution
        verified_pos = None
        if exec_ok:
            positions = self._mt5.get_positions(symbol=mapped.broker_symbol, magic=self.settings.mt5.magic_number)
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
                    "status": "REJECTED",
                    "raw": {**result.raw, "execution_quality": execution_quality(send_ms=send_ms)},
                }
            )
            return ExecutionOutcome(
                False, None, None, 0.0, None, result.retcode,
                f"order_send rejected ({result.retcode}): {result.comment}",
            )

        # 13. Record trade in SQLite before execution audit row (satisfies FK)
        self._recent_signal_keys.add(signal.signal_id)
        self._recent_signal_keys.add(dedup_key)

        actual_ticket = verified_pos.ticket if verified_pos else result.order
        actual_price = verified_pos.price_open if verified_pos else (result.price or live_entry)
        actual_volume = verified_pos.volume if verified_pos else (result.volume or risk_res.volume)

        if verified_pos and verified_pos.sl > 0:
            sl_price = verified_pos.sl
            exact_tp = target_price(signal.direction, actual_price, sl_price, ratio, spec, maximum=maximum)
            tp_price = verified_pos.tp
            tick = self._mt5.get_tick(mapped.broker_symbol)
            min_distance = max(spec.min_stop_distance(), spec.trade_freeze_level * spec.point)
            close_quote = (tick.bid if side == 1 else tick.ask) if tick else 0.0
            if exact_tp != tp_price:
                tick_time = now_utc or datetime.now(timezone.utc)
                pip = 0.01 if spec.digits in (2, 3) else 0.0001
                spread_ok = bool(tick and 0 < tick.spread_price <= defn.max_spread_pips_or_points * (
                    1.0 if defn.is_metal else pip
                ) and abs((tick_time - tick.time).total_seconds()) <= self.settings.mt5.max_tick_age_seconds)
                if (spread_ok and side * (exact_tp - actual_price) + 1e-10 >= abs(actual_price - sl_price) * minimum
                    and side * (exact_tp - close_quote) > min_distance and (
                    side * (close_quote - sl_price) > min_distance
                ) and (not tp_price or side * (tp_price - close_quote) > min_distance)):
                    adjusted = self._mt5.order_send({
                        "action": 6, "position": actual_ticket, "symbol": mapped.broker_symbol,
                        "sl": sl_price, "tp": exact_tp, "magic": self.settings.mt5.magic_number,
                    })
                    if adjusted.retcode == TRADE_RETCODE_DONE:
                        tp_price = exact_tp
                if tp_price != exact_tp:
                    self._repo.insert_risk_event(
                        "FILL_TARGET_ADJUSTMENT_FAILED", "WARNING", "Broker fill target adjustment unavailable",
                        "RETAIN_BROKER_PROTECTION", defn.canonical,
                        {"ticket": actual_ticket, "desired_tp": exact_tp, "retained_tp": tp_price},
                    )

        actual_risk = abs(actual_price - sl_price) / spec.trade_tick_size * spec.trade_tick_value * actual_volume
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
                    "score": signal.score, "entry_strength": grade, "target_rr": ratio,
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
                "filled_volume": result.volume,
                "requested_price": live_entry,
                "executed_price": actual_price,
                "sl_price": sl_price,
                "tp_price": tp_price,
                "slippage_points": round(slippage_pts, 2),
                "retcode": result.retcode,
                "comment": result.comment,
                "status": "FILLED",
                "raw": {**result.raw, "execution_quality": execution_quality(
                    actual_price if verified_pos or result.price else None, actual_volume, send_ms, verified_pos is not None,
                )},
            }
        )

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
            message=f"Executed ticket {actual_ticket}",
        )
