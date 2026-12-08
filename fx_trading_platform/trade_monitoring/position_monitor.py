"""Monitors open bot positions, reconciles SQLite with MT5, and records closures."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

from fx_trading_platform.config.settings import RiskSettings
from fx_trading_platform.database.repository import TradingRepository
from fx_trading_platform.mt5.client import MT5Client
from fx_trading_platform.mt5.models import PositionInfoData
from fx_trading_platform.mt5.symbol_mapper import SymbolMapper

logger = logging.getLogger("fx_trading_platform.trade_monitoring")

TRADE_ACTION_SLTP = 6
TRADE_ACTION_DEAL = 1
ORDER_TYPE_BUY = 0
ORDER_TYPE_SELL = 1
ORDER_TIME_GTC = 0
ORDER_FILLING_IOC = 1


@dataclass(frozen=True)
class ReconciliationSummary:
    open_bot_positions: int
    closed_detected: int
    breakeven_moved: int
    partial_tp_closed: int


class PositionMonitor:
    """Reconciles bot trades with MT5 (ignoring manual trades) and manages BE/partial-TP."""

    def __init__(
        self,
        mt5_client: MT5Client,
        symbol_mapper: SymbolMapper,
        repository: TradingRepository,
        risk_settings: RiskSettings,
        magic_number: int,
        mode: str = "DEMO",
        on_position_closed: Callable[[dict], None] | None = None,
    ) -> None:
        self._mt5 = mt5_client
        self._mapper = symbol_mapper
        self._repo = repository
        self._risk = risk_settings
        self.magic_number = magic_number
        self.mode = mode
        self._on_closed = on_position_closed
        self._partial_taken_tickets: set[int] = set()

    def reconcile(self, now_utc: datetime | None = None) -> ReconciliationSummary:
        """Synchronize SQLite open trades with live MT5 positions & deal history."""
        if not self._mt5.ensure_connected():
            return ReconciliationSummary(0, 0, 0, 0)

        ref_now = now_utc or datetime.now(timezone.utc)
        live_positions = self._mt5.get_positions(magic=self.magic_number)
        live_by_ticket: dict[int, PositionInfoData] = {p.ticket: p for p in live_positions}
        db_open = self._repo.get_open_trades(mode=self.mode)

        be_moved = 0
        partial_done = 0
        closed_count = 0

        # Update live positions & manage BE / partial TP
        for trade in db_open:
            ticket = trade.get("ticket")
            if ticket is None:
                continue
            pos = live_by_ticket.get(int(ticket))
            if pos is not None:
                self._repo.update_trade_live_state(
                    trade_id=trade["trade_id"],
                    current_price=pos.price_current,
                    profit=pos.profit,
                    sl_price=pos.sl,
                    volume=pos.volume,
                )
                did_be, did_ptp = self._manage_open_position(trade, pos)
                be_moved += int(did_be)
                partial_done += int(did_ptp)
            else:
                # Position no longer open on MT5 -> inspect history deals to compute realized P/L
                self._finalize_closed_trade(trade, ref_now)
                closed_count += 1

        # Also ensure any bot-magic MT5 positions opened before DB sync get tracked
        db_tickets = {int(t["ticket"]) for t in db_open if t.get("ticket")}
        for ticket, pos in live_by_ticket.items():
            if ticket not in db_tickets:
                canonical = self._mapper.to_canonical(pos.symbol)
                self._repo.insert_trade(
                    {
                        "trade_id": f"trd-sync-{ticket}",
                        "signal_id": None,
                        "ticket": ticket,
                        "magic_number": pos.magic,
                        "symbol": canonical,
                        "broker_symbol": pos.symbol,
                        "direction": pos.direction,
                        "volume": pos.volume,
                        "entry_price": pos.price_open,
                        "sl_price": pos.sl,
                        "tp_price": pos.tp,
                        "status": "OPEN",
                        "mode": self.mode,
                        "strategy_name": "reconciled",
                    }
                )

        return ReconciliationSummary(
            open_bot_positions=len(live_positions),
            closed_detected=closed_count,
            breakeven_moved=be_moved,
            partial_tp_closed=partial_done,
        )

    def _manage_open_position(self, trade: dict, pos: PositionInfoData) -> tuple[bool, bool]:
        """Move SL to break-even or take partial TP when R-multiple trigger is reached."""
        entry = float(trade["entry_price"])
        initial_sl = float(trade["sl_price"])
        risk_dist = abs(entry - initial_sl)
        if risk_dist <= 0:
            return False, False

        if pos.direction == "BUY":
            current_r = (pos.price_current - entry) / risk_dist
        else:
            current_r = (entry - pos.price_current) / risk_dist

        did_be = False
        did_ptp = False

        # Break-even management
        if current_r >= self._risk.breakeven_trigger_r:
            needs_be = (pos.direction == "BUY" and pos.sl < entry) or (pos.direction == "SELL" and (pos.sl > entry or pos.sl == 0))
            if needs_be:
                mapped = self._mapper.get(pos.symbol)
                be_price = mapped.spec.normalize_price(entry) if mapped else entry
                res = self._mt5.order_send(
                    {
                        "action": TRADE_ACTION_SLTP,
                        "position": pos.ticket,
                        "symbol": pos.symbol,
                        "sl": be_price,
                        "tp": pos.tp,
                    }
                )
                if res.retcode == 10009:
                    did_be = True
                    logger.info("Moved SL to break-even for ticket %s (%s)", pos.ticket, pos.symbol)

        # Partial take-profit at 1.5R if volume allows splitting
        if (
            self._risk.partial_tp_enabled
            and pos.ticket not in self._partial_taken_tickets
            and current_r >= 1.5
        ):
            mapped = self._mapper.get(pos.symbol)
            if mapped and pos.volume >= mapped.spec.volume_min * 2:
                step = mapped.spec.volume_step
                close_vol = round(int((pos.volume * self._risk.partial_tp_close_ratio) / step) * step, 2)
                if close_vol >= mapped.spec.volume_min and pos.volume - close_vol >= mapped.spec.volume_min:
                    close_type = ORDER_TYPE_SELL if pos.direction == "BUY" else ORDER_TYPE_BUY
                    res = self._mt5.order_send(
                        {
                            "action": TRADE_ACTION_DEAL,
                            "position": pos.ticket,
                            "symbol": pos.symbol,
                            "volume": close_vol,
                            "type": close_type,
                            "price": pos.price_current,
                            "deviation": 20,
                            "magic": self.magic_number,
                            "comment": "FXAI:PartialTP",
                            "type_time": ORDER_TIME_GTC,
                            "type_filling": ORDER_FILLING_IOC,
                        }
                    )
                    if res.retcode == 10009:
                        self._partial_taken_tickets.add(pos.ticket)
                        did_ptp = True
                        logger.info("Partial TP closed %.2f lots on ticket %s", close_vol, pos.ticket)

        return did_be, did_ptp

    def _finalize_closed_trade(self, trade: dict, ref_now: datetime) -> None:
        ticket = int(trade["ticket"])
        deals = self._mt5.get_history_deals(ref_now - timedelta(days=30), ref_now + timedelta(days=1), position_id=ticket)
        out_deals = [d for d in deals if d.entry in (1, 2, 3)]  # OUT / INOUT / OUT_BY
        total_profit = sum(d.profit for d in deals)
        total_comm = sum(d.commission for d in deals)
        total_swap = sum(d.swap for d in deals)
        close_price = out_deals[-1].price if out_deals else float(trade.get("current_price") or trade["entry_price"])
        close_reason = out_deals[-1].comment if (out_deals and out_deals[-1].comment) else "BROKER_CLOSED"
        closed_at = out_deals[-1].time.strftime("%Y-%m-%dT%H:%M:%SZ") if out_deals else ref_now.strftime("%Y-%m-%dT%H:%M:%SZ")

        risk_amt = float(trade.get("open_risk_amount") or 0.0)
        r_mult = round((total_profit + total_comm + total_swap) / risk_amt, 2) if risk_amt > 0 else None

        self._repo.update_trade_on_close(
            trade_id=trade["trade_id"],
            close_price=close_price,
            profit=round(total_profit, 2),
            commission=round(total_comm, 2),
            swap=round(total_swap, 2),
            r_multiple=r_mult,
            close_reason=close_reason,
            closed_at=closed_at,
        )
        logger.info("Detected closed trade %s (ticket=%s, profit=%.2f, R=%s)", trade["trade_id"], ticket, total_profit, r_mult)
        if self._on_closed:
            try:
                updated = dict(trade)
                updated.update({"close_price": close_price, "profit": total_profit, "r_multiple": r_mult, "close_reason": close_reason})
                self._on_closed(updated)
            except Exception as exc:
                logger.warning("on_position_closed callback failed: %s", exc)
