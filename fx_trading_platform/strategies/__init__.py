"""Independent trading strategy modules feeding the unified signal engine."""

from fx_trading_platform.strategies.base import BaseStrategy, StrategyResult
from fx_trading_platform.strategies.breakout_retest import BreakoutRetestStrategy
from fx_trading_platform.strategies.reversal_trading import ReversalTradingStrategy
from fx_trading_platform.strategies.smc_strategy import SMCStrategy
from fx_trading_platform.strategies.supply_demand import SupplyDemandStrategy
from fx_trading_platform.strategies.support_resistance import SupportResistanceStrategy
from fx_trading_platform.strategies.trend_following import TrendFollowingStrategy

ALL_STRATEGIES: tuple[type[BaseStrategy], ...] = (
    TrendFollowingStrategy,
    BreakoutRetestStrategy,
    SupportResistanceStrategy,
    SupplyDemandStrategy,
    SMCStrategy,
    ReversalTradingStrategy,
)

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
