# Financial engineering in FX-Maestro

See the [December 2026 engineering review](ENGINEERING_REVIEW.md) for current execution controls, replay results and research limitations.

## Using the workstation

| Page | New section |
| --- | --- |
| **Intelligence** | Select an analyzed instrument to see the regime, bullish and bearish narratives, attributable macro observations, scenario levels, strategy cohort evidence, and the Director’s recommendation beside the SignalEngine decision. |
| **Performance** | Open **Quantitative research and execution quality** for research cohorts, walk-forward calibration, broker execution telemetry, and controlled optimization. Select the DEMO, LIVE, or BACKTEST research ledger. |
| **Positions** | **Open position thesis health** shows the last recorded state for bot-managed positions. |
| **Journal** | **Post-trade reviews** shows the original thesis, entry and exit evidence, realized net P&L and R, execution quality, and recorded management actions. |

## Decision and execution paths

The terminal schedules scans every 240 seconds. Market data, multi-timeframe technical analysis, news, economic calendars, fundamental context, currency strength, and Gold analysis continue to feed the original 19-strategy, 100-point SignalEngine. The original six strategies remain enabled by default. **Settings → Strategies** still controls the entire strategy catalog.

The Financial Engineer Intelligence Director takes the same inputs and the authoritative signal. Its Technical, Market Structure, Macro, Quantitative, Portfolio Risk, and Execution analysts collect supporting and conflicting evidence. It records its advisory recommendation separately, including cases where it prefers to wait despite an approved signal. The signal still follows the existing portfolio risk, duplicate-order, account-mode checks, broker preflight, MT5 execution, and emergency-stop paths. The Director has no order interface or external AI dependency.

The versioned regime classifier uses existing closed-candle structure, price action, ADX, and the ATR-to-baseline ratio. A directional CHoCH or breakout takes precedence over the volatility category. A range accompanied by a sweep and directional rejection or a matching supply/demand zone can be classified as accumulation or distribution. These two categories are price-action inferences. The original technical market-condition labels and strategy rules remain in use.

Directional scenarios require a structural trigger, an opposing invalidation level, a qualifying closed entry-timeframe candle, and calendar clearance. The objective is a measured extension of the structural range. The neutral scenario tracks the range and its midpoint when levels are available. Confidence describes agreement across evidence. Probability estimates come from the separate calibration method below.

## Data provenance and replay

News observations use the later of publication and fetch time. Calendar releases require the current stored revision to be available at the decision timestamp. Observations carry the source, category, availability time, actual and forecast when supplied, and a directional reading when the source or calendar supports one. Gold uses the existing dedicated USD, rates, yield, inflation, and safe-haven interpretation. Treasury and policy-expectations topics represent observed headlines and calendar releases. A dedicated time series for yield levels, yield changes, futures-implied policy probabilities, or geopolitical risk has not been added.

A replay uses only candles closed by each decision timestamp and modeled spread, slippage, commission, and swap. It can use the most recent archived macro snapshot once it has been recorded, for up to eight minutes after its analysis timestamp. Gold technical and session checks are recalculated on the replay inputs. Archived calendar windows are clipped to the known time of the stored revision. The mutable calendar table cannot recover older revisions that have already been overwritten. Missing archive coverage yields unavailable macro context. Caller-supplied historical providers must also honor point-in-time availability.

Intrabar stop and target outcomes become available for replay research at the bar close. Broker-confirmed ledger outcomes are eligible for live research after review records their availability. End-of-data forced exits remain in ordinary backtest results and are excluded from calibration cohorts.

## Research and approval

### Learning from completed trades

Each market scan refreshes setup evidence from broker-reconciled trades with a recorded entry regime, original risk and reviewed outcome. Setup ratings use reviewed trades from both DEMO and LIVE, while their fills, financial reporting and calibration remain separate. The learner matches the lead strategy, instrument and regime, measures net results in units of original risk, and weights UTC decision days equally. The latest 180 UTC dates are divided into three chronological 60-day windows. Each needs at least ten distinct decision days. A support or caution rating requires all three windows to show the same material direction and pass a dispersion check. Sparse, mixed or aging evidence loses its influence.

| Setup rating | Decision rule |
| --- | --- |
| **Collecting** | At least one window has fewer than ten eligible decision days. |
| **Caution** | All three window means are below −0.10R per decision day, and the combined dispersion check supports caution. |
| **Support** | All three window means are above +0.10R per decision day, and the combined dispersion check supports the result. |
| **Mixed** | All windows meet the sample requirement, and neither directional rating passes. |

Both DEMO and LIVE can defer otherwise approved entries when their score is below the normal approval threshold plus 2.5 points and comparable history shows caution. The added threshold is capped at 100. The original signal and reason for deferral are recorded, and the setting is available under **Settings → Strategies → Signal thresholds**. Existing entry criteria and broker controls continue to apply.

For example, with an approval threshold of 80 and the experience filter enabled, a caution-rated setup scoring 81 is deferred in either execution mode. A score of 82.5 meets the experience check and proceeds to the usual entry checks. Support does not lower the approval score or increase position size. The **Journal → Post-trade reviews** section shows the outcomes that feed this process. See [startup recovery](FX_TRADING_BOT_OPERATIONS_MANUAL.md#trades-that-close-while-fx-maestro-is-offline) for closures that occur while the bot is offline.

Score calibration runs automatically during scans once at least 120 reviewed observations are available and retries after 20 more observations. Models are versioned in SQLite. Automatic estimates require an accepted, in-range model fitted within the last 90 days. **Performance → Quantitative research and execution quality** lists learned setup ratings and calibration results. **Intelligence** shows evidence for the current approved signal, and **Positions** preserves evidence available at entry.

Replay archives retain the exit comparisons. The **BACKTEST** research view summarizes the latest archived replay per instrument, including how often the original target or stop was reached first after an exit disagreement. Management comparisons remain advisory. Observed returns describe trades the original policy selected and cannot estimate outcomes for unfilled setups or isolate the effect of a strategy that contributed to a consensus signal.

Historical edge reports combine realized net outcomes with the entry-time strategy, instrument, session, regime, and fundamental state. The cohort view includes expectancy, win rate, a Wilson interval, profit factor where losses exist, absolute drawdown on realized P&L, and nonannualized Sharpe and Sortino based on realized R when that coverage is complete. Cohorts reflect fills selected by the existing system and their transaction costs. The entry's lead strategy receives attribution. Sparse cohorts are displayed with their sample size, and the Director requires at least 30 comparable closed trades before treating lead-strategy expectancy as directional research evidence.

The latest completed dashboard replay is archived separately with its settings, time range, metrics, and eligible observations. The BACKTEST view uses one replay at a time so overlapping runs do not duplicate evidence.

Calibration fits a regularized logistic model on the ordinal signal score and predicts strictly positive net P&L. Four expanding chronological folds compare out-of-sample Brier error against each fold's training win rate. Outcomes still unknown at the training cutoff are purged. Acceptance requires improvement in at least three folds and a positive lower bound on a deterministic 95% daily-block bootstrap interval for pooled Brier improvement. The minimum dataset contains 120 distinct decision timestamps and both outcome classes. A failed model, an unsupported score, or a date before fitting suppresses probability output. The report is versioned in SQLite and has no effect on trading.

Controlled optimization compares a fixed candidate with the baseline across chronological 60/20/20 replay windows using identical price data and cost assumptions. Candidates are a 2.5-point increase in the standard score threshold or a two-bar lookback increase for one enabled opt-in strategy, within its allowed range. Each baseline and candidate window needs at least 20 trades. The candidate must improve expectancy, show positive net P&L, and stay at or below baseline drawdown in every window. Proposals record their tests and baseline configuration. Only explicit operator approval can apply a passing proposal, and approval fails if the original configuration changed. Approved settings are shared across DEMO and LIVE and remain subject to every existing live-execution control.

## Position thesis, execution costs, and review

- **HEALTHY** indicates the thesis level holds without detected adverse evidence. **DETERIORATING** indicates opposing structure, signal, or sufficiently strong fundamentals. **INVALIDATED** indicates the liquidation quote crossed the thesis level and remains recorded for that trade. Existing broker protection and reversal-confirmation policies determine actual exits.
- Broker preflight and send latency describe local elapsed time around the MT5 calls. New entry slippage measurements require a verified broker position. Older records may have used a broker-reported fill. Spread costs are estimates in account currency. Realized commission and swap come from broker reconciliation. MT5 slippage, modeled replay costs, and realized net P&L remain separate measurements.
- Reviews run when the bot reconciles closed positions, including on startup. Legacy trades can be reviewed with the evidence available in the existing ledger. An absent entry thesis or missing execution telemetry is reported as unavailable.

See the [implementation report](FINANCIAL_ENGINEERING_REPORT.md) and the [strategy and decision guide](STRATEGIES_AND_DECISIONS.md).
