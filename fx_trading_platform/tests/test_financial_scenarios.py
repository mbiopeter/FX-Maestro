from dataclasses import replace

from fx_trading_platform.financial_engineering.macro import MacroAssessment
from fx_trading_platform.financial_engineering.narrative import MarketNarrative
from fx_trading_platform.financial_engineering.regime import Regime, RegimeAssessment
from fx_trading_platform.financial_engineering.scenarios import ScenarioEngine


def test_scenario_requires_levels_closed_entry_confirmation_and_blackout_clearance():
    narrative = MarketNarrative("range", ("bullish structure",), (), "", "", "H1", 1.1, None, 1.2, 1.0)
    regime = RegimeAssessment(Regime.TRENDING, "BULLISH", "NORMAL", "H1", ())
    macro = MacroAssessment("BULLISH", "", (), (), (), 0.0, None)
    engine = ScenarioEngine()
    primary, opposite, neutral = engine.evaluate(narrative, regime, macro, "BULLISH", "BULLISH", 1.21)
    assert (primary.role, primary.state, primary.invalidation) == ("PRIMARY", "ACTIVE", 1.0)
    assert primary.objective > primary.trigger
    assert opposite.state == "PENDING" and neutral.bias == "NEUTRAL"
    assert engine.evaluate(narrative, regime, macro, "BULLISH", "NEUTRAL", 1.21)[0].state == "PENDING"
    assert engine.evaluate(narrative, regime, replace(macro, blackout="CPI"), "BULLISH", "BULLISH", 1.21)[0].state == "PENDING"
    assert engine.evaluate(replace(narrative, upside_level=None), regime, macro, "BULLISH", "BULLISH", 1.21)[0].state == "UNAVAILABLE"
