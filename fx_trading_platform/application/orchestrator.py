"""Central trading desk orchestrator coordinating data, analysis, signals, risk, execution, and monitoring."""

from __future__ import annotations

import logging
import json
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta, timezone
from enum import Enum
from functools import partial
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore, Lock
from typing import Any

import pandas as pd
from apscheduler.schedulers.background import BackgroundScheduler
from fx_trading_platform.application.events import MarketStream
from fx_trading_platform.application.lease import try_lease

from fx_trading_platform.charting import ChartScreenshotGenerator
from fx_trading_platform.backtesting import BacktestConfig, BacktestEngine, BacktestResult, WalkForwardReport
from fx_trading_platform.backtesting.backtest_engine import management_metrics
from fx_trading_platform.backtesting.inputs import recent_frames, recorded_context
from fx_trading_platform.config import AppSettings, TradingMode, load_settings
from fx_trading_platform.config.settings import apply_analysis_configuration
from fx_trading_platform.config.logging_config import configure_logging
from fx_trading_platform.currency_strength import CurrencyStrengthEngine
from fx_trading_platform.database import TradingRepository
from fx_trading_platform.economic_calendar import EconomicCalendarService
from fx_trading_platform.execution import OrderExecutor
from fx_trading_platform.execution.order_executor import EntryBlocked
from fx_trading_platform.financial_engineering.director import FinancialAnalysis, FinancialEngineerIntelligenceDirector
from fx_trading_platform.financial_engineering.experience import (
    decision_context, entry_experience, learn_setups, management_lessons, policy_version, similar_experience,
)
from fx_trading_platform.financial_engineering.optimization import (
    StrategyPeriodChange, assess_proposal, configuration_baseline,
)
from fx_trading_platform.financial_engineering.reviews import review_trade
from fx_trading_platform.fundamental_analysis import FundamentalAnalysisEngine
from fx_trading_platform.gold_analysis import GoldAnalysisEngine
from fx_trading_platform.market_data import MarketDataService, MarketSnapshot
from fx_trading_platform.financial_engineering.shadow import observe, record_dispositions
from fx_trading_platform.financial_engineering.allocation import aligned_correlations, priority, redundant_exposure
from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS
from fx_trading_platform.mt5 import MT5BackendProtocol, MT5Client, SymbolMapper
from fx_trading_platform.news_intelligence import NewsIntelligenceService
from fx_trading_platform.notifications import NotificationService
from fx_trading_platform.risk_management import PortfolioRiskManager
from fx_trading_platform.signals import SignalDecision, SignalEngine, UnifiedSignal
from fx_trading_platform.strategies.additional import ADDITIONAL_STRATEGIES
from fx_trading_platform.technical_analysis import MultiTimeframeAnalyzer, MTFAnalysisResult
from fx_trading_platform.trade_monitoring import PositionMonitor
from fx_trading_platform.trade_monitoring.intelligence import PositionContext

logger = logging.getLogger("fx_trading_platform.orchestrator")


class BotStatus(str, Enum):
    STOPPED = "STOPPED"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    EMERGENCY_STOPPED = "EMERGENCY_STOPPED"


@dataclass(frozen=True)
class CycleSummary:
    timestamp: str
    mt5_connected: bool
    instruments_scanned: int
    signals_generated: int
    actionable_signals: int
    trades_executed: int
    closed_trades_detected: int
    errors: list[str] = field(default_factory=list)


class TradingOrchestrator:
    """Wires and manages all layered services with dependency injection."""

    def __init__(
        self,
        settings: AppSettings | None = None,
        mt5_backend: MT5BackendProtocol | None = None,
        news_http_getter: Any = None,
        calendar_http_getter: Any = None,
    ) -> None:
        self.settings = settings or load_settings()
        self.settings.ensure_directories()

        self.repository = TradingRepository(self.settings.resolved_db_path)
        self.reload_analysis_settings()
        configure_logging(self.settings.resolved_logs_dir, self.settings.log_level, self.repository)

        self.notifier = NotificationService(self.settings.notifications)
        self.mt5_client = MT5Client(
            self.settings.mt5, backend=mt5_backend,
            order_mode=lambda: self.settings.trading_mode,
        )
        self.symbol_mapper = SymbolMapper(self.mt5_client)
        self.market_data = MarketDataService(
            self.mt5_client,
            self.repository,
            max_tick_age_seconds=self.settings.mt5.max_tick_age_seconds,
        )

        self.mtf_analyzer = MultiTimeframeAnalyzer()
        self.gold_engine = GoldAnalysisEngine()
        self.news_service = NewsIntelligenceService(
            self.settings.news,
            self.repository,
            http_getter=news_http_getter,
        )
        self.calendar_service = EconomicCalendarService(
            self.settings.news,
            self.repository,
            http_getter=calendar_http_getter,
        )
        self.fundamental_engine = FundamentalAnalysisEngine(self.repository)
        self.strength_engine = CurrencyStrengthEngine(self.repository)
        self.signal_engine = SignalEngine(self.settings.signals)
        self.financial_director = FinancialEngineerIntelligenceDirector()
        self._calibration_attempts: dict[str, int] = {}
        self.risk_manager = PortfolioRiskManager(
            self.settings.risk,
            self.settings.sessions,
            self.repository,
            magic_number=self.settings.mt5.magic_number,
        )
        self.chart_generator = ChartScreenshotGenerator(
            self.settings.resolved_screenshots_dir,
            self.repository,
        )
        self.executor = OrderExecutor(
            settings=self.settings,
            mt5_client=self.mt5_client,
            market_data=self.market_data,
            risk_manager=self.risk_manager,
            repository=self.repository,
            on_execution_screenshot=self._capture_lifecycle_chart,
        )
        self.executor.calendar_allowed = lambda mapped, at: (
            self.calendar_service.health(at) == "AVAILABLE"
            and not self.calendar_service.is_in_blackout(
                [mapped.definition.base_currency, mapped.definition.quote_currency], now_utc=at,
            )[0]
        )
        self.executor.entry_allowed = lambda: self.status not in (BotStatus.EMERGENCY_STOPPED, BotStatus.PAUSED)
        self.position_monitor = PositionMonitor(
            mt5_client=self.mt5_client,
            symbol_mapper=self.symbol_mapper,
            repository=self.repository,
            risk_settings=self.settings.risk,
            magic_number=self.settings.mt5.magic_number,
            mode=self.settings.trading_mode.value,
            on_position_closed=self._handle_position_closed,
            management=self.settings.trade_management,
            market_data=self.market_data,
            can_manage=lambda: self.status != BotStatus.EMERGENCY_STOPPED,
            clock=(lambda: datetime.now(timezone.utc)) if mt5_backend is None else None,
        )

        self.status: BotStatus = BotStatus.STOPPED
        self._scheduler: BackgroundScheduler | None = None
        self.stream: MarketStream | None = None
        self._scheduler_lease = None
        self._scheduler_lock = Lock()
        self._cycle_lock = Lock()
        self._auxiliary = None
        self._auxiliary_slots = BoundedSemaphore(48)
        self.scan_interval_seconds = 60
        self.start_error: str | None = None
        self._last_cycle: CycleSummary | None = None
        self._last_news_refresh: datetime | None = None
        self._latest_snapshots: dict[str, MarketSnapshot] = {}
        self._latest_mtf: dict[str, MTFAnalysisResult] = {}
        self._latest_dfs: dict[str, dict[str, Any]] = {}
        self._latest_signals: dict[str, UnifiedSignal] = {}
        self.latest_financial_analyses: dict[str, FinancialAnalysis] = {}
        self._latest_fund_summaries: dict[str, str] = {}
        self._latest_news_headlines: list[str] = []

    def initialize(
        self, *, follow_mt5_account: bool = False, persist_control_state: bool = True,
        require_account_mode: bool = False,
    ) -> bool:
        """Connect to MT5, discover broker symbols, and run startup position reconciliation."""
        ok = self.mt5_client.connect(broker_wait_seconds=20 if require_account_mode else 0)
        if not ok:
            self.notifier.notify("MT5 Disconnected", self.mt5_client.last_error_msg or "Failed to connect", "ERROR")
            return False

        if follow_mt5_account:
            account = self.mt5_client.get_account_info()
            if account is None:
                self.mt5_client.last_error_msg = "Unable to identify the signed-in MT5 account."
                return False
            self.mt5_client.bind_account(account)
            self.settings.trading_mode = TradingMode.for_account(account.is_real)
            self.position_monitor.mode = self.settings.trading_mode.value
        elif require_account_mode:
            account = self.mt5_client.get_account_info()
            if account is None or TradingMode.for_account(account.is_real) != self.settings.trading_mode:
                self.mt5_client.last_error_msg = f"Sign in to an MT5 account matching {self.settings.trading_mode.value} mode."
                logger.error(self.mt5_client.last_error_msg)
                return False
            self.mt5_client.bind_account(account)

        account = self.mt5_client.get_account_info()
        if not account or TradingMode.for_account(account.is_real) != self.settings.trading_mode:
            return False
        self.mt5_client.bind_account(account)
        if not self.repository.bind_ledger(self.settings.trading_mode.value, account):
            self.mt5_client.last_error_msg = "Ledger bound to another broker account"
            return False
        self.symbol_mapper.discover(include_exotics=self.settings.enable_exotic_pairs)
        self.executor.reconcile_entry(account)
        self.position_monitor.reconcile(manage=False)
        self._review_closed_trades(datetime.now(timezone.utc))
        self.refresh_intelligence()
        if persist_control_state:
            self._persist_control_state()
        return True

    def start(
        self, interval_seconds: int | None = None, *, follow_mt5_account: bool = False,
        restore_controls: bool = False,
    ) -> bool:
        """Start background trading scheduler."""
        with self._scheduler_lock:
            self.start_error = None
            restored_status = BotStatus.RUNNING
            if self._scheduler is None:
                path = self.repository.db_path
                lease = try_lease(path.with_suffix(path.suffix + ".engine.lock"))
                if lease is None:
                    self.start_error = "A trading engine already owns this database."
                    return False
                try:
                    if restore_controls:
                        state = self.repository.get_config("bot_runtime_state") or {}
                        if state.get("status") in (BotStatus.PAUSED, BotStatus.EMERGENCY_STOPPED):
                            restored_status = BotStatus(state["status"])
                    if follow_mt5_account or not self.mt5_client.is_connected:
                        if not self.initialize(
                            follow_mt5_account=follow_mt5_account, persist_control_state=not restore_controls,
                            require_account_mode=restore_controls,
                        ):
                            self.start_error = self.mt5_client.last_error_msg or "MT5 connection failed."
                            return False
                    account = self.mt5_client.get_account_info()
                    if account is None or TradingMode.for_account(account.is_real) != self.settings.trading_mode:
                        self.start_error = f"Sign in to an MT5 account matching {self.settings.trading_mode.value} mode."
                        return False
                    if not self.repository.bind_ledger(self.settings.trading_mode.value, account):
                        self.start_error = "Broker identity cannot be verified for this ledger"
                        return False
                    self.mt5_client.bind_account(account)
                    if interval_seconds is not None:
                        self.scan_interval_seconds = interval_seconds
                    scheduler = BackgroundScheduler(timezone="UTC")
                    now = datetime.now(timezone.utc)
                    boundary = now.replace(second=2, microsecond=0) + timedelta(minutes=1)
                    if self.scan_interval_seconds in (60, 300):
                        if self.scan_interval_seconds == 300:
                            boundary += timedelta(minutes=(-boundary.minute) % 5)
                    else:
                        boundary = now + timedelta(seconds=self.scan_interval_seconds)
                    scheduler.add_job(
                        self._scheduled_reconciliation, "interval",
                        seconds=self.settings.trade_management.position_poll_seconds,
                        id="position_reconciliation", max_instances=1, coalesce=True, misfire_grace_time=3,
                    )
                    scheduler.add_job(
                        self._fallback_cycle, "interval", seconds=self.scan_interval_seconds,
                        next_run_time=boundary, id="trading_cycle", max_instances=1, coalesce=True, misfire_grace_time=None,
                    )
                    self.status = restored_status
                    self._auxiliary = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fx-reports")
                    self.notifier.dispatch = self._submit_report
                    scheduler.start()
                    self._scheduler = scheduler
                    self._scheduler_lease = lease
                    if self.settings.stream_token:
                        self.stream = MarketStream(
                            self.settings, account,
                            (m.broker_symbol for m in self.symbol_mapper.mapped_symbols.values()),
                            self._scheduled_reconciliation, self._stream_cycle,
                        )
                        self.stream.start()
                finally:
                    if self._scheduler_lease is None:
                        lease.close()
            self.status = restored_status
            self._persist_control_state()
            self.notifier.notify(
                "Bot Started", f"Trading desk: {self.status.value} in {self.settings.trading_mode.value} mode", "INFO",
            )
            return True

    def _fallback_cycle(self):
        stream = self.stream
        if stream is None or (not stream.healthy and self.settings.stream_fallback):
            self._scheduled_cycle()

    def _stream_cycle(self):
        if self.status == BotStatus.STOPPED:
            return True
        summary = self.run_cycle(scheduled=True)
        return summary.errors not in (["MT5 unavailable"], ["A scan is already in progress."])

    def _scheduled_reconciliation(self):
        """Poll managed tickets under the same mutation lease as the market scan."""
        if self.status == BotStatus.STOPPED:
            return
        if not self._cycle_lock.acquire(blocking=False):
            return False
        try:
            path = self.repository.db_path
            lease = try_lease(path.with_suffix(path.suffix + ".cycle.lock"))
            if lease is None:
                return False
            with lease:
                self._reconcile_broker(datetime.now(timezone.utc))
        finally:
            self._cycle_lock.release()

    def _reconcile_broker(self, now):
        """Called under the cycle lease, including between symbols of a long scan."""
        if self.stream and not self.mt5_client.ensure_connected():
            return 0
        account = self.mt5_client.get_account_info()
        if not account or TradingMode.for_account(account.is_real) != self.settings.trading_mode:
            return 0
        self.risk_manager.update_equity_baselines(account, now)
        self.executor.reconcile_entry(account)
        poll = self._poll_positions(now)
        stream = self.stream
        if stream and poll.open_bot_positions is not None:
            stream.positions = poll.open_bot_positions
            stream.held = frozenset(
                row["broker_symbol"] for row in self.repository.get_open_trades(mode=self.settings.trading_mode.value)
                if row["magic_number"] == self.settings.mt5.magic_number
            )
        if poll.closed_detected:
            self._submit_report(self._review_closed_trades, now, self.settings.trading_mode.value)
        return poll.closed_detected

    def _poll_positions(self, now):
        """Caller owns both the in-process lock and cross-process cycle lease."""
        return self.position_monitor.reconcile(
            now_utc=now, manage=self.status == BotStatus.RUNNING,
            poll_blackout=lambda instrument: self.calendar_service.health(now) != "AVAILABLE"
            or self.calendar_service.is_in_blackout(
                [instrument.base_currency, instrument.quote_currency], now_utc=now,
            )[0],
        )

    def _scheduled_cycle(self, retry: bool = False) -> None:
        if retry and self.stream and self.stream.healthy:
            return
        if self.status == BotStatus.STOPPED:
            return
        summary = self.run_cycle(scheduled=True)
        if summary.errors in (["MT5 unavailable"], ["A scan is already in progress."]):
            scheduler = self._scheduler
            next_attempt = datetime.now(timezone.utc) + timedelta(seconds=15)
            regular_job = scheduler.get_job("trading_cycle") if scheduler and scheduler.running else None
            if not retry and regular_job and next_attempt < regular_job.next_run_time:
                scheduler.add_job(
                    self._scheduled_cycle, "date", run_date=next_attempt, args=(True,),
                    id="trading_retry", replace_existing=True, misfire_grace_time=10,
                )
                logger.info("Scan deferred: %s. Retrying once in 15 seconds.", summary.errors[0])
            else:
                logger.info("Scan deferred: %s", summary.errors[0])
            return
        logger.info(
            "Scan complete: %d instruments, %d actionable signals, %d orders",
            summary.instruments_scanned, summary.actionable_signals, summary.trades_executed,
        )

    def pause(self) -> None:
        self.status = BotStatus.PAUSED
        self._persist_control_state()
        self.notifier.notify("Bot Paused", "New entries paused; monitoring continues", "WARNING")

    def resume(self) -> None:
        if self.status == BotStatus.EMERGENCY_STOPPED:
            logger.warning("Clearing emergency stop on explicit user resume.")
        self.status = BotStatus.RUNNING
        self._persist_control_state()
        self.notifier.notify("Bot Resumed", "Automated scanning resumed", "INFO")

    def stop(self, wait: bool = False, *, preserve_controls: bool = False) -> None:
        with self._scheduler_lock:
            if not preserve_controls or self.status not in (BotStatus.PAUSED, BotStatus.EMERGENCY_STOPPED):
                self.status = BotStatus.STOPPED
            if self._scheduler is not None:
                if self.stream:
                    self.stream.stop()
                    self.stream = None
                self._scheduler.shutdown(wait=wait)
                self._scheduler = None
                self.notifier.dispatch = None
                worker, self._auxiliary = self._auxiliary, None
                if worker:
                    worker.shutdown(wait=wait)
                self._scheduler_lease.close()
                self._scheduler_lease = None
            self._persist_control_state()
            self.notifier.notify("Bot Stopped", "Trading desk stopped cleanly", "INFO")

    def emergency_stop(self) -> None:
        """Immediately halt all new entries while keeping existing positions untouched."""
        self.status = BotStatus.EMERGENCY_STOPPED
        self._persist_control_state()
        self.repository.insert_risk_event(
            "EMERGENCY_STOP",
            "CRITICAL",
            "Emergency stop activated by operator; new entries blocked.",
            "HALT_NEW_ENTRIES",
        )
        self.notifier.notify("EMERGENCY STOP", "New entries halted immediately. Existing positions preserved.", "CRITICAL")

    def close_all_bot_positions(self, confirm_token: str) -> list[dict[str, Any]]:
        """Explicitly confirmed separate action to close all bot-magic positions."""
        if confirm_token != "CONFIRM_CLOSE_ALL_BOT_POSITIONS":
            raise ValueError("Invalid confirmation token for closing all positions.")
        results = []
        for pos in self.mt5_client.get_positions(magic=self.settings.mt5.magic_number):
            tick = self.mt5_client.get_tick(pos.symbol)
            spec = self.mt5_client.get_symbol_spec(pos.symbol)
            if not spec or spec.immediate_fill is None:
                results.append({"ticket": pos.ticket, "symbol": pos.symbol, "retcode": -1,
                                "comment": "No verified immediate filling policy"})
                continue
            if not tick:
                continue
            close_type = 1 if pos.direction == "BUY" else 0
            close_px = tick.bid if pos.direction == "BUY" else tick.ask
            res = self.mt5_client.order_send(
                {
                    "action": 1,
                    "position": pos.ticket,
                    "symbol": pos.symbol,
                    "volume": pos.volume,
                    "type": close_type,
                    "price": close_px,
                    "deviation": 30,
                    "magic": self.settings.mt5.magic_number,
                    "comment": "FXAI:EmergencyClose",
                    "type_time": 0,
                    "type_filling": spec.immediate_fill,
                }
            )
            results.append({"ticket": pos.ticket, "symbol": pos.symbol, "retcode": res.retcode, "comment": res.comment})
        self.position_monitor.reconcile(manage=False)
        return results

    def refresh_intelligence(self, now_utc: datetime | None = None) -> None:
        ref_now = now_utc or datetime.now(timezone.utc)
        self.news_service.refresh(now_utc=ref_now)
        self.calendar_service.refresh(ref_now)
        self._last_news_refresh = ref_now

    def backtest(self, symbol: str, *, walk_forward: bool = False) -> BacktestResult | WalkForwardReport:
        """Run the historical pipeline with the current saved settings and archived calendar."""
        frozen = self._replay_settings()
        frames, mapped, windows, context_at = self._replay_inputs(symbol, frozen)
        engine = BacktestEngine(settings=frozen, load_saved_settings=False)
        args = (frames, mapped.definition, mapped.spec, BacktestConfig.operational(frozen), windows, context_at)
        if walk_forward:
            return engine.walk_forward(*args)
        result = engine.run(*args)
        if not result.missing_timeframes and not frames["M5"].empty:
            candles = frames["M5"]
            try:
                self.repository.save_replay_research(
                    result, pd.Timestamp(candles.timestamp.min()).to_pydatetime(),
                    pd.Timestamp(candles.timestamp.max()).to_pydatetime(), configuration_baseline(frozen),
                )
            except Exception:
                logger.exception("Could not archive replay research for %s", symbol)
        return result

    def _research_task(self, callback, background):
        if not background:
            return callback()
        # Only immutable replay inputs cross this boundary. No worker calls MT5.
        with self._scheduler_lock:
            last = getattr(self, "_research_future", None)
            if last and not last.done():
                raise ValueError("A replay is already running.")
            worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fx-research")
            self._research_future = worker.submit(callback)
            worker.shutdown(wait=False)
            return self._research_future

    def compare_position_management(self, symbol: str, *, background=False):
        frozen = self._replay_settings()
        frames, mapped, windows, context_at = self._replay_inputs(symbol, frozen)
        cfg = BacktestConfig()

        def compare():
            engine = BacktestEngine(settings=frozen, load_saved_settings=False)
            results = engine.compare_management(frames, mapped.definition, mapped.spec, cfg, windows, context_at)
            rows = [{"Policy": name, **management_metrics(result)} for name, result in results.items()]
            candles = frames["M5"]
            self.repository.save_policy_comparison(symbol, {
                "mode": "BACKTEST", "symbol": symbol, "policy": policy_version(frozen, baseline=True),
                "settings": configuration_baseline(frozen), "costs": asdict(cfg), "spec": asdict(mapped.spec),
                "start": str(candles.timestamp.min()), "end": str(candles.timestamp.max()),
                "metrics": rows, **management_lessons(results),
            })
            return rows
        return self._research_task(compare, background)

    def compare_entry_policies(self, symbol: str) -> list[dict]:
        frozen = self._replay_settings()
        frames, mapped, windows, context_at = self._replay_inputs(symbol, frozen)
        engine = BacktestEngine(settings=frozen, load_saved_settings=False)
        results = [
            (name, engine.run(frames, mapped.definition, mapped.spec, BacktestConfig(entry_policy=policy),
                              windows, context_at))
            for name, policy in (
                ("Current", "current"),
                ("M5 retest", "m5_retest"),
                ("M15/M30 setup stop", "setup_stop"),
                ("H4/D1 target after clearance", "cleared_objective"),
            )
        ]
        baseline = results[0][1]
        if baseline.missing_timeframes:
            raise ValueError("Missing closed history for " + ", ".join(baseline.missing_timeframes))
        return [
            {
                "Policy": name,
                "Qualified hours": len(result.qualified_opportunities),
                "Filled hours": len(result.filled_opportunities),
                "Current fills missed": len(baseline.filled_opportunities - result.filled_opportunities),
                "New filled hours": len(result.filled_opportunities - baseline.filled_opportunities),
                "SL exits": sum(trade.exit_reason == "SL" for trade in result.trades),
                "TP exits": sum(trade.exit_reason == "TP" for trade in result.trades),
                "Net P&L": result.metrics.net_profit,
                "Average R": result.metrics.avg_r_multiple,
                "Max drawdown (%)": result.metrics.max_drawdown_pct,
            }
            for name, result in results
        ]

    def _replay_inputs(self, symbol: str, frozen, *, research_bars: int = 0):
        mapped = self.symbol_mapper.get(symbol)
        if mapped is None:
            raise ValueError(f"Symbol {symbol} unavailable on connected broker")
        frames = recent_frames(mapped, frozen, self.mt5_client, self.repository, datetime.now(timezone.utc), research_bars)
        windows, context = recorded_context(mapped, frozen, self.repository, frames)
        return frames, mapped, windows, context

    def _replay_settings(self):
        return BacktestEngine(settings=self.settings, repository=self.repository)._settings_snapshot()

    def research_configuration(self, symbol: str, research_bars: int = 3500, *, strategy: str | None = None, background=False):
        if not 500 <= research_bars <= 60000:
            raise ValueError("Research lookback must be between 500 and 60,000 M5 bars.")
        base = self._replay_settings()
        baseline = configuration_baseline(base)
        modified = base.model_copy(deep=True)
        period_change = None
        if strategy is None:
            modified.signals.min_signal_score = min(100.0, base.signals.min_signal_score + 2.5)
        else:
            strategy_class = next((cls for cls in ADDITIONAL_STRATEGIES if cls.name == strategy), None)
            if strategy_class is None or not base.signals.enabled_strategies.get(strategy):
                raise ValueError("Select an enabled opt-in strategy with a configurable lookback.")
            original = base.signals.strategy_periods.get(strategy, strategy_class.default_period)
            upper = 19 if strategy == "sessionbreak" else 120
            period_change = StrategyPeriodChange(strategy, original, min(upper, original + 2))
            if period_change.current == period_change.proposed:
                raise ValueError("The strategy is already at its maximum lookback.")
            modified.signals.strategy_periods = {**modified.signals.strategy_periods, strategy: period_change.proposed}
        keys = ("signal_settings", "trade_management", "risk_settings", "news_session_settings")
        stored = {key: self.repository.get_config(key) for key in keys}
        frames, mapped, windows, context_at = self._replay_inputs(symbol, base, research_bars=research_bars)
        candles = frames.get("M5")
        if candles is None or candles.empty:
            raise ValueError("M5 closed history is unavailable for research.")
        inputs = (frames, mapped.definition, mapped.spec, BacktestConfig(), windows, context_at)
        times = pd.to_datetime(candles.timestamp, utc=True).drop_duplicates().sort_values().reset_index(drop=True)
        if len(times) < 5:
            raise ValueError("Insufficient completed M5 bars.")
        test_start = times.iloc[int(.8 * len(times))].to_pydatetime()
        end = times.iloc[-1].to_pydatetime()

        def research():
            self.repository.reserve_holdout(mapped.definition.canonical, test_start, end, {
                "baseline": baseline, "candidate": configuration_baseline(modified), "costs": asdict(inputs[3]),
                "spec": asdict(mapped.spec), "split": [60, 20, 20], "method": "paired-days-v2",
            })
            reference = BacktestEngine(settings=base, load_saved_settings=False).walk_forward(*inputs)
            candidate = BacktestEngine(settings=modified, load_saved_settings=False).walk_forward(*inputs)
            proposal = assess_proposal(
                mapped.definition.canonical, times.iloc[0].to_pydatetime(), end, baseline, stored,
                reference, candidate, period_change=period_change,
            )
            self.repository.save_configuration_proposal(proposal)
            return proposal
        return self._research_task(research, background)

    def approve_research_proposal(self, proposal_id: str, *, confirmed: bool) -> None:
        with self._cycle_lock:
            self.reload_analysis_settings()
            self.repository.approve_configuration_proposal(
                proposal_id, configuration_baseline(self.settings), confirmed=confirmed,
            )
            self.reload_analysis_settings()

    def reload_analysis_settings(self) -> None:
        """Apply persisted configuration before the next scan or historical run."""
        apply_analysis_configuration(self.settings, self.repository)
        saved_risk = self.repository.get_config("risk_settings", {})
        if saved_risk:
            risk = self.settings.risk
            validated = type(risk).model_validate({**risk.model_dump(), **saved_risk})
            for field, value in validated.model_dump().items():
                setattr(risk, field, value)
        if hasattr(self, "signal_engine"):
            self.signal_engine.settings = self.settings.signals
            self.position_monitor.management = self.settings.trade_management

    def run_cycle(
        self,
        now_utc: datetime | None = None,
        instruments_limit: list[str] | None = None,
        *,
        scheduled: bool = False,
    ) -> CycleSummary:
        """Execute one complete scan -> analyze -> score -> risk -> execute -> monitor cycle."""
        ref_now = now_utc or datetime.now(timezone.utc)
        if self._cycle_lock.acquire(blocking=False):
            try:
                path = self.repository.db_path
                lease = try_lease(path.with_suffix(path.suffix + ".cycle.lock"))
                if lease is not None:
                    with lease:
                        return self._run_cycle(ref_now, instruments_limit, scheduled=scheduled, execution_time=now_utc)
            finally:
                self._cycle_lock.release()
        return CycleSummary(
            ref_now.strftime("%Y-%m-%dT%H:%M:%SZ"), self.mt5_client.is_connected,
            0, 0, 0, 0, 0, ["A scan is already in progress."],
        )

    def _run_cycle(
        self, ref_now: datetime, instruments_limit: list[str] | None, *, scheduled: bool,
        execution_time: datetime | None = None,
    ) -> CycleSummary:
        errors: list[str] = []

        if not self.mt5_client.ensure_connected():
            self.notifier.notify("MT5 Disconnected", "Halting new entries; preserving open positions", "CRITICAL")
            summary = CycleSummary(ref_now.strftime("%Y-%m-%dT%H:%M:%SZ"), False, 0, 0, 0, 0, 0, ["MT5 unavailable"])
            self._last_cycle = summary
            return summary

        acct = self.mt5_client.get_account_info()
        if (acct is None or TradingMode.for_account(acct.is_real) != self.settings.trading_mode
                or not self.repository.bind_ledger(self.settings.trading_mode.value, acct)):
            summary = CycleSummary(ref_now.strftime("%Y-%m-%dT%H:%M:%SZ"), True, 0, 0, 0, 0, 0,
                                   [f"MT5 account unavailable or does not match {self.settings.trading_mode.value} mode."])
            self._last_cycle = summary
            return summary

        if not self.symbol_mapper.mapped_symbols:
            self.symbol_mapper.discover(include_exotics=self.settings.enable_exotic_pairs)

        self.reload_analysis_settings()
        daily_dd, max_dd = self.risk_manager.update_equity_baselines(acct, ref_now)
        self.executor.reconcile_entry(acct)
        rec = self.position_monitor.reconcile(now_utc=ref_now, manage=False)

        # Refresh news & economic calendar periodically
        if (
            self._last_news_refresh is None or ref_now < self._last_news_refresh
            or (ref_now - self._last_news_refresh).total_seconds() >= self.settings.news.refresh_interval_minutes * 60
        ):
            try:
                self.refresh_intelligence(now_utc=ref_now)
            except Exception as exc:
                errors.append(f"Intelligence refresh error: {exc}")

        management_context = {}
        position_context = {}
        fresh_analysis: set[str] = set()

        # Record account snapshot
        if acct is not None:
            try:
                portfolio = self.mt5_client.get_positions()
                bot_pos = [p for p in portfolio if p.magic == self.settings.mt5.magic_number]
            except ConnectionError:
                summary = CycleSummary(ref_now.strftime("%Y-%m-%dT%H:%M:%SZ"), True, 0, 0, 0, 0,
                                       rec.closed_detected, ["Broker positions unavailable. Entries halted."])
                self._last_cycle = summary
                return summary
            self.repository.insert_account_snapshot(
                {
                    "balance": acct.balance,
                    "equity": acct.equity,
                    "margin": acct.margin,
                    "free_margin": acct.margin_free,
                    "margin_level": acct.margin_level,
                    "floating_pl": acct.profit,
                    "daily_drawdown_pct": daily_dd,
                    "max_drawdown_pct": max_dd,
                    "open_positions_count": len(bot_pos),
                    "mode": self.settings.trading_mode.value,
                    "captured_at": ref_now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
            )

        # A long scan owns the mutation lease. Service due polls between symbols.
        poll_interval = timedelta(seconds=self.settings.trade_management.position_poll_seconds)
        next_poll = ref_now + poll_interval
        polled_closures = 0

        def service_positions():
            nonlocal next_poll, polled_closures
            stream = self.stream
            if scheduled and stream and stream.urgent.is_set():
                stream.urgent.clear()
                at = datetime.now(timezone.utc)
                next_poll = at + poll_interval
                polled_closures += self._reconcile_broker(at)
            elif scheduled and bot_pos and self.status == BotStatus.RUNNING:
                at = datetime.now(timezone.utc)
                if at >= next_poll:
                    next_poll = at + poll_interval
                    polled_closures += self._poll_positions(at).closed_detected

        # Sync market data & MTF analysis across mapped instruments
        mapped_items = self.symbol_mapper.mapped_symbols
        target_symbols = instruments_limit or list(mapped_items.keys())
        for sym in target_symbols:
            service_positions()
            mapped = mapped_items.get(sym)
            if mapped is None:
                continue
            try:
                snap = self.market_data.get_live_snapshot(mapped, now_utc=ref_now)
                if snap is None:
                    continue
                self._latest_snapshots[sym] = snap

                dfs_by_tf = self._entry_frames(mapped, ref_now)
                if "H1" not in dfs_by_tf:
                    continue
                self._latest_dfs[sym] = dfs_by_tf
                mtf = self.mtf_analyzer.analyze_all(sym, dfs_by_tf)
                self._latest_mtf[sym] = mtf
                fresh_analysis.add(sym)

                h1_res = mtf.timeframes["H1"]
                self.repository.insert_technical_analysis(
                    {
                        "symbol": sym,
                        "timeframe": "H1",
                        "timestamp": h1_res.last_bar_time,
                        "market_condition": mtf.overall_condition.value,
                        "trend_direction": h1_res.indicators.trend_direction,
                        "trend_strength": h1_res.indicators.trend_strength,
                        "ema_20": h1_res.indicators.ema_20,
                        "ema_50": h1_res.indicators.ema_50,
                        "ema_100": h1_res.indicators.ema_100,
                        "ema_200": h1_res.indicators.ema_200,
                        "atr": h1_res.indicators.atr_14,
                        "rsi": h1_res.indicators.rsi_14,
                        "adx": h1_res.indicators.adx_14,
                        "macd": h1_res.indicators.macd,
                        "macd_signal": h1_res.indicators.macd_signal,
                        "structure": {"trend": h1_res.structure.trend, "event": h1_res.structure.structure_event},
                    }
                )
            except Exception as exc:
                errors.append(f"{sym} analysis failed: {exc}")
                logger.exception("Error analyzing %s", sym)

        # News, Fundamental, and Currency Strength
        has_news, active_news = self.news_service.get_active_news(now_utc=ref_now)
        self._latest_news_headlines = [f"[{a['source']}] {a['title']}" for a in active_news[:5]]
        econ_events = self.repository.get_economic_events(limit=200)
        fund_outlooks = self.fundamental_engine.analyze_currencies(active_news, econ_events, has_news_coverage=has_news, persist=True)
        strength_map = self.strength_engine.compute(self._latest_mtf, fund_outlooks, persist=True)
        try:
            macro_observations = self.financial_director.macro.collect(active_news, econ_events, ref_now)
        except Exception:
            logger.exception("Could not collect advisory macro observations")
            macro_observations = ()
        financial_analyses: dict[str, FinancialAnalysis] = {}
        mode = self.settings.trading_mode.value
        version = policy_version(self.settings)
        mode_lessons = {}
        quantitative_rows = []
        calibration = None
        try:
            quantitative_rows = self.repository.get_quantitative_observations(
                mode, ref_now, policy=version, account=(acct.login, acct.server),
            )
            cohorts = self.financial_director.quantitative.edge.cohorts(quantitative_rows, ref_now, mode)
            mode_lessons = learn_setups(quantitative_rows, ref_now, (mode,))
        except Exception:
            logger.exception("Could not load advisory quantitative history")
            cohorts = {}
        else:
            try:
                calibration = self._refresh_calibration(quantitative_rows, ref_now, mode, version)
            except Exception:
                logger.exception("Could not refresh trade score calibration")
        enabled_strategies = tuple(strategy.name for strategy in self.signal_engine.strategies)

        candidates = []
        # Unified Signal Generation & Execution
        signals_gen = 0
        actionable = 0
        executed = 0

        for sym in target_symbols:
            service_positions()
            mapped = mapped_items.get(sym)
            snap = self._latest_snapshots.get(sym)
            mtf = self._latest_mtf.get(sym)
            if not (mapped and snap and mtf and sym in fresh_analysis):
                continue

            defn = mapped.definition
            evaluate = partial(
                self._evaluate_entry, mapped, strength_map=strength_map, fund_outlooks=fund_outlooks,
                active_news=active_news, has_news=has_news,
            )
            sig, fund_ctx, gold_report, cs_diff, blackout = evaluate(snap, mtf, ref_now)
            self._latest_fund_summaries[sym] = fund_ctx.summary
            management_context[sym] = (
                sig.decision.value if sig.decision in (SignalDecision.BUY, SignalDecision.SELL) else None,
                fund_ctx.outlook if fund_ctx.has_data and fund_ctx.news_quality_score >= 0.6
                and abs(fund_ctx.bias_score) >= 0.35 else None,
            )
            position_context[sym] = PositionContext(mtf, management_context[sym][1], management_context[sym][0],
                                                    blackout[0], fund_ctx.summary)
            self._latest_signals[sym] = sig
            signals_gen += 1
            try:
                financial_analyses[sym] = self.financial_director.evaluate(
                    defn, snap, mtf, sig, fund_ctx, cs_diff, gold_report, blackout, ref_now, macro_observations,
                    cohorts=cohorts, enabled_strategies=enabled_strategies,
                )
            except Exception:
                logger.exception("Advisory financial analysis failed for %s", sym)
            if sig.direction in ("BUY", "SELL"):
                sig = replace(sig, evidence={**sig.evidence, "decision_context": decision_context(
                    sig, mtf, version, acct, portfolio, ref_now, financial_analyses.get(sym))})
                self._latest_signals[sym] = sig
            analysis_for_position = financial_analyses.get(sym)
            learning = matched = None
            if analysis_for_position is not None:
                position_context[sym] = replace(position_context[sym], headlines=tuple(
                    observation.title for observation in analysis_for_position.macro.observations
                ))
                if sig.decision in (SignalDecision.BUY, SignalDecision.SELL):
                    lesson = mode_lessons.get((sig.strategy_name, sym, analysis_for_position.regime.primary))
                    matched = lesson
                    threshold = sig.evidence.get("approval_threshold", self.settings.signals.min_signal_score)
                    learning = entry_experience(lesson, mode, self.settings.signals.demo_experience_filter,
                                                sig.score, threshold)
                    learning["policy_version"] = version
                    learning["similar"] = similar_experience(
                        quantitative_rows, ref_now, mode, version, sig.strategy_name, sym,
                        analysis_for_position.regime.primary, sig.evidence["decision_context"],
                    )
                    if matched and matched.assessment == "SUPPORT":
                        learning["supported_mean_daily_r"] = matched.mean_daily_r
                    if calibration is not None:
                        model_id, model = calibration
                        learning["calibration_model"] = model_id
                        learning["estimated_win_probability"] = model.probability(sig.score, ref_now)
                    sig = replace(sig, evidence={**sig.evidence, "historical_learning": learning})
                    self._latest_signals[sym] = sig
                    financial_analyses[sym] = replace(analysis_for_position, experience=learning)

            if "M5" in mtf.timeframes and not snap.is_stale:
                regime = analysis_for_position.regime.primary if analysis_for_position else None
                observe(self.repository, sig, snap.tick, ref_now, mtf.timeframes["M5"].indicators.atr_14,
                        regime, self.settings.risk.min_risk_reward)
            # Persist signals that produced directional setups or rejections
            if sig.direction in ("BUY", "SELL"):
                self.repository.insert_signal(
                    {
                        "signal_id": sig.signal_id,
                        "symbol": sig.canonical_symbol,
                        "broker_symbol": sig.broker_symbol,
                        "direction": sig.direction,
                        "decision": sig.decision.value,
                        "score": sig.score,
                        "confidence": sig.confidence,
                        "strategy_name": sig.strategy_name,
                        "entry_price": sig.entry_price,
                        "sl_price": sig.sl_price,
                        "tp1_price": sig.tp1_price,
                        "tp2_price": sig.tp2_price,
                        "risk_reward": sig.risk_reward,
                        "timeframe": sig.timeframe,
                        "evidence": sig.evidence,
                        "reason": sig.reason,
                        "mode": sig.mode,
                        "created_at": sig.created_at,
                    }
                )

            if sig.decision in (SignalDecision.BUY, SignalDecision.SELL):
                if learning and learning["defer"]:
                    financial_analyses[sym] = replace(
                        financial_analyses[sym], execution_outcome="Entry deferred by recent setup experience."
                    )
                    continue
                health = self.calendar_service.health(ref_now)
                if health != "AVAILABLE":
                    reason = f"Entry deferred by calendar health ({health})"
                    errors.append(f"{sym} {reason}")
                    if sym in financial_analyses:
                        financial_analyses[sym] = replace(financial_analyses[sym], execution_outcome=reason)
                    continue
                actionable += 1
                candidates.append((priority(sig, snap, matched, portfolio), sym, sig, mapped, snap, evaluate))

        management_time = datetime.now(timezone.utc) if scheduled else ref_now
        if scheduled and int(management_time.timestamp()) // 300 != int(ref_now.timestamp()) // 300:
            managed = self._poll_positions(management_time)
        else:
            managed = self.position_monitor.reconcile(
                now_utc=management_time, manage=self.status != BotStatus.EMERGENCY_STOPPED, context=management_context,
                intelligence_context=position_context,
            )

        holdings = [(self.symbol_mapper.to_canonical(p.symbol), p.direction) for p in portfolio]
        correlations = aligned_correlations(
            {sym: self._latest_dfs[sym]["H1"] for sym in fresh_analysis}, ref_now,
        ) if candidates and (holdings or len(candidates) > 1) else {}
        for rank, sym, sig, mapped, snap, evaluate in sorted(candidates, key=lambda item: item[0]):
            conflict = redundant_exposure(sig, holdings, correlations)
            if conflict:
                if sym in financial_analyses:
                    financial_analyses[sym] = replace(financial_analyses[sym], execution_outcome=conflict)
                continue
            if len(candidates) > 1 and rank[0]:
                if sym in financial_analyses:
                    financial_analyses[sym] = replace(
                        financial_analyses[sym], execution_outcome="WAIT for same-ledger evidence before competing for capital"
                    )
                continue
            self.notifier.notify(
                f"Signal: {sig.canonical_symbol} {sig.decision.value}",
                f"Score {sig.score:.1f}/100 | {sig.strategy_name} | Entry {sig.entry_price} | R:R 1:{sig.risk_reward}",
                "INFO",
            )
            self._capture_lifecycle_chart(sig, None, "SIGNAL_DETECTION")

            if self.status in (BotStatus.PAUSED, BotStatus.EMERGENCY_STOPPED) or (
                scheduled and self.status == BotStatus.STOPPED
            ):
                continue

            outcome = self.executor.execute_signal(
                signal=sig,
                mapped=mapped,
                emergency_stop=(self.status == BotStatus.EMERGENCY_STOPPED),
                now_utc=execution_time,
                signal_snapshot=snap,
                revalidate_setup=partial(self._revalidate_entry, mapped, evaluate, mode_lessons),
                execution_allowed=lambda: not scheduled or self.status == BotStatus.RUNNING,
            )
            if outcome.executed:
                with self.repository.connection() as conn:
                    conn.execute("UPDATE shadow_setups SET state='EXECUTED' WHERE mode=? AND setup=?",
                                 (mode, f"{sig.opportunity_key}:{sig.strategy_name}:{sig.direction}"))
            analysis = financial_analyses.get(sym)
            if analysis is not None:
                financial_analyses[sym] = replace(analysis, execution_outcome=outcome.message)
            if outcome.executed:
                holdings.append((sym, sig.direction))
                executed += 1
                try:
                    self.position_monitor.record_entry(
                        outcome.trade_id, ref_now, asdict(sig), asdict(analysis) if analysis else None,
                        position_context[sym],
                    )
                except Exception:
                    logger.exception("Could not capture original position thesis for %s", sym)
                self.notifier.notify(
                    f"Trade Executed: {sig.canonical_symbol} {sig.direction}",
                    f"Ticket {outcome.ticket} | Vol {outcome.filled_volume} @ {outcome.executed_price}",
                    "INFO",
                )
            else:
                logger.info("Signal %s not executed: %s", sig.signal_id, outcome.message)

        self.latest_financial_analyses = financial_analyses
        try:
            self.repository.insert_financial_analyses(list(financial_analyses.values()))
            record_dispositions(self.repository, financial_analyses, self._latest_signals, version)
        except Exception:
            logger.exception("Could not persist advisory financial analysis")
        self._submit_report(self._review_closed_trades, ref_now, mode)

        summary = CycleSummary(
            timestamp=ref_now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            mt5_connected=True,
            instruments_scanned=len(self._latest_mtf),
            signals_generated=signals_gen,
            actionable_signals=actionable,
            trades_executed=executed,
            closed_trades_detected=rec.closed_detected + managed.closed_detected + polled_closures,
            errors=errors,
        )
        self._last_cycle = summary
        return summary

    def _entry_frames(self, mapped, now, *, refresh_entry=False):
        frames = {}
        cached = self._latest_dfs.get(mapped.definition.canonical, {})
        for timeframe in self.settings.signals.timeframes:
            bars = 260 if timeframe in ("D1", "H4", "H1") else 180
            duration = TIMEFRAME_SECONDS[timeframe]
            frame = cached.get(timeframe)
            if (frame is None or (refresh_entry and timeframe in ("M5", "M1"))
                    or not duration <= now.timestamp() - frame.timestamp.iloc[-1].timestamp() < 2 * duration):
                frame = self.market_data.sync_ohlcv(mapped, timeframe, bars=bars, closed_only=True, now_utc=now)
            if len(frame) >= 25:
                frames[timeframe] = frame
        return frames

    def _evaluate_entry(self, mapped, snap, mtf, now, *, strength_map, fund_outlooks, active_news, has_news):
        defn = mapped.definition
        gold_report = None
        if defn.is_gold:
            usd_item = strength_map.get("USD")
            xau_fund = fund_outlooks.get("XAU")
            gold_report = self.gold_engine.analyze(
                mtf=mtf,
                spread_dollars=snap.spread_pips_or_points,
                usd_strength_score=usd_item.combined_score if usd_item else None,
                news_items=active_news,
                fundamental_gold_bias=xau_fund.bias_score if (xau_fund and xau_fund.has_data) else None,
                has_news_coverage=has_news,
                now_utc=now,
            )

        fund_ctx = self.fundamental_engine.evaluate_instrument(
            defn=defn,
            currency_outlooks=fund_outlooks,
            gold_macro_score=gold_report.macro_score if gold_report else None,
            gold_macro_bias=gold_report.macro_bias if gold_report else None,
        )
        cs_diff = self.strength_engine.pair_differential(defn.base_currency, defn.quote_currency, strength_map)
        blackout = self.calendar_service.is_in_blackout([defn.base_currency, defn.quote_currency], now_utc=now)

        sig = self.signal_engine.evaluate(
            defn=defn,
            snapshot=snap,
            mtf=mtf,
            fundamental_ctx=fund_ctx,
            currency_strength_diff=cs_diff,
            gold_report=gold_report,
            news_blackout=blackout,
            min_risk_reward=self.settings.risk.min_risk_reward,
            mode=self.settings.trading_mode,
            now_utc=now,
        )
        return sig, fund_ctx, gold_report, cs_diff, blackout

    def _revalidate_entry(self, mapped, evaluate, mode_lessons, original, snapshot, now):
        frames = self._entry_frames(mapped, now, refresh_entry=True)
        initial = self._latest_mtf[mapped.definition.canonical]
        for timeframe in ("H1", "M5", "M1"):
            if timeframe not in initial.timeframes:
                continue
            frame = frames.get(timeframe)
            duration = TIMEFRAME_SECONDS[timeframe]
            if frame is None or not duration <= now.timestamp() - frame.timestamp.iloc[-1].timestamp() < 2 * duration:
                raise EntryBlocked(
                    "STRUCTURE_DATA_STALE", f"Current closed {timeframe} candles unavailable", retryable=True,
                )
        mtf = self.mtf_analyzer.analyze_all(mapped.definition.canonical, frames)
        refreshed, *_ = evaluate(snapshot, mtf, now)
        if refreshed.decision != original.decision or refreshed.strategy_name != original.strategy_name:
            raise EntryBlocked("SETUP_INVALIDATED", f"Original setup failed revalidation: {refreshed.reason}")
        keys = ("m5_pullback_confirmation_bar", "m5_pullback_reclaim_level")
        if any(refreshed.evidence.get(key) != original.evidence.get(key) for key in keys):
            raise EntryBlocked("RECLAIM_CHANGED", "Closed M5 candles no longer confirm the original reclaim")
        if mode_lessons and self.settings.signals.demo_experience_filter:
            regime = self.financial_director.structure.regimes.evaluate(mtf).primary
            lesson = mode_lessons.get((original.strategy_name, original.canonical_symbol, regime))
            experience = entry_experience(
                lesson, original.mode, True, refreshed.score, refreshed.evidence["approval_threshold"],
            )
            if experience["defer"]:
                raise EntryBlocked("EXPERIENCE_DEFERRED", "Refreshed setup deferred by recent setup experience")
        return refreshed.evidence["minimum_target_rr"]

    def _refresh_calibration(self, observations, as_of: datetime, mode: str, version):
        stored = self.repository.latest_calibration(mode, as_of, version)
        key = f"{mode}/{version}"
        sample_size = stored[1].sample_size if stored else 0
        attempted = self._calibration_attempts.get(key, 0)
        count = len(observations)
        if count >= max(120, sample_size + 20, attempted + 20):
            def fit():
                model = self.financial_director.quantitative.calibrate(observations, as_of, mode)
                if model is not None:
                    self.repository.save_calibration(replace(model, policy_version=version))
                self._calibration_attempts[key] = count

            self._submit_report(fit)
        if stored and as_of - stored[1].fitted_as_of <= timedelta(days=90):
            return stored
        return None

    def _review_closed_trades(self, as_of: datetime, mode=None) -> None:
        mode = mode or self.settings.trading_mode.value
        try:
            trades = self.repository.get_unreviewed_trades(mode, as_of)
            for trade in trades:
                try:
                    executions = self.repository.get_trade_executions(mode, limit=-1, trade_id=trade["trade_id"])
                    snapshot = self.repository.get_position_intelligence(trade["trade_id"])
                    events, _ = self.repository.get_position_management_history(trade["trade_id"], limit=-1)
                    events = [e for e in events if datetime.fromisoformat(e["observed_at"]) <= datetime.fromisoformat(trade["closed_at"])]
                    review = review_trade(trade, json.loads(trade["entry_analysis_json"] or "{}"),
                                          executions, trade["thesis_state"], snapshot=snapshot, events=events)
                    self.repository.insert_trade_review(review, self.settings.trade_management.review_horizon_hours)
                except Exception:
                    logger.exception("Could not review trade %s", trade["trade_id"])
        except Exception:
            logger.exception("Could not load trades for advisory review")

    def _submit_report(self, callback, *args, **kwargs):
        """Keep rendering and delivery away from MT5. Bound retained snapshots on slow hosts."""
        worker = self._auxiliary
        if not worker:
            return callback(*args, **kwargs)
        if not self._auxiliary_slots.acquire(blocking=False):
            logger.warning("Report queue full, skipped %s", callback.__name__)
            return

        def run():
            try:
                callback(*args, **kwargs)
            except Exception:
                logger.exception("Background report failed")
            finally:
                self._auxiliary_slots.release()

        try:
            worker.submit(run)
        except RuntimeError:
            self._auxiliary_slots.release()
            logger.warning("Report worker stopped")

    def _capture_lifecycle_chart(self, signal: UnifiedSignal, trade_id: str | None, stage: str) -> None:
        sym = signal.canonical_symbol
        dfs = self._latest_dfs.get(sym, {})
        mtf = self._latest_mtf.get(sym)
        if not dfs or not mtf:
            return
        tf = signal.timeframe if signal.timeframe in dfs else "H1"
        if tf not in dfs or tf not in mtf.timeframes:
            return
        snap = self._latest_snapshots.get(sym)
        self._submit_report(
            self.chart_generator.generate,
            df=dfs[tf].tail(90).copy(),
            tf_analysis=mtf.timeframes[tf],
            signal=signal,
            stage=stage,
            trade_id=trade_id,
            fundamental_summary=self._latest_fund_summaries.get(sym, ""),
            news_headlines=list(self._latest_news_headlines),
            current_price=snap.tick.mid if snap else None,
        )

    def _handle_position_closed(self, trade: dict) -> None:
        self.notifier.notify(
            f"Position Closed: {trade['symbol']}",
            f"Ticket {trade.get('ticket')} | Profit {trade.get('profit'):+.2f} | R={trade.get('r_multiple')} ({trade.get('close_reason')})",
            "INFO",
        )
        sym = trade["symbol"]
        sig = self._latest_signals.get(sym)
        if sig is not None:
            self._capture_lifecycle_chart(sig, trade["trade_id"], "POSITION_CLOSURE")

    def _persist_control_state(self) -> None:
        self.repository.set_config(
            "bot_runtime_state",
            {
                "status": self.status.value,
                "mode": self.settings.trading_mode.value,
                "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            },
            updated_by="orchestrator",
        )

    @property
    def next_scan_at(self) -> datetime | None:
        scheduler = self._scheduler
        if scheduler is None or not scheduler.running:
            return None
        stream = self.stream
        if stream and stream.healthy:
            return datetime.fromtimestamp((stream.last_bar + 1) * 300 + 2, timezone.utc) if stream.last_bar >= 0 else None
        if stream and not self.settings.stream_fallback:
            return None
        return min(
            (job.next_run_time for job in scheduler.get_jobs()
             if job.id in ("trading_cycle", "trading_retry") and job.next_run_time is not None),
            default=None,
        )

    @property
    def scan_in_progress(self) -> bool:
        return self._cycle_lock.locked()

    def get_health_status(self) -> dict[str, Any]:
        db_health = self.repository.health_check()
        term = self.mt5_client.get_terminal_info() if self.mt5_client.is_connected else None
        acct = self.mt5_client.get_account_info() if self.mt5_client.is_connected else None
        return {
            "bot_status": self.status.value,
            "trading_mode": self.settings.trading_mode.value,
            "mt5_connected": self.mt5_client.is_connected,
            "mt5_server": acct.server if acct else None,
            "mt5_account_mode": ("DEMO" if acct.is_demo else "REAL") if acct else None,
            "terminal_trade_allowed": term.trade_allowed if term else False,
            "mapped_instruments": len(self.symbol_mapper.mapped_symbols),
            "news_coverage": bool(self.news_service.last_fetch_summary and self.news_service.last_fetch_summary.has_coverage),
            "calendar_ok": self.calendar_service.health(datetime.now(timezone.utc)) == "AVAILABLE",
            "calendar_health": self.calendar_service.health(datetime.now(timezone.utc)),
            "db_ok": db_health["ok"],
            "market_stream": self.stream.snapshot() if self.stream else None,
            "scheduler_running": bool(self._scheduler and self._scheduler.running),
            "scan_interval_seconds": self.scan_interval_seconds,
            "last_cycle": self._last_cycle.__dict__ if self._last_cycle else None,
            "recent_errors": self.repository.get_system_logs(limit=15, level="ERROR"),
        }
