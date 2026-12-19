# Engine upgrade and validation report

## Release decision

The nine rules are available for analysis. All nine are blocked from LIVE orders. DEMO submission requires a separate strategy-settings opt-in, an eligible account and the normal execution checks. No rule has passed a profitability screen. No broker order, reset or deployment was performed during development.

## Accounting investigation

The original guard stored a raw equity peak and accumulated breach flags with logical OR. A move from 1,000 to 112 after an 888 withdrawal therefore produced a raw 88.80% drawdown. The flag survived subsequent readings below the limit. The warning interpolated the latest percentage without giving the original activation. All three reported warnings were present in local application risk events. Local observations alone cannot verify the source of a balance movement.

The upgrade builds on the partial settlement work already in the working tree. It uses strict broker history, orders unique deals by timestamp and ticket, verifies the prior history digest, checks settlement capital and persists guard and checkpoint together. See [risk definitions](risk-management.md). Identical tickets collapse. Conflicting versions, canceled deals and ambiguous correction types stop entry verification. Ordinary balance operations use their sign. A broker that labels internal transfers as generic balance operations cannot be distinguished from other funding by that field alone.

Legacy migration replays observed equity and settlements. A documented withdrawal can explain a raw breach when funding-only history reconciles, or when matching snapshots bracket the withdrawal and the reconstructed peak agrees. A breach identified by adjusted replay remains held. Inconclusive historical locks remain held for manual review. New drawdown activations record the original percentage, limit and time. Daily holds roll at the next observed UTC day. Unobserved floating extremes cannot be reconstructed from settlements. First synchronization cannot independently prove completeness of an apparently successful but truncated broker response. Full-history reads per evaluation may be expensive on large accounts.

## Entry and management

[Strategy rules](trading-strategies.md) and [screening](signal-engine.md) describe the closed-candle path. The classifier records efficiency and realized volatility and detects flat histories. Specific rules gate on their own trend, range, displacement or compression evidence. The wider regime classification remains partly advisory. The initial activity ranking does not incorporate every requested historical, macro or session factor. Those inputs also operate later in the decision path. The news classifier uses source and wording heuristics. It cannot independently verify every claim or provide complete inflation, rates and yield coverage. Unsupported currencies can remain ineligible.

An entry records family, direction, regime, technical evidence, fundamentals, confirmation frame, development horizon, structural invalidation and planned bracket. The monitor uses the original invalidation. Existing health states cover healthy, strengthening, deteriorating and invalidated positions. There is no distinct persisted recovery state for every transition. Dynamic management uses confirmed swings, volatility spacing, broker constraints and continuation evidence. New native target expansions require aligned fundamental direction and a simultaneous profitable stop improvement beyond estimated costs. Reversion setups retain equilibrium objectives. Opening range and stalled reversion rules have additional time checks. Dynamic actions depend on existing management settings. Broker acknowledgements and real modification latency remain unverified.

Opportunity keys prevent opposing entries from consuming one opening session twice. A lost acknowledgement can be reconciled from a uniquely tagged full entry and matching single exit. The normal close path then settles the reconstructed opening record. Partial, ambiguous or absent evidence leaves reservations pending. An order timeout alone never authorizes another send.

Learning separates the new policy fingerprint. It requires ten decision days in each of three 60-day periods and applies relative weights of 1, 2 and 3 from oldest to newest for the dispersion check. Existing bounded ranking and marginal-entry deferral remain. This heuristic is not a calibrated confidence interval. Full causal attribution of rejected signals and all requested management counterfactuals remain outstanding.

## Reproduction and evidence

Linux, isolated Python environment, project requirements, simulated MT5 backend. The working-tree suite passed 312 tests with one optional terminal-binding skip. A clean Git archive passed 67 focused tests. Earlier sandbox stream runs stalled. The successful full run used local loopback access. Windows, macOS and broker-backed DEMO were not tested.

Focused checks before the corresponding commits included 16 accounting and guard tests, 19 after lock changes, 25 dashboard tests, 5 news tests, 49 profile and dashboard tests, 53 strategy and execution tests, 36 regime and strategy tests, 2 screening and orchestrator tests, 24 execution tests, 49 thesis and strategy tests, 31 management tests, 17 learning tests, 3 reset tests, 32 news and strategy integration tests, 38 settlement and dashboard tests and 35 profile and sizing tests. These overlapping selections must not be added. The updated end-to-end fixture passed in both simulated modes. Sizing checks covered USD 5, 10, 20, 50, 100, 500, 1,000 and 100,000.

Run the cache audit with a read-only ledger and an explicit UTC decision timestamp.

```sh
python -m fx_trading_platform.backtesting.cache_audit LEDGER 2026-12-17T14:30:00Z
```

The largest inspected local cache contained 80 symbols with M15 observations from December 11–18, M5 from December 14–18 and M1 from December 15–18, 2026. Coverage differs by symbol. The audit excludes incomplete candles and uses the last synchronized M5 close as a technical reference. At the timestamp above, three opening-range and two relative-momentum candidates appeared across 80 symbols. The other seven rules abstained. This was a single technical snapshot without verified executable bid/ask, contemporaneous fundamentals or simulated fills. Cache provenance was not independently authenticated against the broker.

No walk-forward portfolio simulation, management comparison, untouched holdout, 300-trade sample, instrument breadth test or 1.5× cost stress test was completed. Net expectancy, profit factor, drawdown, Sharpe, Sortino and other return statistics are unavailable. Independent broker history and execution costs are required before assessing the requested thresholds.

## Reset status and procedure

No operational backup or deletion has occurred. No new baseline has been installed. Do not authorize a reset until the account, exposure, settlement history and outstanding restrictions have been reconciled. The following command only inventories a specified ledger.

```sh
python -m fx_trading_platform.database.learning_reset --ledger LEDGER NEW_PRIVATE_RECOVERY_PATH
```

The inventory covers signals, trades, execution and management records, screenshot references, financial reviews and models, shadow observations, cached market data, technical and fundamental analyses, currency strength, news, calendar and system logs. It deliberately retains configurations, account guards, settlement checkpoints, risk events and account snapshots. Screenshot files outside SQLite are not deleted. This is a learning reset and does not satisfy a full operational purge.

The CLI requires an explicit confirmation flag for deletion and prompts for a passphrase. It exports an encrypted backup and verifies it with the existing preview mechanism. The underlying reset also requires worker leases, a separate private unencrypted SQLite recovery copy with integrity and foreign-key checks, a matching broker identity, no open exposure and no unresolved intents. Secure both backup locations. A persistent timestamp protects the existing history importer and quantitative observations. Loss streaks are preserved. Tests used temporary ledgers only. Operational export, restore, all synchronization boundaries and post-reset startup remain unverified.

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
