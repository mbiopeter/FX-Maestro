"""Unified signal generation, M5/M1 entry confirmation, and SL/TP calculation."""

from fx_trading_platform.signals.entry_confirmation import EntryConfirmationResult, EntryConfirmer
from fx_trading_platform.signals.signal_engine import SignalDecision, SignalEngine, UnifiedSignal
from fx_trading_platform.signals.sl_tp_calculator import SLTPCalculator, SLTPPlan

__all__ = [
    "EntryConfirmationResult",
    "EntryConfirmer",
    "SLTPCalculator",
    "SLTPPlan",
    "SignalDecision",
    "SignalEngine",
    "UnifiedSignal",
]
