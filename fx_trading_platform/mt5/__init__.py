"""MT5 integration layer for broker connectivity, specifications, and execution."""

from fx_trading_platform.mt5.client import MT5Client, RealMT5Backend
from fx_trading_platform.mt5.models import (
    AccountInfoData,
    DealInfoData,
    MT5BackendProtocol,
    OrderInfoData,
    OrderSendResultData,
    PositionInfoData,
    SymbolSpec,
    TerminalInfoData,
    TickData,
)
from fx_trading_platform.mt5.symbol_mapper import MappedSymbol, SymbolMapper

__all__ = [
    "AccountInfoData",
    "DealInfoData",
    "MT5BackendProtocol",
    "MT5Client",
    "MappedSymbol",
    "OrderInfoData",
    "OrderSendResultData",
    "PositionInfoData",
    "RealMT5Backend",
    "SymbolMapper",
    "SymbolSpec",
    "TerminalInfoData",
    "TickData",
]
