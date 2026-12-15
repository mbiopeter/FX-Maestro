# Production signal engine

FX-Maestro discovers its instrument universe from the connected MT5 account. The scheduler retrieves completed candles, builds technical, regime and market-wide currency context, and applies the [eight strategy rules](trading-strategies.md). Each eligible strategy evaluates independently. D1 is context for short-term setups and required only by rules using daily or weekly observations.

## Discovery and refresh

The mapper enumerates the full `symbols_get()` catalogue, including symbols outside Market Watch. It classifies base/quote currency and calculation mode with `symbol_info()`, selects entry-capable contracts, and checks their bid and ask. Suffixes and prefixes are resolved from broker metadata. Each economic pair uses its preferred available alias, prioritising fresh quotes, both trading directions and spread. Other known aliases remain addressable for existing positions. Supported metals are gold and silver. The mapper refreshes at startup, on reconnect, on a verified account change and periodically. Ledger ownership still controls which account may trade.

The scan processes the current catalogue sequentially and services urgent position work between instruments. Cached closed frames are reused until the next boundary. The candle service fetches recent changes incrementally from MT5 and persists them in SQLite. Missing history prevents the rules that depend on it from qualifying. When the broker cannot supply a current quote or margin check, entries are deferred.

## Selection, sizing and execution

- Strategy timeframes define setup formation, confirmation, entry expiry and invalidation. A long setup can use closed H1 confirmation with a daily thesis. An intraday setup can use a recent M1 confirmation without a D1 directional veto.
- The weighted 100-point score considers context, structure, setup quality, confirmation, volatility, macro evidence and net reward. Same-direction proposals remain visible as evidence and earn zero agreement points. The engine compares eligible opposing proposals using score, expected net reward and sufficiently sampled comparable history. It waits when the difference falls within the configured conflict margin.
- Executable entry uses ask for BUY and bid for SELL. Stops and targets must clear the tick lattice, stop and freeze distances, relative spread limits and expected net reward floor. Expected costs include configured commission and slippage and supported broker financing estimates for multi-session setups. Spread is reflected in the executable quote and separately compared with expected movement.
- Opportunities compete across the whole scan. The executor checks signal age, original setup identity and quote, account binding, permitted side, portfolio exposure, volume and margin. It reruns validation when quotes move or candles advance. News health, economic blackout, configured UTC trading windows, account guard, position limits, and explicit LIVE authorization remain active.
- A filled native setup has a stable identifier derived from pair, strategy, direction and a strategy-defined anchor. New scans cannot consume the same filled opening-range event. Stops, targets and the originating thesis are captured for position management. The existing risk manager authorizes only protective stop adjustments.

The broker-specific MT5 preflight is the authoritative check for permissions, recognised trade sessions and projected margin. [MT5 symbol specifications](https://www.mql5.com/en/docs/python_metatrader5/mt5symbolinfo_py), [MT5 order preflight](https://www.mql5.com/en/docs/python_metatrader5/mt5ordercheck_py)
