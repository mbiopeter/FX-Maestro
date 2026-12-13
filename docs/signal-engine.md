# From quote to trading decision

[Decision gates](#how-a-candidate-becomes-a-signal) · [Weights](#default-score-weights) · [Bracket](#structural-entry-bracket) · [Examples](#worked-examples)

```mermaid
flowchart TD
    A[Closed frames and live quote] --> B[Run enabled strategies]
    B --> C{Eligible setup with clear direction?}
    C -->|No| W[WAIT]
    C -->|Yes| V[Select highest-confidence lead]
    V --> P[Score context and build structural plan]
    P --> F{Safety or bracket failure?}
    F -->|Yes| R[REJECT]
    F -->|No| M{Reclaim, confirmation and score pass?}
    M -->|No| W
    M -->|Yes| D[BUY or SELL candidate]
    D --> L[Experience, calendar and allocation]
    L --> X[Portfolio and execution checks]
```

## How a candidate becomes a signal

1. **Choose a direction.** The engine discards invalidated setups and compares both directions on closed H4, H1, M30 and M15. Each frame contributes two points for directional structure, two for matching MACD histogram sign with ADX ≥16, one for a confirmed BOS or CHoCH and one for a matching liquidity sweep. A break supersedes the old swing trend. Conflicting breaks give neither side structure. Require both structure and momentum across at least two frames in total and a lead of at least two points. No particular frame is mandatory. Only setups on the winning side can contribute agreement or supply the highest-confidence lead. Otherwise wait.
2. **Check safety and build the trade plan.** The engine checks market data freshness, market hours, spread, volatility, and the stop-loss and take-profit plan. A high-impact event for a relevant currency triggers a blackout by default from 30 minutes before to 15 minutes after the scheduled release. Gold also has session, spread, and ATR spike checks. Against directional D1, the engine also requires countertrend permission, matching structure on two or more frames including a BOS or CHoCH, and directional momentum with ADX ≥22 on two or more frames. Neutral or unavailable D1 adds no direction restriction. Data availability and bracket requirements still apply.
3. **Confirm the entry.** Every strategy requires a closed five-minute candle against the trade direction, immediately followed by a closed five-minute candle that closes beyond the pullback candle's open in the trade direction. The confirmation is usable during the next five-minute candle, while the bid holds beyond the reclaimed level. The order executor checks the level again against its fresh quote. The shared M5/M1 score and Gold's price-action confirmation also apply.
4. **Score and classify.** The default threshold is 75. A technical countertrend setup or an opposing fundamental outlook raises it to 85. A safety failure yields `REJECT`. Pending confirmation or a score below the applicable threshold yields `WAIT`. A candidate that passes yields `BUY` or `SELL`.
5. **Check order eligibility.** An approved signal can proceed to execution when the bot's state permits it. The executor still applies portfolio risk, position sizing, duplicate checks, and account-mode safeguards before sending an order to MT5.

DEMO and LIVE use the same direction rules, thresholds and entry policy fingerprint. Changing account mode keeps the rules fixed. Account history, exposure, quotes and broker fills can differ. [Replay comparison](backtesting.md#strategy-selection-comparison) uses `operational` for both modes and reserves the original D1 gate for historical comparisons.

The signal engine rejects requests to use the historical baseline or experimental selectors in either execution mode. For identical market inputs, settings and decision time, the two modes produce the same decision, score, strategy, bracket and evidence. Only the generated signal ID and ledger label differ. Each account retains its own risk settings and learning history. LIVE execution still requires a matching real account and explicit authorization through `FX_MAESTRO_LIVE_ACCOUNT`.

**Profitability remains unvalidated.** The [paired EURUSD replay](backtesting.md#operational-direction-comparison) produced zero fills in both runs. Decision parity cannot establish expected returns or guarantee identical fills.

The alignment weight uses 0.5 plus the directional lead divided by 24, capped at 1. Structure uses 0.35 plus 0.10 per supporting frame and 0.25 for a confirmed break. Full momentum credit requires two supporting frames. The volatility component is unchanged.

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

The score is the sum of rounded components capped at 100. Confidence on the signal is score divided by 100. Changing weights does not automatically normalize them. The strategy factor is bounded to [0,1] after taking 0.75 times leader confidence, adding 0.12 per extra agreement up to two. Correlated triggers can still inflate this baseline bonus. The replay selector replaces that component and the other score weights together.

M5 and M1 earn up to five lower-timeframe points each for direction, candle action, structure, momentum and sweeps. Divide their weighted sum by the available maximum, using weights 1 and 0.8. Confirmation requires at least 0.45 and acceptable spread. M1 alone cannot supply the distinct M5 reclaim. A safety rejection takes precedence over waiting.

See the [signal engine](../fx_trading_platform/signals/signal_engine.py), [entry confirmer](../fx_trading_platform/signals/entry_confirmation.py), and [order executor](../fx_trading_platform/execution/order_executor.py).

### Structural entry bracket

The stop uses the setup's invalidation proposal, a confirmed swing or a protective supply/demand boundary with room for volatility. The target uses forward swing, liquidity or zone levels. When no forward objective exists and the bid has broken the highest high or lowest low of the available closed H1, H4 and D1 history, the system projects a price-discovery target. This check requires D1 history and uses the bars available at the decision time.

The projection starts at `1.60 + 0.65 × technical strength + 0.55 × fundamental strength` R. Technical strength combines signed D1 and higher-timeframe direction, H1 direction scaled by ADX, and H1 MACD histogram normalized by ATR. Fundamental strength is the trade-aligned instrument bias weighted by data quality, using the same FX or gold context as signal scoring. If fundamental data is unavailable, the projection is capped at 1.80R.

Target distance is the smaller of projected R times distance to the structural stop and four H1 ATRs. The calculator rounds the target toward entry on the broker's tick grid and checks the actual R:R against the existing minimum. Signals record the strength inputs and cap in **Structural SL and TP**. The projection is a heuristic and its coefficients are uncalibrated.

The portfolio and instrument reward-to-risk floors reject unsuitable brackets. The signal score still governs entry approval. DEMO, LIVE and replay keep the structural prices and recheck their validity at the executable entry quote.

The [bracket calculator](../fx_trading_platform/signals/sl_tp_calculator.py) compares the proposed stop with H1 swing and zone candidates buffered by 0.25 ATR or a Gold-specific distance. It prefers the nearest valid candidate among those at least 0.6 ATR away, falling back to the nearest valid stop. A leading optional candle strategy retains its invalidation boundary. Objectives receive a buffer of at least one tick or 0.1 ATR. The closest broker-valid target must clear the minimum reward floor. The second level is context, not a second simultaneous broker TP.

## Worked examples

Hypothetical prices and scores illustrate branches only. Assume a 1.5R minimum, eligible sessions, and healthy inputs except where stated.

- **BUY.** Closed D1 supports EURUSD upside. An M5 down candle opens at 1.1000 and the next candle closes above 1.1000. Bid still holds the level. Ask 1.1002, SL 1.0982 and TP 1.1042 give 2R. Lower-frame confirmation 0.70 and score 79 clear the normal floor. Portfolio checks still apply.
- **SELL.** D1 is bearish. A bullish pullback is followed by a bearish close below its open. Bid 1.2600, SL 1.2620 and TP 1.2560 give 2R. With opposing fundamentals the score must reach 85. A score of 87 can proceed if all other gates pass.
- **WAIT.** The first candidate scores 79 but the bid has fallen back below the reclaim. Wait for another valid confirmation. Conflicting intraday evidence can also produce WAIT before lead selection.
- **REJECT.** The same BUY with TP at 1.1022 has only 1R. The structural check fails even at score 95. A relevant calendar blackout also rejects a candidate.

A directional signal can be stored without a trade. A later calendar-health deferral or broker refusal is an execution outcome, separate from the signal's original decision. Inspect [allocation](financial-engineering.md) and [order execution](order-execution.md).

[Documentation index](README.md)
