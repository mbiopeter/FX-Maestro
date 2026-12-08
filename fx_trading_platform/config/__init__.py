"""Configuration package for the FX & Gold trading platform."""

from fx_trading_platform.config.instruments import (
    ALL_CANONICAL_INSTRUMENTS,
    EXOTIC_FOREX_PAIRS,
    MAJOR_FOREX_PAIRS,
    MINOR_FOREX_PAIRS,
    PRECIOUS_METALS,
    InstrumentCategory,
    InstrumentDefinition,
    get_default_instruments,
    get_instrument_definition,
)
from fx_trading_platform.config.settings import (
    AppSettings,
    DashboardSettings,
    MT5Settings,
    NewsSettings,
    NotificationSettings,
    RiskSettings,
    SessionSettings,
    SignalSettings,
    TradingMode,
    load_settings,
)

__all__ = [
    "ALL_CANONICAL_INSTRUMENTS",
    "EXOTIC_FOREX_PAIRS",
    "MAJOR_FOREX_PAIRS",
    "MINOR_FOREX_PAIRS",
    "PRECIOUS_METALS",
    "AppSettings",
    "DashboardSettings",
    "InstrumentCategory",
    "InstrumentDefinition",
    "MT5Settings",
    "NewsSettings",
    "NotificationSettings",
    "RiskSettings",
    "SessionSettings",
    "SignalSettings",
    "TradingMode",
    "get_default_instruments",
    "get_instrument_definition",
    "load_settings",
]
