# Engine upgrade and validation report

See the [subsequent deployment, DEMO reset hold and per-strategy broker results](worker-validation.md) for the current status. The following report records the earlier evaluation.

## Release decision

The nine rules are available for analysis. All nine are blocked from LIVE orders. DEMO submission requires a separate strategy-settings opt-in, an eligible account and the normal execution checks. No rule has passed a profitability screen. No broker order, reset or deployment was performed during development.

## Accounting investigation

The original guard stored a raw equity peak and accumulated breach flags with logical OR. A move from 1,000 to 112 after an 888 withdrawal therefore produced a raw 88.80% drawdown. The flag survived subsequent readings below the limit. The warning interpolated the latest percentage without giving the original activation. All three reported warnings were present in local application risk events. Local observations alone cannot verify the source of a balance movement.

The upgrade builds on the partial settlement work already in the working tree. It uses strict broker history, orders unique deals by timestamp and ticket, verifies the prior history digest, checks settlement capital and persists guard and checkpoint together. See [risk definitions](risk-management.md). Identical tickets collapse. Conflicting versions, canceled deals and ambiguous correction types stop entry verification. Ordinary balance operations use their sign. A broker that labels internal transfers as generic balance operations cannot be distinguished from other funding by that field alone.

Legacy migration replays observed equity and settlements. A documented withdrawal can explain a raw breach when funding-only history reconciles, or when matching snapshots bracket the withdrawal and the reconstructed peak agrees. A breach identified by adjusted replay remains held. Inconclusive historical locks remain held for manual review. New drawdown activations record the original percentage, limit and time. Daily holds roll at the next observed UTC day. Unobserved floating extremes cannot be reconstructed from settlements. First synchronization cannot independently prove completeness of an apparently successful but truncated broker response. Full-history reads per evaluation may be expensive on large accounts.

## Entry and management

[Strategy rules](trading-strategies.md) and [screening](signal-engine.md) describe the closed-candle path. The classifier records efficiency and realized volatility and detects flat histories. Specific rules gate on their own trend, range, displacement or compression evidence. The wider regime classification remains partly advisory. Activity ranking now includes session history, volatility quality, structure and cost. Calendar and leg coverage gate full entry analysis. Held instruments bypass entry screening for management.

The news classifier uses source and wording heuristics. It cannot independently verify every claim or provide complete inflation, rates and yield coverage. Unsupported currencies can remain ineligible.

An entry records family, direction, regime, technical evidence, fundamentals, confirmation frame, development horizon, structural invalidation and planned bracket. The monitor uses the original invalidation. Activation, recovery and settlement are recorded alongside health assessments. Reviews retain pre-close evidence, observed profitable time, sampled giveback and extension outcomes. Quote gaps limit these measurements. Simulated mirrored trend paths through 11R tested progressive stop protection. These fixtures establish behavior only.

Dynamic management uses confirmed swings, volatility spacing, broker constraints and continuation evidence. New native target expansions require aligned fundamental direction and a simultaneous profitable stop improvement beyond estimated costs. Reversion setups retain equilibrium objectives. Opening range and stalled reversion rules have additional time checks. Dynamic actions depend on existing management settings. Broker acknowledgements and real modification latency remain unverified.

Opportunity keys prevent opposing entries from consuming one opening session twice. A lost acknowledgement can be reconciled from a uniquely tagged full entry and matching single exit. The normal close path then settles the reconstructed opening record. Partial, ambiguous or absent evidence leaves reservations pending. An order timeout alone never authorizes another send.

Learning separates the new policy fingerprint. It requires ten decision days in each of three 60-day periods and applies relative weights of 1, 2 and 3 from oldest to newest for the dispersion check. Existing bounded ranking and marginal-entry deferral remain. This heuristic is not a calibrated confidence interval. Full causal attribution of rejected signals and all requested management counterfactuals remain outstanding.

## Reproduction and evidence

The December 19 continuation passed 320 Linux working-tree tests in 111.59 seconds with loopback access. The optional binding test skipped on Linux passed separately under Wine with broker order submission disabled. It exercised terminal discovery and closed-bar analysis. Native Windows and macOS deployment, UI automation against the account, order submission, modification latency, closure and restart with real fills remain unverified. The running worker was not redeployed.

Focused checks before the corresponding commits included 16 accounting and guard tests, 19 after lock changes, 25 dashboard tests, 5 news tests, 49 profile and dashboard tests, 53 strategy and execution tests, 36 regime and strategy tests, 2 screening and orchestrator tests, 24 execution tests, 49 thesis and strategy tests, 31 management tests, 17 learning tests, 3 reset tests, 32 news and strategy integration tests, 38 settlement and dashboard tests and 35 profile and sizing tests. These overlapping selections must not be added. The updated end-to-end fixture passed in both simulated modes. Sizing checks covered USD 5, 10, 20, 50, 100, 500, 1,000 and 100,000.

Run the cache audit with a read-only ledger and an explicit UTC decision timestamp.

```sh
python -m fx_trading_platform.backtesting.cache_audit LEDGER 2026-12-17T14:30:00Z
```

The largest inspected local cache contained 80 symbols with M15 observations from December 11–18, M5 from December 14–18 and M1 from December 15–18, 2026. Coverage differs by symbol. The audit excludes incomplete candles and uses the last synchronized M5 close as a technical reference. At the timestamp above, three opening-range and two relative-momentum candidates appeared across 80 symbols. The other seven rules abstained. This was a single technical snapshot without verified executable bid/ask, contemporaneous fundamentals or simulated fills. Cache provenance was not independently authenticated against the broker.

## Broker reconciliation on December 19, 2026

The signed-in DEMO terminal confirmed one protected open position, no pending orders, one historical order and eight deals. The opening order, fill, position and account matched the local reservation. Binary floating-point representation of an acknowledged price caused the protection mismatch. Verification now permits bounded roundoff well below a tick. Repeated reconciliation recovered the intent once without another submission.

The original raw peak included funding immediately before a withdrawal. The first recorded lock used an earlier limit. Subsequent 88.80%, 0.03% and 0.01% warnings reused the latched state. A zero-value archive marker also obstructed settlement verification. Verified history, bracketing observations and reconstructed peak supported release. Replay separated five deposits and one withdrawal from commission and floating losses. The adjusted peak survived. Repeated checks found both guards clear and database integrity intact. A separate drawdown activation still requires review under the persistent policy.

## Isolated broker study

[MT5 history availability](https://www.mql5.com/en/docs/python_metatrader5/mt5copyratesfrompos_py) depends on the chart bar limit, observed at 100,000. Each of 11 instruments supplied 99,999 M1, M5 and M15 bars and 20,000 H1 bars. M30 and H4 were aggregated. D1 and W1 were absent. [Dukascopy history](https://www.dukascopy.com/swiss/english/marketwatch/historical/?ibref=8507&lang=en) was considered separately. No external prices entered these results.

Run from the project root using a signed-in research terminal for collection and new private output paths. Later downloads have different rolling coverage.

```sh
python -m fx_trading_platform.backtesting.collect bars EURUSD GBPUSD XAUUSD XAGUSD AUDUSD NZDUSD USDJPY EURJPY EURGBP GBPJPY CHFSGD
python -m fx_trading_platform.backtesting.walk_forward bars 2026-09-21 2026-12-19 > signals.jsonl
python -m fx_trading_platform.backtesting.collect ticks --signals signals.jsonl
python -m fx_trading_platform.backtesting.tick_study bars signals.jsonl ticks > study.jsonl
python -m fx_trading_platform.backtesting.results < study.jsonl > results.json
```

At 09:00 and 14:00 UTC on weekdays from September 21 through December 18, six USD-quoted instruments yielded 780 symbol-times with broader strength context. Fixed production technical rules produced 46 candidates. Four-hour broker bid/ask windows priced 44. Two observations lacked usable outcomes. Assumptions include USD 10,000 capital, USD 50 stop budget, USD 5,000 standalone margin cap, USD 7 per lot commission and two points of slippage each way. Stress multiplies spreads, commission and slippage by 1.5. R sums describe separate fixed-bracket observations. Overlapping trades preclude interpreting these sums as portfolio returns.

| Chronological window | Priced | Wins | Total R | Stress R |
|---|---:|---:|---:|---:|
| Development |20|15|4.627|3.985|
| Forward 1 |5|2|-1.683|-1.814|
| Forward 2 |8|3|-2.432|-2.582|
| Final holdout |11|3|-2.497|-2.806|

| Rule | All candidates | Priced holdout | Holdout R | Stress R |
|---|---:|---:|---:|---:|
| Time-series momentum |4|2|0.165|0.091|
| Donchian |5|0|—|—|
| MA trend |15|5|-1.149|-1.267|
| Bollinger reversion |0|0|—|—|
| RSI reversion |0|0|—|—|
| Currency strength |9|2|-1.738|-1.739|
| Opening range |6|1|-1.016|-1.016|
| Pullback |7|1|1.240|1.124|
| Compression |0|0|—|—|

Rules stayed fixed across windows. This retrospective screen lacks independently reserved prospective data, contemporaneous macro coverage, full session sampling, financing, correlated portfolio constraints and comparisons of structural, ATR and dynamic exits. Results include exploratory instrument, session and regime breakdowns. No cohort supports reliable risk-adjusted estimates or the required 300 holdout trades per strategy. No LIVE eligibility changed.

## Reset status and procedure

A verified encrypted pre-reconciliation export matched 689,120 rows without conflicts or preview issues. One genuine broker position blocks reset. No records were purged and no baseline was replaced. Repeat inventory and backup at the flat-account cutover.

The following command only inventories a specified ledger.

```sh
python -m fx_trading_platform.database.learning_reset --ledger LEDGER NEW_PRIVATE_RECOVERY_PATH
```

The inventory covers signals, trades, execution and management records, screenshot references, financial reviews and models, shadow observations, cached market data, technical and fundamental analyses, currency strength, news, calendar and system logs. Operational mode also clears account snapshots and obsolete risk events while preserving drawdown activations, guard state, settlement checkpoints, configuration and loss streaks. Screenshot files outside SQLite remain.

After exposure ends normally, reconcile the close and check all pending orders and intents. Stop workers and review the current inventory. With authorization append `--confirm-reset` and enter a private export passphrase. The CLI checks leases, binding, broker state and financial reconciliation, verifies an encrypted export by preview and requires a separate private unencrypted SQLite copy with integrity and foreign-key checks. Secure both. The timestamp boundary separates imported observations from prior history while the financial checkpoint remains available for safety. Verify the new performance baseline, guards, empty history, connection and registered rules after restart before allowing entries. Actual restore, operational deletion and post-reset startup remain untested.

## Continuation commits after 4a96d92

Focused test counts in chronological order were 28, 19, 4, 61, 26, 4, 27, 9 and 40. Selections overlap.

- `fe26d51` Recognize MT5 binary price roundoff when verifying fill protection and recovering intents
- `03ecc96` Recheck checkpointed legacy holds against verified settlements and the original withdrawal breach
- `ea7f676` Check calendar and leg coverage before full analysis and rank tradable ranges by cost and structure
- `71498db` Enforce gross per-currency margin separately from stressed monetary stop exposure
- `304bd9b` Record thesis activation, recovery and settlement and verify protected trend extensions through 11R
- `568f14b` Verify operational reset under worker leases and retain financial guards across a fresh performance baseline
- `d99aca8` Collect isolated broker bars and ticks and evaluate fixed rules in chronological cost-stressed windows
- `5400fa3` Rank session evidence and volatility quality and exclude stale or unavailable macro sources
- `a79d5f2` Preserve pre-close thesis evidence and measure sampled profit duration and giveback

## Commit inventory

- `8ab4c1b` Reconcile MT5 cash flows and observed equity against account-specific settlement checkpoints
- `3bdf54e` Record drawdown activation and distinguish historical holds from current breaches
- `c7906a6` Remove the Portfolio Risk explanatory cards while preserving the settings form
- `92ea5ce` Require fresh relevant feed records and affirmative central bank evidence
- `6b5f2c3` Preview account-specific portfolio limits and require explicit profile application
- `76f896a` Register nine closed-candle strategies and restrict unvalidated orders to opted-in DEMO accounts
- `1adaca7` Distinguish inactive structural frames and deduplicate opposing opening-range entries by session
- `f8cf6e9` Screen and rank closed M15 activity before full analysis while retaining held symbols
- `707aeda` Recover uniquely tagged round trips after lost order acknowledgements without resending
- `fed869a` Persist strategy expectations and bind management to the original invalidation level
- `ba63eed` Require profitable structural advancement and aligned fundamentals for native target extensions
- `92e2df7` Weight recent decision days and isolate learning from previous rule versions
- `aad1662` Exercise nine-strategy DEMO execution, restart recovery and LIVE refusal in integration tests
- `63344b1` Default reset CLI to a read-only inventory and verify encrypted recovery export before deletion
- `84335c5` Require relevant evidence on both currency legs and adapt metal momentum to USD breadth
- `2fea0d5` Audit synchronized cached market coverage and replay technical rules read-only
- `43e24c9` Classify settlements and reconcile legacy withdrawals bracketed by matching equity snapshots
- `d3b6e80` Expose reconciled settlement totals and instrument screening diagnostics on demand
- `844f2b7` Preview structural position sizing with current broker specifications and conversion costs
