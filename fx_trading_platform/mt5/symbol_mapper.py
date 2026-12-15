"""Discover eligible economic instruments across the entire broker catalogue."""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

from fx_trading_platform.config.instruments import InstrumentDefinition, classify_instrument
from fx_trading_platform.mt5.client import MT5Client
from fx_trading_platform.mt5.models import SymbolSpec

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MappedSymbol:
    definition: InstrumentDefinition
    broker_symbol: str
    spec: SymbolSpec


class SymbolMapper:
    def __init__(self, mt5_client: MT5Client) -> None:
        self._client = mt5_client
        self._mapped: dict[str, MappedSymbol] = {}
        self._aliases: dict[str, MappedSymbol] = {}
        self._identity = None
        self._refresh_at = None

    @property
    def mapped_symbols(self) -> dict[str, MappedSymbol]:
        return dict(self._mapped)

    def discover(self, *, select_symbols=True, now=None) -> dict[str, MappedSymbol]:
        now = now or datetime.now(timezone.utc)
        acct = self._client.get_account_info()
        identity = (acct.login, acct.server, self._client.connection_generation) if acct else None
        all_symbols = self._client.list_broker_symbols()
        if not all_symbols:
            if identity != self._identity:
                self._mapped, self._aliases = {}, {}
            return self.mapped_symbols
        primary, aliases, priorities = {}, {}, {}
        for name in all_symbols:
            spec = self._client.get_symbol_spec(name, select_symbol=False)
            if spec is None:
                continue
            definition = classify_instrument(spec.currency_base, spec.currency_profit, spec.trade_calc_mode)
            if definition is None:
                continue
            canonical = definition.canonical
            if select_symbols and spec.trade_mode in (1, 2, 4):
                if not self._client.select_symbol(name):
                    continue
                spec = self._client.get_symbol_spec(name, select_symbol=False) or spec
            if not spec.is_valid():
                continue
            mapped = MappedSymbol(definition, name, replace(spec, canonical_symbol=canonical))
            aliases[name.upper()] = mapped
            if spec.trade_mode not in (1, 2, 4):
                continue
            tick = self._client.get_tick(name) if select_symbols else None
            fresh = tick is not None and -5 <= (now - tick.time).total_seconds() <= 60
            # One execution venue per economic pair, selected again at every refresh.
            quoted_spread = tick.spread_price if fresh else spec.spread * spec.point
            priority = (not fresh, spec.trade_mode != 4, quoted_spread, name.upper() != canonical, name)
            if canonical not in priorities or priority < priorities[canonical]:
                primary[canonical], priorities[canonical] = mapped, priority
        self._mapped, self._aliases = primary, aliases
        self._identity, self._refresh_at = identity, now
        logger.info("Broker catalogue contains %d aliases across %d entry instruments", len(aliases), len(primary))
        return self.mapped_symbols

    def refresh(self, account, now, interval_seconds):
        identity = (account.login, account.server, self._client.connection_generation)
        if (identity != self._identity or self._refresh_at is None or now < self._refresh_at
                or now - self._refresh_at >= timedelta(seconds=interval_seconds)):
            self.discover(now=now)

    def get(self, canonical_or_broker: str) -> MappedSymbol | None:
        key = canonical_or_broker.upper()
        return self._aliases.get(key) or self._mapped.get(key)

    def to_canonical(self, broker_symbol: str) -> str:
        mapped = self.get(broker_symbol)
        if mapped:
            return mapped.definition.canonical
        spec = self._client.get_symbol_spec(broker_symbol, select_symbol=False)
        if spec:
            definition = classify_instrument(spec.currency_base, spec.currency_profit, spec.trade_calc_mode)
            if definition:
                return definition.canonical
        return broker_symbol
