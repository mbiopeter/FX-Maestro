# Open-position intelligence

## Operator guide

Open **Positions → Open position thesis and management** and select a bot-managed position. The panel shows its last observed health, evidence confidence, proposed action, originally recorded entry and risk, current market context, and broker management history. A proposed action appears separately from a broker-confirmed change. Position intelligence runs on the existing scan and reconciliation cadence.

**Settings → Trade Management → Enable adaptive position management** enables adaptive broker actions. This control defaults to off. Health assessments and audit history still run, and break-even, partial take-profit, and reversal policies continue using their saved settings. Enabling the control also applies the adaptive policy to existing bot-managed positions with a verifiable original stop. Positions tracked before the upgrade can have incomplete historical context. The dashboard labels recovered evidence accordingly.

| Health | Meaning |
| --- | --- |
| **HEALTHY** | Original protection holds and available analysis lacks material opposing confirmation. A normal pullback or isolated momentum loss can leave the position healthy. |
| **STRENGTHENING** | The position is profitable by at least 1R, with at least three supportive observations across timeframe alignment, structure, momentum and strong fundamental context. |
| **DETERIORATING** | Opposing technical evidence, several weaker opposing observations, or a closed test of the original boundary calls for monitoring. |
| **INVALIDATED** | The original stop or closer valid entry-scenario boundary has been breached on the configured number of consecutive completed M5 candles. The state persists for that position. A discretionary exit also requires confirmed opposing evidence and the existing reversal switch. |

Evidence confidence is a deterministic strength score. The journal records the evidence and observation timestamp. When the original protective stop cannot be recovered, the assessment reports it as unavailable for automated decisions.

## Action hierarchy

1. **Emergency controls and broker protection.** A disabled mutation gate, unavailable broker state, invalid executable spread, or a quote already at the broker’s stop or target prevents a discretionary mutation. The existing emergency close control is a separate operator action. Existing account drawdown and exposure settings retain their entry-side behavior.
2. **Confirmed exits.** With adaptive actions enabled, a confirmed thesis breach takes priority once M5 evidence satisfies the configured confirmation and reversal thresholds. The shared reversal policy remains available. A stagnation exit additionally requires at least 60 minutes without a new quarter-R improvement on closed candles and repeated opposing evidence.
3. **Structural protection.** The configured break-even rule takes priority over trailing. Adaptive trailing starts at the higher of 1.5R and the break-even trigger. It uses a confirmed post-entry M5 higher low for a BUY or lower high for a SELL, buffered by at least half an ATR and two ticks. The stop must reach entry or better, improve protection by at least 0.25R, and comply with broker distance and tick rules.
4. **Profit management.** With adaptive actions enabled, the existing partial size and 1.5R activation require nearby structural liquidity or confirmed opposition. Both resulting volumes must be legal. H1/H4/D1 swing and liquidity levels can provide an alternate target. An extension requires continued support on consecutive closed bars and a stop already at entry or better. A contraction requires confirmed opposition. An adjustment must be worthwhile, meet configured target bounds and broker rules, and stay within two confirmed target adjustments per position.
5. **Hold.** With mixed or insufficient evidence, the current broker protection stays in place. An active calendar blackout suppresses new adaptive trailing and profit adjustments. Confirmed risk-reducing exits and the configured break-even rule keep their existing eligibility.

## Dynamic management

Under **Settings → Trade Management → Dynamic management**, enable **Dynamic position management** along with **Enable adaptive position management**. The dynamic switch defaults to off. The profitable and losing exit switches control the enhanced confirmation rules. The existing intelligent reversal switch remains the master for discretionary exits. The existing break-even trigger and partial take-profit sizing remain under Risk Settings.

- **Extend an approaching target.** The default evaluation window starts 0.35R before the current TP. The required consecutive completed M5 candles must support continuation through directional structure, Heikin-Ashi bodies and wicks, MACD and directional strength, and acceptable volatility. The next objective comes from H1/H4/D1 swing, liquidity or zone levels. The default minimum extension is 0.25R. An expansion cap of `0` permits further extensions whenever the evidence and broker constraints qualify. The existing minimum and maximum TP fields continue to grade entry targets.
- **Protect profits.** A confirmed post-entry higher low for a BUY or lower high for a SELL can advance the SL. The default buffer is half an M5 ATR, with a floor of two broker ticks. The default minimum improvement is 0.25R. With progressive profit lock enabled, a qualifying extension can advance SL and TP in one MT5 request. If a fresh structural stop is unavailable, an extension requires an already profitable broker stop. Stop prices only advance. Settings for the dynamic minimum improvement and ATR buffer sit beside the expansion controls.
- **Exit before the bracket if evidence confirms.** The enhanced profitable reversal rule retains the configured activation R, confidence, evidence count and candle count. An opposing Heikin-Ashi pattern and weakening or reversing momentum support the assessment. A structure break or an adverse move of at least 0.35 ATR distinguishes meaningful opposition from small fluctuations. A losing exit additionally requires invalidation of a recorded scenario boundary or an eligible setup-specific boundary. When the only verified boundary is the original stop, there may be no defensible early thesis exit before the broker bracket takes over.
- **Resolve competing decisions.** The broker bracket has priority, followed by confirmed thesis and reversal exits, stalled-trade exit and break-even. Expansion uses a confirmed protective stop where available, followed by standalone trailing, partial profit, and target contraction. A blackout suppresses expansion, trailing, partial profit and contraction. A pending or uncertain MT5 request blocks further mutations for its position until verified. Both prices in a combined request must match the broker read-back.

The Positions panel shows the latest assessment, original and current bracket, current and observed highest and lowest R, stop protection in R, confirmed adjustment counts, Heikin-Ashi and momentum assessments, reversal confidence, and the proposed and verified values. R uses the original risk distance. Live excursions reflect executable quotes the bot observed on its normal scans. Replay also includes intrabar extremes for bars the position survived; ambiguous bracket bars retain the existing stop-first convention.

In **Performance → Compare Management Policies**, the backtester runs both policies against the same historical inputs, configuration and costs. It reports total and average realised R, average winner and loser, profit factor, drawdown, win rate, MFE capture and premature exits. MFE capture averages net realised R divided by observed favourable R for winning trades. A premature exit is a resolved case where the current broker bracket would have returned more on the remaining volume during the next 24 hours. Unresolved cases are counted separately from the rate denominator. Earlier exits can change subsequent entries in the paired portfolio runs.

## Setup-specific thesis comparison

New trend-following signals record the entry-time swing and the H1 or M30 timeframe that supplied it. A completed bar on that timeframe must close beyond the swing to invalidate the candidate thesis. New breakout/retest signals record the broken support or resistance. A closed M5 candle on the wrong side starts a reclaim test, and a second consecutive close on that side invalidates the candidate thesis. A reclaim or a gap between observations resets that sequence. The candidate uses closed observations after the fill, so an M5 momentum or reversal signal by itself cannot trigger a setup-specific exit.

**Settings → Trade Management → Compare setup-specific exits in DEMO and replay** controls the comparison and defaults to enabled. In DEMO, the **Open position thesis and management** panel shows both policy actions and records changes in the position history. Broker actions continue to follow the current policy. The comparison requires a recorded entry level on the protective side of the actual fill.

The positions panel preserves historical setup evidence from the entry scan. The **BACKTEST** research view groups archived exit comparisons by instrument, strategy and action so operators can compare early exits with positions that would later have reached the original stop or target.

In replay, **Setup thesis exit comparison** reports the first closing disagreement per position or an executed tightening that led to a stop exit. It checks the original stop and target over the subsequent 24 hours using the same spread and fill conventions as replay. The reported difference compares holding for the observed bracket fill with exiting at the decision, on the remaining volume. A positive difference favors holding. An unresolved window or an ambiguous tightened-stop candle has no estimated difference. These are same-entry exit diagnostics. Full alternate-policy equity and drawdown require a separate paired simulation.

## Broker confirmation and recovery

The management executor routes every mutation through the centralized position risk gate and MT5 preflight. Before transmission it rechecks the exact broker position, account identity and trading authorization, refreshes the executable quote, and checks the emergency gate. Stop and target changes require a broker position read-back showing the requested prices. Reductions require position-specific closing deals linked by the broker deal ID or request tag and a broker volume read consistent with the reduction. Verified partial fills record the actual volume. A confirmed partial take counts as the planned partial even when the broker fills less than requested.

Each mutation has a durable intent keyed by trade, action and evaluation window. Pending and uncertain intents block additional requests for that position. Restart recovery reads broker state and deals and can resolve a lost acknowledgement without resending. When broker evidence remains incomplete, the intent stays uncertain and the panel shows it. Automatic expiry or operator override for unresolved intents is outside this implementation. Broker-held SL and TP continue to apply while the application is disconnected.

## Implementation report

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

## Dynamic management implementation and replay results

Live monitoring and replay use the same closed-bar policy. The implementation shares the Heikin-Ashi calculation with the existing strategy, retains the original entry and risk, records excursions in the existing position state, and derives adjustment counts from confirmed broker intents. The shared risk validator and MT5 preflight verify combined amendments. The executor rechecks SL, TP and volume immediately before transmission to prevent an amendment from overwriting protection changed after the decision. The existing pending-intent gate applies to expansions and discretionary closes.

A controlled same-entry replay moved the original target from 1.10237 to 1.10262 and advanced the stop to 1.10112 after the second confirming candle. The existing policy took profit at 1.10237 under identical historical-bar fixture, entry and cost inputs. Additional cases cover recurring BUY and SELL expansions beyond 5R, a 4.8R reversal before a 4R stop, a −0.55R thesis exit before a −1R stop, isolated Heikin-Ashi noise, blackout handling, verified paired prices, and a partially applied broker amendment that blocks further requests until recovery.

Paired replays used the local MT5 candle cache from 8–10 December 2026, saved signal and management configuration, archived DEMO macro context where available, and modeled costs and contract specifications. These are small single-instrument samples.

| Symbol and policy | Trades | Total R | Avg. R | Avg. winner R | Avg. loser R | Profit factor | Max DD | Win rate | Winner MFE capture | Early exits | Premature / resolved |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| USDCAD existing | 3 | −0.37 | −0.12 | 0.170 | −0.270 | 0.32 | 0.32% | 33.33% | 22.30% | 2 | 1 / 1 |
| USDCAD dynamic | 4 | +0.26 | +0.06 | 0.375 | −0.245 | 1.55 | 0.50% | 50.00% | 30.85% | 4 | 1 / 1 |
| EURGBP existing | 2 | −1.95 | −0.98 | — | −0.975 | 0.00 | 0.97% | 0.00% | — | 0 | — |
| EURGBP dynamic | 2 | −1.35 | −0.68 | — | −0.675 | 0.00 | 0.67% | 0.00% | — | 1 | 0 / 1 |

Separate EURUSD and XAUUSD cache runs with default settings and unavailable archived macro context produced no entries under either policy. The short historical sample cannot establish a general performance advantage. The extension mechanics were exercised in the controlled replay.
