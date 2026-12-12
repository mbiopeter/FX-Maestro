> Historical results only. See [current management](../position-management.md).

# Position management implementation report

| Phase | Result |
| --- | --- |
| Policy and centralized position risk | Shared deterministic intelligence and adaptive hierarchy. Commit `2ed2004`. |
| Live management and persistence | Immutable entry evidence, frequent assessments, schema migration, MT5 preflight, durable intents, verification and recovery. Commit `28955f7`. |
| Replay | Same closed-candle decision and risk rules, with simulated management history and existing costs. Commit `6aa7ad7`. |
| Dashboard | Adaptive opt-in and evidence, thesis, and management history panels on the existing Positions route. Commit `7f76b67`. |

- **Entry provenance.** The record contains the authoritative signal reason and votes, original prices and risk, the financial snapshot, D1/H4/H1 and lower timeframes, structure, price action, momentum, ATR, liquidity, swing levels, zones and available macro evidence. Older positions recover the signal and analysis evidence still in the ledger.
- **Schema 9.** The additive tables are `position_intelligence` for entry evidence and checkpoints, `position_management_events` for state and decision history, and `position_management_intents` for broker requests and verification. Existing thesis history, execution records and the trade journal continue to receive results. Partial confirmation, its one-time flag and the execution audit are written in one transaction.
- **Replay.** The simulator checks broker SL/TP before discretionary management, passes the selected action through the shared position risk validator, and records simulated fills using the existing cost model. History retains the initial stop and target alongside later changes.
- **Scope.** Entry signals, strategy selection, grading, execution routes for new trades, and portfolio risk defaults were retained. Reliability checks added for open-position mutations apply to both legacy and adaptive actions. The implementation uses deterministic rules and requires no AI service.

### Validation

The working-tree release suite passed **99 Python tests**. A clean export of commit `7f76b67` passed **98 Python tests** and **2 JavaScript tests**. Focused cases cover healthy holding, strengthening, normal pullbacks, deterioration, closed-bar invalidation, trailing, targets, partial profit, stagnation, emergency priority, rejected requests, lost acknowledgements, partial broker fills, and restart recovery. The controlled replay fixture applies a trailing stop only after its qualifying candle closes, then exits at the modeled slippage-adjusted stop with commission charged.

The automated legacy migration test applies the migration twice while preserving old configuration and schema tables. A read-only copy of a schema-8 trading ledger migrated to schema 9 with all **23 existing data tables** unchanged. A separate schema-9 copy preserved all 26 existing data tables after repeat initialization. Integrity and foreign-key checks passed on both copies.

### Limitations

Broker action tests use an injected MT5 backend. This implementation work placed no orders on an actual account. Broker-specific SL/TP preflight support, actual fill timing, and recovery when a broker rewrites request comments remain production integration checks. Legacy positions with missing entry evidence cannot reconstruct the original historical thesis. Replay uses closed bid bars, modeled execution costs and archived point-in-time context, with its existing single-instrument replay limits. The tests establish behavior and safeguards, with no claim of improved profitability.

## Dynamic management implementation and prior replay results

Live monitoring and replay use the same closed-bar policy. The implementation shares the Heikin-Ashi calculation with the existing strategy, retains the original entry and risk, records excursions in the existing position state, and derives adjustment counts from confirmed broker intents. The shared risk validator and MT5 preflight verify combined amendments. The executor rechecks SL, TP and volume immediately before transmission to prevent an amendment from overwriting protection changed after the decision. The existing pending-intent gate applies to expansions and discretionary closes.

A controlled same-entry replay moved the original target from 1.10237 to 1.10262 and advanced the stop to 1.10112 after the second confirming candle. The existing policy took profit at 1.10237 under identical historical-bar fixture, entry and cost inputs. Additional cases cover recurring BUY and SELL expansions beyond 5R, a 4.8R reversal before a 4R stop, a −0.55R thesis exit before a −1R stop, isolated Heikin-Ashi noise, blackout handling, verified paired prices, and a partially applied broker amendment that blocks further requests until recovery.

Before the structural entry bracket replaced graded entry targets, paired replays used the local MT5 candle cache from 8–10 December 2026, saved signal and management configuration, archived DEMO macro context where available, and modeled costs and contract specifications. These are small single-instrument samples.

| Symbol and policy | Trades | Total R | Avg. R | Avg. winner R | Avg. loser R | Profit factor | Max DD | Win rate | Winner MFE capture | Early exits | Premature / resolved |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| USDCAD existing | 3 | −0.37 | −0.12 | 0.170 | −0.270 | 0.32 | 0.32% | 33.33% | 22.30% | 2 | 1 / 1 |
| USDCAD dynamic | 4 | +0.26 | +0.06 | 0.375 | −0.245 | 1.55 | 0.50% | 50.00% | 30.85% | 4 | 1 / 1 |
| EURGBP existing | 2 | −1.95 | −0.98 | — | −0.975 | 0.00 | 0.97% | 0.00% | — | 0 | — |
| EURGBP dynamic | 2 | −1.35 | −0.68 | — | −0.675 | 0.00 | 0.67% | 0.00% | — | 1 | 0 / 1 |

Separate EURUSD and XAUUSD cache runs with default settings and unavailable archived macro context produced no entries under either policy. The short historical sample cannot establish a general performance advantage. The extension mechanics were exercised in the controlled replay.
