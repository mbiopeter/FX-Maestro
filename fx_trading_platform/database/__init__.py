"""SQLite persistence layer for the FX & Gold trading platform."""

from fx_trading_platform.database.repository import TradingRepository
from fx_trading_platform.database.schema import SCHEMA_VERSION, initialize_database

__all__ = ["SCHEMA_VERSION", "TradingRepository", "initialize_database"]
