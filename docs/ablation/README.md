# Nine strategy ablation study · 20 December 2026

**Retain the existing production rules and risk limits.** Across ten external instruments and five reviewed years each minimal principle lost money after modeled costs in development and in each annual replay. Filtering improved several averages, yet none of the adequately populated final groups demonstrated positive net expectancy. Management changes were too small to explain most of the shortfall. No weight, threshold, size, learning policy or LIVE permission changed.

## What was compared

The [frozen protocol](../ablation-protocol.md) defines the essential hypotheses, initial stops and objectives. These are deliberately simple implementations of the principles. The current engine has different timeframes, setup logic, expiry, score and account checks. Only the original opening-range reconciliation below reproduces previously reported strategy decisions. A result for a simplified hypothesis cannot be attributed directly to its production counterpart.

[Qualification counts](funnel.csv) start with 425,151 events. Of those, 422,449 had indicator context and 401,035 had continuous paired paths. These populations overlap. The intersection with aligned brackets and usable loss estimates left 394,698 priced counterfactuals. All six technical gates retained 29,040 before pricing and 26,963 after pricing. The execution proxy retained 21,700 and a net 1.5R floor retained 20,498. No contemporaneous fundamental archive, historical account state or exact production scores were available for this population. Blank production columns mean unknown. No missing gate received approval credit.

|Principle|Minimal priced|Mean R|PF|1.5× cost mean R|All research gates N|Mean R|PF|
|---|---:|---:|---:|---:|---:|---:|---:|
|Compression|7,011|−.074|.805|−.113|558|−.041|.883|
|Currency strength|19,527|−.171|.679|−.238|781|−.153|.651|
|Donchian|50,803|−.130|.749|−.183|7,578|−.120|.759|
|Pullback|68,811|−.110|.718|−.159|0|—|—|
|Moving average|82,828|−.145|.726|−.206|6,199|−.130|.721|
|Bollinger|41,490|−.215|.630|−.291|3|+.390|2.156|
|Opening range|23,891|−.287|.512|−.375|365|−.307|.601|
|RSI|26,667|−.166|.676|−.231|3|−.768|0|
|Time series|73,670|−.153|.699|−.212|5,011|−.127|.709|

[Variants](variants.csv) gives every cumulative and leave-one-out comparison, score thresholds, 1/1.5/2R sensitivity, net R, win rate, target probability, excursions, profit factor and maximum drawdown for development, 2022, 2023, 2024 and pooled data. Compare stress with normal_on_stress_sample as stressed entries can become invalid. Each scenario uses its own initial cost-inclusive risk. Drawdown is cumulative equal-risk outcome by decision cohort with overlapping exposures. It does not represent a capital-constrained equity curve. [Cohorts](cohorts.csv) breaks minimal outcomes down by instrument, session and regime approval. Holidays, simultaneous portfolio exposure and historical margin changes remain unmodeled.

## Which checks help?

The order is M15 ADX (below 23 for fades or at least 19 otherwise), H1 weak ADX for fades or EMA50 versus EMA200 alignment, close beyond previous M15 extreme, three-bar signed momentum, ATR within 0.75–1.35 times its 30-bar median and a directional M5 candle closing beyond its predecessor. All features use completed bars. Lookbacks count available complete bars and can span closures. The currency basket uses seven USD pairs with synchronized hourly scores. The probes test specific requirements, not every possible definition of a regime or trend.

[Filter comparisons](filters.csv) measure mean R of passing minus failing priced candidates separately, including avoided losses and excluded wins. Weekly clustered approximate 95% intervals are unadjusted. Holm p-values account for 72 primary comparisons with untestable cells counted conservatively. Require 30 distinct weeks per side for inference. These associations include instrument, market and stop-distance differences. They cannot establish causal benefit. Secondary analyses remain exploratory.

* Execution quality separated outcomes in eight families after correction, with compression inconclusive. No H1 probe cleared correction. The volatility band selected significantly worse returns for six families. These observations do not justify overriding abnormal-market protection.
* Donchian and compression breaches already imply both structure and momentum. All 57,814 priced events passed both. [Pairwise counts](redundancy.csv) show where filters disagree. The research count excludes these two automatic votes. Removing constants changes thresholds without changing within-family ordering.
* MA, currency and time series benefited from momentum selection by .053, .133 and .100R respectively. Their volatility filters cost .046, .105 and .050R respectively in the separate contrasts. Trend alignment alone did not resolve losses. The study does not isolate currency rank persistence or the causal delay of the production MA.
* Pullback structure retained 2,031 of 23,559 direction approvals. The prior extreme as objective and opposite edge as invalidation left zero of 521 execution passes at 1.5R. This is an architectural conflict worth testing independently.
* For Bollinger and RSI the equilibrium objective left just three of 101 and three of 74 execution passes above the floor. Across priced events the floor selected outcomes worse by .101 and .085R. Both families benefited from structure and momentum selection. Three observations cannot support changing a threshold or deploying a lower-payoff rule.

## Reconstructing the original opening range

[Original decision replay](original.csv) matched all 2,162 timestamps, symbols, sessions and directions and reproduced the archived returns of all 14 accepted bar simulations. The first observed blocker is exclusive. Later blockers may also apply.

|First result|Count|Priceable|Profitable|Mean net R|
|---|---:|---:|---:|---:|
|Relative spread|1,078|1,066|525|−.325|
|Reward versus costs|764|762|486|−.173|
|Planned net RR|183|182|91|−.128|
|Quote or setup recheck|119|0|—|—|
|Bracket distance|3|0|—|—|
|Invalidated|1|1|0|−1.000|
|Accepted bar proxy|14|14|1|−.800|

The 119 combined failures cannot be assigned solely to data gaps. Spread and reward economics alone blocked 2,025 decisions. The 764 here are unrelated to the earlier 764 multi-strategy screens in the [execution audit](../execution-review.md). A high winning fraction among cost rejects still lost money. Of 13 accepted stops, four subsequently touched the target within the original window. This differs from the earlier eight-trade sample. Only 14 observations survived, so these results cannot distinguish ordinary noise from independent later breakouts. No M1 sequence, pre-screen funnel or missing macro history can be recovered from M5 bars.

## Delay, calibration and management

[Timing](timing.csv) compares pending events at the initial price and after the first of three further M5 confirmations before either boundary was breached. For opening range, 745 of 2,163 matched after 6.58 minutes on average with 60.5% of the original objective distance left. Matched immediate results (+.325R) fell to −.178R after waiting. Conditioning on future confirmation selects favorable earlier moves. The implementable pending policy including skips as zero returned −.061R per original opportunity versus −.327R immediate. It missed 252 targets. All nine delayed policies remained negative. This isolates lower-timeframe waiting only. H1 alignment was screened at decision time without estimating a later H1 entry.

[Confidence](confidence.csv) compares raw and deduplicated counts. Each year uses earlier observations with four hours purged and 100 pseudo-observations at the training target rate. Minimum training history is 120 observations across 30 dates. Weighted Brier improvement over unconditional frequency was largest for Bollinger (.00866) and RSI (.00323), slightly negative for Donchian, pullback and opening range. Target prediction does not establish net profitability. No results feed live learning. [Component dispersion](demo-components.csv) shows identical 15 entry points on all 460 complete setups. Currency momentum also had constant alignment, structure, strategy and currency scores in all 75 cases. Movement correlations are descriptive, with blanks for constant scores. Production gives fixed entry-confirmation points and already omits a strategy-agreement bonus. Fixed points cannot rank otherwise comparable directional decisions. No production score was reweighted.

[Management](management.csv) compares fixed targets, rolling true-range trailing at 2× after six or twelve M5 bars, four-bar swing with a quarter-range buffer and swing plus conditional trend extension. Updates protect cost-adjusted entry and only tighten after a closed bar. Extension requires an improved stop, proximity to target and a new directional high in signed prices with momentum. These are price-only probes. All 45 averages were negative and no alternative improved a family's mean by .01R. Earlier trailing was slightly worse than delayed for opening range. Exit effects here cannot explain the earlier small-sample management ranking. Four hours cannot validate financed runners, 5R–10R claims or trades containing gaps.

## Data and reproducibility

[Inventory](inventory.json) records SHA-256 sources, mapping, UTC bounds, flat bars, weekend activity and nonpositive quotes. The cache validates chronology, grid, synchronization and OHLC. It refreshes changed symbol pairs. It does not certify the vendor, holiday calendar or continuous intrabar spread. London and New York each use local 08:00–16:00 with independent DST. Both flat sides or nonpositive opening or closing spreads anywhere in the 48 bars censor the path. Stop-first ordering and adverse opening gaps apply. Entries cross the observed spread, with two points adverse slippage at entry and stop or timed exit, USD 7 round trip per lot and last closed conversion fixed at entry. Stress widens paired sides by the opening spread increment. Proxy checks use USD 50 risk, rounded-down lot size, USD 5,000 margin capacity at 400×, spread up to .20 ATR and reward covering four modeled costs. No historical order book, fill latency, swap or liquidation model is implied.

[Dukascopy export](https://www.dukascopy.com/api/data/get/historical-data-export) is an external source candidate. A direct hourly request returned HTTP 429. No rate limit was bypassed. The local EURUSD export uses the [paired tick CSV convention](https://www.dukascopy-node.app/output-formats). [January 2024 parity](parity.json) found 2,173,021 sorted positive-spread quotes, 6,360 aligned intervals and 6,343 exact paired OHLC matches. Seventeen discrepancies remain unresolved. This is a consistency check, not independent provenance. The external series remains technical research. All periods were previously reviewed. Reserve new post-2026-12-20 observations for independent validation before considering deployment.

Run from the project root with the research Python environment and private archives. Use new output directories per study.

```bash
raw=../FX-Research-Lab/data/raw
saved=../FX-Maestro-Ablation-20261220
work=$(mktemp -d)
nice -n 15 python -m fx_trading_platform.backtesting.paired_cache "$raw/candles" "$work/cache"
nice -n 15 python -m fx_trading_platform.backtesting.tick_parity "$raw/ticks/eurusd-tick-2024-01-01-2024-02-01.csv" "$work/cache" EURUSD
nice -n 15 python -m fx_trading_platform.backtesting.ablation "$work/cache" "$saved/additional.json" "$work/results"
nice -n 15 python -m fx_trading_platform.backtesting.ablation_report "$work/results" "$work/report"
nice -n 15 python -m fx_trading_platform.backtesting.opening_audit "$raw/candles" "$saved/additional.json" "$saved/multi2" "$work/report/original.csv"
```

## DEMO and operational boundary

The private snapshot command is `python -m fx_trading_platform.backtesting.demo_telemetry SOURCE_DB NEW_PRIVATE_DIRECTORY`. It opens a DEMO ledger read-only, separates hypothetical setup states and actual opening fills, and measures subsequent complete bid bars from the first full M5 interval for each keyed setup. Never upload private exports. Mode-independent candidate evidence now includes competing directional brackets, score components, expiry, missing fundamentals, news, failures and regime. Directionless observations still depend on existing persistence. This change is committed and has not been rolled out to the running worker.

[Observed bands](demo-bands.csv) include older strategy versions. Of 4,845 decisions, 609 unique keyed setups yielded 460 complete bid paths. Mean signed four-hour movement in initial bid-to-stop distances for bands 75, 80, 85 and 90 was +.288, +.570, −.177 and +.088 respectively. Target touches ignore intervening stops. No monotonic score relationship is established. Only one opening fill exists. Repeated decisions and 75 shadow records are separate from fills.

Service active and enabled. DEMO confirmed one CHFSGDz sell with SL 1.50639 and TP 1.46285 and no pending orders. Reset preparation stays active. No reset backup, reset, resumption or new order was attempted while exposure remained. The research checksum archive is separate from an encrypted reset backup. No new settlement, restart recovery or complete forward lifecycle was verified.

## Verification

Full regression and integration suite after signal parity correction passed 352 tests with one skip. The final component exporter also ran against the read-only DEMO source and its focused telemetry suite passed. Private research inputs, event ledgers and snapshot were verified against 38 SHA-256 manifest entries.
