"""Domain models and backend protocol for MetaTrader 5 integration."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol


@dataclass(frozen=True)
class TerminalInfoData:
    connected: bool
    trade_allowed: bool
    name: str
    company: str
    path: str
    build: int = 0


@dataclass(frozen=True)
class AccountInfoData:
    login: int
    server: str
    currency: str
    balance: float
    equity: float
    margin: float
    margin_free: float
    margin_level: float
    profit: float
    leverage: int
    trade_mode: int  # 0=DEMO, 1=CONTEST, 2=REAL
    trade_allowed: bool
    margin_mode: int | None = None
    credit: float = 0.0

    @property
    def ledger_identity(self) -> tuple[str, int, str, int]:
        return self.server, self.login, self.currency, self.trade_mode

    @property
    def is_demo(self) -> bool:
        return self.trade_mode == 0

    @property
    def is_real(self) -> bool:
        return self.trade_mode == 2


@dataclass(frozen=True)
class SymbolSpec:
    broker_symbol: str
    canonical_symbol: str
    digits: int
    point: float
    trade_tick_size: float
    trade_tick_value: float
    trade_contract_size: float
    volume_min: float
    volume_max: float
    volume_step: float
    trade_stops_level: int
    spread: int
    trade_mode: int
    margin_initial: float = 0.0
    currency_base: str = ""
    currency_profit: str = ""
    currency_margin: str = ""
    description: str = ""
    trade_freeze_level: int = 0
    filling_mode: int = 0
    trade_calc_mode: int | None = None
    swap_mode: int | None = None
    swap_long: float = 0.0
    swap_short: float = 0.0

    def allows(self, direction: str) -> bool:
        return self.trade_mode in ((1, 4) if direction == "BUY" else (2, 4))

    @property
    def immediate_fill(self) -> int | None:
        """Convert symbol flags to the distinct order filling enumeration."""
        return 1 if self.filling_mode & 2 else 0 if self.filling_mode & 1 else None

    def is_valid(self) -> bool:
        return (
            self.digits >= 0
            and self.point > 0
            and self.trade_tick_size > 0
            and self.trade_tick_value > 0
            and self.trade_contract_size > 0
            and self.volume_min > 0
            and self.volume_max >= self.volume_min
            and self.volume_step > 0
        )

    def normalize_price(self, price: float) -> float:
        """Round price to broker tick size and digits."""
        ticks = round(price / self.trade_tick_size)
        return round(ticks * self.trade_tick_size, self.digits)

    def min_stop_distance(self) -> float:
        return self.trade_stops_level * self.point


@dataclass(frozen=True)
class TickData:
    symbol: str
    bid: float
    ask: float
    last: float
    time: datetime
    volume: int = 0

    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2.0

    @property
    def spread_price(self) -> float:
        return max(0.0, self.ask - self.bid)


@dataclass(frozen=True)
class PositionInfoData:
    ticket: int
    symbol: str
    type: int  # 0=BUY, 1=SELL
    volume: float
    price_open: float
    price_current: float
    sl: float
    tp: float
    profit: float
    swap: float
    magic: int
    time: datetime
    comment: str = ""

    @property
    def direction(self) -> str:
        return "BUY" if self.type == 0 else "SELL"


@dataclass(frozen=True)
class OrderInfoData:
    ticket: int
    symbol: str
    type: int
    volume_current: float
    price_open: float
    sl: float
    tp: float
    magic: int
    comment: str = ""


@dataclass(frozen=True)
class DealInfoData:
    ticket: int
    order: int
    position_id: int
    symbol: str
    type: int
    entry: int  # 0=IN, 1=OUT, 2=INOUT, 3=OUT_BY
    volume: float
    price: float
    profit: float
    commission: float
    swap: float
    magic: int
    time: datetime
    comment: str = ""
    fee: float = 0.0


@dataclass(frozen=True)
class OrderSendResultData:
    retcode: int
    deal: int
    order: int
    volume: float
    price: float
    comment: str
    request_id: int = 0
    raw: dict[str, Any] = field(default_factory=dict)


class MT5BackendProtocol(Protocol):
    """Protocol mirroring the official MetaTrader5 Python API for clean mocking."""

    def initialize(self, path: str | None = None, **kwargs: Any) -> bool: ...
    def shutdown(self) -> None: ...
    def last_error(self) -> tuple[int, str]: ...
    def terminal_info(self) -> Any: ...
    def account_info(self) -> Any: ...
    def symbols_get(self, group: str | None = None) -> tuple[Any, ...] | None: ...
    def symbol_select(self, symbol: str, enable: bool = True) -> bool: ...
    def symbol_info(self, symbol: str) -> Any: ...
    def symbol_info_tick(self, symbol: str) -> Any: ...
    def copy_rates_from_pos(self, symbol: str, timeframe: int, start_pos: int, count: int) -> Any: ...
    def copy_ticks_from(self, symbol: str, date_from: datetime, count: int, flags: int) -> Any: ...
    def order_calc_profit(self, side: int, symbol: str, volume: float, price: float, stop: float) -> float | None: ...
    def positions_get(self, **kwargs: Any) -> tuple[Any, ...] | None: ...
    def orders_get(self, **kwargs: Any) -> tuple[Any, ...] | None: ...
    def history_deals_get(
        self, date_from: datetime | None = None, date_to: datetime | None = None, *, position: int | None = None,
    ) -> tuple[Any, ...] | None: ...
    def order_check(self, request: dict[str, Any]) -> Any: ...
    def order_send(self, request: dict[str, Any]) -> Any: ...
