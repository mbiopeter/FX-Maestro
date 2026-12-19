from dataclasses import replace

import pandas as pd
import pytest

from fx_trading_platform.financial_engineering.regime import MarketRegimeEngine, Regime
from fx_trading_platform.technical_analysis.liquidity import LiquiditySweep
from fx_trading_platform.technical_analysis.mtf_analyzer import MultiTimeframeAnalyzer


@pytest.fixture
def market():
    candles = pd.DataFrame({"open": [1.1] * 30, "close": [1.1] * 30, "high": [1.2] * 30, "low": [1.0] * 30})
    return MultiTimeframeAnalyzer().analyze_all("EURUSD", {"H1": candles})


@pytest.mark.parametrize(
    "expected",
    [Regime.TRENDING, Regime.RANGING, Regime.BREAKOUT, Regime.REVERSAL, Regime.ACCUMULATION,
     Regime.DISTRIBUTION, Regime.COMPRESSION, Regime.EXPANSION, Regime.UNAVAILABLE],
)
def test_market_regime_evidence(market, expected):
    ref = market.timeframes["H1"]
    ind = replace(ref.indicators, atr_ratio=1.0, adx_14=12)
    structure = replace(ref.structure, trend="RANGING", choch_bullish=False, choch_bearish=False)
    action = replace(ref.price_action, bullish_breakout=False, bearish_breakout=False)
    liquidity = replace(ref.liquidity, recent_sweep=None)
    match expected:
        case Regime.TRENDING:
            ind = replace(ind, adx_14=30, trend_direction="BULLISH")
            structure = replace(structure, trend="BULLISH")
        case Regime.BREAKOUT:
            action = replace(action, bullish_breakout=True)
        case Regime.REVERSAL:
            structure = replace(structure, choch_bearish=True)
            ind = replace(ind, atr_ratio=1.8)
        case Regime.ACCUMULATION:
            liquidity = replace(liquidity, recent_sweep=LiquiditySweep("BULLISH_SWEEP", 1.05, 1.0, 29))
            action = replace(action, bullish_rejection=True)
        case Regime.DISTRIBUTION:
            liquidity = replace(liquidity, recent_sweep=LiquiditySweep("BEARISH_SWEEP", 1.15, 1.2, 29))
            action = replace(action, bearish_rejection=True)
        case Regime.COMPRESSION:
            ind = replace(ind, atr_ratio=0.7)
        case Regime.EXPANSION:
            ind = replace(ind, atr_ratio=1.5)
    ref = replace(ref, indicators=ind, structure=structure, price_action=action, liquidity=liquidity)
    frames = {} if expected == Regime.UNAVAILABLE else {"H1": ref}
    result = MarketRegimeEngine().evaluate(replace(market, timeframes=frames))
    assert result.primary == expected
    assert result.evidence
    if expected == Regime.REVERSAL:
        assert result.volatility == "EXPANSION"


def test_research_selector_needs_positive_regime_support():
    from types import SimpleNamespace as Row

    from fx_trading_platform.financial_engineering.regime import Regime, research_selection
    from fx_trading_platform.strategies import ALL_STRATEGIES

    signal = Row(direction="BUY", agreeing_strategies=["fibonacci_trend", "momentum_scalp", "smc_liquidity"])
    regime = Row(primary=Regime.TRENDING, direction="BULLISH")
    edges = {"smc_liquidity": Row(expectancy_interval_95=(1., 3.)), "momentum_scalp": Row(expectancy_interval_95=(-1., 2.))}
    assert research_selection(regime, signal, edges, ALL_STRATEGIES) == "WAIT"
    edges["fibonacci_trend"] = Row(expectancy_interval_95=(.1, 1.))
    assert research_selection(regime, signal, edges, ALL_STRATEGIES) == "fibonacci_trend"
    regime.primary = Regime.COMPRESSION
    assert research_selection(regime, signal, edges, ALL_STRATEGIES) == "WAIT"


def test_flat_candles_override_stale_directional_indicators(market):
    import pandas as pd
    candles = pd.DataFrame(dict(high=[1.] * 21, low=[1.] * 21, close=[1.] * 21))
    assert MarketRegimeEngine().evaluate(replace(market, closed_candles={"H1": candles})).primary == Regime.INACTIVE
