# Fundamental analysis and Gold

## How the bot builds fundamental context

- **News and releases.** The bot uses active news tagged to each currency or gold and released economic events from its database. News sentiment is weighted by source credibility, importance, and confirmation status. Economic releases contribute the calendar's directional interpretation of actual versus forecast. When both inputs contribute, the currency outlook blends 55% news and 45% economic surprises. When only one contributes, it supplies the score.
- **FX pair outlook.** The bot subtracts the quote currency's bias from the base currency's bias and clamps the result to −1 through +1. For example, EUR at +0.45 and USD at −0.15 give EURUSD a +0.60 bullish bias. A pair score of at least +0.18 is bullish, a score at or below −0.18 is bearish, and scores between them are neutral. With one unavailable leg, that leg contributes zero. With both unavailable, the pair outlook is `UNAVAILABLE`.
- **Currency strength.** A separate ranking measures trend and momentum across analyzed FX pairs. Where fundamental data is available, each currency's combined strength is 65% technical and 35% fundamental. Otherwise, it uses technical strength. The signal engine compares the base currency's combined strength with the quote currency's.
- **Gold.** XAUUSD uses a dedicated macro outlook informed by relevant headlines, XAU fundamental bias, and USD strength. The gold engine evaluates drivers such as USD, yields, and safe-haven demand. That macro outlook supplies both the instrument's fundamental context and the gold equivalent of the currency-strength score.

See the [fundamental engine](../fx_trading_platform/fundamental_analysis/fundamental_engine.py), [currency strength engine](../fx_trading_platform/currency_strength/strength_engine.py), and [gold engine](../fx_trading_platform/gold_analysis/gold_engine.py).

## Inputs and limits

[News ingestion](../fx_trading_platform/news_intelligence/news_service.py) time-filters articles, tags entities and deduplicates by hash. Default freshness is 24 hours. Confirmation and assigned source credibility are heuristics. [Calendar ingestion](../fx_trading_platform/economic_calendar/calendar_service.py) parses a public weekly feed. A scheduled event and a released actual have different meanings. The raw surprise is actual minus forecast, normalized for K, M and B. For example, 1.2M versus 950K is +250,000. A change from 3% to 3.1% is +0.1 percentage points. Incompatible units have no numeric surprise. Some indicators invert directional interpretation. Direction alone does not measure statistical significance.

The [macro analyst](../fx_trading_platform/financial_engineering/macro.py) excludes future and unobserved versions and releases older than 14 days. It classifies inflation, employment, growth, policy, interest expectations, differential commentary, yields, USD, geopolitics and risk sentiment. It retains up to twelve relevant observations. Publication age weights use 2 raised to minus age divided by half-life, one day for news and seven for releases. These fields describe evidence. They do not create a measured yield curve, policy-rate series or surprise z-score.

Cross-pair technical strength averages signed contributions. Each pair uses 0.7 times signed trend strength plus 0.3 times the RSI displacement from 50 divided by 50 and clipped to ±0.4. The quote leg receives the opposite sign. Changing available pairs can change rankings.

## Gold checks

XAUUSD sessions in UTC are Asian [01,07), London [07,12), London–New York overlap [12,17), New York [17,22) and blocked rollover [22,01). The risk session filter also applies. The default spread ceiling is 0.55 price units. H1 ATR ratio ≥1.45 is elevated, ≥2.4 is a spike, and low absolute ATR below 1.2 can signal compression. The shared abnormal volatility gate can reject earlier at 2.2.

The Gold stop buffer is at least 0.8 price units and normally 0.35 ATR, rising to 0.45 during overlap or elevated volatility. Its reward floor is 2R or 2.2R for elevated/spike or countertrend warning, subject also to the portfolio floor. Price action must confirm. USD strength, rate and safe-haven language are contextual observations. Missing coverage is a reason to inspect uncertainty.

## Calendar health

| State | Interpretation |
|---|---|
| AVAILABLE | Successful nonempty parse covering the current UTC ISO week, observed within two refresh intervals |
| UNAVAILABLE | Disabled, failed, empty, malformed or not yet refreshed |
| STALE | Observation is too old or in the future |
| OUT_OF_COVERAGE | Feed does not include the required week |

Only AVAILABLE permits new scheduled candidates through this gate. High-impact windows include their endpoints. Default blackout runs from 30 minutes before to 15 minutes after for either currency, including USD for Gold. The calendar query considers up to 250 events. Feed health cannot establish completeness. A headline outage can reduce evidence even when the calendar remains usable.

[Documentation index](README.md)
