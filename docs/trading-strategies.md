# Strategy reference

[Core strategies](#core-strategies) · [Optional candle strategies](#optional-candle-strategies) · [Research status](#research-status)

A strategy describes a setup at the current quote midpoint. It returns a [StrategyResult](../fx_trading_platform/strategies/base.py) with direction, entry zone, invalidation, proposed levels, timeframe, confidence and evidence. A proposal alone cannot place an order. All 19 use the [same decision gates and structural bracket calculator](signal-engine.md). In particular, the nearest executable structural objective can defeat an attractive strategy target.

## Common interpretation

- ATR is average true range on the reference frame unless otherwise specified. R in this catalog is the strategy's working risk distance. The final executable bracket establishes a different, immutable entry risk.
- Every row requires [directional evidence](signal-engine.md), M5 pullback and reclaim, lower-frame confirmation, safety checks and score threshold. BUY enters at ask, SELL at bid. A BUY stop belongs below price and a SELL stop above. Midpoint through the proposed invalidation discards the setup before voting.
- The most confident eligible setup on the selected side leads. Additional confirming votes earn a capped bonus. Similar triggers may still be correlated. See [risk checks](risk-management.md) and [management after entry](position-management.md).
- The higher-bias prerequisites for trend following and RSI2 apply to the baseline. DEMO and LIVE use the shared intraday confirmation for both. The strength and limitation columns describe design tradeoffs. No strategy in this catalog has established out-of-sample profitability.

## Core strategies

Enabled on a fresh configuration. Except for SMC, each uses H1 with M30 fallback. The normal orchestrator expects H1. TP suggestions below describe the proposal only.

| Strategy and concept | BUY conditions | SELL conditions | Invalidation, proposed stop and TP1 | Strength and limitation |
|---|---|---|---|---|
| [Trend following](../fx_trading_platform/strategies/trend_following.py) `trend_following` | Bullish trend, bullish higher bias or H4, ADX ≥16, RSI 40–72, within 2.2 ATR of EMA20 | Bearish equivalents, RSI 28–60 | Beyond the swing by 0.25 ATR and at least 1.2 ATR away, with EMA50 fallback. TP 2R | Favors directional participation. Lag and whipsaw in transitions |
| [Breakout and retest](../fx_trading_platform/strategies/breakout_retest.py) `breakout_retest` | At or within 0.2 ATR below swing high or above it, with bullish breakout, break of structure or positive MACD histogram up to 1.1 ATR beyond | At or below swing low allowing 0.2 ATR above, with bearish break or corresponding negative momentum | Opposite side of level by 1.15 ATR. TP 2R | Captures level clearance. Momentum path need not retest |
| [Support and resistance](../fx_trading_platform/strategies/support_resistance.py) `support_resistance` | Within 0.9 ATR of support with bullish rejection, engulfing or RSI <45 | Near resistance with bearish rejection, engulfing or RSI >55 | Beyond level by 0.9 ATR. Opposite level if ≥2R, otherwise 2.2R | Anchors risk to a known level. Repeated touches can precede failure |
| [Supply and demand](../fx_trading_platform/strategies/supply_demand.py) `supply_demand` | Above demand bottom through 0.6 ATR beyond its top | Below supply top down to 0.6 ATR below its bottom | Invalidation at far zone boundary, proposed stop 0.5 ATR past it. TP 2.2R | Explicit zone and strength. Zones depend on detected displacement |
| [Smart money concepts](../fx_trading_platform/strategies/smc_strategy.py) `smc` | H1 or M15. At least two bullish triggers and more than bearish, from gap, order block, discount, sweep, structure break or change of character | Bearish gap, block, premium, sweep or structure with the same count rule | Beyond block or fallback by 0.3 ATR and at least 1 ATR away. Corresponding liquidity objective if ≥2R, otherwise 2.3R | Combines structure and liquidity. Several flags can describe one move |
| [Reversal trading](../fx_trading_platform/strategies/reversal_trading.py) `reversal_trading` | Bullish change of character, sweep or failed downside break with rejection, engulfing or RSI ≤38 | Bearish counterpart with RSI ≥62 as the oscillator alternative | Beyond sweep or fallback swing by 0.35 ATR and at least 1.1 ATR away. TP 2.4R | Demands opposing evidence. Can trigger before a trend ends |

## Optional candle strategies

All thirteen are disabled initially. See [rules](../fx_trading_platform/strategies/additional.py) and [registry](../fx_trading_platform/strategies/__init__.py). Enable individual IDs under Settings. Period means the default lookback in bars. Each requires at least period + 4 closed bars, suitable local condition and no overall abnormal volatility. The entry zone spans the last close and current midpoint. Confidence is 0.74. Each uses the indicated protective extreme as invalidation and proposed SL. **All thirteen leave TP selection to the shared structural calculator**, which also respects their invalidation when they lead.

Condition keys refer to local technical labels. T includes ordinary and strong bullish/bearish trends. R includes sideways and consolidating. B means breaking out. V means potential reversal. A bullish rejection trades below a level, closes back above it and finishes green. A bearish rejection mirrors this. “Bar” under stop means the trigger candle low for BUY and high for SELL.

| ID and concept | Frame / period / conditions | BUY trigger | SELL trigger | Stop | Strength and limitation |
|---|---|---|---|---|---|
| `ict` sweep and displacement | M15 / 20 / T R V B | Prior low swept and reclaimed, bullish impulse body larger than median range, final low above sweep high | Sweep high rejected, bearish impulse, final high below sweep low | Sweep extreme | Distinct three-bar sequence. Rare and sensitive to gaps |
| `trendpull` trend pullback | M15 / 20 / T | EMA20 above EMA40 and bullish rejection at EMA20 | Fast below slow and bearish rejection at fast EMA | Bar | Waits for pullback. A failing trend can still qualify |
| `emacross` EMA crossover | M15 / 20 / T B | EMA10 minus EMA20 crosses from ≤0 to positive | Difference crosses from ≥0 to negative | Three-bar extreme | Fresh transition. Prone to repeated crosses in noise |
| `setforget` range reaction | M30 / 20 / T | Reject prior low with bullish H1 trend | Reject prior high with bearish H1 trend | Bar | Higher-frame alignment. No resting order is placed |
| `failbreak` failed breakout | M15 / 20 / R V B | Prior close below range, green close strictly inside | Prior close above range, red close strictly inside | Extreme of both bars | Detects failed continuation. Re-entry may be temporary |
| `donchian` channel break | M15 / 20 / T R B | Close above prior highest high | Close below prior lowest low | Bar | Objective channel. Late after a wide breakout |
| `retest` immediate retest | M15 / 20 / T B | Prior close through high, bullish rejection of broken high | Prior close through low, bearish rejection of broken low | Retest bar | Requires a second observation. Misses uninterrupted moves |
| `squeeze` volatility release | M15 / 20 / T R B | Prior two-standard-deviation envelope inside EMA ±1.5 mean true range, close above upper band | Same compression, close below lower band | Bar | Identifies expansion. Envelope parameters affect frequency |
| `nr7` narrow range | M15 / 7 / T R B | Previous range strictly smallest of seven, close above its high | Same setup, close below its low | Breakout bar | Simple contraction trigger. Tiny ranges can be spread-sensitive |
| `rsi2` short oscillator reversal | M15 / 2 / T R | Bullish higher bias, RSI crosses above 10 | Bearish higher bias, RSI crosses below 90 | Two-bar extreme | Selective pullback. Extreme readings can persist |
| `bbrevert` band reversion | M15 / 20 / R V | Bullish rejection of prior lower two-sigma band, close inside envelope | Bearish upper-band rejection, close inside | Bar | Measures stretch. A new trend can invalidate the range |
| `sessionbreak` opening range | M15 / 4 / T R B | First close above complete opening range beginning 07:00 UTC | First close below it | Breakout bar | Requires continuous M15 history and bar start before 12:00 UTC. Fixed UTC window does not follow DST |
| `hastoch` Heikin-Ashi and stochastic | M15 / 14 / T R V B | Red to green synthetic body and K crosses above three-bar D from prior K ≤20 | Green to red and K crosses below D from prior K ≥80 | Two-bar extreme | Combines smoothing and momentum. Synthetic prices cannot be used as fills |

## Replay families

The [experimental selector](../fx_trading_platform/backtesting/selection.py) groups triggers by the evidence they use. These families serve a different purpose from dashboard categories. Existing per-strategy eligibility still applies.

| Family | IDs |
|---|---|
| Trend | trend_following, trendpull, emacross |
| Breakout | breakout_retest, donchian, retest, squeeze, nr7, sessionbreak |
| Level | support_resistance, supply_demand, setforget |
| Turn | reversal_trading, failbreak, ict, smc |
| Oscillator | rsi2, bbrevert, hastoch |

Names alone do not establish independence. For example, SMC and supply/demand both depend on structural levels. A trend-following setup and RSI2 both use momentum. Neither pair earns extra credit. The [implementation report](selection-research.md) describes limitations and evidence requirements.

## Research status

Optional strategies become order-capable when enabled. This differs from the Director's advisory regime selection, [shadow experiments](quantitative-learning.md) and [replay-only variants](backtesting.md). Keep experiments isolated. An enabled strategy, positive cohort or validated calibration model is not evidence of profitable future trades.

[Documentation index](README.md)
