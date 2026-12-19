"""Centralized portfolio risk manager using actual MT5 broker specs and correlation/exposure limits."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone

from fx_trading_platform.config.instruments import classify_instrument, InstrumentDefinition, get_instrument_definition
from fx_trading_platform.config.settings import RiskSettings, SessionSettings
from fx_trading_platform.database.repository import TradingRepository
from fx_trading_platform.mt5.models import AccountInfoData, PositionInfoData, SymbolSpec
from fx_trading_platform.risk_management.drawdown import reconcile
from fx_trading_platform.signals.signal_engine import SignalDecision, UnifiedSignal

MIN_ENTRY_LOTS = 0.01


@dataclass(frozen=True)
class RiskValidationResult:
    approved: bool
    volume: float
    risk_amount: float
    risk_pct: float
    reasons: list[str] = field(default_factory=list)


class PortfolioRiskManager:
    """Validates every trade against equity, exposure, correlation, drawdown, margin, and session limits."""

    @staticmethod
    def validate_management(
        *, direction: str, quote: float, current_stop: float, current_target: float, position_volume: float,
        spec: SymbolSpec, proposed_stop: float | None = None, proposed_target: float | None = None,
        close_volume: float = 0, emergency: bool = False, spread_ok: bool = True, entry_price: float | None = None,
    ) -> str | None:
        """Approve a risk-reducing mutation without applying new-position exposure rules to an exit."""
        if emergency or not spread_ok:
            return "Emergency or unavailable executable spread"
        if direction not in ("BUY", "SELL") or not spec.is_valid() or not all(
            math.isfinite(x) and x > 0 for x in (quote, current_stop, position_volume)
        ):
            return "Invalid broker position or specification"
        if not all(math.isfinite(x) and x >= 0 for x in (current_target, close_volume)):
            return "Invalid broker target or closing volume"
        side = 1 if direction == "BUY" else -1
        if side * (quote - current_stop) <= 0 or (current_target and side * (current_target - quote) <= 0):
            return "Broker protection has reached the executable quote"
        if close_volume > 0:
            units = close_volume / spec.volume_step
            remainder = round(position_volume - close_volume, 8)
            if (proposed_stop is not None or proposed_target is not None or close_volume < spec.volume_min
                    or close_volume > min(position_volume, spec.volume_max)
                    or not math.isclose(units, round(units), abs_tol=1e-7, rel_tol=0)
                    or 0 < remainder < spec.volume_min):
                return "Closing volume violates broker size or step"
            return None
        if proposed_stop is None and proposed_target is None:
            return "No position change requested"
        if proposed_stop is not None and (not math.isfinite(proposed_stop) or side * (proposed_stop - current_stop) <= 0):
            return "Proposed stop must improve protection"
        if proposed_target is not None and (not math.isfinite(proposed_target) or proposed_target <= 0
                                            or proposed_target == current_target):
            return "Invalid or unchanged target"
        if (proposed_target is not None and current_target and side * (proposed_target - current_target) > 0
                and (entry_price is None or side * ((proposed_stop if proposed_stop is not None else current_stop)
                                                   - entry_price) < -1e-10)):
            return "Target extension requires a stop at entry or better"
        stop = proposed_stop if proposed_stop is not None else current_stop
        target = proposed_target if proposed_target is not None else current_target
        minimum = max(spec.min_stop_distance(), spec.trade_freeze_level * spec.point)
        if min(side * (quote - current_stop), side * (quote - stop)) <= minimum or (
            current_target and side * (current_target - quote) <= minimum
        ) or (target and side * (target - quote) <= minimum):
            return "Protective order violates broker stop or freeze distance"
        if any(price and not math.isclose(price, spec.normalize_price(price), rel_tol=0, abs_tol=1e-9)
               for price in (stop, target)):
            return "Protective order violates broker tick size"
        return None

    def __init__(
        self,
        risk_settings: RiskSettings,
        session_settings: SessionSettings,
        repository: TradingRepository,
        magic_number: int,
        mt5_client=None,
    ) -> None:
        self.risk = risk_settings
        self.sessions = session_settings
        self._repo = repository
        self.settlements = None
        self.breach = ""
        self._mt5 = mt5_client
        self.history_error = ""
        self.magic_number = magic_number
        self.daily_locked = self.drawdown_locked = False
        self._peak_equity: float = 0.0
        self._day_start_equity: float = 0.0
        self._day_key: str = ""

    def update_equity_baselines(self, account: AccountInfoData, now_utc: datetime | None = None) -> tuple[float, float]:
        """Track high-water mark drawdown and daily loss drawdown."""
        dt = now_utc or datetime.now(timezone.utc)
        day = dt.astimezone(timezone.utc).date().isoformat()
        if not math.isfinite(account.equity) or not math.isfinite(account.balance):
            raise ValueError("Non-finite account valuation")
        if not isinstance(self._repo, TradingRepository):
            return self._observe(day, account)

        mode = "LIVE" if account.is_real else "DEMO"
        identity = (account.server, account.login, account.currency, account.trade_mode)
        if not self._repo.bind_ledger(mode, account):
            raise ValueError("Ledger bound to another broker account or incomplete identity")
        with self._repo.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM account_guard WHERE mode=?", (mode,)).fetchone()
            if self._mt5 is not None:
                try:
                    deals = self._mt5.get_history_deals(datetime(1970, 1, 1, tzinfo=timezone.utc),
                                                        datetime.now(timezone.utc), strict=True)
                    latest = self._mt5.get_account_info()
                    if (latest is None or latest.ledger_identity != account.ledger_identity
                            or latest.balance != account.balance or latest.credit != account.credit):
                        raise ValueError("Broker account changed during reconciliation")
                    levels, result = reconcile(conn, mode, row, account, deals, day, self.risk)
                except (ValueError, OverflowError, TypeError, AttributeError) as exc:
                    self.settlements = None
                    self.history_error = str(exc)
                    self.daily_locked, self.drawdown_locked = row["daily_locked"], row["drawdown_locked"]
                    previous = conn.execute("SELECT daily_pct,total_pct FROM drawdown_checkpoint WHERE mode=?",
                                            (mode,)).fetchone()
                    if previous:
                        return tuple(previous)
                    def legacy_loss(base):
                        return max(0., 100 * (base - account.equity) / base) if base > 0 else 0.
                    return legacy_loss(row["baseline"]), legacy_loss(row["peak"])
                self.settlements = levels.settlements
                self.breach = levels.breach
                self.history_error = ""
                self.daily_locked, self.drawdown_locked = levels.daily_locked, levels.drawdown_locked
                return result
            if row:
                if tuple(row)[1:5] != identity:
                    raise ValueError("Ledger bound to another broker account")
                self._day_key, self._day_start_equity, self._peak_equity = tuple(row)[5:8]
                self.daily_locked, self.drawdown_locked = tuple(row)[8:]
            else:
                self._day_key = ""
                self._peak_equity = 0.0
                self.drawdown_locked = False
            result = self._observe(day, account)
            conn.execute("INSERT OR REPLACE INTO account_guard VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (mode, *identity, day, self._day_start_equity, self._peak_equity,
                          self.daily_locked, self.drawdown_locked))
            return result

    def _observe(self, day, account):
        if day < self._day_key:
            raise ValueError("Stale account observation")
        if day != self._day_key:
            self._day_key = day
            self._day_start_equity = max(account.balance, account.equity)
            self.daily_locked = False
        self._peak_equity = max(self._peak_equity, self._day_start_equity, account.equity)

        def loss(base):
            return max(0., 100 * (base - account.equity) / base) if base > 0 else 100.

        daily, total = loss(self._day_start_equity), loss(self._peak_equity)
        self.daily_locked |= daily >= self.risk.daily_loss_limit_pct
        self.drawdown_locked |= total >= self.risk.max_drawdown_pct
        return daily, total

    def calculate_position_size(
        self,
        equity: float,
        entry_price: float,
        sl_price: float,
        spec: SymbolSpec,
        defn: InstrumentDefinition,
        risk_pct: float | None = None,
        stressed_per_lot: float = 0.,
    ) -> tuple[float, float, str]:
        """
        Compute broker-accurate lot size from equity, SL distance, and broker tick_size/tick_value.
        Never reuses Forex assumptions for XAUUSD/XAGUSD and never rounds up past risk limit.
        """
        eff_risk_pct = risk_pct if risk_pct is not None else self.risk.risk_per_trade_pct
        risk_amount = equity * (eff_risk_pct / 100.0)
        sl_dist = abs(entry_price - sl_price)
        if sl_dist <= 0 or spec.trade_tick_size <= 0 or spec.trade_tick_value <= 0:
            return 0.0, 0.0, "Invalid SL distance or broker tick specification"

        ticks_at_risk = sl_dist / spec.trade_tick_size
        loss_per_lot = max(ticks_at_risk * spec.trade_tick_value, stressed_per_lot)
        if loss_per_lot <= 0:
            return 0.0, 0.0, "Computed zero loss per lot"

        raw_lots = risk_amount / loss_per_lot
        step = spec.volume_step
        minimum_lots = max(MIN_ENTRY_LOTS, spec.volume_min)
        fixed_lots = self.risk.fixed_lot_size
        if fixed_lots:
            if (not minimum_lots <= fixed_lots <= spec.volume_max
                    or not math.isclose(fixed_lots / step, round(fixed_lots / step), rel_tol=0, abs_tol=1e-7)):
                return 0.0, 0.0, f"Fixed lot size {fixed_lots:g} is invalid for {defn.canonical} (min {minimum_lots:g}, max {spec.volume_max:g}, step {step:g})"
            if fixed_lots > raw_lots + 1e-9:
                return 0.0, 0.0, f"Fixed lot size {fixed_lots:g} exceeds the per-trade risk limit"
            return fixed_lots, round(fixed_lots * loss_per_lot, 2), "OK"
        floored_lots = math.floor(raw_lots / step + 1e-9) * step
        precision = max(0, len(f"{step:.8f}".rstrip("0").split(".")[1]) if "." in f"{step:.8f}" else 0)
        lots = min(round(floored_lots, precision), spec.volume_max)

        if lots < minimum_lots:
            return 0.0, 0.0, (
                f"No allowed lot size for {defn.canonical} within the {risk_amount:.4f} account-currency risk budget "
                f"(minimum {minimum_lots:g} lots, broker maximum {spec.volume_max:g})"
            )

        actual_risk = round(lots * loss_per_lot, 2)
        return lots, actual_risk, "OK"

    def validate_trade(
        self,
        signal: UnifiedSignal,
        defn: InstrumentDefinition,
        spec: SymbolSpec,
        account: AccountInfoData,
        open_positions: list[PositionInfoData],
        now_utc: datetime | None = None,
        *, broker=None,
    ) -> RiskValidationResult:
        """Centralized pre-execution risk validation."""
        dt = now_utc or datetime.now(timezone.utc)
        reasons: list[str] = []

        if signal.decision not in (SignalDecision.BUY, SignalDecision.SELL):
            return RiskValidationResult(False, 0.0, 0.0, 0.0, ["Signal decision is not actionable"])
        if signal.entry_price is None or signal.sl_price is None or signal.tp1_price is None:
            return RiskValidationResult(False, 0.0, 0.0, 0.0, ["Missing entry/SL/TP prices"])
        if (signal.risk_reward or 0.0) + 1e-6 < self.risk.min_risk_reward:
            reasons.append(f"R:R {signal.risk_reward} below minimum {self.risk.min_risk_reward}")

        # 1. Session check
        if self.sessions.enforce_sessions:
            if defn.is_gold and not (self.sessions.gold_utc_start_hour <= dt.hour < self.sessions.gold_utc_end_hour):
                reasons.append(f"Outside Gold trading hours ({self.sessions.gold_utc_start_hour}-{self.sessions.gold_utc_end_hour} UTC)")
            elif not defn.is_gold and not (self.sessions.forex_utc_start_hour <= dt.hour <= self.sessions.forex_utc_end_hour):
                reasons.append("Outside Forex trading session")

        # 2. Drawdown & Daily loss
        daily_dd, max_dd = self.update_equity_baselines(account, dt)
        if self.history_error:
            reasons.append(f"Drawdown history unavailable ({self.history_error})")
        elif self.daily_locked:
            msg = f"Daily loss lock active (current {daily_dd:.2f}%, limit {self.risk.daily_loss_limit_pct:.2f}%)"
            if daily_dd < self.risk.daily_loss_limit_pct:
                msg = f"Previous daily breach held until UTC rollover (current {daily_dd:.2f}%)"
            reasons.append(msg)
            self._repo.insert_risk_event("DAILY_LOSS_LIMIT", "CRITICAL", msg, "BLOCK_NEW_ENTRIES", defn.canonical)
        if self.drawdown_locked and not self.history_error:
            msg = f"Max drawdown lock active (current {max_dd:.2f}%, limit {self.risk.max_drawdown_pct:.2f}%)"
            if max_dd < self.risk.max_drawdown_pct:
                msg = (f"Historical drawdown lock ({self.breach or 'origin unavailable'}). "
                       f"Current {max_dd:.2f}%, limit {self.risk.max_drawdown_pct:.2f}%. Manual review required.")
            reasons.append(msg)
            self._repo.insert_risk_event("MAX_DRAWDOWN", "CRITICAL", msg, "BLOCK_NEW_ENTRIES", defn.canonical)

        # 3. Consecutive losses protection
        if isinstance(self._repo, TradingRepository):
            with self._repo.connection() as conn:
                recent_closed = conn.execute(
                    """SELECT profit + commission + swap AS profit FROM trades
                       WHERE mode=? AND status='CLOSED' ORDER BY closed_at DESC, rowid DESC LIMIT 20""",
                    (signal.mode,),
                ).fetchall()
        else:
            recent_closed = self._repo.get_trades(limit=20, mode=signal.mode)
        consec_losses = 0
        for t in recent_closed:
            if float(t["profit"]) < 0:
                consec_losses += 1
            else:
                break
        if isinstance(self._repo, TradingRepository) and consec_losses == len(recent_closed) < 20:
            reset = self._repo.get_config("strategy_learning_reset", {})
            consec_losses += reset.get("loss_streaks", {}).get(signal.mode, 0)
        if consec_losses >= self.risk.max_consecutive_losses:
            msg = f"Consecutive loss guard active ({consec_losses} losses in a row)"
            reasons.append(msg)
            self._repo.insert_risk_event("CONSECUTIVE_LOSS_GUARD", "WARNING", msg, "BLOCK_NEW_ENTRIES", defn.canonical)

        # 4. Margin protection
        if account.margin > 0 and account.margin_level < self.risk.min_margin_level_pct:
            reasons.append(f"Margin level {account.margin_level:.1f}% below min {self.risk.min_margin_level_pct:.1f}%")
        if account.margin_free <= 0:
            reasons.append("No free margin available")

        # 5. Simultaneous positions & duplicate check
        bot_positions = [p for p in open_positions if p.magic == self.magic_number]
        if len(bot_positions) >= self.risk.max_simultaneous_positions:
            reasons.append(f"Max simultaneous positions ({self.risk.max_simultaneous_positions}) reached")

        for p in bot_positions:
            if p.symbol == signal.broker_symbol:
                reasons.append(f"Duplicate position guard: already holding {signal.broker_symbol} (ticket={p.ticket})")

        try:
            stressed = broker.stop_loss_amount(signal.broker_symbol, int(signal.direction == "SELL"),
                                               spec.volume_min, signal.entry_price, signal.sl_price,
                                               self.risk) / spec.volume_min if broker else (
                abs(signal.entry_price - signal.sl_price) / spec.trade_tick_size * spec.trade_tick_value
            )
        except ValueError as exc:
            return RiskValidationResult(False, 0., 0., 0., [str(exc)])

        # 6. Position sizing
        lots, risk_amount, size_msg = self.calculate_position_size(
            equity=account.equity,
            entry_price=signal.entry_price,
            sl_price=signal.sl_price,
            spec=spec,
            defn=defn, stressed_per_lot=stressed,
        )
        if lots <= 0:
            reasons.append(size_msg)

        new_risk_pct = (risk_amount / account.equity * 100.0) if account.equity > 0 else 0.0

        # 7. Aggregate open risk, currency exposure, and Gold exposure
        open_trades_db = {t["ticket"]: t for t in self._repo.get_open_trades(mode=signal.mode) if t.get("ticket")}
        agg_risk_pct = 0.0
        currency_exposure: dict[str, float] = {}
        gold_risk_pct = 0.0

        currency_margin = {}
        margin_limit = self.risk.max_currency_margin_pct * account.equity / 100

        def add_margin(instrument, symbol, side, volume, price):
            if not margin_limit:
                return
            try:
                required = broker.standalone_margin(symbol, side, volume, price)
            except (ValueError, AttributeError, ConnectionError):
                reasons.append(f"Cannot verify standalone margin for {symbol}")
                return
            for leg in (instrument.base_currency, instrument.quote_currency):
                currency_margin[leg] = currency_margin.get(leg, 0.) + required

        if lots > 0:
            add_margin(defn, signal.broker_symbol, int(signal.direction == "SELL"), lots, signal.entry_price)
        signed = {}
        for p in open_positions:
            db_t = open_trades_db.get(p.ticket)
            if not broker or account.equity <= 0:
                reasons.append("Cannot verify open risk")
                continue
            try:
                amount = broker.stop_loss_amount(p.symbol, p.type, p.volume, p.price_current, p.sl, self.risk)
            except ValueError as exc:
                reasons.append(str(exc))
                continue
            pos_risk = amount * 100 / account.equity
            agg_risk_pct += pos_risk
            p_def = get_instrument_definition(db_t["symbol"]) if db_t else None
            if p_def is None:
                held_spec = broker.get_symbol_spec(p.symbol, select_symbol=False)
                if held_spec:
                    p_def = classify_instrument(held_spec.currency_base, held_spec.currency_profit,
                                                held_spec.trade_calc_mode)
            if not p_def:
                reasons.append(f"Unknown currency exposure for {p.symbol}")
            else:
                add_margin(p_def, p.symbol, p.type, p.volume, p.price_current)
                direction = 1 if p.direction == "BUY" else -1
                for leg, sign in ((p_def.base_currency, direction), (p_def.quote_currency, -direction)):
                    signed[leg] = signed.get(leg, 0.) + sign * pos_risk
                if p_def.is_gold:
                    gold_risk_pct += pos_risk
                currency_exposure[p_def.base_currency] = currency_exposure.get(p_def.base_currency, 0.0) + pos_risk
                currency_exposure[p_def.quote_currency] = currency_exposure.get(p_def.quote_currency, 0.0) + pos_risk

        for leg in (defn.base_currency, defn.quote_currency):
            if currency_margin.get(leg, 0.) > margin_limit + 1e-8:
                reasons.append(f"Gross {leg} standalone margin exceeds {margin_limit:.2f} {account.currency}")
        self.last_exposure = {"currency_margin": currency_margin, "signed_stop_risk_pct": signed, "gross_stop_risk_pct": agg_risk_pct,
                              "double_loss_stress_pct": 2 * (agg_risk_pct + new_risk_pct)}
        if agg_risk_pct + new_risk_pct > self.risk.max_aggregate_open_risk_pct + 1e-6:
            reasons.append(
                f"Aggregate open risk {agg_risk_pct + new_risk_pct:.2f}% exceeds limit {self.risk.max_aggregate_open_risk_pct:.2f}%"
            )

        if defn.is_gold and gold_risk_pct + new_risk_pct > self.risk.max_gold_exposure_pct + 1e-6:
            reasons.append(f"Gold exposure {gold_risk_pct + new_risk_pct:.2f}% exceeds limit {self.risk.max_gold_exposure_pct:.2f}%")

        for ccy in (defn.base_currency, defn.quote_currency):
            projected = currency_exposure.get(ccy, 0.0) + new_risk_pct
            if projected > self.risk.max_currency_exposure_pct + 1e-6:
                reasons.append(f"Correlated {ccy} exposure {projected:.2f}% exceeds limit {self.risk.max_currency_exposure_pct:.2f}%")

        if reasons:
            self._repo.insert_risk_event(
                "TRADE_REJECTED_BY_RISK",
                "WARNING",
                "; ".join(reasons),
                "REJECT_ORDER",
                defn.canonical,
                {"signal_id": signal.signal_id, "score": signal.score},
            )
            return RiskValidationResult(False, 0.0, risk_amount, round(new_risk_pct, 3), reasons)

        return RiskValidationResult(True, lots, risk_amount, round(new_risk_pct, 3), ["Risk checks passed"])
