# Historical replay and performance

## Single-instrument replay

Use the dashboard Performance runner or `python -m fx_trading_platform.main --backtest XAUUSD --mode DEMO` in the [configured environment](getting-started.md). The CLI connects to MT5 for symbol specifications and market history. It reads archived configuration, calendar and macro observations through a read-only SQLite connection. Replay owns its account, positions, risk locks and learned outcomes in memory. For offline development use [BacktestEngine](../fx_trading_platform/backtesting/backtest_engine.py) with local frames and the [test fixtures](testing.md).

Supply chronological UTC OHLC bars for D1, H4, H1, M30, M15 and M5. Provide at least 25 rows per required frame and enough M5 history beyond the 120-bar warm-up. M1 is optional. Record the symbol specification, spread series, date range, settings and selected strategies with every run. Sparse higher frames can leave decisions unavailable.

The engine evaluates one instrument with one open trade at a time. It constructs ask from bid and spread, using prior spread information or instrument assumptions. Default assumptions include 10,000 initial capital, 100 leverage, 7 commission per lot, two points slippage and −1.5 swap per lot per day prorated by holding time. Exit cost reservation defaults off. Check broker-specific contract and financing assumptions before comparing results.

A replay uses only candles closed by each decision timestamp and modeled spread, slippage, commission, and swap. It can use the most recent archived macro snapshot once it has been recorded, for up to eight minutes after its analysis timestamp. Gold technical and session checks are recalculated on the replay inputs. Archived calendar windows are clipped to the known time of the stored revision. The mutable calendar table cannot recover older revisions that have already been overwritten. Missing archive coverage yields unavailable macro context. Caller-supplied historical providers must also honor point-in-time availability.

Intrabar stop and target outcomes become available for replay research at the bar close. Broker-confirmed ledger outcomes are eligible for live research after review records their availability. End-of-data forced exits remain in ordinary backtest results and are excluded from calibration cohorts.

### When both exits are possible

The single-instrument engine checks SL first if one candle crosses both SL and TP. A stop gap uses the worse of the stop and opening executable quote, then applies adverse slippage. A target hit fills at the target. For example, a BUY with SL 99 and TP 102 on a bid candle opening at 98, with high 103 and low 97, exits at 98 less slippage. The true intrabar sequence cannot be reconstructed from OHLC alone.

## Multi-year validation

Run the dated command on an MT5 installation with the requested broker history available. Dates are UTC and the end is exclusive. The command fetches additional indicator warmup before the first decision date.

```sh
python -m fx_trading_platform.main --backtest EURUSD --mode DEMO \
  --history-start 2021-01-01 --history-end 2025-01-01 \
  --history-cache ./research-cache > eurusd-validation.json
```

The loader requests native broker timeframes in chunks of at most one calendar month. Compressed archives use the server, broker symbol, timeframe and exact chunk bounds as their key. Writes are atomic. Reads verify ZIP integrity and check candle order, duplicates, finite prices, OHLC bounds and nonnegative spread and volume. Week-long missing edges on long requests fail ingestion. The report records gaps and coverage for each timeframe, including market closures. Check those dates against the instrument's trading calendar. Broker history limits and missing macro archives constrain the usable period.

For a disconnected run, use the same chunk bounds and source identifier with `load_mt5_history(..., reader=None)`, then call `validate_history` with the saved contract, settings, archived context provider and blackout windows. The CLI uses the specification available at download time. Supply a period-appropriate specification for research involving contract or tick-value changes. Retain the source archive, project revision and dependency versions alongside the JSON report. The report includes frame hashes, an archived macro digest, calendar windows, replay assumptions and fold boundaries.

```python
from dataclasses import replace
from fx_trading_platform.backtesting import BacktestConfig
from fx_trading_platform.backtesting.validation import validate_history

base = BacktestConfig.operational(settings)
stress = replace(base, spread_multiplier=1.75, commission_per_lot=9,
                 slippage_points=4, latency_seconds=2)
report = validate_history(frames, definition, spec, settings, config=base,
                          stress_config=stress, context_at=archived_context,
                          windows=blackouts, seed=17, forward_folds=4)
print(report["phases"]["holdout"]["adaptive"])
```

The first 60% of eligible M5 decision bars establishes each policy's own experience. Forward folds partition the next 20%. The final 20% is a reserved holdout. Each fold starts flat at the configured capital and carries earlier closed BACKTEST observations for the same arm. Open trades close at the last executable close in a fold. These forced exits count in P&L and stay outside learning. Production setup experience can defer an operational entry using the saved experience filter and score threshold. Indicator history remains available before each boundary.

All three arms use the production signal and risk components. The static arm holds the original bracket. The adaptive arm enables production dynamic management, including partial exits, adjusted stops and targets, momentum and thesis assessment. Each arm replays its own subsequent entries. By default the execution stress arm doubles spread and slippage, charges 1.5 times commission, and delays requests by five minutes. Operational sizing reserves commission and adverse stop slippage using the frozen risk settings.

A delayed order keeps its original signal, stop, target and decision analysis. Execution uses the first available M1 or M5 open at or after the delay and expires after five minutes. Repricing checks adverse drift, M5 reclaim expiry, spread, blackout, bracket distances, reward-to-risk, risk budget and margin. A fill inside an M5 bar uses only the remaining M1 candles for protective exits. Sub-minute delays therefore share the same observed minute open. Broker queue position, partial entry fills, live service health and tick-by-tick execution remain outside this OHLC model.

Each phase reports net P&L, win rate, expectancy, profit factor, maximum marked drawdown, trade-return Sharpe, individual R-multiples, and mean realized R divided by positive maximum favorable excursion. Strategy, instrument, entry session and entry regime breakdowns include counts, P&L, expectancy, win rate, profit factor, total R and capture. Undefined profit factors and capture ratios are null. The Monte Carlo report resamples contiguous five-day blocks of observed daily equity changes at fixed cash exposure. It reports net P&L percentiles and the 95th percentile daily-close drawdown. Fewer than ten observed days or a flat path yields insufficient evidence.

## Paired experiments


Use **Compare Entry Policies** in the historical backtest runner to compare the current policy with three replay variants on the same history and costs.

- **M5 retest.** Wait for the very next closed M5 candle to touch and hold the reclaim level. Require a better executable quote and recheck the original stop and target against the current minimum R:R.
- **M15/M30 setup stop.** When the lead setup comes from M15 or M30, use its invalidation with a quarter ATR buffer and a one-tick floor. Apply the current stop rules to other setup timeframes.
- **H4/D1 target after clearance.** Require two consecutive closed M5 bars and the current bid beyond the nearest obstacle known before the breakout. Recalculate from the current quote and require the nearest broker-valid remaining target to have an H4 or D1 source.

The comparison groups qualified and filled opportunities by symbol and UTC hour and reports stop and target exits, net P&L, average R, and drawdown. The three variants run only in historical replay.

Use `walk_forward` for chronological 60/20/20 windows with fixed settings. Freeze a specification before the final segment. Compare management separately using [exit disagreements](position-management.md#setup-specific-thesis-comparison). A better hypothetical exit on one entry cannot account for subsequent changes to position availability.

## Concurrent research API

[portfolio.py](../fx_trading_platform/backtesting/portfolio.py) accepts strictly increasing `PortfolioEvent(at, quotes, signals)` records. Build synchronized symbol-to-MarketSnapshot mappings with observed bid and ask. Supply signals known at that instant. Process exits and pending entries before new decisions. Delays use elapsed time and pending entries expire after five minutes by default. Optional `zone_limits` require trade-through of the midpoint for supply/demand or support/resistance, without favorable price improvement.

The simulator reuses allocation, risk and entry checks. It marks outstanding positions at the end. USD valuation, margin and date-based swap are simplified. It lacks full adaptive management and live correlation parity. Quote gaps hide intervening touches.

1. Feed identical events and costs to `rolling_comparison`. Choose `train_days`, `test_days` and `holdout_days` before inspection. The training interval supplies chronology for fixed configurations.
2. Review delay sensitivity at zero, one and five seconds. The final holdout uses the first delay only. Keep it untouched until candidate selection ends.
3. Inspect `paired_stress` on matched dates. It uses 2,000 paired five-day block draws by default and needs at least 61 dates and 30 closes per arm. Report insufficient evidence when coverage fails. Resampling historical differences cannot simulate every possible market shock.

## Interpreting metrics

| Measure | Interpretation |
| --- | --- |
| Win rate and profit factor | Positive net trades divided by closes, and sum of gains divided by absolute sum of losses. No losses leaves the latter undefined for inference. |
| Expectancy and realized R | Mean net P&L per trade and individual net P&L divided by original monetary risk. Missing initial risk prevents reliable R. |
| Drawdown | Peak minus subsequent value, divided by peak for a percentage. A closed-trade curve misses floating losses. |
| Sharpe and Sortino | Single-instrument replay uses net trade returns on starting capital, mean divided by population deviation times √trade count. Sortino uses deviation of negative returns and falls back to Sharpe when that denominator vanishes. These are sample statistics. |
| Research ratios | Complete R cohorts use mean R divided by population deviation or by root mean squared negative part across all observations. Keep these separate from replay ratios. |
| MFE and MAE | Best favorable and worst adverse excursions relative to entry in original risk units. Compare realized R with positive MFE for capture efficiency. Live samples can miss extremes. |
| Execution | Compare BUY fill minus reference ask or reference bid minus SELL fill in points for adverse slippage. Inspect spread, partial fills and request outcomes alongside it. |

[Research cohorts](quantitative-learning.md) distinguish BACKTEST, DEMO and LIVE. [Archived findings](archive/ENGINEERING_REVIEW.md) are historical observations with limited samples. No profitability conclusion follows.

[Documentation index](README.md)

## Strategy selection comparison

Use [selection_validation.compare](../fx_trading_platform/backtesting/selection_validation.py) with timestamped closed frames, definition, contract specification, frozen settings, and optional archived context and blackout windows. The comparison reserves the last fifth after warmup for fixed policies. See [methodology and results](selection-research.md).

```python
from fx_trading_platform.backtesting.selection_validation import compare

report = compare(frames, definition, spec, settings, context_at=archived_context)
print(report["holdout"]["operational"])
```

For the shared DEMO and LIVE direction policy pass `BacktestConfig(selection="operational")`. The comparison pairs this fixed policy with the historical D1 baseline in each chronological fold. For the older experimental selectors pass `BacktestConfig(selection="aligned")` or `BacktestConfig(selection="intraday")` to `BacktestEngine.run`. The default remains `baseline`. Use identical settings across variants. Keep archived observations point-in-time and supply broker-specific costs and contract specifications.

### Operational direction comparison

A paired EURUSD replay used the local December 9–11, 2026 UTC cache with 634 M5 bars, 120 warmup bars, default settings and costs, a five-digit contract with a 12-point reference spread, and no archived fundamental feed or blackout windows. Both runs used the same seven frames and current entry policy. Counts below describe decisions per bar. Directional candidates can still fail every execution check.

| Policy | BUY rejected / waiting | SELL rejected / waiting | No direction | Trades |
| --- | ---: | ---: | ---: | ---: |
| Baseline | 0 / 0 | 427 / 27 | 60 | 0 |
| Operational | 48 / 3 | 266 / 16 | 181 | 0 |

Both runs ended at the starting balance of 10,000. This checks directional eligibility only. Zero fills leave expectancy and drawdown under exposure unknown. The shared policy changes LIVE decisions when deployed. Validate it before running on a real account. Compare out-of-sample net R, paired daily uncertainty, drawdown, execution costs and trade counts across symbols and regimes with point-in-time news and broker specifications. Review neutral and opposing D1 trades separately and confirm DEMO execution behavior before LIVE deployment.
