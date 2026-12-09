from dataclasses import replace

import pandas as pd

from fx_trading_platform.financial_engineering.thesis import ThesisState, assess_thesis
from fx_trading_platform.technical_analysis.mtf_analyzer import MultiTimeframeAnalyzer


def test_thesis_tracks_adverse_context_without_resetting_invalidation():
    bars = pd.DataFrame({"open": [1.1] * 25, "high": [1.2] * 25, "low": [1.0] * 25, "close": [1.1] * 25})
    mtf = MultiTimeframeAnalyzer().analyze_all("EURUSD", {"H1": bars})
    assert assess_thesis("BUY", 1.1, 1.0, 1.05, 1.1, mtf, None, None).state == ThesisState.HEALTHY
    against = replace(mtf, primary_bias="BEARISH", entry_bias="BEARISH")
    assert assess_thesis("BUY", 1.1, 1.0, 1.05, 1.08, against, None, None).state == ThesisState.DETERIORATING
    invalidated = assess_thesis("BUY", 1.1, 1.0, 1.05, 1.04, mtf, None, None)
    assert invalidated.state == ThesisState.INVALIDATED and invalidated.level == 1.05
    assert assess_thesis("BUY", 1.1, 1.0, 1.05, 1.11, mtf, None, None, invalidated.state).state == ThesisState.INVALIDATED
    assert assess_thesis("SELL", 1.1, 1.2, 1.15, 1.16, mtf, None, None).state == ThesisState.INVALIDATED
