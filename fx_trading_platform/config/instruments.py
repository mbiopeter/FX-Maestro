"""Classification of broker instruments from currency and calculation metadata."""

import re
from dataclasses import dataclass
from enum import Enum


class InstrumentCategory(str, Enum):
    MAJOR_FOREX = "MAJOR_FOREX"
    MINOR_FOREX = "MINOR_FOREX"
    PRECIOUS_METAL = "PRECIOUS_METAL"
    EXOTIC_FOREX = "EXOTIC_FOREX"


LIQUID_CURRENCIES = frozenset(("USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD"))
SUPPORTED_METALS = {"XAU": .55, "XAG": .06}
FIAT = frozenset("""
AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB BRL BSD BTN
BWP BYN BZD CAD CDF CHF CLP CNH CNY COP CRC CUP CVE CZK DJF DKK DOP DZD EGP ERN ETB EUR
FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF IDR ILS INR IQD IRR ISK JMD JOD
JPY KES KGS KHR KMF KPW KRW KWD KYD KZT LAK LBP LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT
MOP MRU MUR MVR MWK MXN MYR MZN NAD NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG
QAR RON RSD RUB RWF SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL THB TJS
TMT TND TOP TRY TTD TWD TZS UAH UGX USD UYU UZS VES VND VUV WST XAF XCD XCG XOF XPF
YER ZAR ZMW ZWG
""".split())


@dataclass(frozen=True)
class InstrumentDefinition:
    canonical: str
    base_currency: str
    quote_currency: str
    category: InstrumentCategory
    enabled_by_default: bool = True
    max_spread_pips_or_points: float = 3.0
    aliases: tuple[str, ...] = ()

    @property
    def is_metal(self) -> bool:
        return self.category == InstrumentCategory.PRECIOUS_METAL

    @property
    def is_gold(self) -> bool:
        return self.base_currency == "XAU"

    @property
    def is_exotic(self) -> bool:
        return self.category == InstrumentCategory.EXOTIC_FOREX


def classify_instrument(base: str, quote: str, calc_mode: int | None = None) -> InstrumentDefinition | None:
    base, quote = base.upper(), quote.upper()
    if base == quote or quote not in FIAT:
        return None
    if base in SUPPORTED_METALS:
        return InstrumentDefinition(base + quote, base, quote, InstrumentCategory.PRECIOUS_METAL,
                                    max_spread_pips_or_points=SUPPORTED_METALS[base])
    if calc_mode not in (None, 0, 5) or not re.fullmatch(r"[A-Z]{3}", base):
        return None
    if base not in FIAT and calc_mode not in (0, 5):
        return None
    if {base, quote} <= LIQUID_CURRENCIES:
        category = InstrumentCategory.MAJOR_FOREX if "USD" in (base, quote) else InstrumentCategory.MINOR_FOREX
        ceiling = 2.5 if category == InstrumentCategory.MAJOR_FOREX else 4.
    else:
        category, ceiling = InstrumentCategory.EXOTIC_FOREX, 25.
    return InstrumentDefinition(base + quote, base, quote, category, max_spread_pips_or_points=ceiling)


def get_instrument_definition(canonical: str) -> InstrumentDefinition | None:
    """Resolve a canonical ledger name for historical and portfolio views."""
    if not re.fullmatch(r"[A-Z]{6}", canonical.upper()):
        return None
    return classify_instrument(canonical[:3], canonical[3:])
