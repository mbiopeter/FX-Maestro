# Financial engineering and decision authority

| Page | Evidence |
| --- | --- |
| **Intelligence** | Select an analyzed instrument to see the regime, bullish and bearish narratives, attributable macro observations, scenario levels, strategy cohort evidence, and the Director’s recommendation beside the SignalEngine decision. |
| **Performance** | Inspect recorded trade results, signal accuracy, execution telemetry and confirmed SL/TP outcomes in the DEMO or LIVE ledger. |
| **Intelligence → Historical learning and calibration** | Open historical cohorts, setup lessons, shadow observations and chronological score calibration for the selected ledger. |
| **Positions** | **Open position thesis health** shows the last recorded state for bot-managed positions. |
| **Journal** | **Post-trade reviews** shows the original thesis, entry and exit evidence, realized net P&L and R, execution quality, and recorded management actions. |

## Decision and execution paths

The terminal starts a five-minute countdown after each scan finishes. Market data, multi-timeframe technical analysis, news, economic calendars, fundamental context, currency strength, and Gold analysis continue to feed the eight-strategy, 100-point signal engine. All eight strategies are enabled by default. **Settings → Strategies** still controls the entire strategy catalog.

The Financial Engineer Intelligence Director takes the same inputs and the authoritative signal. Its Technical, Market Structure, Macro, Quantitative, Portfolio Risk, and Execution analysts collect supporting and conflicting evidence. It records its advisory recommendation separately, including cases where it prefers to wait despite an approved signal. The signal still follows the existing portfolio risk, duplicate-order, account-mode checks, broker preflight, MT5 execution, and emergency-stop paths. The Director has no order interface or external AI dependency.

The versioned regime classifier uses existing closed-candle structure, price action, ADX, and the ATR-to-baseline ratio. A directional CHoCH or breakout takes precedence over the volatility category. A range accompanied by a sweep and directional rejection or a matching supply/demand zone can be classified as accumulation or distribution. These two categories are price-action inferences. The regime informs the independent production strategy score and separate advisory research.

Directional scenarios require a structural trigger, an opposing invalidation level, a qualifying closed entry-timeframe candle, and calendar clearance. The objective is a measured extension of the structural range. The neutral scenario tracks the range and its midpoint when levels are available. Confidence describes agreement across evidence. Probability estimates come from the separate calibration [model](quantitative-learning.md).

## Reading a decision

A score of 82 measures weighted setup quality. It says nothing by itself about how frequently a trade wins. A calibrated probability estimates the frequency of strictly positive net outcomes among comparable scored observations. Neither gives the magnitude of gains or losses.

For a cohort, net expectancy is `sum(profit + commission + swap) / completed trades` using signed costs. Equivalently use `p × mean winning net − (1 − p) × mean absolute nonwinning net`, counting zero outcomes among nonwins. At 40% wins averaging 2R and 60% losses averaging 1R the sample mean is +0.2R. This illustration assumes net results and says nothing about future fills. Never deduct the same spread twice.

## Candidate allocation

[Allocation](../fx_trading_platform/financial_engineering/allocation.py) compares qualified opportunities before capital is committed. Same-ledger SUPPORTED candidates lead, ordered by descending mean daily R, then fewer overlapping currency legs, smaller spread relative to stop distance and finally symbol for reproducibility. The daily mean weights each active decision date equally, so it can differ from per-trade expectancy. In both DEMO and LIVE, multiple competing candidates require same-ledger support. If none have support, all wait. A single candidate still faces all [risk limits](risk-management.md).

H1 return correlations require at least 60 aligned observations. Multiply the correlation by both direction signs. A value of at least 0.85 can defer redundant exposure. For example, a BUY and a SELL with raw correlation −0.91 give +0.91 after direction adjustment. Missing correlations provide no diversification credit. This check cannot predict a regime change.

Read the [signal gates](signal-engine.md), [regime classifier](../fx_trading_platform/financial_engineering/regime.py), [scenario builder](../fx_trading_platform/financial_engineering/scenarios.py) and [learning rules](quantitative-learning.md) together. The [historical review](archive/ENGINEERING_REVIEW.md) records the data limitations of a particular comparison.

[Documentation index](README.md)
