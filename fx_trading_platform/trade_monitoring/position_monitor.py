"""Monitors open bot positions, reconciles SQLite with MT5, and records closures."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

import pandas as pd

from fx_trading_platform.config.settings import RiskSettings, TradeManagementSettings
from fx_trading_platform.database.repository import TradingRepository
from fx_trading_platform.market_data.data_service import MarketDataService
from fx_trading_platform.technical_analysis.mtf_analyzer import MultiTimeframeAnalyzer
from fx_trading_platform.trade_monitoring.management import ReversalState, decide_management, reversal_evidence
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
        management: TradeManagementSettings | None = None,
        market_data: MarketDataService | None = None,
    ) -> None:
        self._mt5 = mt5_client
        self._mapper = symbol_mapper
        self._repo = repository
        self._risk = risk_settings
        self.magic_number = magic_number
        self.mode = mode
        self._on_closed = on_position_closed
        self._management = management or TradeManagementSettings()
        self._market_data = market_data or MarketDataService(mt5_client, repository)
        self._analyzer = MultiTimeframeAnalyzer()
        self._states: dict[int, ReversalState] = {}

    @property
    def management(self) -> TradeManagementSettings:
        return self._management

    @management.setter
    def management(self, settings: TradeManagementSettings) -> None:
        if settings != self._management:
            self._states.clear()
        self._management = settings

    def reconcile(
        self, now_utc: datetime | None = None, *, manage: bool = True,
        context: dict[str, tuple[str | None, str | None]] | None = None,
    ) -> ReconciliationSummary:
        """Synchronize SQLite open trades with live MT5 positions & deal history."""
        if not self._mt5.ensure_connected():
            return ReconciliationSummary(0, 0, 0, 0)

        ref_now = now_utc or datetime.now(timezone.utc)
        live_positions = self._mt5.get_positions(magic=self.magic_number)
        live_by_ticket: dict[int, PositionInfoData] = {p.ticket: p for p in live_positions if p.magic == self.magic_number}
        self._states = {t: state for t, state in self._states.items() if t in live_by_ticket}
        db_open = self._repo.get_open_trades(mode=self.mode)

        be_moved = 0
        partial_done = 0
        closed_count = 0

        # Update live positions & manage BE / partial TP
        for trade in db_open:
            ticket = trade.get("ticket")
            if ticket is None or trade["magic_number"] != self.magic_number:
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
                if not manage:
                    continue
                directional_context = (context or {}).get(trade["symbol"], (None, None))
                did_be, did_ptp = self._manage_open_position(trade, pos, ref_now, *directional_context)
                be_moved += int(did_be)
                partial_done += int(did_ptp)
            else:
                # Position no longer open on MT5 -> inspect history deals to compute realized P/L
                closed_count += int(self._finalize_closed_trade(trade, ref_now))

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
                        "metadata": {"initial_sl": 0},
                    }
                )

        return ReconciliationSummary(
            open_bot_positions=len(live_positions),
            closed_detected=closed_count,
            breakeven_moved=be_moved,
            partial_tp_closed=partial_done,
        )

    def _manage_open_position(
        self, trade: dict, pos: PositionInfoData, now: datetime,
        approved_direction: str | None, fundamental_outlook: str | None,
    ) -> tuple[bool, bool]:
        if (pos.magic != self.magic_number or pos.symbol != trade["broker_symbol"]
                or pos.direction != trade["direction"] or pos.ticket != int(trade["ticket"])):
            return False, False
        mapped = self._mapper.get(pos.symbol)
        if mapped is None:
            return False, False
        snap = self._market_data.get_live_snapshot(mapped, now_utc=now)
        if snap is None or snap.is_stale or not snap.market_open:
            return False, False
        quote = snap.tick.bid if pos.direction == "BUY" else snap.tick.ask
        metadata = json.loads(trade.get("metadata_json") or "{}")
        initial_sl = float(metadata.get("initial_sl", trade["sl_price"]))
        if initial_sl <= 0 or pos.sl <= 0:
            return False, False
        state = self._states.setdefault(pos.ticket, ReversalState())
        key, evidence, contiguous = "", None, True
        if self.management.reversal_enabled:
            bars = self._market_data.sync_ohlcv(mapped, "M5", bars=180, closed_only=True, now_utc=now)
            if len(bars) >= 21:
                last = pd.Timestamp(bars.timestamp.iloc[-1])
                if last >= pd.Timestamp(pos.time) and last + pd.Timedelta(minutes=10) > now:
                    key = last.isoformat()
                    contiguous = not state.last_bar or last - pd.Timestamp(state.last_bar) == pd.Timedelta(minutes=5)
                    current = self._analyzer.analyze_timeframe("M5", bars)
                    previous = self._analyzer.analyze_timeframe("M5", bars.iloc[:-1])
                    evidence = reversal_evidence(
                        pos.direction, current, previous,
                        approved_direction in ("BUY", "SELL") and approved_direction != pos.direction,
                        fundamental_outlook == ("BEARISH" if pos.direction == "BUY" else "BULLISH"),
                    )
        if not key:
            state.consecutive = 0
        decision = decide_management(
            self.management, self._risk, state, direction=pos.direction, entry=pos.price_open,
            initial_sl=initial_sl, current_sl=pos.sl, target=pos.tp, quote=quote, spec=snap.spec,
            spread_ok=0 < snap.spread_pips_or_points <= mapped.definition.max_spread_pips_or_points,
            volume=pos.volume, partial_taken=bool(metadata.get("partial_taken")), bar_key=key,
            evidence=evidence, contiguous=contiguous,
        )
        if decision.action == "HOLD":
            return False, False
        request = {"position": pos.ticket, "symbol": pos.symbol, "magic": self.magic_number}
        if decision.action == "BREAKEVEN":
            request.update(action=TRADE_ACTION_SLTP, sl=decision.stop, tp=pos.tp)
        else:
            request.update(
                action=TRADE_ACTION_DEAL,
                type=ORDER_TYPE_SELL if pos.direction == "BUY" else ORDER_TYPE_BUY,
                volume=pos.volume if decision.action == "REVERSAL" else decision.close_volume,
                price=snap.spec.normalize_price(quote), deviation=20,
                comment="FXAI:Reversal" if decision.action == "REVERSAL" else "FXAI:PartialTP",
                type_time=ORDER_TIME_GTC, type_filling=ORDER_FILLING_IOC,
            )
        # Re-check the exact broker position before any mutation.
        positions = self._mt5.get_positions(symbol=pos.symbol, magic=self.magic_number)
        if not any(p.ticket == pos.ticket and p.direction == pos.direction and p.volume == pos.volume
                   and p.sl == pos.sl and p.tp == pos.tp for p in positions):
            return False, False
        if decision.action == "BREAKEVEN":
            result = self._mt5.order_send(request)
            code, message = result.retcode, result.comment
        else:
            ok, code, message = self._mt5.order_check(request)
            result = self._mt5.order_send(request) if ok else None
        filled = result is not None and result.retcode in (10009, 10010)
        self._repo.insert_trade_execution({
            "trade_id": trade["trade_id"], "signal_id": trade.get("signal_id"), "ticket": pos.ticket,
            "action_type": decision.action, "symbol": trade["symbol"], "direction": pos.direction,
            "requested_price": quote, "requested_volume": request.get("volume"),
            "filled_volume": result.volume if result else None,
            "executed_price": result.price if result else None,
            "retcode": result.retcode if result else code,
            "comment": result.comment if result else message,
            "status": "FILLED" if filled else "REJECTED",
            "raw": {"reason": decision.action, "evidence": decision.evidence.weights,
                    "confidence": decision.evidence.confidence, "achieved_r": decision.current_r,
                    "confirmation_bars": decision.confirmations, "bar": key, "request": request},
        })
        if filled and decision.action == "PARTIAL_TP":
            self._repo.mark_partial_taken(trade["trade_id"])
        return filled and decision.action == "BREAKEVEN", filled and decision.action == "PARTIAL_TP"

    def _finalize_closed_trade(self, trade: dict, ref_now: datetime) -> bool:
        ticket = int(trade["ticket"])
        opened_at = datetime.fromisoformat(trade["opened_at"])
        history = self._mt5.get_history_deals(opened_at - timedelta(days=1), ref_now + timedelta(days=1), position_id=ticket)
        deals = [
            d for d in history
            if d.position_id == ticket and d.symbol == trade["broker_symbol"] and d.type in (0, 1)
        ]
        out_deals = [d for d in deals if d.entry in (1, 2, 3)]  # OUT / INOUT / OUT_BY
        total_profit = sum(d.profit for d in deals)
        total_comm = sum(d.commission for d in deals)
        total_swap = sum(d.swap for d in deals)
        if not out_deals:
            return False
        closing_deal = max(out_deals, key=lambda d: (d.time, d.ticket))
        close_price = closing_deal.price
        close_reason = closing_deal.comment or "BROKER_CLOSED"
        closed_at = closing_deal.time.strftime("%Y-%m-%dT%H:%M:%SZ")

        risk_amt = float(trade.get("open_risk_amount") or 0.0)
        r_mult = round((total_profit + total_comm + total_swap) / risk_amt, 2) if risk_amt > 0 else None

        recorded = self._repo.update_trade_on_close(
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
        if not recorded:
            return False
                updated = dict(trade)
                updated.update({"close_price": close_price, "profit": total_profit, "r_multiple": r_mult, "close_reason": close_reason})
                self._on_closed(updated)
            except Exception as exc:
                logger.warning("on_position_closed callback failed: %s", exc)
        return True
