# Opportunity quality and forward evaluation · 20 December 2026

**Decision** — retain the nine native rules, legacy authorization thresholds, risk policy and thesis management. Keep both alternative policies isolated. There is no forward evidence of improvement yet. The [protocol](protocol.md) was committed at 2588703 before observing outcomes. This work follows the [five-year study](../ablation/README.md).

## Is direction or friction the problem?

We reused the 425,151 historical events and 394,698 priced counterfactuals. After the execution proxy and quote quarantine, 317,969 observations remained. For each fixed exit, reconstruct signed movement of the exit-side quote since entry, adding back the observed opening spread, commission and applicable slippage in original net risk units. This is an accounting decomposition conditional on the same stop, target and exit sequence. A different price path under zero costs cannot be inferred. Exit-side quote movement includes spread variation.

The first three numerical columns use all remaining observations. The rest reserve both currencies for the full four-hour horizon, oldest signal first with symbol tie-breaks, independently within each strategy and threshold. This conservative overlap sensitivity retains 47,288 observations at no additional floor. It overstates occupancy after early exits. The reserved pools cannot be summed into one tradable portfolio. The zero floor still requires a technically aligned bracket, positive spread, modeled size, margin, volatility-relative costs and reward covering four times friction.

|Family|Move R|Cost R|Net R|Reserved N|Win %|PF|Reserved R|At 1.5R|At 2R|Stress R at zero floor|
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|Compression|.010|.072|−.062|2,778|43.0|.832|−.063|−.063|−.063|−.099|
|Currency|−.004|.138|−.142|3,948|36.4|.732|−.141|−.143|−.124|−.200|
|Donchian|−.014|.103|−.118|6,400|37.5|.765|−.121|−.121|−.121|−.175|
|Pullback|−.006|.088|−.095|6,717|48.7|.776|−.084|−.442¹|—|−.131|
|MA|−.006|.122|−.128|6,721|36.8|.721|−.143|−.143|−.141|−.199|
|Bollinger|−.015|.189|−.203|5,578|35.0|.629|−.233|−.310|−.305|−.306|
|Opening range|.015|.209|−.195|3,191|36.5|.700|−.190|−.206|−.221|−.267|
|RSI|−.012|.143|−.155|4,715|39.8|.669|−.186|−.222|−.249|−.247|
|Time series|−.015|.119|−.134|7,240|36.9|.718|−.144|−.144|−.139|−.199|

¹ Only two reserved pullbacks survived 1.5R. The earlier all-filter intersection had zero. [Planned payoff bands](payoffs.csv) include average win, average loss and target rate. [Floor experiments](floors.csv) include all four floors, stressed counts and both exposure assumptions. Stress uses the prior 1.5× scenario and its own risk denominator. No nonempty reserved cell was profitable. Lower floors admitted more equilibrium trades without establishing an edge. Higher floors sometimes selected more distant targets with poor hit rates. Even the strongest mean movement, opening range, covered about 7% of average modeled friction. This evidence supports investigating selection before extending holding periods or changing stops.

## Three stages

1. **Opportunity.** The [family definitions](protocol.md) specify the minimum completed-bar event, structural boundary and objective. Classify a positive prior signed 20-bar move with recent retracement as correction, continued movement as continuation and an opposing prior move as emerging. A three-bar directional run exceeding two average ranges takes precedence as possible exhaustion. Log expansion, regime and available macro direction separately. The range and rank labels are hypotheses. Neither a liquidity sweep nor the permanence of equilibrium can be established from a candle.
2. **Entry.** Persist identified events and their original levels. Wait for a distinct later quote, optionally for boundary acceptance, correction or equilibrium progress. Recompute executable room and distance to invalidation. Reject failed acceptance, contrary macro, rank loss or excessive displacement under the location policy. Track missed objectives and adverse moves separately from executed outcomes. Expiry, invalidation, cost rejection and overlap never reopen the same key. Adjacent bars can still produce distinct events. Currency occupancy prevents concurrent exposure to them.
3. **Feasibility.** Research simulates contract grid, allowed side, lot step, maximum and minimum volume, stop and freeze distance, costs and sampled exit-side gaps. The actual engine retains broker validation, free-margin checks, execution intents, risk locks, existing account limits, macro coverage and reset hold. Shadow size is a fixed research budget. It has no authority to authorize an order.

For breakouts, a close beyond all prior 12 or 20 bars logically implies a break of the preceding extreme and a same-sign three-bar change. All 57,814 priced compression and Donchian cases passed both checks automatically. The earlier matched opening subset had 60.5% of target room remaining after waiting. Selection of successful confirmations makes that statistic unsuitable for a causal estimate. The location policy tests the trade-off prospectively.

All 460 complete historical DEMO setups had the same entry score. Context-v1 removes constant entry and strategy conviction credits from displayed confidence, drops structure and regime credits for the three breakout classes, and drops the currency strategy's own currency credit. It divides remaining weighted evidence by available weight capacity. These exclusions are conservative hypotheses about overlap. The previous corrected contrasts supported execution economics and some family-specific momentum associations, but they did not establish independent predictive value for each retained component. A missing fundamental input remains explicitly marked and earns no points. The stored confidence is heuristic, with probability absent. The existing 100-point score still drives authorization and ranking for compatibility. Never pool the two versions as calibrated probabilities.

Targets and structural stops are frozen for the sampled comparison. Successful trends should progress with intact swing structure, breaks should hold the reclaimed edge and fades should approach the frozen equilibrium. The actual position manager continues to apply its existing strategy-specific thesis, protection and extension logic. No sampled result authorizes an increase in monetary risk. No new 5R–10R, financing or dynamic-extension conclusion follows from four-hour sampled exits.

## Data integrity and reproduction

All 17 [exceptions](exceptions.csv) have the same explanation at the OHLC level. Prepending the previous bar close on each mismatching side reproduces its open, high, low and close exactly, including Sunday's reopening. This explains the numbers without establishing vendor intent. A carried price is unsafe as an executable opening quote. The new audit excludes any EURUSD path containing these intervals, including the entry. Original files and prior reports remain unchanged. Feature histories outside these paths and other months have no comprehensive tick verification. No provider requests were required.

Run from the checkout using the same Python research environment as the original study.

```bash
saved=../FX-Maestro-Ablation-20261220
ticks=../FX-Research-Lab/data/raw/ticks/eurusd-tick-2024-01-01-2024-02-01.csv
out=$(mktemp -d)
nice -n 15 python -m fx_trading_platform.backtesting.tick_parity "$ticks" "$saved/cache" EURUSD --exceptions "$out/exceptions.csv"
nice -n 15 python -m fx_trading_platform.backtesting.opportunity_audit "$saved" "$out"
```

## Phase diagnostic

The [phase table](phases.csv) applies the frozen label to the same 47,288 reserved, zero-floor observations before inspecting their outcomes. It uses only the last completed M15 bars, including for M5 opening-range decisions. Seventeen events lacked continuous context. The labels describe signed price paths, without proving an actual regime transition.

* Donchian emerging events averaged −.051R across 655 cases versus −.143R across 4,567 continuations. Their signed movement was +.057R and −.036R respectively. Even the first group failed to cover .108R friction.
* Time-series momentum's 650 nominally exhausted events averaged −.031R versus −.141R for 2,860 continuations. Rejecting every strong impulse could discard the better subset. The forward location veto remains an experiment.
* Bollinger corrections averaged −.002R across 63 cases after +.215R movement and .217R costs. Most other fade events were labeled emerging because the prior trend opposed the fade. This label cannot reliably distinguish a range from a young reversal. Positive RSI phase cells contained at most 17 observations each. No roll-out follows from these retrospective comparisons.

## Forward operation

The worker emits only DEMO decision snapshots when the boot launcher sets its stop-file environment and a private 32-byte key is present. The key is excluded from Git. Signed datagrams use a nonblocking sender on loopback port 37942. No incoming command path, retry queue or broker history fetch is used. The independent user service uses Python's standard library, a private SQLite file, a memory limit and a CPU quota. Its only inputs are authenticated snapshots. Production and hypothetical deals have separate storage. Disabling the observer cannot block an order or a protection update.

The system worker is enabled at boot. The observer is enabled with the user service manager. Login lingering is off, so collection is not guaranteed before login or after logout. The observer starts counting eligible quotes on 21 December 2026 UTC. The worker first screens instruments for coverage, liquidity and activity. As a result these are conditional samples of symbols reaching signal evaluation. No additional scans or MT5 subscriptions were added. A nominal 300-second scan cycle plus processing time may exceed the gap limit. Loss of a datagram, stale price or process interruption can censor an opportunity. No interpolation or price backfill is allowed. A later observation detects a gap. Pending records on a completely silent feed must not be interpreted as exits.

Inspect the running units and generate a private read-only summary with these commands.

```bash
systemctl is-active fx-maestro
systemctl --user is-active fx-maestro-shadow
python3 -m fx_trading_platform.backtesting.forward_report "$HOME/.local/state/fx-maestro-shadow/opportunity-v1.sqlite"
```

For a separate installation, generate the key once in the checkout under the service identity with an owner-only umask, using exclusive creation. The unit assumes the checkout at ~/FX-Maestro. Enable it with the absolute path to packaging/linux/fx-maestro-shadow.service using systemctl --user enable --now. An intentional key rotation requires coordinated restarts. Never copy the key or operational database into a report.

### Interpretation and learning

The reference is a sampled native signal after signal authorization, before account execution. Essential and location portfolios use the same paired event keys. Each portfolio allows three concurrent hypothetical exposures and at most one per currency. Terminal states include economic veto, failed structure, lost rank, expiry and unresolved gap. Closed outcomes use the original cost-inclusive denominator, executable exit side, adverse stop gaps, capped target and time exit. The stress field deducts half the entry friction again without replaying different intrabar paths. Shadow reports track observed excursions, giveback, abstention, missed objectives, elapsed entry seconds, conditional outcomes and overlapping exposure. Costs and invalidation distance in the private report are price units and should be compared within an instrument. No simulated margin guarantee, swap, partial-exit or financed extension performance is implied.

Only finished UTC decision weeks enter the summary. Weeks 17–24 stay withheld from the standard report until all eight finish. The private ledger itself is not a cryptographic seal. The frozen protocol forbids inspecting withheld records or using them to tune a candidate. Completed positions are grouped by policy, strategy, phase, regime and macro state. Missing coverage remains distinct from neutral. Prior resolved observations train a phase-level net-positive frequency estimate with 26-week half-life, 100 observations of shrinkage toward the previous unconditional rate and a five-percentage-point bound. Both training groups require 100 exits over 30 weeks. The Brier change measures subsequent improvement versus that base rate. These are research estimates only, without weight updates, automatic promotion or a path to change risk.

The report compares shared, resolved decision weeks, excluding weeks with open, developing or unresolved events. It reports equal-week net R differences and approximate simultaneous normal intervals after 30 common weeks using a Bonferroni family of 18 comparisons. Coverage differences and serial dependence can bias these estimates. A week without a common observation is not scored as zero. An empty report is not evidence for abstention. Require independent follow-up and audit the gap rate before making any selection decision.

## Deployment and verification

The full suite passed 360 tests with one skip. It includes closed-bar causality, directional symmetry, gap losses, occupancy, stale and unauthorized packet rejection, restart persistence, phase classification, calibration limits and sealed-window checks. The operational SQLite quick check returned ok. All 21 pre-existing working-tree edits remained unstaged.

The system worker booted revision 7dfcea1+local after an orderly service stop. A second clean stop at 11:43:17 UTC was observed independently of the requested restart. Its cause was not established. The same revision booted again and reported RUNNING in DEMO at 11:44:22 UTC with 80 mapped instruments. Subsequent commits concern offline analysis, tests and documentation. The broker and private ledger matched on ticket, side, size, stop and target with original stop preserved. The 11:49:22 UTC account snapshot confirmed one open DEMO position. The scan recorded zero actionable signals and zero orders.

CHFSGDz SELL remained protected at SL 1.50639 and TP 1.46285 with no pending orders. The preparation hold remained true, with one recovered entry intent and no management intents. Natural closure, settlement, renewed encrypted backup, reset, fresh learning initialization and resumption remain outstanding. No settlement, protective modification, synthetic broker execution or new forward trade was generated to test the lifecycle. All three forward arms have zero released weeks at this report date. Their expectancy, drawdown, uncertainty and calibration are unknown.
