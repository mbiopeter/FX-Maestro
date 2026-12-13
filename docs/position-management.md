# Open-position intelligence

## Operator guide

Open **Positions → Open position thesis and management** and select a bot-managed position. The panel shows its last observed health, evidence confidence, proposed action, originally recorded entry and risk, current market context, and broker management history. A proposed action appears separately from a broker-confirmed change. The full scan and a separate position poll share the same execution lease.

Adaptive management, dynamic management, break-even, reversal exits, partial take-profit and all confirmation options default to enabled. Existing saved switches keep their values. Already open trades retain their broker bracket until a qualified management decision changes it. Positions tracked before the upgrade can have incomplete entry evidence.

| Health | Meaning |
| --- | --- |
| **HEALTHY** | Original protection holds and available analysis lacks material opposing confirmation. A normal pullback or isolated momentum loss can leave the position healthy. |
| **STRENGTHENING** | The position is profitable and has at least three supportive observations across timeframe alignment, structure, momentum and strong fundamental context, with no material opposing technical evidence or recorded momentum deterioration. |
| **DETERIORATING** | Opposing technical evidence, several weaker opposing observations, or a closed test of the original boundary calls for monitoring. |
| **INVALIDATED** | Completed M5 candles confirmed a breach of the original stop or a closer recorded boundary, or the enabled setup-specific rule confirmed invalidation. The state persists for that position. A discretionary exit also requires confirmed opposing evidence and the reversal switch. |

Evidence confidence is a deterministic strength score. The journal records the evidence and observation timestamp. When the original protective stop cannot be recovered, the assessment reports it as unavailable for automated decisions.

## Action hierarchy

1. **Emergency controls and broker protection.** A disabled mutation gate, unavailable broker state, invalid executable spread, or a quote already at the broker’s stop or target prevents a discretionary mutation. The existing emergency close control is a separate operator action. Existing account drawdown and exposure settings retain their entry-side behavior.
2. **Confirmed exits.** With adaptive actions enabled, a confirmed thesis breach takes priority once M5 evidence satisfies the configured confirmation and reversal thresholds. The shared reversal policy remains available. A stagnation exit additionally requires at least 60 minutes without a new quarter-R improvement on closed candles and repeated opposing evidence.
3. **Break-even.** A favourable structure break or a post-entry swing can justify moving the stop to entry.
4. **Target expansion and trailing.** A confirmed continuation can extend TP to a further swing, liquidity or zone objective, with a tighter SL in the same request when a qualifying stop is available. Otherwise, standalone trailing can advance the stop behind a buffered higher low for a BUY or lower high for a SELL. The stop must reach entry or better and improve protection by the required ATR and tick spacing.
5. **Partial profit and target adjustment.** A one-time partial exit requires proximity to a structural objective or confirmed opposition. A target contraction also requires confirmed opposition. Broker spacing and volume rules apply.
6. **Hold.** The current broker bracket stays in place when evidence is insufficient. Calendar blackouts suppress adaptive trailing and profit adjustments while eligible exits and break-even retain their priority.

## Dynamic management

**Settings > Trade Management > Dynamic management** groups the switches and ATR spacing. The portfolio reward-to-risk minimum is an entry filter. R remains available to measure outcomes and excursions.

| Setting | Fresh configuration |
| --- | --- |
| Reversal confidence, evidence types and consecutive completed M5 candles | 65 points, 3 types and 2 candles |
| Distance from TP at which expansion is considered | 1.5 M5 ATR |
| Minimum TP expansion and minimum SL improvement | 0.5 M5 ATR each, with a one-tick floor |
| Structure buffer | 0.5 M5 ATR, with a two-tick floor |
| Partial take-profit | Enabled in **Portfolio Risk**, with 50% of the position requested once, subject to legal broker volumes |

ATR measures typical price movement. One R represents the original risk distance for price tracking or the original risk amount for realized performance. Earlier saved R-based controls no longer set bracket prices. Existing saved switches still control which actions are enabled.

- **Extend an approaching target.** The default evaluation window starts 1.5 M5 ATR before the existing TP. The required consecutive completed M5 candles must support continuation through directional structure, Heikin-Ashi bodies and wicks, MACD and directional strength, and acceptable volatility. The next objective comes from H1/H4/D1 swing, liquidity or zone levels. The minimum extension defaults to half an ATR, with a floor of one tick.
- **Protect profits.** A confirmed post-entry higher low for a BUY or lower high for a SELL can advance the SL. The default buffer is half an M5 ATR, with a floor of two ticks. The minimum improvement defaults to half an ATR. A qualifying extension can advance SL and TP in one MT5 request. If a fresh structural stop is unavailable, an extension requires an already profitable broker stop.
- **Exit before the bracket when confirmed.** A favourable move of at least one M5 ATR can arm profitable reversal monitoring. Completed candles must meet the confidence and evidence requirements before a close. When Heikin-Ashi confirmation is enabled, each qualifying M5 candle needs an opposing Heikin-Ashi body at least 0.15 M5 ATR wide. A shrinking body and a long wick in the trade direction flag exhaustion and pause target expansion. The exhaustion candle does not count as a reversal confirmation. A losing exit additionally requires invalidation of verified entry or scenario structure. If the only verified boundary is the original stop, there may be no defensible early thesis exit.
- **Verify with MT5.** A pending or uncertain request blocks further mutations for that position. Both prices in a combined amendment must match the broker read-back before it counts as confirmed.

The Positions panel shows the original and current bracket, current and observed highest and lowest R, protection, adjustment counts, evidence and the broker outcome. R uses original risk. Live excursions reflect executable quotes observed on scans and position polls. Replay also includes intrabar extremes for bars the position survived.

## Monitoring and runner research

The scheduler polls every 10 seconds by default. Set 3–60 seconds under **Trade Management → Monitoring and shadow runner** and restart the engine to reschedule. During a long scan, the scan itself services due polls between instruments. A blocking call can still delay a poll. The running engine applies its existing management policy to executable bid for BUY and ask for SELL. The poll refreshes expired completed frames for held instruments, rechecks the calendar and reuses fresh analyses. It drops cached signal votes when rebuilding the market context. A disconnected terminal, unavailable account, stale data or unverified intent cannot authorize a new order. Repeated quotes on one M5 candle cannot accumulate confirmations.

**Runner proposals are research only.** Positions shows what the adaptive runner would do against the actual broker bracket. Only the ordinary management decision reaches the executor. A shadow proposal never updates a confirmed extension count. The existing append-only intent history records the before and verified after prices. Added fields use the existing JSON assessment and state with defaults for older records. Recovered legacy trades may lack their original target or entry evidence.

The runner requires a profitable trade, healthy thesis, aligned higher timeframe, directional structure and consecutive closed M5 advances with efficient Heikin-Ashi bodies, MACD, RSI, ADX and directional confirmation. An opposing sweep or structural break can suspend expansion. Divergence here means an advancing close with both MACD histogram and RSI deteriorating. Exhaustion or a pullback alone does not confirm reversal. Confirmed exits and break-even retain priority.

- The approach window adds momentum and estimated travel during the poll and execution delay to the ATR setting. The default delay assumption is two seconds. There is no guarantee that an amendment can beat a broker fill.
- A buffered H1, H4 or D1 swing, liquidity level or zone comes first. If none qualifies, a projected increment uses ATR, capped volatility expansion and up to three recent directional close changes. The candidate can extend again on another confirmed bar without an R ceiling.
- From 1.5R peak by default, adaptive retention allows 0.35 times the square root of peak R in R units, subject to at least 1.6 ATR of room or broker clearance. The ATR alternative uses just that floor. Weakening reduces the volatility allowance by a quarter. An eligible confirmed swing can improve protection. An existing tighter stop stays in place. Strong continuation defers discretionary partial exits.
- Peak and current price R use the original stop distance. Capture divides current R by peak R. A stop estimate includes known negative swap in live shadow and modeled commission, adverse swap and exit slippage in replay. Actual gaps, fees, partial fills and changing tick values can change realized results.

## Matched historical comparison

**Performance → Compare Management Policies** copies each dynamic fill, including volume, risk, initial bracket and thesis, into independent adaptive, runner and ATR runner replays. Each variant uses the same history and cost settings. Longer holds can overlap. Drawdown combines their time-aligned equity changes without reapplying portfolio limits to hypothetical overlapping entries. Use this as an exit comparison only. The normal portfolio simulation and entry controls are unchanged.

Decisions use completed history and the next M5 open after checking opening gaps. Intrabar extremes cannot trigger amendments. Ambiguous bars hit the stop first. Extension success counts each simulated expansion whose final exit price beats its prior TP. Pullback stops use the last available momentum classification. Exceptional winners contribute their net realized R at 5R or above. Giveback compares gross peak price R to net realized R for trades with positive excursion. A premature exit means the prior bracket would have yielded more within 24 hours among resolved cases. Missing outcomes are excluded from that rate.

### Local diagnostic, December 2026

The cached EURUSD sample contained 634 M5 bars from December 9–11 UTC. Default replay without external context produced zero qualifying entries. As a separate mechanical check, both directions were injected at zero-based M5 rows 150 through 600 in steps of 90 with 0.10 lot, five pips of risk and a 2R target. The assumed five-digit contract used a USD 1 tick per lot, two-point minimum stop, prior spread and default replay costs. Across 12 hypothetical fills, the dynamic policy totaled −7.45R and both runners totaled −8.01R. One earlier stop accounted for the difference. No target was extended. These probes test execution behavior and provide no basis for promotion. Evaluate longer out-of-sample histories across instruments, regimes, costs and broker conditions before considering any live change.

## Setup-specific thesis comparison

New trend-following signals record the entry-time swing and the H1 or M30 timeframe that supplied it. A completed bar on that timeframe must close beyond the swing to invalidate the candidate thesis. New breakout/retest signals record the broken support or resistance. A closed M5 candle on the wrong side starts a reclaim test, and a second consecutive close on that side invalidates the candidate thesis. A reclaim or a gap between observations resets that sequence. The candidate uses closed observations after the fill, so an M5 momentum or reversal signal by itself cannot trigger a setup-specific exit.

**Settings → Trade Management → Compare setup-specific exits** controls the comparison and defaults to enabled. In DEMO and LIVE, the **Open position thesis and management** panel shows both policy actions and records changes in the position history. Broker actions continue to follow the current policy. The comparison requires a recorded entry level on the protective side of the actual fill.

The positions panel preserves historical setup evidence from the entry scan. The **BACKTEST** research view groups archived exit comparisons by instrument, strategy and action so operators can compare early exits with positions that would later have reached the original stop or target.

In replay, **Setup thesis exit comparison** reports the first closing disagreement per position or an executed tightening that led to a stop exit. It checks the original stop and target over the subsequent 24 hours using the same spread and fill conventions as replay. The reported difference compares holding for the observed bracket fill with exiting at the decision, on the remaining volume. A positive difference favors holding. An unresolved window or an ambiguous tightened-stop candle has no estimated difference. These are same-entry exit diagnostics. Full alternate-policy equity and drawdown require a separate paired simulation.

## Broker confirmation and recovery

The management executor routes every mutation through the centralized position risk gate and MT5 preflight. Before transmission it rechecks the exact broker position, account identity and trading authorization, refreshes the executable quote, and checks the emergency gate. Stop and target changes require a broker position read-back showing the requested prices. Reductions require position-specific closing deals linked by the broker deal ID or request tag and a broker volume read consistent with the reduction. Verified partial fills record the actual volume. A confirmed partial take counts as the planned partial even when the broker fills less than requested.

Each mutation has a durable intent keyed by trade, action and evaluation window. Pending and uncertain intents block additional requests for that position. Restart recovery reads broker state and deals and can resolve a lost acknowledgement without resending. When broker evidence remains incomplete, the intent stays uncertain and the panel shows it. Automatic expiry or operator override for unresolved intents is outside this implementation. Broker-held SL and TP continue to apply while the application is disconnected.


## Decision path

```mermaid
flowchart TD
  A[Read position and original thesis] --> B{Safe to mutate?}
  B -->|No| C[Observe or reconcile]
  B -->|Yes| D[Assess closed candles and structure]
  D --> E{Confirmed exit?}
  E -->|Yes| F[Request close]
  E -->|No| G[Evaluate protection and objectives]
  G --> H[Hold or select one management action]
  F --> I[Persist intent before sending]
  H -->|Change| I
  I --> J[Verify broker evidence]
```

For break-even, check a profitable trade for a structure break with a close at least one M5 ATR beyond entry or a buffered post-entry swing protecting entry. Spread, stop distance and freeze rules still apply. Entry price can leave a net loss after fees. For partial exits round down to the volume step and verify both the close size and the remainder meet minimum volume.

Support/resistance and supply/demand comparisons use two consecutive setup-timeframe closes beyond the recorded boundary. These zone rules remain shadow observations. Trend and breakout invalidation can also inform the dynamic loss-exit checks. Trace [thesis evidence](../fx_trading_platform/financial_engineering/setup_thesis.py), [management decisions](../fx_trading_platform/trade_monitoring/management.py) and [requests](../fx_trading_platform/trade_monitoring/management_execution.py) separately. See [performance definitions](backtesting.md) and [operator controls](risk-management.md#operator-controls).

[Documentation index](README.md)
