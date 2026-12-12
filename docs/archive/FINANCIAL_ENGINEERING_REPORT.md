> **Historical snapshot.** Commands, metrics and safeguards may have changed. Use the [current guides](../README.md) for operations.

# FX-Maestro financial engineering upgrade

## Repository audit

The upgrade started from commit `43a14b1` with local changes in the dashboard, trade monitor, tests, and documentation. Those changes are part of the working baseline. No graph cache was present, so the audit traced the source entry points directly.

| Area | Existing behavior and upgrade boundary |
| --- | --- |
| Terminal | The combined terminal starts a 240-second scan schedule and owns the database lease. The orchestrator manages pause, stop, and emergency stop. |
| Market inputs | MT5 market data feeds the closed-candle multi-timeframe analyzer. Its condition is already used by strategies and safety checks. A separate regime classification can describe the same input without changing those rules. |
| Strategies and signals | The registry contains six default and thirteen opt-in strategies. The shared signal engine chooses direction by strategy consensus and applies confirmation, scoring, and safety checks. Advisory reports can consume its output without creating a second order path. |
| Fundamentals | Active public news and archived calendar rows feed the fundamental and currency-strength engines. XAUUSD also has a dedicated macro engine. The mutable calendar archive alone cannot establish when a revised release value first became known. |
| Replay | The simulator evaluates timestamp-bounded closed bars through the same signal engine. Its optional historical context callback can supply fundamentals and blackout data. The normal dashboard replay has limited historical macro coverage. |
| Execution | The executor refreshes quotes, checks account mode, sizes and validates through the centralized risk manager, and routes orders to MT5. A live fill and a simulated fill have different evidence and must be reported accordingly. |
| Position management | Live monitoring and replay share a management decision function. Broker stop-loss and take-profit, break-even, partial exits, and confirmed reversals remain the execution policies. |
| Persistence | SQLite schema version 1 stores signals, trades, execution attempts, news, calendar rows, risk events, and configuration. Additive migrations can preserve ledger history. |
| Research | Existing analytics summarize realized trades and replay has chronological folds. A valid calibration dataset must additionally retain decision timestamps, outcome availability timestamps, and entry-time features. |

## Validation baseline

The full Python baseline passed 62 tests in 90.77 seconds. The JavaScript trade chart suite passed 2 tests.

## Historical evidence requirements

- Preserve market and macro observations with availability timestamps. A historical release's scheduled timestamp does not establish when its actual value was received.
- Attribute strategy research only to a documented selection policy and known decision-time features. A trade selected by strategy consensus does not establish an independent result for every contributing strategy.
- Separate ordinal signal scores, scenario confidence, and empirically calibrated win probabilities. Suppress probability output where the chronological sample is insufficient.
- Evaluate outcomes after costs and allow only outcomes known at the start of each out-of-sample window into model fitting.
- Keep optimization proposals advisory until an operator explicitly approves a specific configuration.

## Implemented phases

| Phase | Delivered |
| --- | --- |
| Audit | Recorded live, replay, execution, monitoring, persistence, and research boundaries and ran the original suites. Commit `888e47e`. |
| Regime intelligence | Added deterministic, closed-candle regime and volatility classification with explicit rule evidence and an unavailable state. Commit `7950f2b`. |
| Market narrative | Connected timeframe bias, liquidity, structure, zones, fair value gaps, order blocks, displacement, and lower-timeframe evidence. Commit `2a18240`. |
| Macro intelligence | Added attributable and timestamped observations, release comparisons, missing coverage, and Gold driver context. Commit `24b0f80`. |
| Scenario analysis | Added bullish, bearish, and range hypotheses with conditional activation and advisory objectives and invalidation levels. Commit `2fe1483`. |
| Director | Coordinated the analysts, kept the SignalEngine decision authoritative, integrated advisory analysis with live scanning and replay, and added SQLite snapshots. Commit `a0c8e7b`. |
| Quantitative research | Added causal cohorts, uncertainty and cost-aware metrics, outcome-purged logistic calibration, and model version storage. Commit `27ff02c`. |
| Execution intelligence | Recorded order check and send latency, quote age, spread estimates, signed slippage, broker distance requirements, and fill verification. Commit `d0c3e6a`. |
| Thesis-aware management | Added the three thesis states, transition records, and the shared replay assessment while keeping the existing order-management policy. Commit `bb64849`. |
| Post-trade review | Added auditable entry, execution, management, and outcome reviews on closure reconciliation and restart. Commit `29e45cb`. |
| Controlled learning | Added causal archival replay inputs, paired chronological research, eligibility checks, and transactionally approved configuration changes. Commit `2d25ea2`. |
| Dashboard | Extended the existing Intelligence, Performance, Positions, and Journal pages with analysis, empirical research, telemetry, and reviews. Added a deterministic bootstrap calibration gate. Commit `442e176`. |
| Refinement and validation | Added neutral range objectives, historical cohorts for the full strategy catalog, enabled-strategy lookback proposals, replay archive storage, and a read-only validation command. Commit `9fa9507`. |

## Safety and backward compatibility

The strategy registry, six default strategies, opt-in settings, signal scoring rules, MT5 order routing, portfolio limits, closed-candle analysis, DEMO default, account-mode matching, duplicate protection, emergency stop, and 240-second terminal scheduler remain in the original paths. The advisory layer can report disagreement and thesis invalidation. The existing signal, risk, and trade-management policies determine actual orders and exits.

Schema migrations add analysis snapshots, availability records, model versions, thesis transitions, post-trade reviews, proposals, and replay research archives. The live research view joins persisted outcomes with entry snapshots. No previous trade, signal, or configuration row is rewritten by migration.

On a copy of the original schema-1 trading ledger, applying schema 8 twice preserved the row contents of all 15 legacy data tables. A separate copy of the schema-8 ledger also passed repeat initialization. SQLite integrity and foreign-key checks passed on both copies. The source database files were opened read-only for these checks.

## Test verification

- A clean export of commit `9fa9507` passed **81 Python tests** in 66.32 seconds and **2 JavaScript tests**. The working-tree release suite also passed all 81 Python tests.
- After serializing proposal approval with the scan lock, the focused research, scenarios, dashboard, migration, and MT5 suite passed **8 Python tests**.
- Automated tests cover all regime categories, conflicting narrative evidence, macro availability, scenario activation, causal calibration, approval gating, migration compatibility, dashboard rendering, and end-to-end DEMO execution, restart reconciliation, execution telemetry, and reviews.

## Historical replay and timing

The read-only benchmark used the local cached MT5 bid-bar histories with current broker contract specifications, the default strategy selection, and modeled replay costs. It compared replay outcomes with and without full decision observation, and ran the existing chronological 60/20/20 split. The sample ended at **2026-12-09 09:05 UTC**.

| Instrument | Cached M5 bars | Advisory evaluations | Median director time | P95 director time | Trades in train / validation / test |
| --- | ---: | ---: | ---: | ---: | --- |
| EURUSD | 688 | 568 | 0.152 ms | 0.289 ms | 0 / 0 / 0 |
| XAUUSD | 675 | 555 | 0.219 ms | 0.397 ms | 0 / 0 / 0 |

Replay outcomes matched with and without observation. The historical sample had no eligible fills and produced no validated market probability, configuration recommendation, or evidence of profitability. The one-process timing measurements cover the Director call only and exclude terminal I/O, SQLite writes, market-data refresh, and indicator computation. Whole-run replay took 42.7–68.0 seconds across these runs, and running load varied.

Reproduce on a local MT5 terminal and SQLite candle cache from the project root:

```powershell
.\.venv\Scripts\python.exe -m fx_trading_platform.financial_engineering.validation fx_trading_platform/data/trading_platform.db EURUSD XAUUSD
```

### Calibration validation

The 200-observation synthetic fixture encodes a known score–outcome relationship and a three-hour outcome delay. Folds purged outcomes unavailable at their cutoff, produced 30 out-of-sample decisions each, and yielded the following Brier errors. Lower is better.

| Fold | Training observations | Model | Training win-rate baseline |
| --- | ---: | ---: | ---: |
| 1 | 77 | 0.07205 | 0.24024 |
| 2 | 107 | 0.06121 | 0.24013 |
| 3 | 137 | 0.05405 | 0.24008 |
| 4 | 167 | 0.04883 | 0.24005 |

The daily-block bootstrap 95% interval for pooled Brier improvement was **0.17203 to 0.18872**. The fixture verifies the model, baseline comparison, blocked sampling, and availability cutoff mechanics. It supplies no evidence of a reproducible market advantage.

## Limitations and outstanding validation

- A larger broker-history sample with archived decision-time fundamentals and enough completed trades is still needed to estimate real strategy suitability, validate win probabilities, or qualify a proposal. The desk suppresses probability output when the acceptance criteria fail.
- The macro pipeline uses tagged news, available economic releases, currency strength, and the existing Gold analysis. Direct Treasury yield curves, futures-implied policy expectations, and independently maintained geopolitical datasets would require separate point-in-time input feeds.
- The calendar can enforce archived windows using the latest stored revision's availability. Earlier overwritten revisions are unavailable. A replay also uses the current broker specification and modeled execution costs, which may differ from historical broker conditions.
- Strategy evidence is observational and attributed to the lead strategy on an eligible fill. The research system evaluates a bounded threshold or lookback change and does not conduct unrestricted parameter searches.
- Thesis states and review evidence describe conditions observed by the running system. An exit while offline can be verified against broker history, while the evolution of an unobserved thesis remains unknown.
- Analysis and availability archives grow with the number of scans. The upgrade does not automatically delete historical records.
- Existing trades were preserved. Production rollout and prospective LIVE orders were outside this validation.
