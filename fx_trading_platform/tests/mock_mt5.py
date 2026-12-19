"""Realistic mock MT5 backend for unit and integration testing without live orders."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import numpy as np

from fx_trading_platform.mt5.client import TIMEFRAME_SECONDS


def generate_synthetic_ohlcv(
    symbol: str,
    timeframe: str,
    count: int = 350,
    start_price: float = 1.0800,
    drift: float = 0.0001,
    volatility: float = 0.0012,
    seed: int = 42,
    end_time: datetime | None = None,
) -> list[dict[str, Any]]:
    """Generate deterministic realistic OHLCV bars for testing."""
    rng = np.random.default_rng(seed)
    tf_sec = TIMEFRAME_SECONDS[timeframe.upper()]
    end_dt = end_time or datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)
    # Align end_dt cleanly to timeframe boundary
    epoch_end = int(end_dt.timestamp()) // tf_sec * tf_sec

    bars: list[dict[str, Any]] = []
    price = start_price
    for i in range(count):
        bar_time = epoch_end - (count - 1 - i) * tf_sec
        ret = drift + rng.normal(0.0, volatility)
        open_p = price
        close_p = max(0.0001, open_p + ret)
        wick_up = abs(rng.normal(0.0, volatility * 0.6))
        wick_dn = abs(rng.normal(0.0, volatility * 0.6))
        high_p = max(open_p, close_p) + wick_up
        low_p = max(0.0001, min(open_p, close_p) - wick_dn)
        bars.append(
            {
                "time": bar_time,
                "open": round(open_p, 5),
                "high": round(high_p, 5),
                "low": round(low_p, 5),
                "close": round(close_p, 5),
                "tick_volume": int(rng.integers(50, 500)),
                "spread": 8 if "XAU" not in symbol else 200,
                "real_volume": 0,
            }
        )
        price = close_p
    return bars


@dataclass
class MockMT5Config:
    trade_mode: int = 0  # 0=DEMO, 2=REAL
    balance: float = 10_000.0
    equity: float = 10_000.0
    connected: bool = True
    trade_allowed: bool = True


class MockMT5Backend:
    """In-memory MetaTrader 5 backend implementing MT5BackendProtocol."""

    def __init__(self, config: MockMT5Config | None = None) -> None:
        self.config = config or MockMT5Config()
        self.initialized = False
        self._last_error = (1, "Success")
        self._positions: list[SimpleNamespace] = []
        self._orders: list[SimpleNamespace] = []
        self._deals: list[SimpleNamespace] = []
        self._next_ticket = 500001
        self._now = datetime(2026, 12, 8, 10, 5, tzinfo=timezone.utc)
        self.sent_requests: list[dict[str, Any]] = []

        self._specs: dict[str, SimpleNamespace] = {
            "EURUSDm": SimpleNamespace(
                name="EURUSDm",
                digits=5,
                point=1e-5,
                trade_tick_size=1e-5,
                trade_tick_value=1.0,
                trade_contract_size=100_000.0,
                volume_min=0.01,
                volume_max=200.0,
                volume_step=0.01,
                trade_stops_level=0,
                spread=6,
                trade_mode=4,
                margin_initial=0.0,
                currency_base="EUR",
                currency_profit="USD",
                currency_margin="EUR",
                description="Euro vs US Dollar",
            ),
            "GBPUSDm": SimpleNamespace(
                name="GBPUSDm",
                digits=5,
                point=1e-5,
                trade_tick_size=1e-5,
                trade_tick_value=1.0,
                trade_contract_size=100_000.0,
                volume_min=0.01,
                volume_max=200.0,
                volume_step=0.01,
                trade_stops_level=0,
                spread=8,
                trade_mode=4,
                margin_initial=0.0,
                currency_base="GBP",
                currency_profit="USD",
                currency_margin="GBP",
                description="British Pound vs US Dollar",
            ),
            "USDJPYm": SimpleNamespace(
                name="USDJPYm",
                digits=3,
                point=1e-3,
                trade_tick_size=1e-3,
                trade_tick_value=0.67,
                trade_contract_size=100_000.0,
                volume_min=0.01,
                volume_max=200.0,
                volume_step=0.01,
                trade_stops_level=0,
                spread=10,
                trade_mode=4,
                margin_initial=0.0,
                currency_base="USD",
                currency_profit="JPY",
                currency_margin="USD",
                description="US Dollar vs Japanese Yen",
            ),
            "XAUUSDm": SimpleNamespace(
                name="XAUUSDm",
                digits=3,
                point=1e-3,
                trade_tick_size=1e-3,
                trade_tick_value=0.1,
                trade_contract_size=100.0,
                volume_min=0.01,
                volume_max=200.0,
                volume_step=0.01,
                trade_stops_level=0,
                spread=200,
                trade_mode=4,
                margin_initial=0.0,
                currency_base="XAU",
                currency_profit="USD",
                currency_margin="XAU",
                description="Gold vs US Dollar",
            ),
            "XAUUSD247m": SimpleNamespace(
                name="XAUUSD247m",
                digits=3,
                point=1e-3,
                trade_tick_size=1e-3,
                trade_tick_value=0.1,
                trade_contract_size=100.0,
                volume_min=0.01,
                volume_max=200.0,
                volume_step=0.01,
                trade_stops_level=0,
                spread=250,
                trade_mode=4,
                margin_initial=0.0,
                currency_base="XAU",
                currency_profit="USD",
                currency_margin="XAU",
                description="Gold 24/7 CFD",
            ),
            "XAGUSDm": SimpleNamespace(
                name="XAGUSDm",
                digits=3,
                point=1e-3,
                trade_tick_size=1e-3,
                trade_tick_value=5.0,
                trade_contract_size=5000.0,
                volume_min=0.01,
                volume_max=200.0,
                volume_step=0.01,
                trade_stops_level=0,
                spread=17,
                trade_mode=4,
                margin_initial=0.0,
                currency_base="XAG",
                currency_profit="USD",
                currency_margin="XAG",
                description="Silver vs US Dollar",
            ),
        }

        self._ticks: dict[str, SimpleNamespace] = {
            "EURUSDm": SimpleNamespace(bid=1.08500, ask=1.08506, last=1.08500, time=int(self._now.timestamp()), volume=10),
            "GBPUSDm": SimpleNamespace(bid=1.27500, ask=1.27508, last=1.27500, time=int(self._now.timestamp()), volume=10),
            "USDJPYm": SimpleNamespace(bid=150.100, ask=150.110, last=150.100, time=int(self._now.timestamp()), volume=10),
            "XAUUSDm": SimpleNamespace(bid=2650.000, ask=2650.200, last=2650.000, time=int(self._now.timestamp()), volume=10),
            "XAUUSD247m": SimpleNamespace(bid=2650.000, ask=2650.250, last=2650.000, time=int(self._now.timestamp()), volume=10),
            "XAGUSDm": SimpleNamespace(bid=31.500, ask=31.517, last=31.500, time=int(self._now.timestamp()), volume=10),
        }

        self._rates_cache: dict[tuple[str, int], list[dict[str, Any]]] = {}

    def set_rates(self, symbol: str, tf_code: int, bars: list[dict[str, Any]]) -> None:
        self._rates_cache[(symbol, tf_code)] = bars

    def initialize(self, path: str | None = None, **kwargs: Any) -> bool:
        self.initialized = True
        return True

    def shutdown(self) -> None:
        self.initialized = False

    def last_error(self) -> tuple[int, str]:
        return self._last_error

    def terminal_info(self) -> Any:
        if not self.initialized:
            return None
        return SimpleNamespace(
            connected=self.config.connected,
            trade_allowed=self.config.trade_allowed,
            name="Mock MetaTrader 5",
            company="MockBroker",
            path=r"C:\Program Files\MetaTrader 5\terminal64.exe",
            build=4620,
        )

    def account_info(self) -> Any:
        if not self.initialized:
            return None
        margin = sum(p.volume * 100.0 for p in self._positions)
        floating = sum(p.profit for p in self._positions)
        equity = self.config.balance + floating
        margin_free = max(0.0, equity - margin)
        margin_level = (equity / margin * 100.0) if margin > 0 else 0.0
        return SimpleNamespace(
            login=999999,
            server="MockBroker-Demo",
            currency="USD",
            balance=self.config.balance,
            equity=equity,
            margin=margin,
            margin_free=margin_free,
            margin_level=margin_level,
            profit=floating,
            leverage=500,
            trade_mode=self.config.trade_mode,
            trade_allowed=self.config.trade_allowed,
        )

    def symbols_get(self, group: str | None = None) -> tuple[Any, ...]:
        return tuple(self._specs.values())

    def symbol_select(self, symbol: str, enable: bool = True) -> bool:
        return symbol in self._specs

    def symbol_info(self, symbol: str) -> Any:
        spec = self._specs.get(symbol)
        if spec and not hasattr(spec, "filling_mode"):
            spec.filling_mode = 2
        return spec

    def symbol_info_tick(self, symbol: str) -> Any:
        return self._ticks.get(symbol)

    def copy_rates_from_pos(self, symbol: str, timeframe: int, start_pos: int, count: int) -> Any:
        key = (symbol, timeframe)
        if key in self._rates_cache:
            bars = self._rates_cache[key]
        else:
            tf_name = next((k for k, v in TIMEFRAME_SECONDS.items() if k and v), "H1")
            from fx_trading_platform.mt5.client import TIMEFRAME_MAP

            tf_name = next((k for k, v in TIMEFRAME_MAP.items() if v == timeframe), "H1")
            start_p = 2640.0 if "XAU" in symbol else (31.0 if "XAG" in symbol else (149.0 if "JPY" in symbol else 1.0800))
            vol = 2.5 if "XAU" in symbol else (0.15 if "XAG" in symbol else (0.12 if "JPY" in symbol else 0.0012))
            drift = 0.2 if "XAU" in symbol else (0.01 if "XAG" in symbol else 0.00005)
            bars = generate_synthetic_ohlcv(symbol, tf_name, count=max(count + start_pos, 400), start_price=start_p, drift=drift, volatility=vol, end_time=self._now)
            self._rates_cache[key] = bars
        end_idx = len(bars) - start_pos
        start_idx = max(0, end_idx - count)
        return bars[start_idx:end_idx]

    def copy_ticks_from(self, symbol: str, date_from: datetime, count: int, flags: int) -> Any:
        tick = self._ticks.get(symbol)
        if not tick:
            return []
        return [{"time": tick.time, "bid": tick.bid, "ask": tick.ask, "last": tick.last, "volume": tick.volume}]

    def order_calc_profit(self, side, symbol, volume, price, stop):
        spec = self._specs[symbol]
        return (stop - price) * (1 if side == 0 else -1) * spec.trade_tick_value / spec.trade_tick_size * volume

    def positions_get(self, **kwargs: Any) -> tuple[Any, ...]:
        sym = kwargs.get("symbol")
        if sym:
            return tuple(p for p in self._positions if p.symbol == sym)
        return tuple(self._positions)

    def orders_get(self, **kwargs: Any) -> tuple[Any, ...]:
        return tuple(self._orders)

    def history_deals_get(
        self, date_from: datetime | None = None, date_to: datetime | None = None, *, position: int | None = None,
    ) -> tuple[Any, ...]:
        if position is not None:
            assert date_from is None and date_to is None
            return tuple(d for d in self._deals if d.position_id == position)
        assert date_from is not None and date_to is not None
        return tuple(self._deals)

    def order_check(self, request: dict[str, Any]) -> Any:
        sym = request.get("symbol", "")
        if sym not in self._specs:
            return SimpleNamespace(retcode=10013, comment="Invalid symbol")
        if request.get("action") == 6:
            found = any(p.ticket == request.get("position") and p.symbol == sym for p in self._positions)
            return SimpleNamespace(retcode=0 if found else 10013, comment="Done" if found else "Position not found")
        vol = float(request.get("volume", 0.0))
        spec = self._specs[sym]
        if vol < spec.volume_min or vol > spec.volume_max:
            return SimpleNamespace(retcode=10014, comment="Invalid volume")
        return SimpleNamespace(retcode=0, comment="Done")

    def order_send(self, request: dict[str, Any]) -> Any:
        self.sent_requests.append(dict(request))
        action = int(request.get("action", 1))
        sym = str(request.get("symbol", ""))
        tick = self._ticks.get(sym)
        if tick is None:
            return SimpleNamespace(retcode=10013, deal=0, order=0, volume=0.0, price=0.0, comment="Unknown symbol")

        # TRADE_ACTION_SLTP = 6 (modify existing position SL/TP)
        if action == 6:
            pos_ticket = int(request.get("position", 0))
            for p in self._positions:
                if p.ticket == pos_ticket:
                    p.sl = float(request.get("sl", p.sl))
                    p.tp = float(request.get("tp", p.tp))
                    return SimpleNamespace(retcode=10009, deal=0, order=pos_ticket, volume=p.volume, price=p.price_current, comment="Modified")
            return SimpleNamespace(retcode=10013, deal=0, order=0, volume=0.0, price=0.0, comment="Position not found")

        # TRADE_ACTION_DEAL = 1
        order_type = int(request.get("type", 0))
        vol = float(request.get("volume", 0.0))
        pos_id = request.get("position")

        # Closing an existing position
        if pos_id is not None:
            for idx, p in enumerate(self._positions):
                if p.ticket == int(pos_id):
                    close_px = tick.bid if p.type == 0 else tick.ask
                    spec = self._specs[sym]
                    diff = (close_px - p.price_open) if p.type == 0 else (p.price_open - close_px)
                    profit = (diff / spec.trade_tick_size) * spec.trade_tick_value * vol
                    deal_id = self._next_ticket + 1000
                    self._deals.append(
                        SimpleNamespace(
                            ticket=deal_id,
                            order=self._next_ticket,
                            position_id=p.ticket,
                            symbol=sym,
                            type=order_type,
                            entry=1,
                            volume=vol,
                            price=close_px,
                            profit=round(profit, 2),
                            commission=-round(vol * 3.5, 2),
                            swap=0.0,
                            magic=p.magic,
                            time=int(tick.time),
                            comment=request.get("comment", "Closed"),
                        )
                    )
                    if vol >= p.volume - 1e-6:
                        self._positions.pop(idx)
                    else:
                        p.volume = round(p.volume - vol, 2)
                    self.config.balance += self._deals[-1].profit + self._deals[-1].commission
                    self._next_ticket += 1
                    return SimpleNamespace(retcode=10009, deal=deal_id, order=self._next_ticket, volume=vol, price=close_px, comment="Request executed")

        ticket = self._next_ticket
        self._next_ticket += 1
        fill_price = tick.ask if order_type == 0 else tick.bid
        pos = SimpleNamespace(
            ticket=ticket,
            symbol=sym,
            type=order_type,
            volume=vol,
            price_open=fill_price,
            price_current=fill_price,
            sl=float(request.get("sl", 0.0)),
            tp=float(request.get("tp", 0.0)),
            profit=0.0,
            swap=0.0,
            magic=int(request.get("magic", 0)),
            time=int(self._now.timestamp()),
            comment=str(request.get("comment", "")),
        )
        self._positions.append(pos)
        deal_id = ticket + 1000
        self._deals.append(
            SimpleNamespace(
                ticket=deal_id,
                order=ticket,
                position_id=ticket,
                symbol=sym,
                type=order_type,
                entry=0,
                volume=vol,
                price=fill_price,
                profit=0.0,
                commission=-round(vol * 3.5, 2),
                swap=0.0,
                magic=pos.magic,
                time=pos.time,
                comment=pos.comment,
            )
        )
        self.config.balance += self._deals[-1].commission
        return SimpleNamespace(retcode=10009, deal=deal_id, order=ticket, volume=vol, price=fill_price, comment="Request executed")

    def simulate_position_close(self, ticket: int, close_price: float, reason: str = "TP") -> None:
        """Helper for tests to simulate broker-side SL/TP hit."""
        for idx, p in enumerate(self._positions):
            if p.ticket == ticket:
                spec = self._specs[p.symbol]
                diff = (close_price - p.price_open) if p.type == 0 else (p.price_open - close_price)
                profit = round((diff / spec.trade_tick_size) * spec.trade_tick_value * p.volume, 2)
                deal_id = self._next_ticket + 2000
                self._deals.append(
                    SimpleNamespace(
                        ticket=deal_id,
                        order=ticket + 1,
                        position_id=p.ticket,
                        symbol=p.symbol,
                        type=1 if p.type == 0 else 0,
                        entry=1,
                        volume=p.volume,
                        price=close_price,
                        profit=profit,
                        commission=-round(p.volume * 3.5, 2),
                        swap=0.0,
                        magic=p.magic,
                        time=int(self._now.timestamp()) + 1800,
                        comment=reason,
                    )
                )
                self._positions.pop(idx)
                self.config.balance += self._deals[-1].profit + self._deals[-1].commission
                return
