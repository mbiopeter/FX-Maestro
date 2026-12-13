"""Experimental selectors for historical simulation only."""
from dataclasses import dataclass
from enum import Enum

from fx_trading_platform.financial_engineering.quantitative import spread_band
from fx_trading_platform.financial_engineering.regime import MarketRegimeEngine, Regime
from fx_trading_platform.financial_engineering.setup_history import local_session
from fx_trading_platform.technical_analysis.mtf_analyzer import MarketCondition

# Conservative unions across alternative trigger paths. Different names or frames
# alone do not establish independence.
FAMILIES = {
    "trend": {"trend_following", "trendpull", "emacross"},
    "break": {"breakout_retest", "donchian", "retest", "squeeze", "nr7", "sessionbreak"},
    "level": {"support_resistance", "supply_demand", "setforget"},
    "turn": {"reversal_trading", "failbreak", "ict", "smc"},
    "oscillator": {"rsi2", "bbrevert", "hastoch"},
}
FAMILY = {name: family for family, names in FAMILIES.items() for name in names}
SOURCES = {
    "trend": {"ema", "momentum"},
    "break": {"level", "expansion"},
    "level": {"level", "rejection"},
    "turn": {"level", "rejection", "sweep"},
    "oscillator": {"momentum"},
}
EXTRA = {
    "trend_following": {"structure"}, "trendpull": {"rejection", "level"},
    "breakout_retest": {"momentum", "structure"}, "support_resistance": {"momentum"},
    "reversal_trading": {"momentum", "structure"}, "smc": {"structure", "expansion"},
    "ict": {"expansion"}, "setforget": {"ema"}, "bbrevert": {"level", "rejection"},
    "retest": {"rejection"}, "squeeze": {"ema"}, "rsi2": {"ema"},
}
RANGE = {"level", "turn", "oscillator"}
ELIGIBLE = {
    Regime.TRENDING: {"trend", "level", "oscillator", "break"},
    Regime.RANGING: RANGE, Regime.ACCUMULATION: RANGE, Regime.DISTRIBUTION: RANGE,
    Regime.BREAKOUT: {"break", "trend"}, Regime.REVERSAL: RANGE,
    Regime.EXPANSION: {"break", "trend"},
}


def independent(a, b):
    left, right = FAMILY[a], FAMILY[b]
    return left != right and (SOURCES[left] | EXTRA.get(a, set())).isdisjoint(
        SOURCES[right] | EXTRA.get(b, set()))


def bias(direction):
    return "BULLISH" if direction == "BUY" else "BEARISH"


def shifted(mtf, direction):
    expected = bias(direction)
    side = 1 if direction == "BUY" else -1
    for tf in ("H4", "H1", "M30", "M15"):
        frame = mtf.timeframes.get(tf)
        if not frame or (tf != "H1" and frame.structure.trend != expected):
            return False
        s, ind = frame.structure, frame.indicators
        if (s.choch_bearish if side > 0 else s.choch_bullish):
            return False
        if tf == "H1" and not (s.choch_bullish if side > 0 else s.choch_bearish):
            return False
        if tf != "H4" and not (ind.adx_14 >= 22 and side * ind.macd_hist > 0):
            return False
    return True


def rank(rows):
    """Only the best disjoint corroborator can add credit. Near ties abstain."""
    best = {}
    for lead, quality in rows:
        group = [lead]
        support = max(((q, r.strategy_name, r) for r, q in rows
                       if r.direction == lead.direction and q >= .65
                       and independent(lead.strategy_name, r.strategy_name)),
                      default=None, key=lambda item: item[:2])
        if support:
            quality += .06 * support[0]
            group.append(support[2])
        previous = best.get(lead.direction)
        if previous is None or quality > previous[0]:
            best[lead.direction] = quality, group
    ordered = sorted(best.values(), key=lambda x: -x[0])
    if not ordered or ordered[0][0] < .6 or (
        len(ordered) > 1 and ordered[0][0] - ordered[1][0] <= .05 + 1e-9
    ):
        return 0., []
    return min(1., ordered[0][0]), ordered[0][1]


def entry_features(mtf, snapshot, direction, level, stop, efficiency):
    frame = mtf.timeframes.get("M5")
    bars = mtf.closed_candles.get("M5")
    if not frame or bars is None or bars.empty or not stop:
        return None
    side = 1 if direction == "BUY" else -1
    bid, ask = snapshot.tick.bid, snapshot.tick.ask
    entry = ask if side > 0 else bid
    risk = side * (entry - stop)
    last = bars.iloc[-1]
    ind = frame.indicators
    atr, width = ind.atr_14, last.high - last.low
    if not (risk > 0 and atr > 0 and width > 0 and .6 <= ind.atr_ratio <= 1.8):
        return None
    sweep = frame.liquidity.recent_sweep
    if sweep and sweep.direction != bias(direction) + "_SWEEP":
        return None
    body = side * (last.close - last.open) / width
    if (efficiency <= body <= 1 and width <= 1.8 * atr and side * ind.macd_hist > 0
            and 0 < side * (bid - level) <= .8 * atr
            and -.15 <= side * (bid - last.close) / atr <= .35
            and 0 < (ask - bid) / risk <= .10):
        return "sweep" if sweep else "efficient"
    return None


def score(quality, entry, rr, fund, direction):
    aligned = fund.has_data and fund.outlook == bias(direction)
    macro = abs(fund.bias_score) * fund.news_quality_score if aligned else 0.
    return {"setup": round(55 * quality, 2), "entry": round(20 * entry, 2),
            "reward_risk": round(10 * rr, 2),
            "macro": round(15 * macro, 2) if 0 <= macro <= 1 else 0.}


class ReplayMode(Enum):
    BACKTEST = "BACKTEST"


@dataclass
class Selection:
    score = staticmethod(score)
    entry_features = staticmethod(entry_features)

    policy: str
    efficiency: float
    weights: dict

    @staticmethod
    def key(r, mtf, snapshot, fund, now):
        regime = MarketRegimeEngine().evaluate(mtf)
        risk = abs(snapshot.tick.mid - r.proposed_sl) if r.proposed_sl else None
        m5 = mtf.timeframes.get("M5")
        sweep = m5 and m5.liquidity.recent_sweep
        return (mtf.symbol, r.strategy_name, r.direction, local_session(now),
                regime.primary.value, regime.volatility, "sweep" if sweep else "efficient",
                fund.outlook if fund.has_data else "UNAVAILABLE",
                spread_band(snapshot.spread_price / risk) if risk else None)

    def choose(self, rows, mtf, daily, snapshot, fund, now):
        regime = MarketRegimeEngine().evaluate(mtf)
        allowed = ELIGIBLE.get(regime.primary, set())
        h1 = mtf.timeframes.get("H1")
        if (not daily or not allowed or not h1 or mtf.overall_condition in {
                MarketCondition.CONSOLIDATING, MarketCondition.ABNORMAL_VOLATILITY}
                or regime.primary == Regime.RANGING and h1.structure.trend != "RANGING"
                or regime.primary == Regime.EXPANSION and regime.direction != h1.structure.trend):
            return 0., []
        s, action = h1.structure, h1.price_action
        if ((s.choch_bullish or action.bullish_breakout) and
                (s.choch_bearish or action.bearish_breakout)):
            return 0., []
        ranked = []
        for r in rows:
            expected = bias(r.direction)
            if (FAMILY.get(r.strategy_name) not in allowed or not 0 < r.confidence <= 1
                    or regime.direction not in ("NEUTRAL", expected)
                    or mtf.primary_bias not in ("NEUTRAL", expected)):
                continue
            if r.direction != daily and (self.policy != "intraday" or not shifted(mtf, r.direction)):
                continue
            if FAMILY[r.strategy_name] == "break":
                level = broken_level(r)
                side = 1 if r.direction == "BUY" else -1
                if level is None or not 0 < side * (snapshot.tick.bid - level) <= h1.indicators.atr_14:
                    continue
            quality = r.confidence
            if self.weights:
                key = self.key(r, mtf, snapshot, fund, now)
                quality += self.weights.get(key, 0.)
            ranked.append((r, quality))
        quality, group = rank(ranked)
        macro_support = (group and fund.has_data and fund.outlook == bias(group[0].direction)
                         and fund.news_quality_score >= .6 and abs(fund.bias_score) >= .35)
        if group and group[0].direction != daily and len(group) < 2 and not macro_support:
            return 0., []
        return quality, group


def broken_level(row):
    return next((row.evidence[k] for k in ("broken_high", "broken_low", "broken_support",
                "broken_resistance", "reclaimed_high", "reclaimed_low") if k in row.evidence), None)
