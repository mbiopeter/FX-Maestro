"""Independent trading strategy modules feeding the unified signal engine."""

from fx_trading_platform.config.settings import SignalSettings
from fx_trading_platform.strategies.additional import ADDITIONAL_STRATEGIES
from fx_trading_platform.strategies.base import BaseStrategy, StrategyResult
from fx_trading_platform.strategies.breakout_retest import BreakoutRetestStrategy
from fx_trading_platform.strategies.reversal_trading import ReversalTradingStrategy
from fx_trading_platform.strategies.smc_strategy import SMCStrategy
from fx_trading_platform.strategies.supply_demand import SupplyDemandStrategy
from fx_trading_platform.strategies.support_resistance import SupportResistanceStrategy
from fx_trading_platform.strategies.trend_following import TrendFollowingStrategy

LEGACY_STRATEGIES: tuple[type[BaseStrategy], ...] = (
    TrendFollowingStrategy,
    BreakoutRetestStrategy,
    SupportResistanceStrategy,
    SupplyDemandStrategy,
    SMCStrategy,
    ReversalTradingStrategy,
)

ALL_STRATEGIES = LEGACY_STRATEGIES + ADDITIONAL_STRATEGIES
DEFAULT_SELECTION = {cls.name: cls in LEGACY_STRATEGIES for cls in ALL_STRATEGIES}
LEGACY_DETAILS = {
    "trend_following": ("Trend Following", "Trend", "Continuation", "Directional trend", "EMA alignment and structural continuation."),
    "breakout_retest": ("Breakout and Retest", "BO Retest", "Breakout", "Breakout and retest", "Established breakout with a retest or momentum confirmation."),
    "support_resistance": ("Support and Resistance", "S/R", "Reversal", "Range and key levels", "Rejection at a nearby support or resistance level."),
    "supply_demand": ("Supply and Demand", "S/D", "Zone trading", "Supply and demand zones", "Reaction from a qualifying supply or demand zone."),
    "smc": ("Smart Money Concepts", "SMC", "Structure", "Structure and liquidity", "Order blocks, fair value gaps, and liquidity context."),
    "reversal_trading": ("Reversal Trading", "Reversal", "Reversal", "Potential reversal", "CHoCH, liquidity sweeps, and price action."),
}


def enabled_strategies(settings: SignalSettings, overrides: list[BaseStrategy] | None = None) -> list[BaseStrategy]:
    # Resolve the same selection and parameters for every analysis path.
    if overrides is not None:
        return [s for s in overrides if settings.enabled_strategies.get(s.name, True)]
    return [
        cls(settings.strategy_periods.get(cls.name)) if cls in ADDITIONAL_STRATEGIES else cls()
        for cls in ALL_STRATEGIES
        if settings.enabled_strategies.get(cls.name, False)
    ]


__all__ = [
    "ALL_STRATEGIES",
    "BaseStrategy",
    "BreakoutRetestStrategy",
    "ReversalTradingStrategy",
    "SMCStrategy",
    "StrategyResult",
    "SupplyDemandStrategy",
    "SupportResistanceStrategy",
    "TrendFollowingStrategy",
]
