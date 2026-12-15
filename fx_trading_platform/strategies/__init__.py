"""The production strategy registry, shared by both account modes."""

from fx_trading_platform.config.strategy_rules import STRATEGY_NAMES
from fx_trading_platform.strategies.base import BaseStrategy, StrategyResult
from fx_trading_platform.strategies.production import (
    CurrencyMomentum, DonchianTurtle, FibonacciTrend, MeanReversion, MomentumScalp,
    OpeningRange, SmartMoney, TimeSeriesMomentum,
)

ALL_STRATEGIES = (
    SmartMoney, MomentumScalp, OpeningRange, MeanReversion, FibonacciTrend,
    DonchianTurtle, TimeSeriesMomentum, CurrencyMomentum,
)
DEFAULT_SELECTION = dict.fromkeys(STRATEGY_NAMES, True)


def enabled_strategies(settings):
    return [strategy(settings.strategy_rules) for strategy in ALL_STRATEGIES if settings.enabled_strategies[strategy.name]]
