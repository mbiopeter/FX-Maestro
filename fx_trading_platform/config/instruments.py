"""Canonical instrument universe definitions for Forex pairs and Precious Metals."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class InstrumentCategory(str, Enum):
    """Asset class classification for risk, analysis, and display separation."""

    MAJOR_FOREX = "MAJOR_FOREX"
    MINOR_FOREX = "MINOR_FOREX"
    PRECIOUS_METAL = "PRECIOUS_METAL"
    EXOTIC_FOREX = "EXOTIC_FOREX"


@dataclass(frozen=True)
class InstrumentDefinition:
    """Canonical instrument metadata independent of broker naming suffixes/prefixes."""

    canonical: str
    base_currency: str
    quote_currency: str
    category: InstrumentCategory
    enabled_by_default: bool = True
    max_spread_pips_or_points: float = 3.0  # pips for FX, price-points/dollars for metals
    aliases: tuple[str, ...] = ()

    @property
    def is_metal(self) -> bool:
        return self.category == InstrumentCategory.PRECIOUS_METAL

    @property
    def is_gold(self) -> bool:
        return self.canonical == "XAUUSD"

    @property
    def is_exotic(self) -> bool:
        return self.category == InstrumentCategory.EXOTIC_FOREX


MAJOR_FOREX_PAIRS: tuple[str, ...] = (
    "EURUSD",
    "GBPUSD",
    "USDJPY",
    "USDCHF",
    "USDCAD",
    "AUDUSD",
    "NZDUSD",
)

MINOR_FOREX_PAIRS: tuple[str, ...] = (
    "EURGBP",
    "EURJPY",
    "EURCHF",
    "EURCAD",
    "EURAUD",
    "EURNZD",
    "GBPJPY",
    "GBPCHF",
    "GBPCAD",
    "GBPAUD",
    "GBPNZD",
    "AUDJPY",
    "AUDCAD",
    "AUDCHF",
    "AUDNZD",
    "NZDJPY",
    "NZDCAD",
    "CADJPY",
    "CHFJPY",
)

PRECIOUS_METALS: tuple[str, ...] = (
    "XAUUSD",
    "XAGUSD",
)

EXOTIC_FOREX_PAIRS: tuple[str, ...] = (
    "USDZAR",
    "USDMXN",
    "USDTRY",
    "EURTRY",
)


def _build_registry() -> dict[str, InstrumentDefinition]:
    registry: dict[str, InstrumentDefinition] = {}

    for pair in MAJOR_FOREX_PAIRS:
        registry[pair] = InstrumentDefinition(
            canonical=pair,
            base_currency=pair[:3],
            quote_currency=pair[3:],
            category=InstrumentCategory.MAJOR_FOREX,
            enabled_by_default=True,
            max_spread_pips_or_points=2.5,
        )

    for pair in MINOR_FOREX_PAIRS:
        registry[pair] = InstrumentDefinition(
            canonical=pair,
            base_currency=pair[:3],
            quote_currency=pair[3:],
            category=InstrumentCategory.MINOR_FOREX,
            enabled_by_default=True,
            max_spread_pips_or_points=4.0,
        )

    registry["XAUUSD"] = InstrumentDefinition(
        canonical="XAUUSD",
        base_currency="XAU",
        quote_currency="USD",
        category=InstrumentCategory.PRECIOUS_METAL,
        enabled_by_default=True,
        max_spread_pips_or_points=0.55,  # $0.55 price spread limit (550 points at 3-digit)
        aliases=("GOLD", "XAU/USD", "GOLDUSD"),
    )
    registry["XAGUSD"] = InstrumentDefinition(
        canonical="XAGUSD",
        base_currency="XAG",
        quote_currency="USD",
        category=InstrumentCategory.PRECIOUS_METAL,
        enabled_by_default=True,
        max_spread_pips_or_points=0.06,  # $0.06 price spread limit
        aliases=("SILVER", "XAG/USD", "SILVERUSD"),
    )

    for pair in EXOTIC_FOREX_PAIRS:
        registry[pair] = InstrumentDefinition(
            canonical=pair,
            base_currency=pair[:3],
            quote_currency=pair[3:],
            category=InstrumentCategory.EXOTIC_FOREX,
            enabled_by_default=False,
            max_spread_pips_or_points=25.0,
        )

    return registry


ALL_CANONICAL_INSTRUMENTS: dict[str, InstrumentDefinition] = _build_registry()


def get_instrument_definition(canonical: str) -> InstrumentDefinition | None:
    """Return instrument definition by canonical symbol (case-insensitive)."""
    return ALL_CANONICAL_INSTRUMENTS.get(canonical.upper())


def get_default_instruments(include_exotics: bool = False) -> list[InstrumentDefinition]:
    """Return enabled instrument definitions in priority order."""
    return [
        defn
        for defn in ALL_CANONICAL_INSTRUMENTS.values()
        if defn.enabled_by_default or (include_exotics and defn.is_exotic)
    ]
