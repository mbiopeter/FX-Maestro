# Strategy selection research report

## Decision and scope

**Insufficient evidence for promotion.** DEMO and LIVE retain the baseline scoring, D1 direction, enabled strategies, thresholds, entry requirements, risk controls, management and order path. The only execution-path simplification removes dead vote arithmetic. D1 filtering already made opposing votes and the BUY tie-break unreachable. A neutral D1 still yields WAIT. There is no new execution switch, database migration, broker write, model dependency or automatic promotion.

[Replay selection](../fx_trading_platform/backtesting/selection.py) is installed only for explicit historical simulations. The signal engine rejects that selector in either execution mode. The historical runner keeps the original safety, structural bracket, minimum R:R, Gold restrictions, spread, blackout, sizing and fill checks. No strategy, instrument period, UTC trading window or indicator was added or retuned.

## What the review found

- The [19 strategies](trading-strategies.md#replay-families) include several ways to describe the same event. A Donchian break, session break and NR7 release can all describe one candle. Support/resistance, SMC, reversal and zone reactions can share a level. Confidence formulas already include some higher-frame alignment, momentum or structural evidence.
- The baseline adds agreement, structure, momentum and higher-frame points independently. Currency strength blends pair trend, RSI and fundamental bias. News quality and fundamental outlook share inputs. Missing fundamentals still earn 5.5 baseline points across two components. These features are useful context but their scores cannot be interpreted as independent probabilities.
- D1 controls eligibility even when the blended D1/H4 bias differs. H1/M30/M15 primary bias and M5/M1 entry bias answer different questions. H1 change of character requires the pre-break trend to be opposite or ranging. Requiring the H1 swing label to have already changed would prevent that signal.
- The regime engine can fall back to ranging when directional evidence is weak. Some strategies already have regime gates and the Director has family advice. Neither removes correlated confirmations from the baseline signal score.
- Existing quantitative observations, calibration, experience filters and shadow tables have distinct purposes. Reusing a broker win rate, a simulated outcome or a score calibration across these boundaries could contaminate decisions.

## Replay candidates

**Aligned** retains D1. **Intraday** additionally admits a setup opposing directional D1 only after an H1 change of character, aligned H4, M30 and M15 swings, no contrary change on those frames, and directional MACD histogram with ADX at least 22 on H1, M30 and M15. It requires a disjoint supporting setup or aligned fundamental coverage with quality at least 0.60 and absolute bias at least 0.35. Opposite D1 forces the existing countertrend checks and higher score threshold. Neutral D1 remains ineligible.

The regime filter uses the existing H1 classifier. Trends permit trend, level, oscillator and breakout setups. Breakouts and expansions permit trend and breakout setups. Ranges, accumulation, distribution and reversals permit level, turn and oscillator setups. Compression, consolidation, abnormal volatility, missing regimes, conflicting H1 directional events and opposing primary bias block selection. A fallback range needs ranging swing structure. Expansion needs agreement with the H1 swing direction.

Each lead starts with strategy confidence plus any supported cohort adjustment. One other setup with quality at least 0.65 can add 6% of its quality only across families with disjoint trigger tags. Same-family duplicates add nothing. A winning quality under 0.60 or opposing sides within 0.05 yields WAIT. Directional eligibility usually removes one side before ranking. Trigger tags conservatively combine possible paths. They approximate evidence overlap and do not establish empirical independence. Shared price history and embedded strategy confidence can still correlate.

The heuristic score budgets 55 points for bounded setup quality, 20 for lower-frame confirmation, 10 for existing bracket quality and 15 for aligned absolute fundamental bias times news quality. Absent or opposing macro evidence adds zero. Currency strength stays visible as context without adding points. Momentum and structure gate eligibility. Score divided by 100 remains heuristic confidence. A different score distribution may make unchanged 75/85 thresholds highly selective.

The original M5 pullback, fresh closed reclaim and current bid hold remain mandatory. Replay checks directional body efficiency (default 50%), candle range up to 1.8 ATR, ATR ratio 0.6–1.8, aligned MACD, no contrary sweep, distance up to 0.8 ATR past reclaim, quote drift from −0.15 to +0.35 directional ATR and spread up to 10% of stop distance. Breakout quotes must hold beyond the reported level within one H1 ATR. The retest variant also uses the existing better-price retest and bracket repricing. These are hypotheses. A held level cannot guarantee continuation.

## Historical evidence

[Attribution](../fx_trading_platform/financial_engineering/setup_history.py) separates account, mode, policy and management. Within each partition it matches symbol, lead, side, session, regime, volatility, entry type, fundamental outlook and spread band relative to the proposed stop. Actual entry checks use the calculated stop. Net R includes modeled costs. Sessions use 08:00–17:00 local London and New York, including overlap and different DST transition weeks. Existing production UTC labels and sessionbreak triggers remain unchanged.

Only distinct identified outcomes available strictly before fold start qualify. The first two thirds must have at least 60 outcomes resolved before the chronological split. The remaining third needs 30. Both need at least 20 UTC decision dates. Daily average net R must have the same sign beyond 2.58 standard errors in both blocks. A 180-day half-life, minimum decayed mass of 30, shrinkage toward zero by 30 observations and a ±0.05 cap limit influence. These are conservative screening rules, with no correction for searching many cohorts. Correlated days can still bias standard errors. Sparse cohorts receive no change. No account or hypothetical shadow history is imported by the comparison.

## Validation protocol

[Comparison code](../fx_trading_platform/backtesting/selection_validation.py) runs the same ordered M5 timestamps after 120 warmup bars with prior closed frames available. Each policy starts flat with the same account at each boundary. The first 60% trains, two successive 10% windows evaluate frozen historical adjustments from preceding completed trades, and the final 20% evaluates fixed policies. Forced fold-end exits count in simulation metrics and are excluded from learning. The efficiency sensitivity runs at 40% and 60% stop before holdout. No holdout result is used to choose settings. This is a within-run holdout. Prior use of the local cache cannot be ruled out.

Paired differences use daily net R totals on the union of active exit dates, zero on one-sided dates. The existing five-date circular block bootstrap requires 30 active dates for a 95% interval. Compare signs across forward windows and holdout. Report expectancy, profit factor, drawdown, win rate, MFE, MAE, trades per 1,000 M5 bars, realized R divided by positive MFE and excursion efficiency MFE / (MFE + |MAE|) where defined. False breakout means a close back through the setup level within three consecutive M5 bars from entry. Unfilled approvals, WAIT and REJECT are counted separately. Post-fold shadow diagnostics measure three-bar directional bid movement in ATR on identifiable setups, without treating movement as fillable P&L. Repeated bar decisions can represent one opportunity.

## Local replay assumptions

The read-only cache contained 75,624 bars across 28 symbols and no trades. M5 spans 9–11 December 2026 UTC across the cache. EURUSD (634 M5 bars) and XAUUSD (554) had the longest histories. Only the six default strategies were enabled in this comparison. The 13 optional strategies were catalogued and exercised in tests. No evidence establishes their individual performance.

The replay used fresh AppSettings, prior recorded M5 spreads, 10,000 initial balance, leverage 100, commission 7 per lot, two points slippage and −1.5 swap per lot per day. No archived news, fundamental context or calendar windows were supplied. The replay therefore cannot validate the independent macro path. Contract specifications are illustrative assumptions, without a terminal connection. EURUSD used five digits, 0.00001 point and tick, 100,000 contract size and 12 fallback spread points. XAUUSD used two digits, 0.01 point and tick, 100 contract size and 25 fallback spread points. Both used tick value 1, volume 0.01–100 in 0.01 steps, stop distance two points and trade mode 4.

## Baseline versus candidate results

Every policy had **zero approvals and zero fills**. Counts below are M5 decisions. Each candidate column applies individually to aligned, intraday and aligned with retest. The sensitivity variants produced identical counts to aligned in all three development segments. These are descriptive results from the bundled policy changes and cannot isolate the effect of one rule.

| Symbol | Segment | Evaluated | Baseline WAIT | Baseline REJECT | Each candidate WAIT | Each candidate REJECT |
|---|---|---:|---:|---:|---:|---:|
| EURUSD | Train | 308 | 45 | 263 | 163 | 145 |
| EURUSD | Forward 1 | 51 | 13 | 38 | 23 | 28 |
| EURUSD | Forward 2 | 52 | 19 | 33 | 52 | 0 |
| EURUSD | Holdout | 103 | 10 | 93 | 103 | 0 |
| XAUUSD | Train | 260 | 126 | 134 | 216 | 44 |
| XAUUSD | Forward 1 | 43 | 43 | 0 | 43 | 0 |
| XAUUSD | Forward 2 | 44 | 44 | 0 | 44 | 0 |
| XAUUSD | Holdout | 87 | 87 | 0 | 87 | 0 |

A selector can abstain before the bracket or safety checks that previously rejected an idea. Changing REJECT to WAIT establishes no performance gain. Trade frequency was zero per 1,000 bars. There were no unfilled approvals, eligible historical weights or active exit dates. Net expectancy in R, profit factor, win rate, informative drawdown, MFE, MAE, false breakout frequency, efficiency, paired confidence intervals and performance consistency are **unavailable**. The historical run measured disposition counts. The additional post-fold bid-movement diagnostic was tested separately on fixtures.

## Verification and remaining work

The offline command `PYTHONPATH=/tmp/fxlibs python3 -m pytest -q -k "not real_mt5_terminal_readonly_integration"` passed 213 tests with one deselected on Linux, including 26 new cases. The environment supplied dependencies in that temporary directory. No terminal, native Windows runtime or live order path was exercised against a broker.

A larger point-in-time data set with verified contract history, spreads, news, calendar, slippage and financing is needed. Cover multiple volatility cycles, daylight-saving changes and both directions per symbol. Predeclare the policy and cost assumptions, run individual component ablations and period sensitivity on development data, then reserve genuinely fresh data. Validate any specialization separately for its instrument and session. The current sample supports neither changing fixed indicator periods nor treating one setup family as profitable. There is no basis for enabling the experimental policies in DEMO or LIVE.
