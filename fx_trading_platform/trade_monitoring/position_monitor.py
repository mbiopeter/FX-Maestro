"""Monitors open bot positions, reconciles SQLite with MT5, and records closures."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from typing import Callable

import pandas as pd

from fx_trading_platform.config.settings import RiskSettings, TradeManagementSettings, TradingMode
from fx_trading_platform.database.repository import TradingRepository
from fx_trading_platform.market_data.data_service import MarketDataService
from fx_trading_platform.technical_analysis.mtf_analyzer import MultiTimeframeAnalyzer, TimeframeAnalysis
from fx_trading_platform.trade_monitoring.intelligence import (
    IntelligenceState, ManagedTrade, PositionContext, TradeManagementIntelligenceEngine, describe_market,
)
from fx_trading_platform.trade_monitoring.management import reversal_evidence
from fx_trading_platform.trade_monitoring.management_execution import ManagementExecutor, management_spread_ok
from fx_trading_platform.mt5.client import MT5Client, TIMEFRAME_SECONDS
from fx_trading_platform.mt5.models import PositionInfoData
from fx_trading_platform.mt5.symbol_mapper import SymbolMapper

logger = logging.getLogger("fx_trading_platform.trade_monitoring")
POLL_TIMEFRAMES = ("M5", "M15", "M30", "H1", "H4", "D1")

@dataclass(frozen=True)
class ReconciliationSummary:
    open_bot_positions: int | None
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
        can_manage: Callable[[], bool] | None = None,
        clock: Callable[[], datetime] | None = None,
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
        self._intelligence = TradeManagementIntelligenceEngine()
        self._contexts = {}
        self._frame_retries = {}
        self._previous_m5 = {}
        self._clock = clock
        self._can_manage = can_manage or (lambda: True)
        self._executor = ManagementExecutor(mt5_client, repository, self._can_manage, lambda: TradingMode(self.mode))

    @property
    def management(self) -> TradeManagementSettings:
        return self._management

    @management.setter
    def management(self, settings: TradeManagementSettings) -> None:
        self._management = settings

    def reconcile(
        self, now_utc: datetime | None = None, *, manage: bool = True,
        context: dict[str, tuple[str | None, str | None]] | None = None,
        intelligence_context: dict[str, PositionContext] | None = None,
        poll_blackout: Callable | None = None,
    ) -> ReconciliationSummary:
        """Synchronize SQLite open trades with live MT5 positions & deal history."""
        if not self._mt5.ensure_connected():
            return ReconciliationSummary(None, 0, 0, 0)
        account = self._mt5.get_account_info()
        if (account is None or TradingMode.for_account(account.is_real) != self.mode
                or not self._repo.bind_ledger(self.mode, account)):
            return ReconciliationSummary(None, 0, 0, 0)

        ref_now = now_utc or datetime.now(timezone.utc)
        try:
            live_positions = self._mt5.get_positions(magic=self.magic_number, require_available=True)
        except ConnectionError:
            return ReconciliationSummary(None, 0, 0, 0)
        live_by_ticket: dict[int, PositionInfoData] = {p.ticket: p for p in live_positions if p.magic == self.magic_number}
        db_open = self._repo.get_open_trades(mode=self.mode)
        db_tickets = {int(t["ticket"]) for t in db_open if t.get("ticket")}
        untracked = live_by_ticket.keys() - db_tickets
        for ticket in untracked:
            pos = live_by_ticket[ticket]
            self._repo.insert_trade({
                "trade_id": f"trd-sync-{ticket}", "signal_id": None, "ticket": ticket,
                "magic_number": pos.magic, "symbol": self._mapper.to_canonical(pos.symbol),
                "broker_symbol": pos.symbol, "direction": pos.direction, "volume": pos.volume,
                "entry_price": pos.price_open, "sl_price": pos.sl, "tp_price": pos.tp,
                "status": "OPEN", "mode": self.mode, "strategy_name": "reconciled",
                "opened_at": pos.time.strftime("%Y-%m-%dT%H:%M:%SZ"), "metadata": {"initial_sl": 0},
            })
        if untracked:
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
            try:
                recovered = self._executor.recover(trade, pos, self._clock() if self._clock else ref_now)
            except Exception:
                logger.exception("Could not verify pending management for ticket %s", ticket)
                recovered = None
            be_moved += int(recovered == "BREAKEVEN")
            partial_done += int(recovered == "PARTIAL_TP")
            if pos is not None:
                self._repo.update_trade_live_state(
                    trade_id=trade["trade_id"],
                    current_price=pos.price_current,
                    profit=pos.profit,
                    sl_price=pos.sl,
                    volume=pos.volume,
                    tp_price=pos.tp,
                )
                if not manage or recovered or not self._can_manage():
                    continue
                directional_context = (context or {}).get(trade["symbol"], (None, None))
                try:
                    identity = (account.login, account.server, pos.symbol)
                    market = (intelligence_context or {}).get(trade["symbol"])
                    missing_timeframes = ()
                    if poll_blackout:
                        mapped = self._mapper.get(pos.symbol)
                        if not mapped:
                            continue
                        # Reconciliation, live state and intent recovery above are unconditional.
                        # Skip expensive frame refresh only for a demonstrably stale tick.
                        tick = self._mt5.get_tick(mapped.broker_symbol)
                        if tick is not None and not self._market_data.fresh(tick, ref_now):
                            continue
                        market = self._poll_context(identity, mapped, ref_now, poll_blackout)
                        available = market.mtf.timeframes if market.mtf else {}
                        missing_timeframes = tuple(tf for tf in POLL_TIMEFRAMES if tf not in available)
                        directional_context = market.approved_direction, market.fundamental_outlook
                    elif market and market.mtf:
                        self._contexts[identity] = (ref_now, market)
                    did_be, did_ptp = self._manage_open_position(
                        trade, pos, ref_now, *directional_context,
                        intelligence_context=market, missing_timeframes=missing_timeframes,
                    )
                except Exception:
                    logger.exception("Position intelligence failed for ticket %s", ticket)
                    continue
                be_moved += int(did_be)
                partial_done += int(did_ptp)
            else:
                # Position no longer open on MT5 -> inspect history deals to compute realized P/L
                try:
                    closed_count += int(self._finalize_closed_trade(trade))
                except Exception:
                    logger.exception("Close reconciliation failed for ticket %s; retry on next poll", ticket)

        return ReconciliationSummary(
            open_bot_positions=len(live_positions),
            closed_detected=closed_count,
            breakeven_moved=be_moved,
            partial_tp_closed=partial_done,
        )

    def _poll_context(self, identity, mapped, now, blackout):
        """Refresh only closed frames for held symbols. Never reuse expired signal votes."""
        cached_at, cached = self._contexts.get(identity, (None, PositionContext()))
        frames = dict(cached.mtf.closed_candles) if cached.mtf else {}
        changed = False
        for tf in POLL_TIMEFRAMES:
            duration = pd.Timedelta(seconds=TIMEFRAME_SECONDS[tf])
            frame = frames.get(tf)
            if frame is not None and len(frame) >= 21 and duration <= now - frame.timestamp.iloc[-1] < 2 * duration:
                continue
            retry_key = (identity, tf)
            last_attempt = self._frame_retries.get(retry_key)
            if last_attempt is not None and 0 <= (now - last_attempt).total_seconds() < self.management.position_poll_seconds:
                frame = None
            else:
                frame = self._market_data.sync_ohlcv(mapped, tf, bars=180 if tf.startswith("M") else 260,
                                                     closed_only=True, now_utc=now)
                self._frame_retries[retry_key] = now
            if frame is None or len(frame) < 21 or not duration <= now - frame.timestamp.iloc[-1] < 2 * duration:
                if tf in frames:
                    del frames[tf]
                    changed = True
                continue
            self._frame_retries.pop(retry_key, None)
            frames[tf] = frame
            changed = True
        if changed:
            frames.pop("M1", None)
            cached = PositionContext(self._analyzer.analyze_all(mapped.definition.canonical, frames) if frames else None)
            self._contexts[identity] = (now, cached)
        elif cached_at and (now - cached_at).total_seconds() >= 300:
            cached = PositionContext(cached.mtf)
        return replace(cached, blackout=blackout(mapped.definition))

    def _manage_open_position(
        self, trade: dict, pos: PositionInfoData, now: datetime,
        approved_direction: str | None, fundamental_outlook: str | None,
        *, intelligence_context: PositionContext | None = None, missing_timeframes: tuple[str, ...] = (),
    ) -> tuple[bool, bool]:
        if (pos.magic != self.magic_number or pos.symbol != trade["broker_symbol"]
                or pos.direction != trade["direction"] or pos.ticket != int(trade["ticket"])):
            return False, False
        mapped = self._mapper.get(pos.symbol)
        if mapped is None:
            return False, False
        observed_at = max(pos.time, self._clock() if self._clock else now)
        snap = self._market_data.get_live_snapshot(mapped, now_utc=observed_at)
        if snap is None or snap.is_stale or not snap.market_open:
            return False, False
        quote = snap.tick.bid if pos.direction == "BUY" else snap.tick.ask
        metadata = json.loads(trade.get("metadata_json") or "{}")
        context = replace(intelligence_context or PositionContext(), approved_direction=approved_direction,
                          fundamental_outlook=fundamental_outlook)
        stored = self._repo.get_position_intelligence(trade["trade_id"])
        if stored is None:
            signal = self._repo.get_signal(trade["signal_id"]) if trade.get("signal_id") else None
            analysis = self._repo.get_financial_analysis(trade["signal_id"]) if trade.get("signal_id") else None
            self.record_entry(trade["trade_id"], observed_at, signal, analysis, None)
            stored = self._repo.get_position_intelligence(trade["trade_id"])
        if stored is None:
            return False, False
        entry = stored["entry"]
        if entry.get("account_binding"):
            account = self._mt5.get_account_info()
            if not account or [account.login, account.server] != entry["account_binding"]:
                return False, False
        initial_sl = float(entry.get("initial_sl") or 0)
        state = IntelligenceState(**stored["state"])
        state.target_adjustments = stored["target_adjustments"]
        state.target_extensions = stored["target_extensions"]
        state.stop_advancements = stored["stop_advancements"]
        state.last_extension_bar = stored["last_extension_bar"]
        key, evidence, contiguous = "", None, True
        current = previous = None
        setup = entry.get("signal_evidence", {}).get("position_thesis") or {}
        timeframe = setup["timeframe"] if setup.get("native") else "M5"
        interval = pd.Timedelta(seconds=TIMEFRAME_SECONDS[timeframe])
        bars = context.mtf.closed_candles.get(timeframe) if context.mtf and not missing_timeframes else None
        if bars is None and not missing_timeframes:
            count = max(180, max(setup.get("momentum_horizons", (2,))) + 2)
            bars = self._market_data.sync_ohlcv(mapped, timeframe, bars=count, closed_only=True, now_utc=now)
            if setup.get("native") and bars is not None and len(bars) >= 21:
                frames = dict(context.mtf.closed_candles) if context.mtf else {}
                frames[timeframe] = bars
                context = replace(context, mtf=self._analyzer.analyze_all(mapped.definition.canonical, frames))
        if bars is not None:
            if len(bars) >= 21:
                last = pd.Timestamp(bars.timestamp.iloc[-1])
                if (last >= pd.Timestamp(pos.time)
                        and last + interval <= now < last + 2 * interval):
                    key = last.isoformat()
                    contiguous = not state.last_bar or last - pd.Timestamp(state.last_bar) == interval
                    current = (context.mtf.timeframes.get(timeframe) if context.mtf else None)
                    if current is None:
                        current = self._analyzer.analyze_timeframe(timeframe, bars)
                    prior = self._previous_m5.get((pos.symbol, timeframe))
                    if prior is None or prior[0] is not bars:
                        prior = (bars, self._analyzer.analyze_timeframe(timeframe, bars.iloc[:-1]))
                        self._previous_m5[(pos.symbol, timeframe)] = prior
                    previous = prior[1]
                    evidence = reversal_evidence(
                        pos.direction, current, previous,
                        not setup.get("native") and approved_direction in ("BUY", "SELL") and approved_direction != pos.direction,
                        fundamental_outlook == ("BEARISH" if pos.direction == "BUY" else "BULLISH"),
                    )
        cost = (max(0., -pos.swap) * snap.spec.trade_tick_size / (pos.volume * snap.spec.trade_tick_value)
                if pos.volume > 0 and snap.spec.trade_tick_value > 0 else 0.)
        report = self._intelligence.compare(
            self.management, self._risk, state,
            ManagedTrade(pos.direction, pos.price_open, initial_sl, pos.sl, pos.tp, quote, pos.volume, pos.time,
                         bool(metadata.get("partial_taken")), entry.get("thesis_level"),
                         entry.get("signal_evidence", {}).get("position_thesis"), cost),
            context, snap.spec, now,
            spread_ok=management_spread_ok(snap, mapped.definition.max_spread_pips_or_points),
            bar=current if isinstance(current, TimeframeAnalysis) else None, bar_key=key, evidence=evidence,
            contiguous=contiguous, emergency=not self._can_manage(), shadow=True,
            previous_bar=previous if isinstance(previous, TimeframeAnalysis) else None,
            missing_timeframes=missing_timeframes,
        )
        document = {**asdict(report), "management_settings": self.management.model_dump(mode="json"),
                    "market": describe_market(context), "quote": quote, "quote_at": snap.tick.time.isoformat(),
                    "spread": snap.spread_pips_or_points, "spread_limit": mapped.definition.max_spread_pips_or_points,
                    "stop": pos.sl, "target": pos.tp, "volume": pos.volume}
        if not self._repo.save_position_assessment(trade["trade_id"], observed_at.isoformat(), asdict(state), document):
            return False, False
        action = self._executor.submit(
            trade, pos, report.management, key, observed_at,
            lambda: self._market_data.get_live_snapshot(mapped, now_utc=self._clock() if self._clock else now),
            mapped.definition.max_spread_pips_or_points,
        )
        return action == "BREAKEVEN", action == "PARTIAL_TP"

    def record_entry(self, trade_id: str, as_of: datetime, signal: dict | None,
                     analysis: dict | None, context: PositionContext | None) -> None:
        signal = signal or {}
        evidence = signal.get("evidence") or json.loads(signal.get("evidence_json") or "{}")
        direction = signal.get("direction")
        bias = "BULLISH" if direction == "BUY" else "BEARISH" if direction == "SELL" else None
        level = next((row["invalidation"] for row in (analysis or {}).get("scenarios", ())
                      if row["bias"] == bias), None)
        original = evidence.get("position_thesis") or {}
        if original.get("native"):
            level = original["level"]
        account = self._mt5.get_account_info()
        self._repo.initialize_position_intelligence(trade_id, {
            "entry_reason": signal.get("reason"), "signal_score": signal.get("score"),
            "signal_evidence": evidence, "entry_analysis": analysis, "entry_market": describe_market(context) if context else None,
            "thesis_level": level,
            "provenance": "entry-time inputs" if context else "recovered ledger evidence",
            "account_binding": [account.login, account.server] if account else None,
        }, as_of.isoformat())

    def _finalize_closed_trade(self, trade: dict) -> bool:
        ticket = int(trade["ticket"])
        history = self._mt5.get_history_deals(position_id=ticket)
        deals = {
            d.ticket: d for d in history
            if d.position_id == ticket and d.symbol == trade["broker_symbol"] and d.type in (0, 1)
        }.values()
        out_deals = [d for d in deals if d.entry in (1, 2, 3)]  # OUT / INOUT / OUT_BY
        # The live position can disappear before MT5 publishes its final deal.
        remaining_volume = sum(d.volume if d.type == 0 else -d.volume for d in deals)
        if not out_deals or not any(d.entry == 0 for d in deals) or abs(remaining_volume) > 1e-8:
            return False
        closing_deal = max(out_deals, key=lambda d: (d.time, d.ticket))
        total_profit = sum(d.profit for d in deals)
        total_comm = sum(d.commission + d.fee for d in deals)
        total_swap = sum(d.swap for d in deals)
        close_price = closing_deal.price
        close_reason = closing_deal.comment or "BROKER_CLOSED"
        closed_at = closing_deal.time.strftime("%Y-%m-%dT%H:%M:%SZ")

        metadata = json.loads(trade.get("metadata_json") or "{}")
        risk_amt = float(metadata.get("initial_risk") or trade.get("open_risk_amount") or 0.)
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
            broker_deals=[{**asdict(deal), "time": deal.time.isoformat()}
                          for deal in sorted(deals, key=lambda d: (d.time, d.ticket))],
        )
        if not recorded:
            return False
        logger.info("Detected closed trade %s (ticket=%s, profit=%.2f, R=%s)", trade["trade_id"], ticket, total_profit, r_mult)
        if self._on_closed:
            try:
                updated = dict(trade)
                updated.update(status="CLOSED", closed_at=closed_at, close_price=close_price, current_price=close_price,
                               profit=round(total_profit, 2), commission=round(total_comm, 2), swap=round(total_swap, 2),
                               r_multiple=r_mult, close_reason=close_reason)
                self._on_closed(updated)
            except Exception as exc:
                logger.warning("on_position_closed callback failed: %s", exc)
        return True
