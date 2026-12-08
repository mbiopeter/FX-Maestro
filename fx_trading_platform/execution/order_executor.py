"""15-step automated MT5 order execution engine with DEMO/LIVE guardrails and duplicate prevention."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

from fx_trading_platform.config.instruments import InstrumentDefinition
from fx_trading_platform.config.settings import AppSettings, TradingMode
from fx_trading_platform.database.repository import TradingRepository
from fx_trading_platform.market_data.data_service import MarketDataService
from fx_trading_platform.mt5.client import MT5Client
from fx_trading_platform.mt5.symbol_mapper import MappedSymbol
from fx_trading_platform.risk_management.risk_manager import PortfolioRiskManager, RiskValidationResult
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

        # 5-8. Position sizing, SL/TP validation, margin & portfolio exposure
        open_positions = self._mt5.get_positions()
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
        dedup_key = f"{signal.canonical_symbol}:{signal.direction}:{signal.timeframe}:{signal.created_at[:13]}"
        if signal.signal_id in self._recent_signal_keys or dedup_key in self._recent_signal_keys:
            return ExecutionOutcome(False, None, None, 0.0, None, -1, "Duplicate execution prevented")

        # Refresh entry price from live tick immediately before execution
        live_entry = snapshot.spec.normalize_price(
            snapshot.tick.ask if signal.direction == "BUY" else snapshot.tick.bid
        )
        sl_price = snapshot.spec.normalize_price(float(signal.sl_price))
        tp_price = snapshot.spec.normalize_price(float(signal.tp1_price))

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
        ok_check, check_code, check_msg = self._mt5.order_check(request)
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
                    "raw": request,
                }
            )
            return ExecutionOutcome(False, None, None, 0.0, None, check_code, f"order_check failed ({check_code}): {check_msg}")

        # 11. order_send()
        result = self._mt5.order_send(request)
        exec_ok = result.retcode in (TRADE_RETCODE_DONE, TRADE_RETCODE_DONE_PARTIAL) and result.order > 0

        # 12. Verify actual broker execution
        verified_pos = None
        if exec_ok:
            for p in self._mt5.get_positions(symbol=mapped.broker_symbol, magic=self.settings.mt5.magic_number):
                if p.ticket == result.order or abs(p.price_open - (result.price or live_entry)) < snapshot.spec.point * 50:
                    verified_pos = p
                    break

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
                    "raw": result.raw,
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
                "open_risk_amount": risk_res.risk_amount,
                "open_risk_pct": risk_res.risk_pct,
                "status": "OPEN",
                "mode": signal.mode,
                "strategy_name": signal.strategy_name,
                "metadata": {"score": signal.score, "risk_reward": signal.risk_reward},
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
                "raw": result.raw,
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
