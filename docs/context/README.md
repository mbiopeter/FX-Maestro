# Market context v2 · deployment and evidence report

20 December 2026 UTC · starting revision 60be1f3 · protocol 15cdf42

**Decision.** Keep the current production decisions, weights, sizing, stops, thesis management and authorization rules. Deploy one separate hypothetical selector to the DEMO observer. Neither positive directional expectancy nor improvement over the existing selectors has been established. There are no new broker executions attributable to this experiment.

## Question and comparison

The [previous opportunity study](../opportunity/README.md) measured negative average signed price movement in seven families. The small positive averages for compression and opening range covered only a fraction of friction. Those observations motivated the [prospective protocol](protocol.md). No previously inspected trade outcomes were used to tune v2 or labeled as new validation.

The three frozen portfolios still run through the original opportunity-v1 receiver and database. The new selector reads the same authenticated inputs in a separate archive. Its essential event definitions, initial bracket, expiry, adverse slippage, cost checks, sampled management, stop priority, currency occupancy and three-position limit come from v1. It can decline or prioritize an opportunity. It cannot submit an order, relax a broker check, issue a learning weight or modify any position. All code changes are confined to research, tests, the observer launcher and these documents.

## Market interpretation

The [context implementation](../../fx_trading_platform/backtesting/market_context.py) uses the completed M15 prefix of each snapshot. It rejects stale, discontinuous, future-dated or malformed windows. A strict local peak or trough requires two candles on each side. Its confirmation time is the close of the second right-hand candle. Only swings already known before the trigger candle may define its boundary. A close beyond an opposing protected swing in an established progression is a reversal hypothesis. A wick through that boundary followed by a close back inside is a possible sweep. No candle identifies the intentions of market participants.

|Reported behavior|Decision-time evidence|Consequence|
|---|---|---|
|Emerging|Fresh break or persistent displacement without an established progression|Consider directionally aligned continuation or acceptance|
|Established|Rising or falling pairs of confirmed highs and lows, intact protected swing and aligned progress, or a fresh break along that progression|Consider continuation|
|Correction|Intact progression, pullback against it over three changes, retracement no deeper than two thirds|Consider return toward the prior extreme|
|Exhausted|At least two normal ranges of directional progress followed by a failed new extreme|Abstain even when trend indicators remain aligned|
|Structural reversal|Close across a previously confirmed opposing boundary|Require an aligned break or MA reclaim|
|Equilibrium|No directional swing progression, repeated crossings of the prior mean and a close inside the envelope|Require deviation into the outer quarter before attempting a fade|
|Compression|Four-bar average range below 60% of the prior 16-bar mean and a contracting envelope|Wait for release unless a qualifying break already occurred|
|Expansion|Recent average range above 150% of the prior reference|Record separately from direction, never award an extra vote|
|Inactive|Typical recent range no larger than twice spread or zero prior movement|Abstain|
|Unresolved|No supported mechanism or insufficient structure|Abstain|

Volatility is an independent label. The primary phase has explicit precedence, so a fresh break can coexist with expansion. Range-to-spread inactivity is instrument-relative and cannot distinguish a closed market from a temporary liquidity shortage on its own. The layer records swing progression, signed displacement divided by total path length, fraction of aligned changes, age since the adverse pivot, leg size, correction depth, range crossings and volatility change. A fallback lookback when pivots are absent is an approximation. It cannot establish a confirmed reversal.

## Strategy routing and entry thesis

|Available family|Required interpretation|What should happen next|
|---|---|---|
|Donchian|Channel acceptance or structural reversal|Price holds the boundary and extends|
|Volatility compression|Release through the contracted channel|Expansion holds outside the previous range|
|Opening range|Session boundary acceptance or reversal|Price defends the broken session edge|
|Momentum pullback|Correction within intact directional structure|The adverse swing holds and the prior extreme is revisited|
|Moving average|Reclaim consistent with continuation, correction or reversal|Price progresses from the reclaimed structure|
|Time series|Emerging or established directional persistence|The leg extends without losing its origin|
|Currency strength|Aligned cross-sectional direction and a supported continuation|Relative leadership and directional progress persist|
|Bollinger|Deviation and re-entry in an equilibrium range|Return toward the original mean|
|RSI|Recovery near a range edge in equilibrium|Return toward the original mean|

Only an eligible event from an existing family can enter the comparison. The selector assigns a mechanism before accepting the setup. If several proposals express one side and mechanism on the same symbol and bar, the fixed representatives are opening range for acceptance, Donchian for reversal, pullback for correction and Bollinger for deviation when eligible. Otherwise the larger structural room relative to friction takes priority, then lexical order. Continuations use the latter two rules. These are deterministic tie-breakers without evidence of superiority. Shared proposals are recorded as such. Different mechanisms may survive screening but remain subject to exposure limits. Simultaneous choices can change which trade occupies a slot, so the comparison includes selection and allocation effects.

A stored thesis contains the source event, observed context, mechanism, expected follow-through, structural invalidation, original stop and objective, nearest confirmed obstacle, available room, fraction remaining, projected costs, bracket and rejection. On the next distinct quote the selector rebuilds the thesis against the frozen setup. It cannot move the obstacle farther away to salvage a late entry. It rejects a lost boundary, unsupported mechanism, less than half the original usable room or less than four times modeled cost before the obstacle. Shared execution checks still apply. The obstacle limits the admission test only. The original exit remains frozen to isolate selection. Available distance is a price ceiling, never a predicted average return.

The feed's macro sign is interpreted relative to the proposed side. Support, contradiction and neutrality are distinct. A missing or quality-filtered sign remains unavailable. Blackout or an uninterpretable supplied sign can flag uncertainty. A blackout still vetoes an entry. Macro support earns no extra vote. No new macro source, freshness inference, revision history or imputed neutral observation was introduced. The feed cannot distinguish all causes of missing coverage. The trading worker continues to enforce its original guards before a signal enters its execution path.

## Observation and recovery

The [observer](../../fx_trading_platform/backtesting/context_observer.py) calls the original receiver first. A bounded queue then passes authenticated DEMO payloads to a separate SQLite writer. No terminal calls, broker credentials, account ledger or production order functions are required. The listener binds only to loopback. An independent archive thread retries storage failures. The queue holds at most 256 items. It cannot block the original portfolio logic when full. Overflow counts are recorded with the next queued item. Abrupt shutdown can lose buffered observations. An unreachable sender or lost UDP packet cannot be identified individually without sequence numbers.

The private archive contains compressed payloads, receipt and quote times, bid, ask, validation status, per-symbol interval, market context, trial keys and decision transitions. Missing context, overlaps, rejections and subsequent prices are retained. Closed trials record observed excursions, exit, giveback and costs. A later objective touch within four hours of a stop is tracked separately without reversing a realized loss. The same pattern after a rejection is a missed objective proxy. Neither proves that an executable alternative would have won. Gaps over 300 seconds invalidate ongoing sampled outcomes. The report also exposes time since last contact for silent symbols, observer starts, 30-second heartbeats and heartbeat interruptions over 60 seconds. Detection of a symbol-specific gap requires another packet or an age check. Closed-market silence must be distinguished from a stopped observer.

**Sampling is a material limitation.** In the local log from 11–20 December, 525 of 1,428 positive same-day intervals between adjacent scans each analyzing at least two instruments exceeded 300 seconds. The median was 260 seconds. These are completion times across earlier runs, not per-symbol arrival rates. With a nominal 300-second schedule, reliable M5 sequencing, intrabar sweeps and exact protective fills cannot be assumed. Instrument screening may further reduce coverage. Keep the conservative gap rule and inspect actual per-symbol sampling before interpreting outcomes. No additional polling load was placed on MT5.

The user service is enabled and was restarted twice. The new heartbeat and loopback listener were verified. The original v1 SQLite checksum and trading worker PID remained unchanged. User lingering remains off, so uninterrupted observation before login or after logout is unverified. The system trading worker remains active and enabled independently. An isolated ephemeral-port test with its own key and disposable files verified socket delivery, database integrity and recovery across two processes. No synthetic packet was sent to the installed receiver.

## Reproduction and interpretation

Run from the checkout. The report opens only the private research databases in read-only mode. The optional replay reconstructs released transitions in memory. Reserve sufficient memory for long histories.

```bash
systemctl --user is-active fx-maestro-shadow
python3 -m fx_trading_platform.backtesting.context_report "$HOME/.local/state/fx-maestro-shadow" --verify
```

Keep the observer key and raw evidence private. The original launcher remains available through the earlier service definition. The [comparison code](../../fx_trading_platform/backtesting/context_report.py) never exports estimates to the trading worker. The report holds back weeks 17–24 until all eight finish. This is a reporting boundary, not cryptographic sealing. Do not inspect the private future evaluation rows for tuning.

* Per arm and family report opportunity counts, overlaps, veto states, sampled exits, realized R, profit factor, peak-to-trough drawdown, time exposed on closed trades, entry delay, MFE, MAE, stress and calibration. Cost in R is the original round-trip price friction divided by original modeled risk. Adding it back to sampled net R estimates gross signed movement using identical exit timing. There is no historical fill guarantee, swap model or unobserved intrabar path.
* Match essential and context by family, symbol, event and detection time. Report unmatched counts. Exclude weeks containing unresolved, pending or unmatched opportunities from the paired comparison. Treat resolved abstentions as zero. Average gross differences per opportunity within weeks and sum family net contributions within weeks. The report provides approximate simultaneous normal intervals across 18 contrasts after 30 usable weeks. Shared exposure and serial dependence remain limitations.
* Descriptive learning groups phase, progression, volatility, sweep, age, retracement, entry location, macro and cost burden. Weekly dispersion, observed stops, subsequent target touches and excursions are reported. Expectancy estimation requires 100 distinct prior decision dates and 30 weeks within the cell. Train only on outcomes settled before the evaluation week. Apply a 26-week half-life, 100 observations of shrinkage toward prior family performance and a maximum adjustment of 0.05R. Positive absolute-error improvement is descriptive. Sparse cells remain uncalibrated.
* The [frozen criteria](protocol.md) require a separate independent review and positive stressed evidence. No output constitutes automatic promotion. The first 24 weeks alone cannot meet the 30-week minimum.

## Status at deployment

All nine families and all four arms have **zero released weeks**. Candidate counts, trades and matched comparisons from genuine new validation are unavailable. The replay of the installed archive initially contained zero packets. Synthetic fixture outcomes are excluded. The full suite passed 372 tests with one skip. Tests include swing confirmation, sweep versus reversal, phase separation, repricing, shared evidence, missing macro, post-stop tracking, deterministic packet replay, sealed periods, backpressure and exact equivalence of frozen database contents.

MT5 and the ledger matched on CHFSGDz SELL ticket, volume, side, SL 1.50639 and TP 1.46285 with original protection preserved. One open position, zero pending orders and the active reset hold were confirmed. The existing entry intent was recovered. No new order was placed. Settlement, renewed verified encrypted backup, historical reset, clean learning initialization and DEMO resumption remain conditional on normal closure and broker reconciliation. No accounting, portfolio limits, recovery settings, operational management or LIVE authorization changed.
