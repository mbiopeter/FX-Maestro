"""Shadow-only timing comparisons on the original session thesis. No orders."""
from types import SimpleNamespace

import pandas as pd

from fx_trading_platform.backtesting.eligibility import entry_check, tick_problem
from fx_trading_platform.backtesting.tick_study import price
from fx_trading_platform.backtesting.walk_forward import closed
from fx_trading_platform.config.strategy_rules import StrategyRules
from fx_trading_platform.gold_analysis.gold_engine import GoldAnalysisEngine
from fx_trading_platform.strategies.market import atr, confirmation
from fx_trading_platform.technical_analysis import MultiTimeframeAnalyzer


def alternatives(row, data, ticks, spec):
    """Consider only the first occurrence of each event, never the best later fill."""
    rules = StrategyRules()
    at = pd.Timestamp(row["at"])
    evidence = row["evidence"]
    opening = pd.Timestamp(evidence["setup_key"].split("/", 1)[1])
    expires = opening+pd.Timedelta(minutes=rules.opening_window_minutes)
    boundary = evidence["reclaim"]
    side = 1 if row["side"] == "BUY" else -1
    analyzer = MultiTimeframeAnalyzer()
    failed = False
    seen = set()
    target = row["target"]
    # Original entry must have a usable quote even when the alternative waits.
    issue = tick_problem(ticks, at)
    if issue:
        return
    for now in pd.date_range(at, expires, freq="5min"):
        frames = closed(data, now)
        lower = frames.get("M5")
        if lower is None:
            return
        last = lower.iloc[-1]
        if now > at and side*((last.high if side > 0 else last.low)-target) >= 0:
            return
        vol = atr(lower).iloc[-2]
        if not vol > 0:
            return
        failed |= side*(last.close-boundary) < -.15*evidence["entry_atr"]
        edge = lower.low if side > 0 else lower.high
        decisive = confirmation(lower, side) and side*(last.close-boundary) > 0
        tests = {"structural_stop": now == at}
        if now > at and decisive:
            prior = lower.iloc[-4:-1]
            tests.update(
                retest=not failed and min(side*(edge.iloc[-4:-1]-boundary)) <= .2*vol,
                recovery=failed,
                reclaim=side*(last.close-(prior.high.max() if side > 0 else prior.low.min())) > 0,
                displacement=not failed and side*(last.close-last.open) >= rules.displacement_atr*vol)
        for method, ready in tests.items():
            if not ready or method in seen:
                continue
            seen.add(method)
            # A fresh bracket is priced from the last completed swing, never by
            # changing an existing position. Preserve the session objective.
            swing = side*min(side*edge.tail(5))
            stop = swing-side*rules.stop_buffer_atr*vol
            signal = SimpleNamespace(direction=row["side"], timeframe="M5", invalidation_price=swing,
                                     proposed_sl=stop, proposed_tp1=target, evidence=dict(
                                         entry_atr=vol, reclaim=boundary, confirmed_at=now.isoformat(),
                                         confirmation_tf="M5"))
            path = ticks[ticks[:, 0] >= now.timestamp()*1000]
            minutes = 240-int((now-at).total_seconds()/60)
            reason = tick_problem(path, now, minutes)
            if not reason and not row["rate"]:
                reason = "missing_conversion"
            if not reason:
                contract = dict(spec, trade_contract_size=spec["trade_contract_size"]*row["rate"])
                _, _, rr, reason = entry_check(signal, path[0], contract)
                mtf = analyzer.analyze_all(row["symbol"], frames)
                if "ABNORMAL_VOLATILITY" in (mtf.overall_condition.value, mtf.timeframes["M5"].condition.value):
                    reason = "abnormal_volatility"
                if not reason and row["symbol"] == "XAUUSD":
                    gold = GoldAnalysisEngine().analyze(mtf, path[0, 2]-path[0, 1], now_utc=now)
                    if (not gold.session_tradable or not gold.spread_acceptable or not gold.price_action_confirmed
                            or gold.atr_regime == "ABNORMAL_SPIKE" or rr < gold.min_rr_required):
                        reason = "gold_filter"
            outcome = None if reason else price(signal, path, now, contract, 1., horizon_minutes=minutes)
            yield dict(method=method, at=now.isoformat(), status=reason or ("technical_only" if outcome else "size"),
                       outcome=outcome)
