"""Configuration package for the FX & Gold trading platform."""

from fx_trading_platform.config.instruments import (
    InstrumentCategory,
    InstrumentDefinition,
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
    "get_instrument_definition",
    "load_settings",
]
