"""Research replay of concurrent structural brackets on timestamped bid/ask snapshots."""

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from math import isfinite

from fx_trading_platform.backtesting.backtest_engine import BacktestConfig, BacktestTrade, SimulationRiskHistory
from fx_trading_platform.config.instruments import get_instrument_definition
from fx_trading_platform.financial_engineering.allocation import priority
from fx_trading_platform.market_data.data_service import MarketSnapshot
from fx_trading_platform.mt5.models import AccountInfoData, PositionInfoData
from fx_trading_platform.risk_management.risk_manager import PortfolioRiskManager
from fx_trading_platform.signals.entry_confirmation import excessive_drift
from fx_trading_platform.signals.signal_engine import SignalDecision, UnifiedSignal
from fx_trading_platform.signals.sl_tp_calculator import entry_reward_to_risk


@dataclass(frozen=True)
class PortfolioEvent:
    at: datetime
    quotes: dict[str, MarketSnapshot]
    signals: tuple[UnifiedSignal, ...] = ()


@dataclass
class PortfolioResult:
    trades: list[BacktestTrade] = field(default_factory=list)
    equity: list[tuple[datetime, float]] = field(default_factory=list)
    rejected: list[tuple[str, str]] = field(default_factory=list)
    positions: dict[str, PositionInfoData] = field(default_factory=dict)
    pending: list[UnifiedSignal] = field(default_factory=list)


class ReplayContracts:
    def __init__(self, cfg):
        self.cfg = cfg
        self.specs = {}

    def stop_loss_amount(self, symbol, side, volume, price, stop, risk):
        spec = self.specs[symbol]
        distance = (price - stop) * (1 if side == 0 else -1)
        if distance <= 0:
            raise ValueError("Position through stop")
        return volume * ((distance + self.cfg.slippage_points * spec.point)
                         * spec.trade_tick_value / spec.trade_tick_size + self.cfg.commission_per_lot)


def replay_portfolio(events, settings, cfg=BacktestConfig(), delay=timedelta(0), ttl=timedelta(minutes=5),
                     *, zone_limits=False):
    """Process exits, then prior decisions, then queue signals. Unresolved exposure stays open."""
    if (delay < timedelta(0) or ttl <= delay or min(cfg.leverage, cfg.initial_balance) <= 0
            or min(cfg.commission_per_lot, cfg.slippage_points) < 0):
        raise ValueError("Invalid replay assumptions")
    result = PortfolioResult()
    positions = result.positions
    magic = settings.mt5.magic_number
    risk = PortfolioRiskManager(settings.risk, settings.sessions, SimulationRiskHistory(result.trades), magic)
    contracts = ReplayContracts(cfg)
    balance = cfg.initial_balance
    margins, originals, seen = {}, {}, set()
    previous = None
    ticket = 0

    def account():
        margin = sum(margins.values())
        floating = sum(p.profit + p.swap - cfg.commission_per_lot*p.volume for p in positions.values())
        equity = balance + floating
        return AccountInfoData(1, "Replay", "USD", balance, equity, margin, equity-margin,
                               equity*100/margin if margin else 0, floating, cfg.leverage, 0, True)

    for event in events:
        at = event.at
        if at.utcoffset() is None or previous is not None and at <= previous:
            raise ValueError("Require strictly increasing timezone-aware events")
        previous = at
        quotes = {}
        for symbol, snap in event.quotes.items():
            if (snap.tick.time != at or snap.canonical_symbol != symbol or not snap.spec.is_valid()
                    or not 0 < snap.tick.bid <= snap.tick.ask or not isfinite(snap.tick.ask)):
                raise ValueError("Invalid or asynchronous quote")
            if snap.is_stale or not snap.market_open:
                continue
            quotes[symbol] = snap
            contracts.specs[snap.broker_symbol] = snap.spec
            if symbol not in positions:
                continue
            p = positions[symbol]
            side = 1 if p.type == 0 else -1
            price = snap.tick.bid if side == 1 else snap.tick.ask
            spec = snap.spec
            multiplier = side * p.volume * spec.trade_tick_value / spec.trade_tick_size
            swap = (at.date() - p.time.date()).days * cfg.swap_per_lot_per_day * p.volume
            sl = side * (price - p.sl) <= 0
            if not sl and side * (price - p.tp) < 0:
                positions[symbol] = replace(p, price_current=price, profit=(price-p.price_open)*multiplier, swap=swap)
                continue
            exit_price = (price if sl else p.tp) - side * cfg.slippage_points * spec.point
            gross = multiplier * (exit_price - p.price_open)
            commission = -cfg.commission_per_lot * p.volume
            net = gross + commission + swap
            balance += net
            strategy, initial = originals.pop(symbol)
            result.trades.append(BacktestTrade(
                symbol, strategy, p.direction, p.time.isoformat(), at.isoformat(), p.price_open,
                exit_price, p.sl, p.tp, p.volume, gross, commission, swap, net, net/initial,
                "SL" if sl else "TP",
            ))
            del positions[symbol], margins[symbol]

        risk.update_equity_baselines(account(), at)
        ready = []
        pending, result.pending = result.pending, []
        for sig in pending:
            age = at - datetime.fromisoformat(sig.created_at)
            if age >= ttl:
                result.rejected.append((sig.signal_id, "Expired"))
            elif age < delay or sig.canonical_symbol not in quotes:
                result.pending.append(sig)
            else:
                ready.append(sig)
        ready.sort(key=lambda s: priority(s, quotes[s.canonical_symbol], None, positions.values()))
        for sig in ready:
            symbol = sig.canonical_symbol
            snap = quotes[symbol]
            spec, tick = snap.spec, snap.tick
            definition = get_instrument_definition(symbol)
            if (not definition or sig.broker_symbol != snap.broker_symbol or set(positions) - quotes.keys()
                    or snap.spread_pips_or_points > definition.max_spread_pips_or_points):
                result.rejected.append((sig.signal_id, "Spread or incomplete portfolio prices"))
                continue
            side = 1 if sig.direction == "BUY" else -1
            executable = tick.ask if side == 1 else tick.bid
            entry = executable + side * cfg.slippage_points * spec.point
            zone = sig.evidence.get("original_entry_zone")
            if zone_limits and zone and sig.strategy_name in ("support_resistance", "supply_demand"):
                # Passive midpoint request. Require a trade-through and grant no price improvement.
                limit = spec.normalize_price(sum(zone)/2)
                if not sig.entry_price or side * (sig.entry_price - limit) <= 0:
                    result.rejected.append((sig.signal_id, "No passive entry inside the zone"))
                    continue
                if side * (executable - limit) >= 0:
                    result.pending.append(sig)
                    continue
                entry = limit
            elif excessive_drift(sig, executable, spec.point, 20):
                result.rejected.append((sig.signal_id, "Adverse price drift"))
                continue
            price = tick.bid if side == 1 else tick.ask
            rr = entry_reward_to_risk(side, entry, price, sig.sl_price or 0, sig.tp1_price or 0, spec)
            if rr < float((sig.evidence.get("gold_report") or {}).get("min_rr_required", 0)):
                result.rejected.append((sig.signal_id, "Gold reward-to-risk floor"))
                continue
            filled = replace(sig, entry_price=entry, risk_reward=rr)
            acct = account()
            approval = risk.validate_trade(filled, definition, spec, acct, list(positions.values()), at,
                                            broker=contracts)
            if not approval.approved or sig.opportunity_key in seen:
                result.rejected.append((sig.signal_id, "Duplicate" if sig.opportunity_key in seen
                                        else ", ".join(approval.reasons)))
                continue
            size = approval.volume
            margin = size * (spec.margin_initial or entry*spec.trade_tick_value/spec.trade_tick_size/cfg.leverage)
            floating = (price-entry)*side*size*spec.trade_tick_value/spec.trade_tick_size
            projected = acct.equity + floating - cfg.commission_per_lot*size
            if projected <= (margin + acct.margin)*max(1., settings.risk.min_margin_level_pct/100):
                result.rejected.append((sig.signal_id, "Margin"))
                continue
            ticket += 1
            positions[symbol] = PositionInfoData(ticket, snap.broker_symbol, int(side < 0), size, entry, price,
                                                 sig.sl_price, sig.tp1_price, floating, 0., magic, at)
            margins[symbol] = margin
            originals[symbol] = (sig.strategy_name, size * abs(entry-sig.sl_price) * spec.trade_tick_value / spec.trade_tick_size)
            seen.add(sig.opportunity_key)
        for signal in event.signals:
            if datetime.fromisoformat(signal.created_at) > at:
                raise ValueError("Future signal")
            if signal.decision in (SignalDecision.BUY, SignalDecision.SELL):
                result.pending.append(signal)
        result.equity.append((at, account().equity))
    return result


def paired_stress(baseline, proposed, *, seed=7, draws=2000):
    """Paired five-day block bootstrap on aligned daily mark-to-market changes."""
    import numpy as np

    if [t for t, _ in baseline.equity] != [t for t, _ in proposed.equity]:
        raise ValueError("Replay clocks differ")
    daily = {}
    for (at, a), (_, b) in zip(baseline.equity, proposed.equity):
        daily[at.date()] = (a, b)
    if len(daily) < 61 or min(len(baseline.trades), len(proposed.trades)) < 30:
        return {"status": "INSUFFICIENT_EVIDENCE", "days": len(daily)}
    changes = np.diff(list(daily.values()), axis=0)
    rng = np.random.default_rng(seed)
    delta, drawdown = [], []
    for _ in range(draws):
        starts = rng.integers(0, len(changes)-4, size=(len(changes)+4)//5)
        indices = (starts[:, None] + np.arange(5)).flatten()[:len(changes)]
        path = np.vstack(([0., 0.], changes[indices].cumsum(axis=0)))
        delta.append(path[-1, 1] - path[-1, 0])
        drawdown.append((np.maximum.accumulate(path, axis=0)-path).max(axis=0))
    return {"status": "RESEARCH_ONLY", "days": len(daily),
            "net_difference_interval": np.quantile(delta, [.025, .975]).tolist(),
            "drawdown_p95": np.quantile(drawdown, .95, axis=0).tolist()}


def rolling_comparison(events, baseline, candidate, *, train_days, test_days, holdout_days,
                       cfg=BacktestConfig(), delays=(0, 1, 5)):
    """Walk forward frozen policies. Reserve the tail for a single base-delay comparison.

    Both policies receive the same prepared signals. Each split starts flat. This evaluates
    allocation and risk, not changes to the upstream signal generator.
    """
    events = tuple(events)
    if min(train_days, test_days, holdout_days) <= 0 or not delays:
        raise ValueError("Positive windows and at least one delay are required")
    if any(b.at <= a.at for a, b in zip(events, events[1:])):
        raise ValueError("Unordered portfolio events")
    by_date = {}
    for event in events:
        by_date.setdefault(event.at.date(), []).append(event)
    days = list(by_date)
    stop = len(days) - holdout_days
    if stop < train_days + test_days:
        return {"status": "INSUFFICIENT_EVIDENCE", "days": len(days)}

    def compare(start, end, delay):
        segment = [event for date in days[start:end] for event in by_date[date]]
        pair = [replay_portfolio(segment, policy, cfg, timedelta(seconds=delay))
                for policy in (baseline, candidate)]
        return {"first": segment[0].at, "last": segment[-1].at, "delay_seconds": delay,
                "trades": [len(r.trades) for r in pair],
                "net_marked": [r.equity[-1][1] - cfg.initial_balance for r in pair],
                "open": [len(r.positions) for r in pair], "stress": paired_stress(*pair)}

    folds = []
    for split in range(train_days, stop-test_days+1, test_days):
        folds.append({"train": compare(split-train_days, split, delays[0]),
                      "validation": [compare(split, split+test_days, d) for d in delays]})
    final = compare(stop, len(days), delays[0])
    return {"status": final["stress"]["status"], "folds": folds, "holdout": final}
