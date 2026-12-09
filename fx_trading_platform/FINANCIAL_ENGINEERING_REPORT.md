# FX Desk financial engineering upgrade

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
