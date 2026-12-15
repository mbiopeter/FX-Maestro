# Quantitative learning

```mermaid
flowchart TD
  A[Broker history and entry evidence] --> B[Reviewed net outcomes]
  B --> C[Account and policy matched experience]
  C --> D[Possible marginal deferral]
  B --> E[Separate DEMO and LIVE cohorts]
  E --> H[Chronological validation by ledger]
  H --> I[Display eligible estimates or withhold]
  L[Deferred or missed signals] --> M[Separate shadow observations]
```

## Reading a trade review

**Journal → Post-trade reviews** links the outcome to the recorded signal, immutable position thesis, entry analysis, confirmed executions and time-stamped management decisions. Review version 2 adds observations about the entry, stop, thesis, management and exit. It uses net P&L including recorded commission and swap. Original price risk and original account-currency risk remain separate. New broker closures preserve the individual reconciled fills and their charges in the same transaction as the close. Unknown evidence stays unavailable.

A profitable exit can retain less than half of an observed 2R or greater excursion. This raises a review question. It does not prove the peak could have been captured. A confirmed loss with a verified fill and no detected process issue can be consistent with market uncertainty. Review categories are descriptive and do not alter order permissions.

**Intelligence → Historical learning and calibration** groups observations by policy, strategy and entry regime. Management attribution counts a trade once per confirmed action even when a stop moved repeatedly. These groups overlap and reflect selection effects. A runner eligibility observation describes the shadow policy. Bands at 3R, 5R, 8R and 10R distinguish the largest sampled move from the net realized result. Compare the entry structure, volatility, momentum, Heikin-Ashi bodies, fundamentals and higher timeframe with the broader cohorts before attributing a cause.

**Intelligence** and **Positions** show the evidence available at entry. The additional historical lookup searches up to 365 days within the same strategy and regime. It starts with instrument, direction, session and momentum, then falls back to instrument and finally all instruments. The first group with at least 30 UTC decision days is used. Sparse results carry their counts. A 60-day half-life weights daily mean R. Drift requires ten recent and ten older dates, at least 30 total, and a change exceeding both 0.2R and twice the estimated standard error of the difference. An observation set with no recent date is stale. This diagnostic and its broader matches are advisory.

## Learning from completed trades

Each market scan refreshes setup evidence from broker-reconciled trades with a recorded entry regime, original risk and reviewed outcome. The engine uses the bound broker account, execution ledger and entry policy fingerprint. DEMO and LIVE never vote in each other’s setup ratings. Historical reviews without these keys remain visible for audit. For an offline replication study, `compare_account_evidence` takes two explicit repository and account pairs, one ledger, a policy, a strategy, a symbol, a regime and a preselected cutoff. The source outcomes must be known before the cutoff. The second account contributes later decisions only. Both daily R intervals must independently clear the same +0.10R or −0.10R boundary to flag replication. This function returns a research summary and never pools observations or changes execution. Keep the target period untouched until the study is specified. The learner matches the lead strategy, instrument and regime, measures net results in units of original risk, and weights UTC decision days equally. The latest 180 UTC dates are divided into three chronological 60-day windows. Each needs at least ten distinct decision days. A support or caution rating requires all three windows to show the same material direction and pass a dispersion check. Sparse, mixed or aging evidence loses its influence.

| Setup rating | Decision rule |
| --- | --- |
| **Collecting** | At least one window has fewer than ten eligible decision days. |
| **Caution** | All three window means are below −0.10R per decision day, and the combined dispersion check supports caution. |
| **Support** | All three window means are above +0.10R per decision day, and the combined dispersion check supports the result. |
| **Mixed** | All windows meet the sample requirement, and neither directional rating passes. |

Both DEMO and LIVE can defer otherwise approved entries when their score is below the normal approval threshold plus 2.5 points and comparable history shows caution. The added threshold is capped at 100. The original signal and reason for deferral are recorded, and the setting is available under **Settings → Strategies → Signal thresholds**. Existing entry criteria and broker controls continue to apply.

For example, with an approval threshold of 80 and the experience filter enabled, a caution-rated setup scoring 81 is deferred in either execution mode. A score of 82.5 meets the experience check and proceeds to the usual entry checks. Support does not lower the approval score or increase position size. The **Journal → Post-trade reviews** section shows the outcomes that feed this process. See [startup recovery](order-execution.md#restart-recovery) for closures that occur while the bot is offline.

Scans schedule score calibration on the reporting worker once at least 120 reviewed observations are available and retries after 20 more observations. Models are versioned in SQLite. Automatic estimates require an accepted, in-range model fitted within the last 90 days. **Intelligence → Historical learning and calibration** lists learned setup ratings and calibration results. **Intelligence** shows evidence for the current approved signal, and **Positions** preserves evidence available at entry.


Historical edge reports combine realized net outcomes with the entry-time strategy, instrument, session, regime, and fundamental state. The cohort view includes expectancy, win rate, a Wilson interval, profit factor where losses exist, absolute drawdown on realized P&L, and nonannualized Sharpe and Sortino based on realized R when that coverage is complete. Cohorts reflect fills selected by the existing system and their transaction costs. The entry's lead strategy receives attribution. Sparse cohorts are displayed with their sample size, and the Director requires at least 30 comparable closed trades before treating lead-strategy expectancy as directional research evidence.


The [experience check](../fx_trading_platform/financial_engineering/experience.py) uses a dispersion margin of twice the sample standard deviation divided by the square root of the number of daily observations. Check sample coverage alongside the mean. The ledger-specific caution switch retains its historical `demo_experience_filter` name. For research, examine volatility, spread relative to risk and recorded management policy as well as broad strategy cohorts. The same trades can appear in several groupings.

## Probability acceptance

Calibration fits a regularized logistic model on the ordinal signal score and predicts strictly positive net P&L. Four expanding chronological folds compare out-of-sample Brier error against each fold's training win rate. Outcomes still unknown at the training cutoff are purged. Acceptance requires improvement in at least three folds and a positive lower bound on a deterministic 95% daily-block bootstrap interval for pooled Brier improvement. The minimum dataset contains 120 distinct decision timestamps and both outcome classes. A failed model, an unsupported score, or a date before fitting suppresses probability output. The report is versioned in SQLite and has no effect on trading.

In [quantitative.py](../fx_trading_platform/financial_engineering/quantitative.py), let `x = (score − 50) / 25`. The fitted probability is `1 / (1 + exp(−(intercept + slope × x)))`. The dataset needs at least 20 of each outcome. The time boundaries are 40%, 55%, 70%, 85% and 100%. Each training set needs ten of each class and each test segment at least 15 observations. Compare mean squared probability error `mean((p − outcome)²)` against the training prevalence. Bootstrap daily improvements 1,000 times over at least five UTC days. The lower bound must exceed 0.000001 and predictions must vary. Do not substitute the raw score when probability is missing.

## Shadow observations

[Shadow tracking](../fx_trading_platform/financial_engineering/shadow.py) separates the mode, symbol-hour, lead strategy and direction. A later decision can confirm a waiting setup. Rejected probes and confirmed setups need a subsequent executable quote within the quarter-ATR tolerance and sufficient remaining reward. Level violations can invalidate before entry and the entry window expires after one hour. The sampled exit horizon is 24 hours from detection. Gross R omits commission, swap and slippage. Sampling can miss intrabar extremes. Keep actual executions distinct and exclude these hypothetical observations from broker calibration.

### Post-exit observation

Set **Settings → Trade Management → Monitoring and shadow runner → Post-exit observation hours** between 1 and 168 hours. The default is 24 hours. The review freezes a deadline relative to broker closure. For an exit inside the original bracket, subsequent scan quotes sample the original stop and target from that point forward. Longs use bid and shorts use ask. Target gaps pay the target and stop gaps use the observed adverse quote. Duplicate timestamps are ignored. An expired watch without an observed touch is unresolved. No missing path is interpolated.

The sampled hold difference is a directional price difference divided by original stop distance for the final tranche. It excludes incremental fees, financing and slippage. The earlier exit comparison uses the first recorded discretionary exit proposal with a quote. Neither alternative changes actual P&L or model training. Rejected, waiting and deferred setups use the separate shadow ledger and retain their decision reasons.

## Persistence and recovery

The review, outcome availability and post-exit watch are recorded transactionally. Review recovery fills missing experience fields using recorded evidence and preserves earlier reviews. Watch progress and skipped signal reasons survive restart. The application processes review backlogs in batches of 50. See [Performance analytics](performance.md) for measures based on executed trades and observed signal direction.

[Documentation index](README.md)

## Strategy replacement reset

Run the reset explicitly against a stopped application and an already signed-in, matching MT5 account:

```bash
python -m fx_trading_platform.database.learning_reset /private/path/strategy-reset-recovery.db
```

The command uses a private complete SQLite recovery copy and checks schema version, integrity, foreign keys and row counts. The complete recovery copy includes private settings. Continue using Settings → Backup for passphrase-protected, portable exports that follow the platform's existing credential privacy rules. Keep complete recovery copies in private storage outside version control.

The reset requires a verified empty broker portfolio and order book, empty active ledger and completed reconciliation. It deletes completed trade and signal history and derived learning in one transaction. Account guard, previous consecutive-loss count, equity snapshots, operational logs, risk events, stored connections and preferences survive. A database marker prevents a second reset and excludes observations and legacy history imports predating the transition.

Reviewed outcomes add setup timeframe, regime, instrument, session and side to the strategy cohort. The report includes sample size, net expectancy, win rate, realised drawdown, realised R, average requested R:R and recorded commission and swap. Execution and position reviews retain slippage observations. The exact cohort starts neutral and influences ranking only when at least 30 independent decision dates support a signed expectancy interval. The existing broader experience diagnostic remains visible separately.
