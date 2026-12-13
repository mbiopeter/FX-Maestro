"""Event-driven bar-by-bar backtester with spread, commission, slippage, swap, and walk-forward validation."""

from __future__ import annotations

import math
from copy import deepcopy
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from typing import Any, Callable, Sequence

import numpy as np
import pandas as pd

from fx_trading_platform.backtesting.history import ReplayArchive
from fx_trading_platform.backtesting.selection import ReplayMode, Selection
from fx_trading_platform.financial_engineering.setup_history import Scope, adjustments
from fx_trading_platform.config.instruments import InstrumentDefinition
from fx_trading_platform.config.settings import AppSettings, apply_analysis_configuration, load_settings
from fx_trading_platform.database.repository import TradingRepository
from fx_trading_platform.financial_engineering.director import FinancialAnalysis, FinancialEngineerIntelligenceDirector
from fx_trading_platform.financial_engineering.experience import learn_setups, entry_experience
from fx_trading_platform.financial_engineering.macro import MacroObservation
from fx_trading_platform.financial_engineering.quantitative import QuantitativeObservation, session_at
from fx_trading_platform.financial_engineering.thesis import ThesisAssessment
from fx_trading_platform.fundamental_analysis.fundamental_engine import InstrumentFundamentalContext
from fx_trading_platform.gold_analysis.gold_engine import GoldAnalysisEngine, GoldIntelligenceReport
from fx_trading_platform.market_data.data_service import MarketSnapshot
from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS
from fx_trading_platform.mt5.models import AccountInfoData, SymbolSpec, TickData
from fx_trading_platform.risk_management.risk_manager import PortfolioRiskManager
from fx_trading_platform.signals.entry_confirmation import excessive_drift, pullback_still_confirmed
from fx_trading_platform.signals.signal_engine import ReplayEntryPolicy, SignalDecision, SignalEngine
from fx_trading_platform.signals.sl_tp_calculator import entry_reward_to_risk
from fx_trading_platform.strategies import BaseStrategy
from fx_trading_platform.trade_monitoring.intelligence import (
    IntelligenceState, ManagedTrade, PositionContext, TradeManagementIntelligenceEngine, describe_market,
)
from fx_trading_platform.trade_monitoring.management import reversal_evidence
from fx_trading_platform.technical_analysis.mtf_analyzer import MultiTimeframeAnalyzer


@dataclass(frozen=True)
class BacktestConfig:
    initial_balance: float = 10_000.0
    commission_per_lot: float = 7.0
    slippage_points: float = 2.0
    swap_per_lot_per_day: float = -1.5
    warmup_bars: int = 120
    leverage: int = 100
    entry_policy: ReplayEntryPolicy = "current"
    reserve_exit_costs: bool = False
    selection: str = "baseline"
    min_efficiency: float = .50
    spread_multiplier: float = 1.0
    latency_seconds: float = 0.0
    static_brackets: bool = False

    @classmethod
    def operational(cls, settings):
        return cls(selection="operational", reserve_exit_costs=True,
                   slippage_points=settings.risk.stop_slippage_points,
                   commission_per_lot=settings.risk.commission_per_lot)


@dataclass(frozen=True)
class BacktestTrade:
    symbol: str
    strategy_name: str
    direction: str
    entry_time: str
    exit_time: str
    entry_price: float
    exit_price: float
    sl_price: float
    tp_price: float
    volume: float
    gross_profit: float
    commission: float
    swap: float
    net_profit: float
    r_multiple: float
    exit_reason: str
    agreeing_strategies: tuple[str, ...] = ()
    exit_evidence: dict[str, Any] = field(default_factory=dict)
    analysis: FinancialAnalysis | None = field(default=None, compare=False)
    thesis: ThesisAssessment | None = field(default=None, compare=False)
    outcome_available_at: str | None = field(default=None, compare=False)
    management_history: tuple[dict, ...] = field(default=(), compare=False)
    highest_r: float = 0.0
    lowest_r: float = 0.0


@dataclass(frozen=True)
class BacktestMetrics:
    mode: str  # Strictly "BACKTEST"
    symbol: str
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate: float
    profit_factor: float
    expectancy: float
    net_profit: float
    max_drawdown_pct: float
    sharpe_ratio: float
    sortino_ratio: float
    avg_r_multiple: float
    max_consecutive_losses: int
    final_balance: float
    by_strategy: dict[str, dict[str, Any]] = field(default_factory=dict)


@dataclass(frozen=True)
class BacktestResult:
    metrics: BacktestMetrics
    trades: list[BacktestTrade]
    equity_curve: list[float]
    missing_timeframes: tuple[str, ...] = ()
    thesis_comparisons: list[dict] = field(default_factory=list)
    early_exit_outcomes: list[dict] = field(default_factory=list)
    qualified_opportunities: frozenset[str] = frozenset()
    filled_opportunities: frozenset[str] = frozenset()

    def quantitative_observations(self) -> list[QuantitativeObservation]:
        return [row for trade in self.trades if (row := _quantitative_observation(trade)) is not None]


def _quantitative_observation(trade: BacktestTrade) -> QuantitativeObservation | None:
    from fx_trading_platform.financial_engineering.quantitative import spread_band

    analysis = trade.analysis
    if analysis is None or trade.exit_reason == "END_OF_DATA":
        return None
    return QuantitativeObservation(
        trade.symbol, trade.strategy_name, session_at(analysis.as_of), analysis.regime.primary, analysis.macro.outlook,
        analysis.as_of, datetime.fromisoformat(trade.outcome_available_at or trade.exit_time), analysis.score, trade.net_profit,
        trade.r_multiple, "BACKTEST", analysis.regime.volatility,
        spread_band(analysis.execution.spread_as_stop_fraction), direction=trade.direction,
        mfe_r=trade.highest_r, mae_r=trade.lowest_r,
    )


def _compare_original_bracket(
    trade: BacktestTrade, bars: pd.DataFrame, timestamps: pd.DatetimeIndex,
    spec: SymbolSpec, config: BacktestConfig, slippage: float,
) -> dict | None:
    entry = trade.management_history[0] if trade.management_history else {}
    if not entry.get("setup_thesis"):
        return None
    exits = {"REVERSAL", "THESIS_EXIT", "TIME_EXIT"}
    case = None
    side = 1 if trade.direction == "BUY" else -1
    for event in trade.management_history:
        shadow = event.get("setup_thesis_shadow")
        if shadow and ((shadow["baseline"]["action"] in exits) != (shadow["candidate"]["action"] in exits)):
            baseline_exits = shadow["baseline"]["action"] in exits
            if baseline_exits and not (trade.exit_time == event["at"] and trade.exit_reason in exits):
                continue
            case = "Current policy exit" if baseline_exits else "Candidate exit"
            at, volume = pd.Timestamp(event["at"]), event["volume"]
            exit_price = spec.normalize_price(event["quote"] - side * slippage)
            break
    if case is None:
        modifications = [
            event for event in trade.management_history if event.get("status") == "SIMULATED"
            and event.get("decision", {}).get("stop") is not None
        ]
        if trade.exit_reason != "SL" or not modifications:
            return None
        case = "Tightened stop exit"
        at, exit_price = pd.Timestamp(trade.exit_time), trade.exit_price
        volume = next(
            (event["position_volume"] for event in reversed(trade.management_history) if "position_volume" in event),
            trade.volume,
        )
    outcome, difference = _original_bracket_outcome(
        bars, timestamps, spec, config, slippage, side, entry, at, exit_price, volume, case == "Tightened stop exit",
    )
    return {"Entry": trade.entry_time, "Strategy": trade.strategy_name, "Decision time": at.isoformat(),
            "Comparison": case, "24h original bracket outcome": outcome, "Hold minus exit (account currency)": difference}


def _original_bracket_outcome(bars, timestamps, spec, config, slippage, side, entry, at, exit_price, volume,
                              tightened=False):
    stop, target = entry["initial_stop"], entry["initial_target"]
    first = int(timestamps.searchsorted(at))
    deadline = at + pd.Timedelta(hours=24)
    end = min(len(bars), int(timestamps.searchsorted(deadline)))
    outcome, difference = "Unresolved", None
    for index in range(first, end):
        bar = bars.iloc[index]
        prior_spread = bars.iloc[index - 1].get("spread", spec.spread)
        spread = (float(prior_spread) if pd.notna(prior_spread) and prior_spread > 0 else spec.spread) * spec.point * config.spread_multiplier
        offset = spread if side < 0 else 0.0
        quote, high, low = bar.open + offset, bar.high + offset, bar.low + offset
        stop_hit = low <= stop if side > 0 else high >= stop
        target_hit = high >= target if side > 0 else low <= target
        if stop_hit:
            price = min(quote, stop) - slippage if side > 0 else max(quote, stop) + slippage
            outcome = "Original stop first"
        elif target_hit:
            if tightened and index == first:
                outcome = "Ambiguous exit candle"
                break
            price, outcome = target, "Original target first"
        else:
            continue
        gross_difference = side * (spec.normalize_price(price) - exit_price) / spec.trade_tick_size
        extra_days = (bar.timestamp - at).total_seconds() / 86400
        difference = round(volume * (gross_difference * spec.trade_tick_value + extra_days * config.swap_per_lot_per_day), 2)
        break
    return outcome, difference


def management_metrics(result: BacktestResult) -> dict:
    trades = result.trades
    wins = [row for row in trades if row.net_profit > 0]
    losses = [row for row in trades if row.net_profit < 0]
    capture = [row.r_multiple / row.highest_r for row in wins if row.highest_r > 0]
    resolved = [row for row in result.early_exit_outcomes if row["hold_minus_exit"] is not None]
    premature = sum(row["hold_minus_exit"] > 0 for row in resolved)
    expansions = [(row, event) for row in trades for event in row.management_history
                  if event.get("status") == "SIMULATED" and event["decision"]["action"] == "EXPAND_TARGET"]
    successes = sum((row.exit_price - event["target_before"]) * (1 if row.direction == "BUY" else -1) > 0
                    for row, event in expansions)
    pullbacks = sum(row.exit_reason == "SL" and bool(row.management_history)
                    and row.management_history[-1].get("condition") == "Healthy pullback" for row in trades)
    return {
        "Net expectancy (account currency)": result.metrics.expectancy if trades else None,
        "Mean giveback (R)": round(sum(max(0, t.highest_r - t.r_multiple) for t in trades if t.highest_r > 0)
                                   / sum(t.highest_r > 0 for t in trades), 3) if any(t.highest_r > 0 for t in trades) else None,
        "Healthy pullback stops": pullbacks,
        "Extensions": len(expansions), "Final fills beyond prior TP": successes,
        "Extension success (%)": round(100 * successes / len(expansions), 2) if expansions else None,
        "Winners ≥5R (total R)": round(sum(row.r_multiple for row in wins if row.r_multiple >= 5), 2),
        "Trades": len(trades), "Total realised R": round(sum(row.r_multiple for row in trades), 2),
        "Average realised R": result.metrics.avg_r_multiple,
        "Average winner (R)": round(sum(row.r_multiple for row in wins) / len(wins), 3) if wins else None,
        "Average loser (R)": round(sum(row.r_multiple for row in losses) / len(losses), 3) if losses else None,
        "Profit factor": result.metrics.profit_factor, "Maximum drawdown (%)": result.metrics.max_drawdown_pct,
        "Win rate (%)": result.metrics.win_rate,
        "Average winner MFE captured (%)": round(100 * sum(capture) / len(capture), 2) if capture else None,
        "Early exits": len(result.early_exit_outcomes), "Resolved early exits": len(resolved),
        "Premature exits": premature,
        "Premature exits among resolved (%)": round(100 * premature / len(resolved), 2) if resolved else None,
    }


@dataclass(frozen=True)
class WalkForwardReport:
    symbol: str
    train_metrics: BacktestMetrics
    validation_metrics: BacktestMetrics
    test_metrics: BacktestMetrics
    missing_timeframes: tuple[str, ...] = ()
    daily_net: dict[str, dict[str, float]] = field(default_factory=dict)


@dataclass(frozen=True)
class HistoricalContext:
    """Point-in-time external inputs supplied by the historical data provider."""

    fundamentals: InstrumentFundamentalContext
    currency_strength_diff: float = 0.0
    gold_report: GoldIntelligenceReport | None = None
    blackout: tuple[bool, str | None] = (False, None)
    macro_observations: tuple[MacroObservation, ...] = ()
    available_at: datetime | None = None


@dataclass
class SimulatedPosition:
    direction: str
    strategy: str
    contributors: tuple[str, ...]
    opened: datetime
    entry: float
    initial_sl: float
    stop: float
    target: float
    volume: float
    initial_volume: float
    risk_amount: float
    management: IntelligenceState = field(default_factory=IntelligenceState)
    partial_taken: bool = False
    gross: float = 0.0
    commission: float = 0.0
    swap: float = 0.0
    analysis: FinancialAnalysis | None = None
    thesis: ThesisAssessment | None = None
    management_history: list[dict] = field(default_factory=list)
    setup_thesis: dict | None = None


class SimulationRiskHistory:
    """In-memory account history used by the production portfolio risk manager."""

    def __init__(self, trades: list[BacktestTrade]) -> None:
        self.trades = trades

    def get_trades(self, limit, mode):
        return [{"profit": trade.net_profit, "status": "CLOSED"} for trade in self.trades[-limit:][::-1]]

    def get_open_trades(self, mode):
        return []

    def insert_risk_event(self, *args):
        pass


class BacktestEngine:
    """Simulate MT5 bid bars, paying spread, modeled execution costs and swap."""

    required_timeframes = ("D1", "H4", "H1", "M30", "M15", "M5")

    def __init__(self, strategies: list[BaseStrategy] | None = None, *,
                 settings: AppSettings | None = None, repository: TradingRepository | None = None,
                 load_saved_settings: bool = True) -> None:
        self.settings = settings or load_settings()
        self._repository = repository
        if repository is None and load_saved_settings and self.settings.resolved_db_path.is_file():
            self._repository = ReplayArchive(self.settings.resolved_db_path)
        self._strategies = strategies
        self._mtf = MultiTimeframeAnalyzer()
        self._gold = GoldAnalysisEngine()

    def _settings_snapshot(self) -> AppSettings:
        settings = self.settings.model_copy(deep=True)
        if self._repository is not None:
            apply_analysis_configuration(settings, self._repository)
            overrides = self._repository.get_config("risk_settings")
            if overrides:
                settings.risk = type(settings.risk).model_validate({**settings.risk.model_dump(), **overrides})
        return settings

    @property
    def strategy_selection(self) -> list[tuple[str, int | None]]:
        engine = SignalEngine(self._settings_snapshot().signals, self._strategies)
        return [(strategy.name, getattr(strategy, "period", None)) for strategy in engine.strategies]

    def compare_management(self, frames, defn, spec, config=None, windows=None, context_at=None):
        """Replay isolated copies of each dynamic fill, even when longer holds overlap."""
        cfg = config or BacktestConfig()
        fills = []
        args = (frames, defn, spec, cfg, windows, context_at)
        current = self.run(*args, dynamic_policy=True, capture_fills=fills)
        if current.missing_timeframes:
            raise ValueError("Missing closed history for " + ", ".join(current.missing_timeframes))
        results = {"Dynamic": current}
        for label, dynamic, retention in (("Existing adaptive", False, None),
                                          ("Runner · adaptive", True, "adaptive"),
                                          ("Runner · ATR", True, "atr")):
            trades, early = [], []
            changes = np.zeros(len(current.equity_curve))
            for offset, fill in fills:
                result = self.run(*args, dynamic_policy=dynamic, runner_research=retention,
                                  isolated_fill=(offset, fill))
                trade, = result.trades
                trades.append(trade)
                early.extend(result.early_exit_outcomes)
                # Align each isolated mark to its original bar, carrying realized P/L forward.
                delta = np.diff(result.equity_curve)
                changes[offset:offset + len(delta)] += delta
            equity = (cfg.initial_balance + np.cumsum(changes)).tolist()
            metrics = self._compute_metrics(defn.canonical, trades, equity, cfg.initial_balance)
            results[label] = BacktestResult(metrics, trades, equity, early_exit_outcomes=early)
        return results

    def run(
        self,
        df: pd.DataFrame | dict[str, pd.DataFrame],
        defn: InstrumentDefinition,
        spec: SymbolSpec,
        config: BacktestConfig | None = None,
        news_blackout_windows: list[tuple[datetime, datetime]] | None = None,
        context_at: Callable[[datetime], HistoricalContext] | None = None,
        *,
        trade_from: datetime | None = None,
        trade_until: datetime | None = None,
        signal_observer: Callable | None = None,
        training: tuple[Scope, tuple] | None = None,
        prior_observations: Sequence[QuantitativeObservation] = (),
        analysis_observer: Callable[[FinancialAnalysis], None] | None = None,
        dynamic_policy: bool | None = None,
        runner_research: str | None = None,
        capture_fills: list | None = None,
        isolated_fill: tuple[int, SimulatedPosition] | None = None,
    ) -> BacktestResult:
        cfg = config or BacktestConfig()
        if runner_research not in (None, "adaptive", "atr"):
            raise ValueError("Unknown runner retention method")
        if min(cfg.warmup_bars, cfg.initial_balance, cfg.leverage) <= 0 or min(
            cfg.slippage_points, cfg.commission_per_lot
        ) < 0:
            raise ValueError("Backtest balance, leverage and warmup must be positive, and execution costs nonnegative")
        if (not all(math.isfinite(value) for value in (
                cfg.spread_multiplier, cfg.latency_seconds, cfg.slippage_points, cfg.commission_per_lot,
                cfg.swap_per_lot_per_day, cfg.initial_balance, cfg.leverage))
                or cfg.spread_multiplier <= 0 or not 0 <= cfg.latency_seconds <= 300):
            raise ValueError("Require finite costs, positive spread multiplier and 0–300 seconds entry latency")
        if cfg.entry_policy not in ("current", "m5_retest", "setup_stop", "cleared_objective"):
            raise ValueError(f"Unknown replay entry policy {cfg.entry_policy!r}")
        settings = self._settings_snapshot()
        if dynamic_policy is not None:
            settings.trade_management.adaptive_management_enabled = True
            settings.trade_management.dynamic_management_enabled = dynamic_policy
        signal_engine = SignalEngine(
            settings.signals, self._strategies, replay_entry_policy=cfg.entry_policy,
            replay_baseline=cfg.selection == "baseline",
        )
        if cfg.selection not in ("baseline", "aligned", "intraday", "operational") or not 0 < cfg.min_efficiency <= 1:
            raise ValueError("Invalid replay selection or candle efficiency")
        if cfg.selection in ("aligned", "intraday"):
            weights = {}
            if training is not None:
                scope, records = training
                if scope.mode != "BACKTEST" or scope.policy != cfg.selection or trade_from is None:
                    raise ValueError("Require same-policy BACKTEST history and chronological start")
                weights = adjustments(records, scope, trade_from)
            signal_engine._selection = Selection(cfg.selection, cfg.min_efficiency, weights)
        director = FinancialEngineerIntelligenceDirector()
        intelligence = TradeManagementIntelligenceEngine()
        enabled_strategies = tuple(strategy.name for strategy in signal_engine.strategies)
        frames = {"H1": df} if isinstance(df, pd.DataFrame) else df
        missing = tuple(tf for tf in self.required_timeframes if tf not in frames or len(frames[tf]) < 25)
        if missing:
            balance = cfg.initial_balance
            return BacktestResult(self._compute_metrics(defn.canonical, [], [balance], balance),
                                  [], [balance], missing)

        normalized = {}
        for tf, frame in frames.items():
            if tf not in settings.signals.timeframes:
                continue
            stamp = frame.timestamp
            utc = isinstance(stamp.dtype, pd.DatetimeTZDtype) and str(stamp.dt.tz) == "UTC"
            if (utc and stamp.is_monotonic_increasing and stamp.is_unique
                    and frame.index.equals(pd.RangeIndex(len(frame)))):
                normalized[tf] = frame
            else:
                normalized[tf] = (frame.assign(timestamp=pd.to_datetime(stamp, utc=True))
                                  .sort_values("timestamp").drop_duplicates("timestamp").reset_index(drop=True))
        frames = normalized
        missing = tuple(tf for tf in self.required_timeframes if tf not in frames)
        if missing:
            balance = cfg.initial_balance
            return BacktestResult(self._compute_metrics(defn.canonical, [], [balance], balance),
                                  [], [balance], missing)
        times = {tf: pd.DatetimeIndex(frame.timestamp) for tf, frame in frames.items()}
        work = frames["M5"]
        if trade_until is not None:
            end = times["M5"].searchsorted(pd.Timestamp(trade_until) - pd.Timedelta(minutes=5), side="right")
            work = work.iloc[:end]

        balance = cfg.initial_balance
        equity = [balance]
        trades: list[BacktestTrade] = []
        if any(row.mode != "BACKTEST" or trade_from is None or row.outcome_at > trade_from
               for row in prior_observations):
            raise ValueError("Prior observations must be closed BACKTEST outcomes before this fold")
        quantitative_rows = list(prior_observations)
        pending = None
        filled_opportunities: set[str] = set()
        qualified_opportunities: set[str] = set()
        risk = PortfolioRiskManager(settings.risk, settings.sessions, SimulationRiskHistory(trades),
                                    settings.mt5.magic_number)
        pos: SimulatedPosition | None = None
        slip = cfg.slippage_points * spec.point
        unavailable = HistoricalContext(
            InstrumentFundamentalContext(defn.canonical, "UNAVAILABLE", 0.0, False, "No historical context supplied", 0.0)
        )
        analysis_cache = {}
        previous_m5_cache = None

        def mark_excursion(price):
            multiple = (price - pos.entry) / (pos.entry - pos.initial_sl)
            pos.management.highest_r = max(pos.management.highest_r, multiple)
            pos.management.lowest_r = min(pos.management.lowest_r, multiple)

        def realize(price, volume, at, reason="", evidence=None, available_at=None):
            nonlocal pos, balance
            mark_excursion(price)
            direction = 1 if pos.direction == "BUY" else -1
            gross = direction * (price - pos.entry) / spec.trade_tick_size * spec.trade_tick_value * volume
            commission = -cfg.commission_per_lot * volume
            days = max(0.0, (at - pos.opened).total_seconds() / 86400)
            swap = cfg.swap_per_lot_per_day * volume * days
            pos.gross += gross
            pos.commission += commission
            pos.swap += swap
            balance += gross + commission + swap
            pos.volume = round(pos.volume - volume, 8)
            if pos.volume == 0:
                pos.management_history.append({"at": at.isoformat(), "position_volume": volume,
                                               "condition": pos.management.momentum_condition,
                                               "runner_eligible": pos.management.runner_active,
                                               "continuation_bars": pos.management.runner_bars})
                net = pos.gross + pos.commission + pos.swap
                trades.append(BacktestTrade(
                    defn.canonical, pos.strategy, pos.direction, pos.opened.isoformat(), at.isoformat(),
                    pos.entry, price, pos.initial_sl, pos.target, pos.initial_volume,
                    round(pos.gross, 2), round(pos.commission, 2), round(pos.swap, 2),
                    round(net, 2), round(net / pos.risk_amount, 2), reason, pos.contributors, evidence or {},
                    pos.analysis,
                    pos.thesis,
                    (available_at or at).isoformat(),
                    tuple(pos.management_history),
                    pos.management.highest_r, pos.management.lowest_r,
                ))
                observation = _quantitative_observation(trades[-1])
                if observation is not None:
                    quantitative_rows.append(observation)
                pos = None

        def broker_exit(at, bid_open, bid_high, bid_low, spread, available_at=None):
            if pos is None:
                return
            buy = pos.direction == "BUY"
            quote, high, low = (bid_open, bid_high, bid_low) if buy else (
                bid_open + spread, bid_high + spread, bid_low + spread
            )
            mark_excursion(quote)
            # Stop first if the OHLC bar touched both. Gaps through stops get the worse open.
            if (low <= pos.stop if buy else high >= pos.stop):
                price = min(quote, pos.stop) - slip if buy else max(quote, pos.stop) + slip
                realize(spec.normalize_price(price), pos.volume, at, "SL", available_at=available_at)
            elif (high >= pos.target if buy else low <= pos.target):
                realize(pos.target, pos.volume, at, "TP", available_at=available_at)
            else:
                mark_excursion(high)
                mark_excursion(low)

        def modeled_spread(points):
            previous = float(points) if pd.notna(points) and points > 0 else spec.spread
            return previous * spec.point * cfg.spread_multiplier

        def analyze_entry():
            return director.evaluate(
                defn, snap, mtf, sig, fund, external.currency_strength_diff, gold, blackout, now,
                external.macro_observations, cohorts=director.quantitative.edge.cohorts(quantitative_rows, now, "BACKTEST"),
                enabled_strategies=enabled_strategies, analysis_mode="BACKTEST",
            )

        start = cfg.warmup_bars + (isolated_fill[0] - 1 if isolated_fill else 0)
        if trade_from is not None:
            start = max(start, int(times["M5"].searchsorted(trade_from)))
        clock = pd.DatetimeIndex(work.timestamp.iloc[start:])
        closed_counts = {tf: index.searchsorted(clock - pd.Timedelta(seconds=TIMEFRAME_SECONDS[tf]), side="right")
                         for tf, index in times.items()}
        history_cache = {}
        for i in range(start, len(work)):
            bar = work.iloc[i]
            now = bar.timestamp.to_pydatetime()
            # Current bar spread is unavailable at its open. Use the latest completed M5 spread.
            prior_spread = work.iloc[i - 1].get("spread", spec.spread)
            spread = modeled_spread(prior_spread)
            bid = float(bar.open)
            ask = bid + spread
            had_position = pos is not None
            broker_exit(now, bid, bid, bid, spread)

            histories = {}
            for tf, frame in frames.items():
                end = closed_counts[tf][i - start]
                if end >= 25:
                    if tf not in history_cache or history_cache[tf][0] != end:
                        limit = 260 if tf in ("D1", "H4", "H1") else 180
                        history_cache[tf] = (end, frame.iloc[max(0, end - limit):end])
                    histories[tf] = history_cache[tf][1]
            metric = spread if defn.is_metal else spread / (0.01 if spec.digits in (2, 3) else 0.0001)
            sig = None
            mtf = None
            analysis = None
            external = context_at(now) if context_at else unavailable
            if external.available_at is not None and external.available_at > now:
                external = unavailable
            blackout = external.blackout
            if any(a <= now <= b for a, b in news_blackout_windows or ()):
                blackout = (True, "Historical calendar blackout")
            fund = external.fundamentals
            strong_outlook = (fund.outlook if fund.has_data and fund.news_quality_score >= 0.6
                              and abs(fund.bias_score) >= 0.35 else None)
            if set(self.required_timeframes) <= histories.keys() and spread > 0:
                for tf, frame in histories.items():
                    last = frame.index[-1]
                    cached = analysis_cache.get(tf)
                    if cached is None or cached[0] != last:
                        analysis_cache[tf] = (last, self._mtf.analyze_timeframe(tf, frame))
                mtf = self._mtf.combine(
                    defn.canonical, {tf: analysis_cache[tf][1] for tf in histories}, histories
                )
                snap = MarketSnapshot(defn.canonical, spec.broker_symbol, spec,
                                      TickData(spec.broker_symbol, bid, ask, bid, now),
                                      spread, metric, False, spec.trade_mode != 0, 0.0)
                gold = external.gold_report
                if defn.is_gold and gold is None:
                    gold = self._gold.analyze(mtf, metric, now_utc=now)
                    if external.fundamentals.has_data:
                        gold = replace(gold, macro_bias=external.fundamentals.outlook,
                                       macro_score=external.fundamentals.bias_score)
                sig = signal_engine.evaluate(
                    defn, snap, mtf, external.fundamentals, external.currency_strength_diff, gold, blackout,
                    min_risk_reward=settings.risk.min_risk_reward,
                    now_utc=now,
                    mode=ReplayMode.BACKTEST,
                )
                sig = replace(sig, signal_id=f"replay-{defn.canonical}-{bar.timestamp.value}")
                if signal_observer is not None:
                    signal_observer(now, sig)
                if sig.decision in (SignalDecision.BUY, SignalDecision.SELL):
                    qualified_opportunities.add(sig.opportunity_key)
                if analysis_observer is not None:
                    analysis = analyze_entry()
                    analysis_observer(analysis)

            if pos is not None and not cfg.static_brackets:
                history = histories.get("M5")
                key, evidence, contiguous = "", None, True
                current_m5 = None
                if history is not None and len(history) >= 21:
                    last = history.timestamp.iloc[-1]
                    if last >= pos.opened and last + pd.Timedelta(minutes=10) > now:
                        key = last.isoformat()
                        previous_key = pos.management.last_bar
                        contiguous = not previous_key or last - pd.Timestamp(previous_key) == pd.Timedelta(minutes=5)
                        current_m5 = analysis_cache.get("M5")
                        if current_m5 is None or current_m5[0] != history.index[-1]:
                            current_m5 = (history.index[-1], self._mtf.analyze_timeframe("M5", history))
                        if previous_m5_cache is None or previous_m5_cache[0] != history.index[-1]:
                            previous_m5_cache = (
                                history.index[-1], self._mtf.analyze_timeframe("M5", history.iloc[:-1])
                            )
                        evidence = reversal_evidence(
                            pos.direction, current_m5[1], previous_m5_cache[1],
                            sig is not None and sig.decision.value in ("BUY", "SELL") and sig.direction != pos.direction,
                            strong_outlook == ("BEARISH" if pos.direction == "BUY" else "BULLISH"),
                        )
                buy = pos.direction == "BUY"
                quote = bid if buy else ask
                bias = "BULLISH" if buy else "BEARISH"
                level = next((s.invalidation for s in pos.analysis.scenarios if s.bias == bias), None) if pos.analysis else None
                context = PositionContext(mtf, strong_outlook, sig.decision.value if sig else None,
                                          blackout[0], fund.summary, tuple(
                    row.title for row in external.macro_observations if row.available_at <= now
                ))
                spread_ok = 0 < metric <= defn.max_spread_pips_or_points
                elapsed = (now - pos.opened).total_seconds() / 86400
                fees = cfg.commission_per_lot + max(0., -cfg.swap_per_lot_per_day * elapsed)
                cost_distance = slip + fees * spec.trade_tick_size / spec.trade_tick_value
                report = intelligence.compare(
                    settings.trade_management, settings.risk, pos.management,
                    ManagedTrade(pos.direction, pos.entry, pos.initial_sl, pos.stop, pos.target, quote, pos.volume,
                                 pos.opened, pos.partial_taken, level, pos.setup_thesis, cost_distance),
                    context, spec, now, spread_ok=spread_ok, bar=current_m5[1] if current_m5 else None,
                    bar_key=key, evidence=evidence, contiguous=contiguous, shadow=True, runner_research=runner_research,
                    previous_bar=previous_m5_cache[1] if key and previous_m5_cache else None,
                )
                comparison = report.references.get("setup_thesis_shadow")
                if comparison and comparison["baseline"]["action"] != comparison["candidate"]["action"]:
                    pos.management_history.append({
                        "at": now.isoformat(), "setup_thesis_shadow": comparison, "quote": quote,
                        "volume": pos.volume,
                    })
                decision = report.management
                previous_state = pos.thesis.state if pos.thesis else None
                pos.thesis = report.thesis or pos.thesis
                if report.thesis and report.thesis.state != previous_state:
                    pos.management_history.append({"at": now.isoformat(), "thesis": asdict(report.thesis)})
                if decision.action != "HOLD":
                    modifies = decision.stop is not None or decision.target is not None
                    volume = 0.0 if modifies else decision.close_volume if decision.action == "PARTIAL_TP" else pos.volume
                    blocked = risk.validate_management(
                        direction=pos.direction, quote=quote, current_stop=pos.stop, current_target=pos.target,
                        position_volume=pos.volume, spec=spec, proposed_stop=decision.stop, proposed_target=decision.target,
                        close_volume=volume, spread_ok=spread_ok, entry_price=pos.entry,
                    )
                    pos.management_history.append({
                        "at": now.isoformat(), "decision": asdict(decision), "status": "SIMULATED" if blocked is None else "BLOCKED",
                        "reason": blocked, "stop_before": pos.stop, "target_before": pos.target, "volume_before": pos.volume,
                        "evidence_confidence": decision.evidence.confidence, "references": report.references,
                    })
                    if blocked is None:
                        if decision.stop is not None:
                            pos.stop = decision.stop
                            pos.management.stop_advancements += 1
                        if decision.target is not None:
                            pos.target = decision.target
                            if decision.action == "EXPAND_TARGET":
                                pos.management.target_extensions += 1
                                pos.management.last_extension_bar = key
                            else:
                                pos.management.target_adjustments += 1
                        if not modifies:
                            pos.partial_taken |= decision.action == "PARTIAL_TP"
                            realize(spec.normalize_price(quote - slip if buy else quote + slip), volume, now, decision.action,
                                    {"weights": decision.evidence.weights, "confidence": decision.evidence.confidence,
                                     "achieved_r": decision.current_r, "confirmations": decision.confirmations, "bar": key})

            candidate = sig and sig.decision in (SignalDecision.BUY, SignalDecision.SELL)
            if not isolated_fill and not had_position and candidate and pending is None:
                if sig.opportunity_key not in filled_opportunities and (cfg.latency_seconds or cfg.selection == "operational"):
                    analysis = analysis or analyze_entry()
                    if cfg.selection == "operational":
                        lessons = learn_setups(quantitative_rows, now, "BACKTEST")
                        learning = entry_experience(
                            lessons.get((sig.strategy_name, defn.canonical, analysis.regime.primary)),
                            settings.trading_mode.value, settings.signals.demo_experience_filter, sig.score,
                            sig.evidence.get("approval_threshold", settings.signals.min_signal_score),
                        )
                        analysis = replace(analysis, experience=learning)
                        candidate = not learning["defer"]
                    if candidate and cfg.latency_seconds:
                        pending = (now, sig, analysis)
                        candidate = False
            # A pending market request can first execute at an observed open after its delay.
            # Keep the signal and analysis from dispatch. Only quotes/blackouts advance.
            minute_index = None
            bar_end = now + pd.Timedelta(minutes=5)
            if "M1" in times and (pending or (isolated_fill and i == start)):
                due = (pending[0] + pd.Timedelta(seconds=cfg.latency_seconds)
                       if pending else isolated_fill[1].opened)
                if now < due < bar_end:
                    idx = int(times["M1"].searchsorted(due))
                    if idx < len(times["M1"]) and times["M1"][idx] < bar_end:
                        minute_index = idx
                        now = times["M1"][idx].to_pydatetime()
                        minute = frames["M1"].iloc[idx]
                        points = frames["M1"].iloc[idx - 1].get("spread", spec.spread) if idx else spec.spread
                        spread = modeled_spread(points)
                        bid, ask = float(minute.open), float(minute.open) + spread
                        metric = spread if defn.is_metal else spread / (0.01 if spec.digits in (2, 3) else 0.0001)
                        update = context_at(now) if context_at else unavailable
                        if update.available_at is not None and update.available_at > now:
                            update = unavailable
                        blackout = update.blackout
                        if any(a <= now <= b for a, b in news_blackout_windows or ()):
                            blackout = (True, "Historical calendar blackout")
            if pending and now > pending[0]:
                sent, sig, analysis = pending
                pending = None
                elapsed = (now - sent).total_seconds()
                candidate = cfg.latency_seconds <= elapsed <= 300 and mtf is not None
            if isolated_fill and i == start:
                pos = deepcopy(isolated_fill[1])
                if pos.opened != now:
                    raise ValueError("Isolated fill does not match historical open")
            elif (
                not isolated_fill and not had_position and candidate
                and sig.opportunity_key not in filled_opportunities
            ):
                buy = sig.direction == "BUY"
                entry = spec.normalize_price(ask + slip if buy else bid - slip)
                stop, target = sig.sl_price or 0.0, sig.tp1_price or 0.0
                minimum = max(settings.risk.min_risk_reward, gold.min_rr_required if gold else 0.0)
                ratio = entry_reward_to_risk(1 if buy else -1, entry, bid if buy else ask, stop, target, spec)
                reclaim = sig.evidence.get("m5_pullback_reclaim_level")
                confirmed = reclaim is None or (
                    now < pd.Timestamp(sig.evidence["m5_pullback_confirmation_bar"]) + pd.Timedelta(minutes=10)
                    and pullback_still_confirmed(sig.direction, bid, reclaim)
                )
                if (ratio + 1e-6 >= minimum and balance > 0 and confirmed and not blackout[0]
                        and snap.market_open and 0 < metric <= defn.max_spread_pips_or_points
                        and not excessive_drift(sig, ask if buy else bid, spec.point, 20)):
                    filled_signal = replace(sig, entry_price=entry, tp1_price=target,
                                            risk_reward=ratio)
                    account = AccountInfoData(
                        0, "BACKTEST", "USD", balance, balance, 0.0, balance, 0.0, 0.0, cfg.leverage, 0, True
                    )
                    reserve = cfg.commission_per_lot + slip / spec.trade_tick_size * spec.trade_tick_value
                    approved = risk.validate_trade(filled_signal, defn, spec, account, [], now_utc=now,
                                                   replay_cost_per_lot=reserve if cfg.reserve_exit_costs else 0.)
                    margin_per_lot = spec.margin_initial or (entry / spec.trade_tick_size) * spec.trade_tick_value / cfg.leverage
                    margin = approved.volume * margin_per_lot
                    entry_cost = (spread + slip) / spec.trade_tick_size * spec.trade_tick_value * approved.volume
                    projected_equity = balance - entry_cost
                    if (approved.approved and filled_signal.risk_reward + 1e-9 >= minimum and margin < projected_equity
                            and projected_equity * 100 >= margin * settings.risk.min_margin_level_pct):
                        analysis = analysis or analyze_entry()
                        filled_opportunities.add(sig.opportunity_key)
                        pos = SimulatedPosition(
                            sig.direction, sig.strategy_name, tuple(sig.agreeing_strategies), now, entry,
                            stop, stop, target, approved.volume, approved.volume, approved.risk_amount,
                            analysis=analysis, setup_thesis=sig.evidence.get("position_thesis"),
                            management_history=[{"at": now.isoformat(), "original_market": describe_market(
                                PositionContext(mtf, strong_outlook, sig.direction, blackout[0], fund.summary)
                            ), "initial_stop": stop, "initial_target": target, "entry_reason": sig.reason,
                                "setup_thesis": sig.evidence.get("position_thesis")}],
                        )

                        if capture_fills is not None:
                            capture_fills.append((len(equity), deepcopy(pos)))

            if minute_index is None:
                broker_exit(now, bid, float(bar.high), float(bar.low), spread, bar_end)
            elif pos is not None:
                # Only the portion of the M5 candle after this fill belongs to the trade.
                minute_times = times["M1"]
                expected = pd.Timestamp(now)
                for j in range(minute_index, minute_times.searchsorted(bar_end)):
                    if minute_times[j] != expected:
                        raise ValueError("Missing M1 exposure history after delayed fill")
                    minute = frames["M1"].iloc[j]
                    if j > minute_index:
                        spread = modeled_spread(frames["M1"].iloc[j-1].get("spread", spec.spread))
                    expected += pd.Timedelta(minutes=1)
                    broker_exit(minute.timestamp, minute.open, minute.open, minute.open, spread)
                    broker_exit(minute.timestamp, minute.open, minute.high, minute.low, spread, expected)
                    if pos is None:
                        break
                if pos and expected != bar_end:
                    raise ValueError("Incomplete M1 exposure history after delayed fill")
            if pos and i == len(work) - 1:
                quote = float(bar.close) - slip if pos.direction == "BUY" else float(bar.close) + spread + slip
                realize(spec.normalize_price(quote), pos.volume, bar_end, "END_OF_DATA")
            floating = 0.0
            if pos:
                diff = float(bar.close) - pos.entry if pos.direction == "BUY" else pos.entry - (float(bar.close) + spread)
                accrued_days = (bar_end - pos.opened).total_seconds() / 86400
                floating = pos.volume * (diff / spec.trade_tick_size * spec.trade_tick_value
                                         + cfg.swap_per_lot_per_day * accrued_days - cfg.commission_per_lot)
            equity.append(round(balance + floating, 2))
            if isolated_fill and pos is None:
                break
            risk.update_equity_baselines(AccountInfoData(
                0, "BACKTEST", "USD", balance, equity[-1], 0.0, equity[-1], 0.0, floating, cfg.leverage, 0, True
            ), now)

        comparisons = [
            row for trade in trades
            if (row := _compare_original_bracket(trade, work, times["M5"], spec, cfg, slip)) is not None
        ]
        early_outcomes = []
        if dynamic_policy is not None:
            for trade in trades:
                if trade.exit_reason not in {"REVERSAL", "THESIS_EXIT", "TIME_EXIT"}:
                    continue
                event = next(event for event in reversed(trade.management_history) if "stop_before" in event)
                bracket = {"initial_stop": event["stop_before"], "initial_target": event["target_before"]}
                outcome, difference = _original_bracket_outcome(
                    work, times["M5"], spec, cfg, slip, 1 if trade.direction == "BUY" else -1,
                    bracket, pd.Timestamp(trade.exit_time), trade.exit_price,
                    trade.management_history[-1]["position_volume"],
                )
                early_outcomes.append({"entry": trade.entry_time, "exit": trade.exit_time, "reason": trade.exit_reason,
                                       "outcome": outcome.replace("Original ", "Current "), "hold_minus_exit": difference})
        return BacktestResult(self._compute_metrics(defn.canonical, trades, equity, cfg.initial_balance),
                              trades, equity, thesis_comparisons=comparisons, early_exit_outcomes=early_outcomes,
                              qualified_opportunities=frozenset(qualified_opportunities),
                              filled_opportunities=frozenset(filled_opportunities))

    def walk_forward(
        self,
        df: pd.DataFrame | dict[str, pd.DataFrame],
        defn: InstrumentDefinition,
        spec: SymbolSpec,
        config: BacktestConfig | None = None,
        news_blackout_windows: list[tuple[datetime, datetime]] | None = None,
        context_at: Callable[[datetime], HistoricalContext] | None = None,
    ) -> WalkForwardReport:
        """Chronological 60/20/20 splits, with earlier bars available for indicator warmup."""
        execution = df if isinstance(df, pd.DataFrame) else df.get("M5", pd.DataFrame())
        if len(execution) < 5 or isinstance(df, pd.DataFrame):
            result = self.run(df, defn, spec, config, news_blackout_windows, context_at)
            return WalkForwardReport(defn.canonical, result.metrics, result.metrics, result.metrics,
                                     result.missing_timeframes)
        timestamps = pd.to_datetime(execution.timestamp, utc=True).sort_values().reset_index(drop=True)
        train_end = timestamps.iloc[int(len(timestamps) * 0.6)]
        validation_end = timestamps.iloc[int(len(timestamps) * 0.8)]
        # Keep one configuration across all three segments even if settings are saved during replay.
        engine = BacktestEngine(strategies=self._strategies, settings=self._settings_snapshot(), load_saved_settings=False)
        args = (df, defn, spec, config, news_blackout_windows, context_at)
        train = engine.run(*args, trade_until=train_end)
        prior = tuple(train.quantitative_observations())
        validation = engine.run(*args, trade_from=train_end, trade_until=validation_end, prior_observations=prior)
        test = engine.run(*args, trade_from=validation_end,
                          prior_observations=prior + tuple(validation.quantitative_observations()))
        daily = {}
        for name, result in (("train", train), ("validation", validation), ("test", test)):
            amounts = daily[name] = {}
            for trade in result.trades:
                day = pd.Timestamp(trade.entry_time).tz_convert("UTC").date().isoformat()
                amounts[day] = amounts.get(day, 0.) + trade.net_profit
        return WalkForwardReport(defn.canonical, train.metrics, validation.metrics, test.metrics,
                                 train.missing_timeframes, daily)

    @staticmethod
    def _compute_metrics(
        symbol: str,
        trades: list[BacktestTrade],
        equity_curve: list[float],
        initial_balance: float,
    ) -> BacktestMetrics:
        total = len(trades)
        wins = [t for t in trades if t.net_profit > 0]
        losses = [t for t in trades if t.net_profit <= 0]
        gross_win = sum(t.net_profit for t in wins)
        gross_loss = abs(sum(t.net_profit for t in losses))
        net_profit = sum(t.net_profit for t in trades)
        win_rate = (len(wins) / total * 100.0) if total > 0 else 0.0
        profit_factor = (gross_win / gross_loss) if gross_loss > 0 else (gross_win if gross_win > 0 else 0.0)
        expectancy = (net_profit / total) if total > 0 else 0.0
        avg_r = (sum(t.r_multiple for t in trades) / total) if total > 0 else 0.0

        # Max drawdown %
        peak = initial_balance
        max_dd = 0.0
        for eq in equity_curve:
            if eq > peak:
                peak = eq
            dd = (peak - eq) / peak * 100.0 if peak > 0 else 0.0
            max_dd = max(max_dd, dd)

        # Max consecutive losses
        cur_consec = 0
        max_consec = 0
        for t in trades:
            if t.net_profit <= 0:
                cur_consec += 1
                max_consec = max(max_consec, cur_consec)
            else:
                cur_consec = 0

        # Sharpe & Sortino from per-trade returns
        returns = np.array([t.net_profit / initial_balance for t in trades], dtype=float)
        if len(returns) >= 2 and np.std(returns) > 0:
            sharpe = float(np.mean(returns) / np.std(returns) * math.sqrt(len(returns)))
            downside = returns[returns < 0]
            downside_std = float(np.std(downside)) if len(downside) >= 1 else 0.0
            sortino = float(np.mean(returns) / downside_std * math.sqrt(len(returns))) if downside_std > 0 else sharpe
        else:
            sharpe = 0.0
            sortino = 0.0

        by_strat: dict[str, dict[str, Any]] = {}
        for t in trades:
            bucket = by_strat.setdefault(t.strategy_name, {"trades": 0, "wins": 0, "net_profit": 0.0})
            bucket["trades"] += 1
            for contributor in t.agreeing_strategies:
                attributed = by_strat.setdefault(contributor, {"trades": 0, "wins": 0, "net_profit": 0.0})
                attributed["contributed_setups"] = attributed.get("contributed_setups", 0) + 1
            if t.net_profit > 0:
                bucket["wins"] += 1
            bucket["net_profit"] = round(bucket["net_profit"] + t.net_profit, 2)
        for s_name, b in by_strat.items():
            b["win_rate"] = round(b["wins"] / b["trades"] * 100.0, 2) if b["trades"] else 0.0

        return BacktestMetrics(
            mode="BACKTEST",
            symbol=symbol,
            total_trades=total,
            winning_trades=len(wins),
            losing_trades=len(losses),
            win_rate=round(win_rate, 2),
            profit_factor=round(profit_factor, 2),
            expectancy=round(expectancy, 2),
            net_profit=round(net_profit, 2),
            max_drawdown_pct=round(max_dd, 2),
            sharpe_ratio=round(sharpe, 2),
            sortino_ratio=round(sortino, 2),
            avg_r_multiple=round(avg_r, 2),
            max_consecutive_losses=max_consec,
            final_balance=round(initial_balance + net_profit, 2),
            by_strategy=by_strat,
        )
