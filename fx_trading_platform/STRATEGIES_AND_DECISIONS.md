# Strategies and trading decisions

Each enabled strategy can propose a BUY or SELL from technical analysis. The bot uses strategy agreement to choose one candidate direction per instrument per scan. Fundamentals then affect the score and approval threshold for that direction. Entry confirmation and safety checks determine whether the bot can pass the signal to order execution.

## Strategy catalog

The first six strategies are enabled by default. Enable the other thirteen or adjust their lookback periods under **Settings → Strategies**. The opt-in strategies use closed candles and check their own timeframe, trend, and market condition requirements. Strategies that support range conditions can produce candidates when the higher-timeframe bias is neutral.

| Strategy | Default | What it looks for |
| --- | --- | --- |
| Trend Following (`trend_following`) | On | Directional EMA alignment and trend structure, with stronger confidence when M15 agrees or structure breaks with the trend. |
| Breakout and Retest (`breakout_retest`) | On | A break of a swing level with retest or momentum evidence. |
| Support and Resistance (`support_resistance`) | On | A directional reaction near swing-based support or resistance. |
| Supply and Demand (`supply_demand`) | On | Price inside or near a qualifying demand or supply zone, with confidence informed by zone strength and higher-timeframe bias. |
| Smart Money Concepts (`smc`) | On | At least two directional triggers from structure, liquidity, order blocks, fair value gaps, or premium/discount context, with more triggers than the opposite side. |
| Reversal Trading (`reversal_trading`) | On | A change of character (CHoCH), liquidity sweep, or failed breakout, backed by a rejection candle, engulfing candle, or RSI extreme. |
| Inner Circle Trader (`ict`) | Off | A liquidity sweep followed by a strong directional candle and a three-candle fair value gap. |
| Trend Pullback (`trendpull`) | Off | A pullback to the fast EMA followed by a directional rejection in line with fast and slow EMA alignment. |
| EMA Crossover (`emacross`) | Off | A fresh fast/slow EMA crossover on a closed candle. |
| Set and Forget (`setforget`) | Off | An M30 rejection of a prior range extreme that agrees with the H1 trend. |
| Failed Breakout (`failbreak`) | Off | A close outside a prior range followed by a directional close back inside. |
| Donchian Channel (`donchian`) | Off | A close beyond the highest high or lowest low of the prior channel. |
| Retest (`retest`) | Off | A closed breakout followed by rejection at the broken level in the breakout direction. |
| Volatility Squeeze (`squeeze`) | Off | A Bollinger envelope inside a Keltner channel followed by a close beyond a Bollinger band. |
| Narrow Range 7 (`nr7`) | Off | A breakout from a candle whose range was narrower than the preceding six at the default period. |
| RSI 2 (`rsi2`) | Off | An RSI move back above 10 in a bullish higher-timeframe bias or below 90 in a bearish bias. |
| Bollinger Band Reversion (`bbrevert`) | Off | A directional rejection back inside a prior two-standard-deviation envelope. |
| Session Breakout (`sessionbreak`) | Off | The first M15 close beyond the opening range built from 07:00 UTC, within the strategy window ending at 12:00 UTC. |
| Heikin-Ashi and Stochastic (`hastoch`) | Off | A Heikin-Ashi color change and a stochastic crossover from an extreme. |

See the [strategy registry](strategies/__init__.py) and [opt-in strategy rules](strategies/additional.py).

## How the bot builds fundamental context

- **News and releases.** The bot uses active news tagged to each currency or gold and released economic events from its database. News sentiment is weighted by source credibility, importance, and confirmation status. Economic releases contribute the calendar's directional interpretation of actual versus forecast. When both inputs contribute, the currency outlook blends 55% news and 45% economic surprises. When only one contributes, it supplies the score.
- **FX pair outlook.** The bot subtracts the quote currency's bias from the base currency's bias and clamps the result to −1 through +1. For example, EUR at +0.45 and USD at −0.15 give EURUSD a +0.60 bullish bias. A pair score of at least +0.18 is bullish, a score at or below −0.18 is bearish, and scores between them are neutral. With one unavailable leg, that leg contributes zero. With both unavailable, the pair outlook is `UNAVAILABLE`.
- **Currency strength.** A separate ranking measures trend and momentum across analyzed FX pairs. Where fundamental data is available, each currency's combined strength is 65% technical and 35% fundamental. Otherwise, it uses technical strength. The signal engine compares the base currency's combined strength with the quote currency's.
- **Gold.** XAUUSD uses a dedicated macro outlook informed by relevant headlines, XAU fundamental bias, and USD strength. The gold engine evaluates drivers such as USD, yields, and safe-haven demand. That macro outlook supplies both the instrument's fundamental context and the gold equivalent of the currency-strength score.

See the [fundamental engine](fundamental_analysis/fundamental_engine.py), [currency strength engine](currency_strength/strength_engine.py), and [gold engine](gold_analysis/gold_engine.py).

## How a candidate becomes a signal

1. **Choose a direction.** The engine groups active setups by BUY and SELL. The side with more setups wins. If counts tie, the highest strategy confidence wins, with BUY winning an exact tie. The most confident strategy on the chosen side supplies the plan inputs. Up to two other agreeing strategies add a capped scoring bonus, while each opposing setup reduces the strategy component. If no strategy finds a setup, the engine returns `WAIT`.
2. **Check safety and build the trade plan.** The engine checks market data freshness, market hours, spread, volatility, and the stop-loss and take-profit plan. A high-impact event for a relevant currency triggers a blackout by default from 30 minutes before to 15 minutes after the scheduled release. Gold also has session, spread, and ATR spike checks. A technical countertrend setup requires countertrend trading to be enabled and a directional CHoCH or liquidity sweep.
3. **Confirm the entry.** A bullish closed D1 bias allows buys only, and a bearish closed D1 bias allows sells only. Neutral or missing D1 analysis blocks entries. The daily filter applies before strategies vote on direction, including when countertrend trading is enabled for the blended higher-timeframe bias. Every strategy also requires a closed five-minute candle against the trade direction, immediately followed by a closed five-minute candle that closes beyond the pullback candle's open in the trade direction. The confirmation is usable during the next five-minute candle, while the bid holds beyond the reclaimed level. The order executor checks the level again against its fresh quote. The shared M5/M1 score and Gold's price-action confirmation also apply.
4. **Score and classify.** The default threshold is 75. A technical countertrend setup or an opposing fundamental outlook raises it to 85. A safety failure yields `REJECT`. Pending confirmation or a score below the applicable threshold yields `WAIT`. A candidate that passes yields `BUY` or `SELL`.
5. **Check order eligibility.** An approved signal can proceed to execution when the bot's state permits it. The executor still applies portfolio risk, position sizing, duplicate checks, and account-mode safeguards before sending an order to MT5.

### Default score weights

| Component | Points available |
| --- | ---: |
| Higher-timeframe alignment | 15 |
| Market structure | 15 |
| Strategy confirmation | 15 |
| Entry confirmation | 15 |
| Momentum and volatility | 10 |
| Fundamental alignment | 10 |
| News quality and impact | 10 |
| Currency strength or gold macro context | 5 |
| Risk/reward quality | 5 |

| Fundamental outlook relative to the candidate | Alignment points | News points | Threshold for a technically aligned setup |
| --- | ---: | ---: | ---: |
| Supports the direction | 7–10, increasing with bias magnitude | 4–10, based on context quality | 75 |
| Neutral | 5.5 | 4–10, based on context quality | 75 |
| Unavailable | 3 | 2.5 | 75 |
| Opposes the direction | 1 | 2 | 85 |

**Example.** Trend Following and Breakout and Retest propose BUY on EURUSD, while Support and Resistance proposes SELL. BUY becomes the candidate. A bullish +0.60 EURUSD fundamental bias contributes 8.8 alignment points, and a news-quality score of 0.70 contributes 7 news points. A final score of 79 passes the default threshold if all confirmations and safety checks pass. With a bearish outlook, those two components drop to 1 and 2, and the threshold rises to 85. A relevant high-impact calendar blackout yields `REJECT` even if the score clears the threshold.

See the [signal engine](signals/signal_engine.py), [entry confirmer](signals/entry_confirmation.py), and [order executor](execution/order_executor.py).

### Structural entry bracket

The stop uses the setup's invalidation proposal, a confirmed swing or a protective supply/demand boundary with room for volatility. The target uses forward swing, liquidity or zone levels. When no forward objective exists and the bid has broken the highest high or lowest low of the available closed H1, H4 and D1 history, the system projects a price-discovery target. This check requires D1 history and uses the bars available at the decision time.

The projection starts at `1.60 + 0.65 × technical strength + 0.55 × fundamental strength` R. Technical strength combines signed D1 and higher-timeframe direction, H1 direction scaled by ADX, and H1 MACD histogram normalized by ATR. Fundamental strength is the trade-aligned instrument bias weighted by data quality, using the same FX or gold context as signal scoring. If fundamental data is unavailable, the projection is capped at 1.80R.

Target distance is the smaller of projected R times distance to the structural stop and four H1 ATRs. The calculator rounds the target toward entry on the broker's tick grid and checks the actual R:R against the existing minimum. Signals record the strength inputs and cap in **Structural SL and TP**. The projection is a heuristic and its coefficients are uncalibrated.

The portfolio and instrument reward-to-risk floors reject unsuitable brackets. The signal score still governs entry approval. DEMO, LIVE and replay keep the structural prices and recheck their validity at the executable entry quote.

## Review decisions and replay behavior

Use the **Signals** page and the stored signal evidence to trace the outcome. Directional records include the lead strategy, agreeing and opposing strategies, fundamental summary, score breakdown, entry reasons, and safety failures. A scan that finds no directional setup returns `WAIT` without inserting a directional signal record.


Expand **Structural SL and TP** in the selected signal. The evidence records the stop, the first two broker-valid targets, their structural sources and timeframes, the entry quote, and the reward-to-risk required and available. Rejected signals keep their candidate prices in this evidence.

Use **Compare Entry Policies** in the historical backtest runner to compare the current policy with three replay variants on the same history and costs:

- **M5 retest.** Wait for the very next closed M5 candle to touch and hold the reclaim level. Require a better executable quote and recheck the original stop and target against the current minimum R:R.
- **M15/M30 setup stop.** When the lead setup comes from M15 or M30, use its invalidation with a quarter ATR buffer and a one-tick floor. Apply the current stop rules to other setup timeframes.
- **H4/D1 target after clearance.** Require two consecutive closed M5 bars and the current bid beyond the nearest obstacle known before the breakout. Recalculate from the current quote and require the nearest broker-valid remaining target to have an H4 or D1 source.

The comparison groups qualified and filled opportunities by symbol and UTC hour and reports stop and target exits, net P&L, average R, and drawdown. The three variants run only in historical replay.

For open positions, the management policy can count adverse fundamentals as reversal evidence when context is available, news quality is at least 0.60, and the absolute bias is at least 0.35. Reversal exits still follow the management policy's confirmation rules.

The backtester uses the same signal engine. A historical context provider can supply point-in-time fundamentals, currency strength, blackout status, and a gold report. Without that provider, the backtester scores fundamentals as unavailable. This matters when comparing a historical result with a live scan that had news and economic coverage.

See the [scan orchestration](application/orchestrator.py), [management policy](trade_monitoring/management.py), and [backtest engine](backtesting/backtest_engine.py).
