"""MetaTrader 5 connection manager and typed API wrapper."""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from time import sleep
from typing import Any

import pandas as pd

from fx_trading_platform.pipeline import timed
from fx_trading_platform.config.settings import MT5Settings, TradingMode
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

_MUTATION_LOCK = threading.RLock()
logger = logging.getLogger("fx_trading_platform.mt5")

# Standard MT5 constants (kept independent of import failure on non-MT5 hosts)
TIMEFRAME_MAP: dict[str, int] = {
    "M1": 1,
    "M5": 5,
    "M15": 15,
    "M30": 30,
    "H1": 16385,
    "H4": 16388,
    "D1": 16408,
    "W1": 32769,
}

TIMEFRAME_SECONDS: dict[str, int] = {
    "M1": 60,
    "M5": 300,
    "M15": 900,
    "M30": 1800,
    "H1": 3600,
    "H4": 14400,
    "D1": 86400,
    "W1": 604800,
}

COMMON_TERMINAL_PATHS: tuple[str, ...] = (
    r"C:\Program Files\MetaTrader 5\terminal64.exe",
    r"C:\Program Files (x86)\MetaTrader 5\terminal64.exe",
)


class RealMT5Backend:
    """Thin adapter delegating directly to the official MetaTrader5 package."""

    def __init__(self) -> None:
        import MetaTrader5 as mt5  # local import so pure-mock unit tests work everywhere

        self._mt5 = mt5

    def initialize(self, path: str | None = None, **kwargs: Any) -> bool:
        if path:
            return bool(self._mt5.initialize(path, **kwargs))
        return bool(self._mt5.initialize(**kwargs))

    def shutdown(self) -> None:
        self._mt5.shutdown()

    def last_error(self) -> tuple[int, str]:
        err = self._mt5.last_error()
        return (int(err[0]), str(err[1])) if err else (0, "Unknown")

    def terminal_info(self) -> Any:
        return self._mt5.terminal_info()

    def account_info(self) -> Any:
        return self._mt5.account_info()

    def symbols_get(self, group: str | None = None) -> tuple[Any, ...] | None:
        return self._mt5.symbols_get(group) if group else self._mt5.symbols_get()

    def symbol_select(self, symbol: str, enable: bool = True) -> bool:
        return bool(self._mt5.symbol_select(symbol, enable))

    def symbol_info(self, symbol: str) -> Any:
        return self._mt5.symbol_info(symbol)

    def symbol_info_tick(self, symbol: str) -> Any:
        return self._mt5.symbol_info_tick(symbol)

    def copy_rates_from_pos(self, symbol: str, timeframe: int, start_pos: int, count: int) -> Any:
        return self._mt5.copy_rates_from_pos(symbol, timeframe, start_pos, count)

    def copy_rates_range(self, symbol: str, timeframe: int, start: datetime, end: datetime) -> Any:
        return self._mt5.copy_rates_range(symbol, timeframe, start, end)

    def copy_ticks_from(self, symbol: str, date_from: datetime, count: int, flags: int) -> Any:
        return self._mt5.copy_ticks_from(symbol, date_from, count, flags)

    def order_calc_margin(self, *args):
        return self._mt5.order_calc_margin(*args)

    def order_calc_profit(self, *args):
        return self._mt5.order_calc_profit(*args)

    def positions_get(self, **kwargs: Any) -> tuple[Any, ...] | None:
        return self._mt5.positions_get(**kwargs)

    def orders_get(self, **kwargs: Any) -> tuple[Any, ...] | None:
        return self._mt5.orders_get(**kwargs)

    def history_deals_get(
        self, date_from: datetime | None = None, date_to: datetime | None = None, *, position: int | None = None,
    ) -> tuple[Any, ...] | None:
        if position is not None:
            return self._mt5.history_deals_get(position=position)
        if date_from is None or date_to is None:
            raise ValueError("A history date range or position ID is required")
        return self._mt5.history_deals_get(date_from, date_to)

    def order_check(self, request: dict[str, Any]) -> Any:
        return self._mt5.order_check(request)

    def order_send(self, request: dict[str, Any]) -> Any:
        return self._mt5.order_send(request)


class MT5Client:
    """High-level MetaTrader 5 connectivity, data retrieval, and execution adapter."""

    def __init__(
        self, settings: MT5Settings, backend: MT5BackendProtocol | None = None,
        *, order_mode: Callable[[], TradingMode] | None = None,
        require_terminal_path: bool = False,
    ) -> None:
        self.settings = settings
        self._backend: MT5BackendProtocol = backend or RealMT5Backend()
        self._order_mode = order_mode
        self._require_terminal_path = require_terminal_path or os.environ.get("FX_MAESTRO_WINE_LINUX") == "1"
        self._bound_account: tuple[str, int, str, int] | None = None
        self._connected = False
        self.connection_generation = 0
        self._selected_symbols: set[str] = set()
        self.last_error_msg: str | None = None

    @property
    def is_connected(self) -> bool:
        if not self._connected:
            return False
        info = self.get_terminal_info()
        if info is None or not info.connected:
            self._connected = False
            return False
        return True

    def detect_terminal_path(self) -> str | None:
        if self.settings.terminal_path:
            if Path(self.settings.terminal_path).is_file():
                return self.settings.terminal_path
            if self._require_terminal_path:
                return None
        for candidate in COMMON_TERMINAL_PATHS:
            if Path(candidate).is_file():
                return candidate
        return None

    def connect(self, *, broker_wait_seconds: int = 0) -> bool:
        """Initialize MT5 and optionally give a freshly opened terminal time to log in."""
        # Wine may still be starting MT5 when the binding begins its IPC handshake.
        timeout = self.settings.timeout_ms
        if self._require_terminal_path and broker_wait_seconds > 0:
            timeout = max(timeout, 60000)
        kwargs: dict[str, Any] = {"timeout": timeout}
        if self.settings.login and self.settings.password and self.settings.server:
            kwargs["login"] = self.settings.login
            kwargs["password"] = self.settings.password.get_secret_value()
            kwargs["server"] = self.settings.server

        if self._require_terminal_path:
            detected = self.detect_terminal_path()
            if detected is None:
                self._connected = False
                self.last_error_msg = "MT5 terminal executable not found in Wine. Set MT5_TERMINAL_PATH to its Windows path."
                logger.error(self.last_error_msg)
                return False
            ok = self._backend.initialize(path=detected, **kwargs)
        else:
            # Default initialization can attach to a terminal already running.
            ok = self._backend.initialize(**kwargs)
            if not ok and (detected := self.detect_terminal_path()):
                ok = self._backend.initialize(path=detected, **kwargs)

        if not ok:
            code, msg = self._backend.last_error()
            self._connected = False
            self.last_error_msg = f"MT5 initialize failed ({code}): {msg}"
            logger.error(self.last_error_msg)
            return False

        acct = None
        for attempt in range(broker_wait_seconds + 1):
            term = self.get_terminal_info()
            if term is not None and term.connected:
                acct = self.get_account_info()
                if acct is not None:
                    break
            if attempt < broker_wait_seconds:
                sleep(1)
        if acct is None:
            self._connected = False
            self.last_error_msg = "MT5 terminal initialized but not connected to broker server"
            logger.warning(self.last_error_msg)
            return False

        self._connected = True
        self.connection_generation += 1
        self._selected_symbols.clear()
        self.last_error_msg = None
        logger.info(
            "Connected to MT5 | server=%s | login=%s | mode=%s | balance=%.2f %s",
            acct.server,
            acct.login,
            "DEMO" if acct.is_demo else "REAL" if acct.is_real else "CONTEST",
            acct.balance,
            acct.currency,
        )
        return True

    def ensure_connected(self) -> bool:
        """Verify live connection or attempt automatic reconnection."""
        if self.is_connected:
            return True
        logger.warning("MT5 connection lost or uninitialized; attempting reconnect...")
        return self.connect()

    def disconnect(self) -> None:
        self._backend.shutdown()
        self._connected = False
        logger.info("MT5 connection closed.")

    @timed("terminal")
    def get_terminal_info(self) -> TerminalInfoData | None:
        raw = self._backend.terminal_info()
        if raw is None:
            return None
        return TerminalInfoData(
            connected=bool(getattr(raw, "connected", False)),
            trade_allowed=bool(getattr(raw, "trade_allowed", False)),
            name=str(getattr(raw, "name", "MetaTrader 5")),
            company=str(getattr(raw, "company", "")),
            path=str(getattr(raw, "path", "")),
            build=int(getattr(raw, "build", 0)),
        )

    def bind_account(self, account: AccountInfoData) -> None:
        """Keep the current process on the same account until the next launch."""
        self._bound_account = account.ledger_identity

    @timed("account")
    def get_account_info(self) -> AccountInfoData | None:
        account = self._read_account()
        if account is not None and self._bound_account not in (None, account.ledger_identity):
            return None
        return account

    def account_changed(self) -> bool:
        """Detect a new sign-in while tolerating temporary broker disconnections."""
        terminal = self.get_terminal_info()
        if self._bound_account is None or terminal is None or not terminal.connected:
            return False
        account = self._read_account()
        return bool(account and account.login > 0 and account.server and account.currency
                    and account.ledger_identity != self._bound_account)

    def _read_account(self) -> AccountInfoData | None:
        raw = self._backend.account_info()
        if raw is None:
            return None
        return AccountInfoData(
            login=int(getattr(raw, "login", 0)),
            server=str(getattr(raw, "server", "")),
            currency=str(getattr(raw, "currency", "")),
            balance=float(getattr(raw, "balance", 0.0)),
            equity=float(getattr(raw, "equity", 0.0)),
            margin=float(getattr(raw, "margin", 0.0)),
            margin_free=float(getattr(raw, "margin_free", 0.0)),
            margin_level=float(getattr(raw, "margin_level", 0.0)),
            profit=float(getattr(raw, "profit", 0.0)),
            leverage=int(getattr(raw, "leverage", 100)),
            trade_mode=int(getattr(raw, "trade_mode", 0)),
            credit=float(getattr(raw, "credit", 0.0)),
            margin_mode=getattr(raw, "margin_mode", None),
            trade_allowed=bool(getattr(raw, "trade_allowed", False)),
        )

    def list_broker_symbols(self) -> list[str]:
        raw_symbols = self._backend.symbols_get() or ()
        return [str(raw.name) for raw in raw_symbols if getattr(raw, "name", None)]

    def get_symbol_catalogue(self) -> list[SymbolSpec]:
        """Read catalogue metadata in one call before selecting entry candidates."""
        catalogue = []
        for raw in self._backend.symbols_get() or ():
            name = getattr(raw, "name", None)
            if not name:
                continue
            if hasattr(raw, "currency_base") and hasattr(raw, "currency_profit"):
                spec = self._symbol_spec(name, name, raw)
            else:
                spec = self.get_symbol_spec(name, select_symbol=False)
            if spec:
                catalogue.append(spec)
        return catalogue

    def select_symbol(self, broker_symbol: str) -> bool:
        selected = self._backend.symbol_select(broker_symbol, True)
        if selected:
            self._selected_symbols.add(broker_symbol)
        else:
            self._selected_symbols.discard(broker_symbol)
        return selected

    @timed("spec")
    def get_symbol_spec(
        self, broker_symbol: str, canonical_symbol: str | None = None, *, select_symbol: bool = True,
    ) -> SymbolSpec | None:
        if select_symbol:
            self._backend.symbol_select(broker_symbol, True)
        raw = self._backend.symbol_info(broker_symbol)
        if raw is None:
            return None
        return self._symbol_spec(broker_symbol, canonical_symbol or broker_symbol, raw)

    @staticmethod
    def _symbol_spec(broker_symbol: str, canonical_symbol: str, raw: Any) -> SymbolSpec:
        return SymbolSpec(
            broker_symbol=broker_symbol,
            canonical_symbol=canonical_symbol,
            digits=int(getattr(raw, "digits", 5)),
            point=float(getattr(raw, "point", 0.00001)),
            trade_tick_size=float(getattr(raw, "trade_tick_size", getattr(raw, "point", 0.00001))),
            trade_tick_value=float(getattr(raw, "trade_tick_value", 1.0)),
            trade_contract_size=float(getattr(raw, "trade_contract_size", 100000.0)),
            volume_min=float(getattr(raw, "volume_min", 0.01)),
            volume_max=float(getattr(raw, "volume_max", 100.0)),
            filling_mode=int(getattr(raw, "filling_mode", 0)),
            volume_step=float(getattr(raw, "volume_step", 0.01)),
            trade_stops_level=int(getattr(raw, "trade_stops_level", 0)),
            trade_freeze_level=int(getattr(raw, "trade_freeze_level", 0)),
            spread=int(getattr(raw, "spread", 0)),
            trade_mode=int(getattr(raw, "trade_mode", 4)),
            margin_initial=float(getattr(raw, "margin_initial", 0.0)),
            currency_base=str(getattr(raw, "currency_base", "")),
            currency_profit=str(getattr(raw, "currency_profit", "")),
            currency_margin=str(getattr(raw, "currency_margin", "")),
            description=str(getattr(raw, "description", "")),
            trade_calc_mode=getattr(raw, "trade_calc_mode", None),
            swap_mode=getattr(raw, "swap_mode", None),
            swap_long=float(getattr(raw, "swap_long", 0.)),
            swap_short=float(getattr(raw, "swap_short", 0.)),
        )

    @timed("tick")
    def get_tick(self, broker_symbol: str) -> TickData | None:
        raw = self._backend.symbol_info_tick(broker_symbol)
        if raw is None:
            return None
        ts = int(getattr(raw, "time", 0))
        if ts <= 0:
            return None
        bid = float(getattr(raw, "bid", 0.0))
        ask = float(getattr(raw, "ask", 0.0))
        if not 0 < bid <= ask < float("inf"):
            return None
        return TickData(
            symbol=broker_symbol,
            bid=bid,
            ask=ask,
            last=float(getattr(raw, "last", bid)),
            time=datetime.fromtimestamp(ts, tz=timezone.utc),
            volume=int(getattr(raw, "volume", 0)),
        )

    @timed("rates")
    def get_rates(self, broker_symbol: str, timeframe: str, count: int = 300, start_pos: int = 0) -> pd.DataFrame:
        tf_code = TIMEFRAME_MAP.get(timeframe.upper())
        if tf_code is None:
            raise ValueError(f"Unsupported timeframe: {timeframe}")
        if broker_symbol not in self._selected_symbols:
            self.select_symbol(broker_symbol)
        rates = self._backend.copy_rates_from_pos(broker_symbol, tf_code, start_pos, count)
        if rates is None:
            self._selected_symbols.discard(broker_symbol)
        return self._rates_frame(rates)

    def get_rates_range(self, broker_symbol: str, timeframe: str, start: datetime, end: datetime) -> pd.DataFrame:
        reader = getattr(self._backend, "copy_rates_range", None)
        if reader is None:
            bars = self.get_rates(broker_symbol, timeframe, count=int((end - start).total_seconds() / TIMEFRAME_SECONDS[timeframe]) + 2)
            return bars.loc[bars["timestamp"].between(start, end)]
        self._backend.symbol_select(broker_symbol, True)
        return self._rates_frame(reader(broker_symbol, TIMEFRAME_MAP[timeframe], start, end))

    @staticmethod
    def _rates_frame(rates: Any) -> pd.DataFrame:
        if rates is None or len(rates) == 0:
            return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "tick_volume", "spread", "real_volume"])
        df = pd.DataFrame(rates)
        df["timestamp"] = pd.to_datetime(df["time"], unit="s", utc=True)
        cols = ["timestamp", "open", "high", "low", "close", "tick_volume", "spread", "real_volume"]
        for col in ("tick_volume", "spread", "real_volume"):
            if col not in df.columns:
                df[col] = 0
        return df[cols].sort_values("timestamp").reset_index(drop=True)

    def get_recent_ticks(self, broker_symbol: str, since: datetime, count: int = 200) -> pd.DataFrame:
        ticks = self._backend.copy_ticks_from(broker_symbol, since, count, 1)
        if ticks is None or len(ticks) == 0:
            return pd.DataFrame(columns=["timestamp", "bid", "ask", "last", "volume"])
        df = pd.DataFrame(ticks)
        df["timestamp"] = pd.to_datetime(df["time"], unit="s", utc=True)
        for col in ("last", "volume"):
            if col not in df.columns:
                df[col] = 0
        return df[["timestamp", "bid", "ask", "last", "volume"]]

    def standalone_margin(self, symbol, side, volume, price):
        """Unhedged initial margin, in account currency, for one position."""
        import math
        calculate = getattr(self._backend, "order_calc_margin", None)
        value = self._read_account_data(calculate, side, symbol, volume, price) if calculate else None
        if value is None or not math.isfinite(value) or value <= 0:
            raise ValueError(f"Cannot verify standalone margin for {symbol}")
        return value

    def stop_loss_amount(self, symbol, side, volume, price, stop, risk):
        """Positive remaining downside in deposit currency, including cost reserves."""
        import math

        spec = self.get_symbol_spec(symbol)
        if (not spec or not spec.is_valid() or side not in (0, 1)
                or not all(math.isfinite(x) and x > 0 for x in (price, stop, volume))
                or (price - stop) * (1 if side == 0 else -1) <= 0):
            raise ValueError(f"Unverified protection on {symbol}")
        stressed = stop + (-1 if side == 0 else 1) * risk.stop_slippage_points * spec.point
        pnl = self._backend.order_calc_profit(side, symbol, volume, price, stressed)
        if pnl is None or not math.isfinite(pnl) or pnl >= 0:
            raise ValueError(f"Unavailable account-currency loss on {symbol}")
        return -pnl + risk.commission_per_lot * volume

    @timed("positions")
    def get_positions(
        self, symbol: str | None = None, magic: int | None = None, *, require_available: bool = True,
    ) -> list[PositionInfoData]:
        kwargs: dict[str, Any] = {}
        if symbol:
            kwargs["symbol"] = symbol
        raw = self._read_account_data(self._backend.positions_get, **kwargs)
        if raw is None and require_available:
            raise ConnectionError("MT5 positions are unavailable")
        if not raw:
            return []
        result: list[PositionInfoData] = []
        for p in raw:
            p_magic = int(getattr(p, "magic", 0))
            if magic is not None and p_magic != magic:
                continue
            result.append(
                PositionInfoData(
                    ticket=int(p.ticket),
                    symbol=str(p.symbol),
                    type=int(p.type),
                    volume=float(p.volume),
                    price_open=float(p.price_open),
                    price_current=float(p.price_current),
                    sl=float(p.sl),
                    tp=float(p.tp),
                    profit=float(p.profit),
                    swap=float(getattr(p, "swap", 0.0)),
                    magic=p_magic,
                    time=datetime.fromtimestamp(int(p.time), tz=timezone.utc),
                    comment=str(getattr(p, "comment", "")),
                )
            )
        return result

    def get_pending_orders(self, symbol: str | None = None, magic: int | None = None, *, require_available: bool = False) -> list[OrderInfoData]:
        kwargs: dict[str, Any] = {}
        if symbol:
            kwargs["symbol"] = symbol
        raw = self._read_account_data(self._backend.orders_get, **kwargs)
        if raw is None and require_available:
            raise ConnectionError("MT5 pending orders are unavailable")
        if not raw:
            return []
        result: list[OrderInfoData] = []
        for o in raw:
            o_magic = int(getattr(o, "magic", 0))
            if magic is not None and o_magic != magic:
                continue
            result.append(
                OrderInfoData(
                    ticket=int(o.ticket),
                    symbol=str(o.symbol),
                    type=int(o.type),
                    volume_current=float(getattr(o, "volume_current", 0.0)),
                    price_open=float(o.price_open),
                    sl=float(o.sl),
                    tp=float(o.tp),
                    magic=o_magic,
                    comment=str(getattr(o, "comment", "")),
                )
            )
        return result

    @timed("deals")
    def get_history_deals(
        self, date_from: datetime | None = None, date_to: datetime | None = None,
        position_id: int | None = None, *, strict: bool = False,
    ) -> list[DealInfoData]:
        if position_id is not None:
            raw = self._read_account_data(self._backend.history_deals_get, position=position_id)
        else:
            if date_from is None or date_to is None:
                raise ValueError("A history date range or position ID is required")
            raw = self._read_account_data(self._backend.history_deals_get, date_from, date_to)
        if raw is None and strict:
            raise ValueError("MT5 deal history unavailable")
        if not raw:
            return []
        deals: list[DealInfoData] = []
        for d in raw:
            seconds = int(d.time)
            if strict and getattr(d, "time_msc", 0):
                seconds = d.time_msc / 1000
            deal_time = datetime.fromtimestamp(seconds, tz=timezone.utc)
            if position_id is not None and (
                (date_from is not None and deal_time < date_from)
                or (date_to is not None and deal_time > date_to)
            ):
                continue
            deals.append(
                DealInfoData(
                    ticket=int(d.ticket),
                    order=int(getattr(d, "order", 0)),
                    position_id=int(getattr(d, "position_id", 0)),
                    symbol=str(getattr(d, "symbol", "")),
                    type=int(d.type if strict else getattr(d, "type", 0)),
                    entry=int(getattr(d, "entry", 0)),
                    volume=float(getattr(d, "volume", 0.0)),
                    price=float(getattr(d, "price", 0.0)),
                    profit=float(d.profit if strict else getattr(d, "profit", 0.0)),
                    fee=float(getattr(d, "fee", 0.0)),
                    commission=float(getattr(d, "commission", 0.0)),
                    swap=float(getattr(d, "swap", 0.0)),
                    magic=int(getattr(d, "magic", 0)),
                    time=deal_time,
                    comment=str(getattr(d, "comment", "")),
                )
            )
        return deals

    def _read_account_data(self, read, *args, **kwargs):
        if self._bound_account is not None and self.get_account_info() is None:
            return None
        result = read(*args, **kwargs)
        if self._bound_account is not None and self.get_account_info() is None:
            return None
        return result

    def order_check(self, request: dict[str, Any], *, min_projected_margin_level: float | None = None) -> tuple[bool, int, str]:
        res = self._backend.order_check(request)
        if res is None:
            code, msg = self._backend.last_error()
            return False, code, msg
        retcode = int(getattr(res, "retcode", -1))
        comment = str(getattr(res, "comment", ""))
        if retcode == 0 and min_projected_margin_level is not None:
            margin = getattr(res, "margin", None)
            level = getattr(res, "margin_level", None)
            free = getattr(res, "margin_free", None)
            if free is not None and free <= 0:
                return False, -1, "Projected free margin is not positive"
            if margin is not None and margin > 0 and level is not None and level < min_projected_margin_level:
                return False, -1, f"Projected margin level {level:.1f}% below minimum {min_projected_margin_level:.1f}%"
        return retcode == 0, retcode, comment

    def order_send(
        self, request: dict[str, Any], *, expected_account: AccountInfoData | None = None,
        before_submit: Callable[[], None] | None = None,
    ) -> OrderSendResultData:
        with _MUTATION_LOCK:
            if before_submit is not None:
                before_submit()
            return self._send_locked(request, expected_account=expected_account)

    def _send_locked(self, request, *, expected_account=None):
        account = self.get_account_info()
        if (not account or not account.trade_allowed or account.trade_mode not in (0, 2)
                or (self._order_mode and TradingMode.for_account(account.is_real) != self._order_mode())
                or (account.is_real and os.getenv("FX_MAESTRO_LIVE_ACCOUNT") != f"{account.server}/{account.login}")):
            message = "SAFETY BLOCK: MT5 account unavailable, disabled, mismatched or unauthorized."
            logger.warning(message)
            return OrderSendResultData(
                retcode=10017, deal=0, order=0, volume=0.0, price=0.0, comment=message,
                raw={"local_rejection": "ACCOUNT_AUTHORIZATION"},
            )
        if expected_account is not None and account != expected_account:
            return OrderSendResultData(
                retcode=10017, deal=0, order=0, volume=0.0, price=0.0,
                comment="Account state changed at broker submission",
                raw={"local_rejection": "ACCOUNT_CHANGED",
                     "account_fields_changed": [key for key, value in vars(account).items()
                                                if value != getattr(expected_account, key)]},
            )
        res = self._backend.order_send(request)
        if res is None:
            code, msg = self._backend.last_error()
            return OrderSendResultData(retcode=code, deal=0, order=0, volume=0.0, price=0.0, comment=msg)
        return OrderSendResultData(
            retcode=int(getattr(res, "retcode", -1)),
            deal=int(getattr(res, "deal", 0)),
            order=int(getattr(res, "order", 0)),
            volume=float(getattr(res, "volume", 0.0)),
            price=float(getattr(res, "price", 0.0)),
            comment=str(getattr(res, "comment", "")),
            request_id=int(getattr(res, "request_id", 0)),
            raw={
                "retcode": int(getattr(res, "retcode", -1)),
                "deal": int(getattr(res, "deal", 0)),
                "order": int(getattr(res, "order", 0)),
                "volume": float(getattr(res, "volume", 0.0)),
                "price": float(getattr(res, "price", 0.0)),
                "bid": float(getattr(res, "bid", 0.0)),
                "ask": float(getattr(res, "ask", 0.0)),
                "retcode_external": int(getattr(res, "retcode_external", 0)),
                "comment": str(getattr(res, "comment", "")),
            },
        )
