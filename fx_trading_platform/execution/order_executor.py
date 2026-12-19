"""15-step automated MT5 order execution engine with DEMO/LIVE guardrails and duplicate prevention."""

from __future__ import annotations

import json
import math
import os
import logging
import uuid
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta, timezone
from time import perf_counter, sleep
from typing import Callable

from fx_trading_platform.config.settings import AppSettings, TradingMode
from fx_trading_platform.database.repository import TradingRepository
from fx_trading_platform.financial_engineering.execution_quality import measure_execution
from fx_trading_platform.market_data.data_service import MarketDataService, MarketSnapshot
from fx_trading_platform.mt5.client import MT5Client
from fx_trading_platform.mt5.models import AccountInfoData, PositionInfoData
from fx_trading_platform.mt5.symbol_mapper import MappedSymbol
from fx_trading_platform.risk_management.risk_manager import PortfolioRiskManager
from fx_trading_platform.signals.entry_confirmation import excessive_drift, pullback_still_confirmed
from fx_trading_platform.signals.sl_tp_calculator import entry_reward_to_risk
from fx_trading_platform.signals.strategy_entry import executable_bracket
from fx_trading_platform.signals.signal_engine import SignalDecision, UnifiedSignal

logger = logging.getLogger("fx_trading_platform.execution")

# MT5 Constants
TRADE_ACTION_DEAL = 1
ORDER_TYPE_BUY = 0
ORDER_TYPE_SELL = 1
ORDER_TIME_GTC = 0
TRADE_RETCODE_DONE = 10009
TRADE_RETCODE_DONE_PARTIAL = 10010
# These broker replies can be retried only when there is no order, deal, or reported fill.
RETRYABLE_SEND_CODES = {10004, 10020, 10021, 10024}  # requote, price changed/off, throttled
RETRYABLE_CHECK_CODES = RETRYABLE_SEND_CODES | {10012, 10031, -10001, -10002, -10003, -10005}
DEFINITIVE_REJECTION_CODES = RETRYABLE_SEND_CODES | {
    10006, 10013, 10014, 10015, 10016, 10017, 10018, 10019, 10030,
}


class EntryBlocked(Exception):
    def __init__(self, reason, message, *, retryable=False, retcode=-1):
        super().__init__(message)
        self.reason = reason
        self.retryable = retryable
        self.retcode = retcode


@dataclass
class EntryReference:
    quote: MarketSnapshot | None = None
    account: AccountInfoData | None = None
    positions: list[PositionInfoData] | None = None


@dataclass(frozen=True)
class ExecutionOutcome:
    executed: bool
    trade_id: str | None
    ticket: int | None
    filled_volume: float
    executed_price: float | None
    retcode: int
    message: str


def bracket_matches(position, stop, target, tick_size):
    """Allow only representation noise, bounded far below one price increment."""
    return all(math.isfinite(x) and math.isfinite(y) and x > 0 and y > 0
               and abs(x-y) <= min(4*max(math.ulp(x), math.ulp(y)), tick_size*1e-6)
               for x, y in ((position.sl, stop), (position.tp, target)))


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

    def _closed_fill(self, req, signal, account):
        """Adopt only a fully matched round trip. Ambiguous fills keep the reservation."""
        from fx_trading_platform.mt5.models import PositionInfoData

        if self._mt5.get_pending_orders(symbol=req["symbol"], require_available=True):
            return None
        start = datetime.fromisoformat(signal["created_at"].replace("Z", "+00:00"))
        deals = self._mt5.get_history_deals(start - timedelta(minutes=5), datetime.now(timezone.utc), strict=True)
        entries = [d for d in deals if d.comment == req["comment"] and d.magic == req["magic"]
                   and d.symbol == req["symbol"] and d.entry == 0 and d.type == req["type"]]
        if len(entries) != 1:
            return None
        fill = entries[0]
        if not fill.position_id or fill.volume != req["volume"]:
            return None
        legs = [d for d in deals if d.position_id == fill.position_id and d.type in (0, 1)]
        if len(legs) != 2:
            return None
        exit_deal = next((d for d in legs if d.entry == 1 and d.type != fill.type), None)
        if (not exit_deal or exit_deal.volume != fill.volume or exit_deal.time < fill.time
                or exit_deal.symbol != fill.symbol or self._mt5.get_positions(symbol=fill.symbol)):
            return None
        latest = self._mt5.get_account_info()
        if not latest or latest.ledger_identity != account.ledger_identity:
            return None
        # Rebuild the opening record for normal deal-based closure reconciliation.
        return PositionInfoData(fill.position_id, fill.symbol, fill.type, fill.volume, fill.price, exit_deal.price,
                                req["sl"], req["tp"], exit_deal.profit, exit_deal.swap, fill.magic, fill.time, fill.comment)

    def reconcile_entry(self, account):
        """Recover uniquely tagged open fills or fully settled round trips."""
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
        if len(matches) > 1:
            return
        if matches:
            pos = matches[0]
        else:
            try:
                pos = self._closed_fill(req, signal, account)
            except (ConnectionError, ValueError, TimeoutError):
                return
            if pos is None:
                return
        spec = self._mt5.get_symbol_spec(pos.symbol)
        if not spec or not spec.is_valid():
            return
        if (not 0 < pos.volume <= req["volume"] or pos.price_open <= 0
                or not bracket_matches(pos, req["sl"], req["tp"], spec.trade_tick_size)
                or (recorded and recorded["ticket"] != pos.ticket)):
            return
        if not recorded:
            with self._repo.connection() as conn:
                if conn.execute("SELECT 1 FROM trades WHERE ticket=?", (pos.ticket,)).fetchone():
                    # A reconciliation pass already adopted this ticket. Never overwrite that history.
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
            changed = conn.execute("""UPDATE entry_intents SET state=? WHERE trade_id=? AND state=?""",
                                   ("RECOVERED_PARTIAL" if pos.volume < req["volume"] else "RECOVERED",
                                    trade_id, intent["state"])).rowcount
            if changed:
                conn.execute("""INSERT INTO risk_events(event_type,severity,message,action_taken,symbol)
                                VALUES ('ENTRY_RECONCILED','INFO',?,'RESOLVE_INTENT',?)""",
                             (f"Matched tagged fill and original bracket from {intent['state']}", pos.symbol))

    def execute_signal(
        self,
        signal: UnifiedSignal,
        mapped: MappedSymbol,
        emergency_stop: bool = False,
        now_utc: datetime | None = None,
        *,
        signal_snapshot: MarketSnapshot | None = None,
        revalidate_setup: Callable[[UnifiedSignal, MarketSnapshot, datetime], float] | None = None,
        execution_allowed: Callable[[], bool] | None = None,
    ) -> ExecutionOutcome:
        """Rebuild and preflight an entry on each retry, keeping the original thesis."""
        from fx_trading_platform.config.strategy_rules import STRATEGY_NAMES

        policy = self.settings.execution
        reference = EntryReference(quote=signal_snapshot)
        run_id = uuid.uuid4().hex[:12]

        def allowed():
            return not emergency_stop and self.entry_allowed() and (execution_allowed is None or execution_allowed())

        for attempt in range(1, policy.max_attempts + 1):
            audit = {
                "run_id": run_id, "attempt": attempt, "max_attempts": policy.max_attempts,
                "mode": signal.mode, "started_at": (now_utc or datetime.now(timezone.utc)).isoformat(),
            }
            try:
                if signal.strategy_name in STRATEGY_NAMES and (
                    signal.mode != "DEMO" or self.settings.trading_mode.value != "DEMO"
                    or not self.settings.signals.demo_strategy_orders
                ):
                    raise EntryBlocked("UNVALIDATED_STRATEGY", "Strategy requires authorized DEMO evaluation")
                outcome = self._execute_attempt(
                    signal, mapped, allowed, now_utc, reference, revalidate_setup, audit,
                )
            except EntryBlocked as exc:
                retry = exc.retryable and attempt < policy.max_attempts
                status = "RETRY" if retry else "BLOCKED"
                message = str(exc)
                if exc.retryable and not retry:
                    message += " (execution attempts exhausted)"
                audit.update(reason=exc.reason, message=message, retryable=exc.retryable)
                self._record_attempt(signal, audit, status, exc.retcode)
                if retry:
                    if exc.reason != "QUOTE_REFRESH_REQUIRED":
                        sleep(policy.retry_delay_seconds)
                    continue
                return ExecutionOutcome(False, None, None, 0., None, exc.retcode, message)

            audit.update(message=outcome.message)
            self._record_attempt(signal, audit, "EXECUTED" if outcome.executed else "BLOCKED", outcome.retcode)
            return outcome

    def _record_attempt(self, signal, audit, status, retcode):
        audit.update(status=status, retcode=retcode)
        logger.info("Entry %s: %s", signal.signal_id, json.dumps(audit))
        request = audit.get("request", {})
        try:
            self._repo.record_entry_attempt(signal.signal_id, signal.mode, {
                "action_type": "ENTRY_VALIDATION",
                "symbol": signal.canonical_symbol,
                "direction": signal.direction,
                "requested_volume": request.get("volume", 0.),
                "requested_price": request.get("price"),
                "sl_price": request.get("sl"),
                "tp_price": request.get("tp"),
                "retcode": retcode,
                "status": status,
                "comment": audit["message"],
                "raw": audit,
            })
        except Exception:
            logger.exception("Could not persist entry audit for %s", signal.signal_id)

    def _check_controls(self, mapped, now, allowed):
        from fx_trading_platform.database.learning_reset import HOLD_KEY
        if self._repo.get_config(HOLD_KEY):
            raise EntryBlocked("RESET_PENDING", "Operational reset pending. Position monitoring continues.")
        if not allowed():
            raise EntryBlocked("ENTRY_DISABLED", "Trading controls block new entries")
        if not self.calendar_allowed(mapped, now):
            raise EntryBlocked("CALENDAR_BLOCK", "Calendar unavailable or news blackout active")

    def _check_signal_validity(self, signal, now, snapshot=None):
        created = datetime.fromisoformat(signal.created_at)
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        if now > created + timedelta(seconds=self.settings.execution.signal_max_age_seconds):
            raise EntryBlocked("SIGNAL_EXPIRED", "Signal expired before execution")
        setup = signal.evidence.get("strategy_setup")
        if setup:
            observed = max(now, snapshot.tick.time) if snapshot else now
            if observed >= datetime.fromisoformat(setup["expires_at"]):
                raise EntryBlocked("SETUP_EXPIRED", "Strategy confirmation expired")
            if snapshot:
                side = 1 if signal.direction == "BUY" else -1
                quote = snapshot.tick.bid if side > 0 else snapshot.tick.ask
                if side * (quote - setup["invalidation"]) <= 0:
                    raise EntryBlocked("SETUP_INVALIDATED", "Quote has breached the strategy invalidation level")
                if setup.get("reclaim") is not None and side * (snapshot.tick.bid - setup["reclaim"]) <= 0:
                    raise EntryBlocked("SETUP_INVALIDATED", "Current bid has lost strategy confirmation")
                _, _, failure = executable_bracket(
                    snapshot, signal.direction, signal.sl_price, signal.tp1_price, self.settings.risk,
                    self.settings.signals.strategy_rules, setup,
                    max(self.settings.risk.min_risk_reward, signal.evidence["minimum_target_rr"]),
                )
                if failure:
                    raise EntryBlocked("STRATEGY_BRACKET", failure)
            return
        reclaim = signal.evidence.get("m5_pullback_reclaim_level")
        if reclaim is None:
            return
        confirmed_at = datetime.fromisoformat(signal.evidence["m5_pullback_confirmation_bar"])
        observed = max(now, snapshot.tick.time) if snapshot else now
        if observed >= confirmed_at + timedelta(minutes=10):
            raise EntryBlocked("RECLAIM_EXPIRED", "M5 reclaim expired or failed: confirmation expired")
        if snapshot and not pullback_still_confirmed(signal.direction, snapshot.tick.bid, reclaim):
            raise EntryBlocked("RECLAIM_INVALIDATED", "M5 reclaim expired or failed: current bid lost the reclaim level")

    @staticmethod
    def _quote_details(snapshot):
        if snapshot is None:
            return None
        return {
            "bid": snapshot.tick.bid, "ask": snapshot.tick.ask, "time": snapshot.tick.time.isoformat(),
            "age_seconds": snapshot.tick_age_seconds, "spread": snapshot.spread_pips_or_points,
        }

    def _read_quote(self, mapped, now, audit, key):
        try:
            snapshot = self._md.get_live_snapshot(mapped, now_utc=now)
        except (ConnectionError, TimeoutError) as exc:
            raise EntryBlocked("QUOTE_UNAVAILABLE", str(exc), retryable=True) from exc
        audit[key] = self._quote_details(snapshot)
        if snapshot is None:
            raise EntryBlocked("QUOTE_UNAVAILABLE", "Live quote unavailable", retryable=True)
        if snapshot.is_stale:
            raise EntryBlocked("QUOTE_STALE", "Live quote is stale", retryable=True)
        if not snapshot.market_open:
            raise EntryBlocked("MARKET_CLOSED", "Market closed or symbol disabled")
        if not snapshot.spec.is_valid() or not 0 < snapshot.tick.bid <= snapshot.tick.ask:
            raise EntryBlocked("INVALID_QUOTE", "Invalid symbol settings or bid/ask")
        limit = mapped.definition.max_spread_pips_or_points
        if snapshot.spread_pips_or_points > limit:
            raise EntryBlocked("SPREAD_LIMIT", f"Live spread {snapshot.spread_pips_or_points:.3f} exceeds max {limit:.3f}")
        return snapshot

    def _max_quote_deviation(self, signal, mapped, tick_size):
        settings = self.settings.execution
        defn = mapped.definition
        default = settings.metal_deviation_ticks if defn.is_metal else settings.forex_deviation_ticks
        limit = settings.instrument_deviation_ticks.get(defn.canonical, default) * tick_size
        atr = signal.evidence.get("entry_atr")
        if atr and atr > 0:
            limit = min(limit, atr)
        return limit

    def _quote_deviation(self, signal, mapped, baseline, snapshot, audit, key):
        tick_size = snapshot.spec.trade_tick_size
        limit = self._max_quote_deviation(signal, mapped, tick_size)
        bid = snapshot.tick.bid - baseline.tick.bid
        ask = snapshot.tick.ask - baseline.tick.ask
        movement = max(abs(bid), abs(ask))
        precision = snapshot.spec.digits + 4
        audit[key] = {
            "bid_price": round(bid, precision), "ask_price": round(ask, precision),
            "bid_ticks": round(bid / tick_size, 6), "ask_ticks": round(ask / tick_size, 6),
            "limit_price": limit, "limit_ticks": round(limit / tick_size, 6),
        }
        if movement > limit + tick_size * 1e-8:
            raise EntryBlocked("QUOTE_DEVIATION", "Quote moved beyond the instrument's execution tolerance")
        return movement > tick_size * 1e-8, max(0., limit - movement)

    @staticmethod
    def _account_changes(before, after):
        return [key for key, value in vars(before).items() if getattr(after, key) != value]

    def _release_intent(self, trade_id):
        with self._repo.connection() as conn:
            conn.execute("DELETE FROM entry_intents WHERE trade_id=? AND state='SENDING'", (trade_id,))

    def _final_entry_check(
        self, signal, mapped, now_utc, validated_at, allowed, account,
        open_positions, snapshot, baseline, audit,
    ):
        try:
            positions = self._mt5.get_positions()
        except ConnectionError as exc:
            raise EntryBlocked("PORTFOLIO_UNAVAILABLE", str(exc), retryable=True) from exc
        current = self._mt5.get_account_info()
        if current is None:
            raise EntryBlocked("ACCOUNT_UNAVAILABLE", "Account unavailable during preflight", retryable=True)
        if current != account:
            audit["account_fields_changed"] = self._account_changes(account, current)
            raise EntryBlocked("ACCOUNT_CHANGED", "Account state changed during preflight")
        if sorted(positions, key=lambda pos: pos.ticket) != open_positions:
            raise EntryBlocked("PORTFOLIO_CHANGED", "Open positions changed during preflight")

        now = now_utc or datetime.now(timezone.utc)
        self._check_controls(mapped, now, allowed)
        fresh = self._read_quote(mapped, now, audit, "final_quote")
        self._check_signal_validity(signal, now_utc or datetime.now(timezone.utc), fresh)
        self._quote_deviation(signal, mapped, baseline, fresh, audit, "final_reference_deviation")
        moved, _ = self._quote_deviation(signal, mapped, snapshot, fresh, audit, "preflight_deviation")
        exit_price = fresh.tick.bid if signal.direction == "BUY" else fresh.tick.ask
        if not min(signal.sl_price, signal.tp1_price) < exit_price < max(signal.sl_price, signal.tp1_price):
            raise EntryBlocked("BRACKET_CROSSED", "Quote crossed the original stop or target during preflight")
        if moved:
            raise EntryBlocked("QUOTE_REFRESH_REQUIRED", "Quote moved within tolerance; rebuilding order", retryable=True)
        broker_spec = self._mt5.get_symbol_spec(mapped.broker_symbol, mapped.definition.canonical)
        if broker_spec is None:
            raise EntryBlocked("SYMBOL_SPEC_UNAVAILABLE", "Broker symbol settings unavailable", retryable=True)
        if fresh.spec != snapshot.spec or broker_spec != snapshot.spec:
            audit["symbol_fields_changed"] = [
                key for key, value in vars(snapshot.spec).items()
                if value != getattr(fresh.spec, key) or value != getattr(broker_spec, key)
            ]
            raise EntryBlocked("SYMBOL_SPEC_CHANGED", "Symbol settings changed during preflight", retryable=True)
        if now_utc is None and int(datetime.now(timezone.utc).timestamp()) // 60 > int(validated_at.timestamp()) // 60:
            raise EntryBlocked("CANDLE_REFRESH_REQUIRED", "New closed candle during preflight", retryable=True)
        now = now_utc or datetime.now(timezone.utc)
        self._check_signal_validity(signal, now, fresh)
        self._check_controls(mapped, now, allowed)

    def _execute_attempt(
        self, signal, mapped, allowed, now_utc, reference, revalidate_setup, audit,
    ):
        now = now_utc or datetime.now(timezone.utc)
        if signal.decision not in (SignalDecision.BUY, SignalDecision.SELL):
            raise EntryBlocked("NON_ACTIONABLE", f"Non-actionable signal decision: {signal.decision.value}")
        defn = mapped.definition
        if self._repo.has_filled_opportunity(signal.opportunity_key, signal.mode, self.settings.mt5.magic_number, defn.canonical):
            raise EntryBlocked("DUPLICATE_OPPORTUNITY", "Duplicate execution prevented")
        if not self._mt5.ensure_connected():
            self._check_signal_validity(signal, now)
            raise EntryBlocked("MT5_UNAVAILABLE", "MT5 unavailable", retryable=True)
        account = self._mt5.get_account_info()
        if account is None:
            self._check_signal_validity(signal, now)
            raise EntryBlocked("ACCOUNT_UNAVAILABLE", "Unable to read MT5 account_info", retryable=True)

        account_mode = TradingMode.for_account(account.is_real)
        if account_mode != self.settings.trading_mode or account_mode != signal.mode:
            msg = f"SAFETY BLOCK: MT5 account type {account_mode.value} differs from the selected mode or signal ledger."
            self._repo.insert_risk_event("ACCOUNT_MODE_MISMATCH", "CRITICAL", msg, "BLOCK_ORDER", defn.canonical)
            raise EntryBlocked("ACCOUNT_MODE_MISMATCH", msg, retcode=-100)
        if account.is_real and os.getenv("FX_MAESTRO_LIVE_ACCOUNT") != f"{account.server}/{account.login}":
            raise EntryBlocked("LIVE_UNAUTHORIZED", "LIVE account authorization required", retcode=-100)
        if not account.trade_allowed:
            raise EntryBlocked("ACCOUNT_TRADING_DISABLED", "MT5 account trade_allowed is False")
        self._check_signal_validity(signal, now)
        self._check_controls(mapped, now, allowed)
        expected = (signal.evidence.get("decision_context") or {}).get("account")
        if expected and tuple(expected) != (account.login, account.server):
            raise EntryBlocked("SIGNAL_ACCOUNT_MISMATCH", "Broker account differs from the original signal account")
        reference.account = reference.account or account
        if account != reference.account:
            audit["account_fields_changed"] = self._account_changes(reference.account, account)
            raise EntryBlocked("ACCOUNT_CHANGED", "Account state changed between execution attempts")
        if (not account.equity > 0 or account.trade_mode not in (0, 2)
                or signal.direction != signal.decision.value or signal.broker_symbol != mapped.broker_symbol
                or signal.canonical_symbol != defn.canonical):
            raise EntryBlocked("INVALID_ACCOUNT_OR_SYMBOL", "Invalid account or signal symbol")

        snapshot = self._read_quote(mapped, now, audit, "quote")
        self._check_signal_validity(signal, now, snapshot)
        spec = snapshot.spec
        reference.quote = reference.quote or snapshot
        audit["reference_quote"] = self._quote_details(reference.quote)
        moved, remaining = self._quote_deviation(signal, mapped, reference.quote, snapshot, audit, "reference_deviation")
        # A production signal carries its original analyzed snapshot. Refresh its setup if
        # the market has moved or the next M1 candle has closed since signal generation.
        new_bar = int(now.timestamp()) // 60 > int(datetime.fromisoformat(signal.created_at).timestamp()) // 60
        refreshed_floor = 0.
        if moved or new_bar or audit["attempt"] > 1:
            if revalidate_setup:
                try:
                    refreshed_floor = revalidate_setup(signal, snapshot, now)
                except (ConnectionError, TimeoutError) as exc:
                    raise EntryBlocked("STRUCTURE_DATA_UNAVAILABLE", str(exc), retryable=True) from exc
                audit["setup_revalidated"] = True
            elif signal.evidence.get("m5_pullback_reclaim_level") is not None or signal.evidence.get("strategy_setup"):
                raise EntryBlocked("SETUP_CONTEXT_UNAVAILABLE", "Fresh strategy validation is unavailable")

        intended_entry = signal.entry_price
        live_entry = spec.normalize_price(snapshot.tick.ask if signal.direction == "BUY" else snapshot.tick.bid)
        if excessive_drift(signal, live_entry, spec.point, 20):
            raise EntryBlocked("ADVERSE_ENTRY_DRIFT", "WAIT for a fresh entry after adverse price drift")
        deviation = max(0, min(20, int(remaining / spec.point + 1e-8)))
        if signal.sl_price is None or signal.tp1_price is None:
            raise EntryBlocked("MISSING_BRACKET", "Missing structural stop or target")
        sl_price = spec.normalize_price(signal.sl_price)
        side = 1 if signal.direction == "BUY" else -1
        quote = snapshot.tick.bid if side == 1 else snapshot.tick.ask
        minimum = max(
            self.settings.risk.min_risk_reward, refreshed_floor,
            signal.evidence.get("minimum_target_rr") or 0.,
            (signal.evidence.get("gold_report") or {}).get("min_rr_required") or 0.,
        )
        tp_price = spec.normalize_price(signal.tp1_price)
        setup = signal.evidence.get("strategy_setup")
        if setup:
            _, ratio, failure = executable_bracket(snapshot, signal.direction, sl_price, tp_price,
                                                    self.settings.risk, self.settings.signals.strategy_rules, setup, minimum)
            if failure:
                raise EntryBlocked("INVALID_BRACKET", failure)
        else:
            ratio = entry_reward_to_risk(side, live_entry, quote, sl_price, tp_price, spec)
        audit.update(reward_to_risk=ratio, minimum_reward_to_risk=minimum)
        if ratio + 1e-6 < minimum:
            raise EntryBlocked("INVALID_BRACKET", "Structural bracket fails broker distance or minimum reward-to-risk at the current quote")
        signal = replace(signal, entry_price=live_entry, sl_price=sl_price, tp1_price=tp_price,
                         risk_reward=ratio)

        # 5-8. Position sizing, SL/TP validation, margin & portfolio exposure
        try:
            open_positions = sorted(self._mt5.get_positions(), key=lambda pos: pos.ticket)
        except ConnectionError as exc:
            raise EntryBlocked("PORTFOLIO_UNAVAILABLE", str(exc), retryable=True) from exc
        if reference.positions is None:
            reference.positions = open_positions
        elif open_positions != reference.positions:
            raise EntryBlocked("PORTFOLIO_CHANGED", "Open positions changed between execution attempts")
        if account.margin_mode in (0, 1) and any(
            p.symbol == mapped.broker_symbol and p.magic != self.settings.mt5.magic_number
            for p in open_positions
        ):
            raise EntryBlocked("NETTING_CONFLICT", "Unrelated position on a netting account")
        try:
            risk_res = self._risk.validate_trade(
                signal=signal, defn=defn, spec=spec, account=account,
                open_positions=open_positions, broker=self._mt5, now_utc=now,
            )
        except ValueError as exc:
            raise EntryBlocked("ACCOUNT_RISK_STATE", str(exc)) from exc
        if not risk_res.approved:
            raise EntryBlocked("RISK_REJECTED", "; ".join(risk_res.reasons))
        audit["risk_pct"] = risk_res.risk_pct

        # Pre-execution screenshot (linked to signal_id; trade row created upon verified execution)
        trade_id = f"trd-{defn.canonical}-{uuid.uuid4().hex[:10]}"
        if self._on_screenshot and audit["attempt"] == 1:
            try:
                self._on_screenshot(signal, None, "PRE_EXECUTION")
            except Exception as exc:
                logger.warning("Pre-execution screenshot failed: %s", exc)

        if spec.immediate_fill is None:
            raise EntryBlocked("NO_FILL_POLICY", "No verified IOC or FOK policy")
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
        audit["request"] = request
        before_check = perf_counter()
        try:
            ok_check, check_code, check_msg = self._mt5.order_check(
                request, min_projected_margin_level=self.settings.risk.min_margin_level_pct,
            )
        except (ConnectionError, TimeoutError) as exc:
            raise EntryBlocked("ORDER_CHECK_UNAVAILABLE", str(exc), retryable=True) from exc
        preflight_ms = (perf_counter() - before_check) * 1000
        audit["order_check"] = {"retcode": check_code, "comment": check_msg, "elapsed_ms": preflight_ms}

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
            raise EntryBlocked(
                "ORDER_CHECK_REJECTED", f"order_check failed ({check_code}): {check_msg}",
                retcode=check_code, retryable=check_code in RETRYABLE_CHECK_CODES,
            )

        if not self._reserve(signal, trade_id, request):
            raise EntryBlocked("INTENT_CONFLICT", "Duplicate or unresolved entry intent")

        before_send = perf_counter()
        final_check_passed = False

        def final_check():
            nonlocal before_send, final_check_passed
            self._final_entry_check(
                signal, mapped, now_utc, now, allowed, account, open_positions,
                snapshot, reference.quote, audit,
            )
            final_check_passed = True
            before_send = perf_counter()

        try:
            result = self._mt5.order_send(request, expected_account=account, before_submit=final_check)
        except Exception as exc:
            if not final_check_passed:
                # The adapter runs final validation before it can submit the request.
                self._release_intent(trade_id)
                raise
            self._state(trade_id, "UNCERTAIN")
            raise EntryBlocked("SEND_UNCERTAIN", f"Order status uncertain: {exc}") from exc
        audit["order_send"] = {
            **(result.raw or {}), "retcode": result.retcode, "comment": result.comment,
            "order": result.order, "deal": result.deal, "volume": result.volume, "request_id": result.request_id,
        }
        send_ms = (perf_counter() - before_send) * 1000
        exec_ok = result.retcode in (TRADE_RETCODE_DONE, TRADE_RETCODE_DONE_PARTIAL) and result.order > 0

        confirmed_no_fill = not (result.order or result.deal or result.volume)
        local_rejection = result.raw.get("local_rejection")
        definitive_rejection = confirmed_no_fill and bool(result.raw) and result.retcode in DEFINITIVE_REJECTION_CODES
        retryable = definitive_rejection and result.retcode in RETRYABLE_SEND_CODES
        retry = retryable and audit["attempt"] < audit["max_attempts"]
        if not (retry or local_rejection):
            self._state(trade_id, "REJECTED" if definitive_rejection else "UNCERTAIN", result)
        # 12. Verify actual broker execution
        verified_pos = None
        if exec_ok:
            try:
                positions = self._mt5.get_positions(symbol=mapped.broker_symbol, magic=self.settings.mt5.magic_number)
            except ConnectionError:
                raise EntryBlocked("FILL_UNVERIFIED", "Fill verification unavailable", retcode=result.retcode)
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
            if retry or local_rejection:
                self._release_intent(trade_id)
            raise EntryBlocked(
                local_rejection or ("ORDER_SEND_REJECTED" if definitive_rejection else "SEND_UNCERTAIN"),
                f"order_send {result.retcode}: {result.comment}",
                retryable=retryable, retcode=result.retcode,
            )

        # 13. Record trade in SQLite before execution audit row (satisfies FK)
        if (not verified_pos or verified_pos.volume <= 0 or verified_pos.price_open <= 0
                or verified_pos.volume > risk_res.volume + 1e-8
                or any(p.ticket == verified_pos.ticket for p in open_positions)):
            raise EntryBlocked(
                "FILL_UNVERIFIED", "Unverified fill, further entries locked pending reconciliation",
                retcode=result.retcode,
            )
        actual_ticket = verified_pos.ticket
        actual_price = verified_pos.price_open
        actual_volume = verified_pos.volume
        protected = bracket_matches(verified_pos, sl_price, tp_price, spec.trade_tick_size)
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
