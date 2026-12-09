from dataclasses import replace

import pandas as pd

from fx_trading_platform.financial_engineering.narrative import MarketNarrativeEngine
from fx_trading_platform.financial_engineering.regime import MarketRegimeEngine
from fx_trading_platform.technical_analysis.liquidity import LiquiditySweep
from fx_trading_platform.technical_analysis.mtf_analyzer import MultiTimeframeAnalyzer


def test_narrative_connects_conflicting_structure_to_directional_price_levels():
    candles = pd.DataFrame({"open": [1.1] * 30, "close": [1.1] * 30, "high": [1.2] * 30, "low": [1.0] * 30})
    mtf = MultiTimeframeAnalyzer().analyze_all("EURUSD", {"H1": candles})
    ref = mtf.timeframes["H1"]
    ref = replace(
        ref,
        structure=replace(ref.structure, choch_bearish=True, last_swing_high=1.2, last_swing_low=1.0),
        liquidity=replace(ref.liquidity, recent_sweep=LiquiditySweep("BEARISH_SWEEP", 1.2, 1.21, 29)),
        smc=replace(ref.smc, in_bullish_fvg=True),
    )
    mtf = replace(mtf, htf_bias="BULLISH", timeframes={"H1": ref})
    result = MarketNarrativeEngine().evaluate(mtf, MarketRegimeEngine().evaluate(mtf))
    assert "higher-timeframe" in result.continuation
    assert any("fair value gap" in row for row in result.bullish)
    assert any("change of character" in row for row in result.bearish)
    assert any("sweep" in row for row in result.bearish)
    assert (result.upside_level, result.downside_level) == (1.2, 1.0)
