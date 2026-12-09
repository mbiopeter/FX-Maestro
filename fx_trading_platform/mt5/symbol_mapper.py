"""Broker symbol discovery and canonical-to-broker mapping."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from fx_trading_platform.config.instruments import (
    ALL_CANONICAL_INSTRUMENTS,
    InstrumentDefinition,
    get_default_instruments,
)
from fx_trading_platform.mt5.client import MT5Client
from fx_trading_platform.mt5.models import SymbolSpec

logger = logging.getLogger("fx_trading_platform.mt5.symbol_mapper")

# Known common broker suffixes ordered by preference when exact match isn't present
COMMON_SUFFIXES: tuple[str, ...] = ("", "m", ".a", ".pro", ".raw", ".ecn", "_ecn", "c", "i", ".i", "+")


@dataclass(frozen=True)
class MappedSymbol:
    definition: InstrumentDefinition
    broker_symbol: str
    spec: SymbolSpec


class SymbolMapper:
    """Discovers broker symbols and resolves canonical pairs/metals to valid broker specs."""

    def __init__(self, mt5_client: MT5Client) -> None:
        self._client = mt5_client
        self._mapped: dict[str, MappedSymbol] = {}
        self._broker_to_canonical: dict[str, str] = {}

    @property
    def mapped_symbols(self) -> dict[str, MappedSymbol]:
        return dict(self._mapped)

    def discover(self, include_exotics: bool = False, *, select_symbols: bool = True) -> dict[str, MappedSymbol]:
        """Discover and cache broker symbols and their specifications."""
        broker_symbols = self._client.list_broker_symbols()
        if not broker_symbols:
            logger.warning("No broker symbols returned by MT5.")
            return {}

        self._mapped.clear()
        self._broker_to_canonical.clear()

        definitions = get_default_instruments(include_exotics=include_exotics)
        for defn in definitions:
            matched = self._match_broker_symbol(defn, broker_symbols)
            if not matched:
                logger.debug("Instrument %s not available on broker.", defn.canonical)
                continue
            spec = self._client.get_symbol_spec(matched, canonical_symbol=defn.canonical, select_symbol=select_symbols)
            if spec is None or not spec.is_valid():
                logger.warning("Invalid or unavailable specification for %s (%s).", defn.canonical, matched)
                continue
            mapped = MappedSymbol(definition=defn, broker_symbol=matched, spec=spec)
            self._mapped[defn.canonical] = mapped
            self._broker_to_canonical[matched] = defn.canonical

        logger.info(
            "Symbol discovery complete: %d/%d configured instruments mapped (Gold=%s).",
            len(self._mapped),
            len(definitions),
            self._mapped["XAUUSD"].broker_symbol if "XAUUSD" in self._mapped else "UNAVAILABLE",
        )
        return dict(self._mapped)

    def get(self, canonical_or_broker: str) -> MappedSymbol | None:
        key = canonical_or_broker.upper()
        if key in self._mapped:
            return self._mapped[key]
        canonical = self._broker_to_canonical.get(canonical_or_broker)
        if canonical:
            return self._mapped.get(canonical)
        return None

    def to_canonical(self, broker_symbol: str) -> str:
        if broker_symbol in self._broker_to_canonical:
            return self._broker_to_canonical[broker_symbol]
        cleaned = re.sub(r"[^A-Z]", "", broker_symbol.upper())
        for canonical in ALL_CANONICAL_INSTRUMENTS:
            if cleaned.startswith(canonical) or cleaned.endswith(canonical):
                return canonical
        return broker_symbol

    def _match_broker_symbol(self, defn: InstrumentDefinition, broker_symbols: list[str]) -> str | None:
        candidates = (defn.canonical,) + defn.aliases
        upper_lookup = {s.upper(): s for s in broker_symbols}

        # 1. Exact or standard suffix match (avoids selecting XAUUSD247m over XAUUSDm)
        for base in candidates:
            for suffix in COMMON_SUFFIXES:
                probe = f"{base}{suffix}".upper()
                if probe in upper_lookup:
                    return upper_lookup[probe]

        # 2. Prefix/suffix regex fallback (e.g. mEURUSD, EURUSD.s, XAUUSD_micro)
        for base in candidates:
            pattern = re.compile(rf"^[A-Z]{{0,2}}{re.escape(base)}(?:[._-]?[A-Z]{{1,5}})?$", re.IGNORECASE)
            matches = sorted((s for s in broker_symbols if pattern.match(s)), key=len)
            if matches:
                return matches[0]

        return None
