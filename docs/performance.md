# Performance analytics

Open **Performance** in the terminal and select the **DEMO** or **LIVE** ledger. This selection changes the report. Use **Settings** and **Controls** for trading configuration. The other filters narrow results by inclusive UTC dates, instrument, recorded lead strategy, session and BUY or SELL direction.

| View | Date filter | Session filter |
| --- | --- | --- |
| Executed trades | Position close | Position entry |
| Signal accuracy | Signal issuance | Signal issuance |
| Execution quality | Broker entry submission | Linked position entry or signal issuance |
| SL / TP management | Position close | Position entry |
| Recorded account equity | Snapshot capture | Account-wide |

The session labels use fixed UTC hours. Asia runs 00:00–07:00, London 07:00–12:00, London–New York overlap 12:00–16:00, New York 16:00–21:00 and rollover 21:00–00:00. Each interval includes its opening hour.

## Calendar and report dates

**Trades** groups each closed position by its Nairobi close date. **Performance → Executed trades → Periodic returns → Monthly** groups closes by UTC month and retains the selected report filters. For example, a close at 22:30 UTC on 31 December appears on 1 January at 01:30 EAT in Trades and in December in Performance. To reconcile the two, check the ledger, clear the other report filters and inspect closes near both month boundaries.

Both views use profit plus signed commission (including recorded fees) and swap. Win rate counts profitable positions divided by all closed positions, including breakeven. Profit factor divides positive net results by the magnitude of negative net results. Wins without losses display ∞. With neither gains nor losses it displays a dash.

## Executed trades

The dashboard counts closed positions from the selected ledger. Reconciled partial exits contribute to the final position totals. Historical imports use the values available in the imported records. Amounts are in the ledger's broker currency when the account binding records it.

| Metric | Calculation |
| --- | --- |
| Win rate | Positions with positive net P&L divided by all closed positions. Breakeven positions also appear in the sample. |
| Net P&L | Recorded broker profit plus signed commission and swap. |
| Profit factor | Sum of positive net P&L divided by the absolute sum of negative net P&L. It displays infinity when there are gains and no losses, and a dash when both sums are zero. |
| Expectancy | Average net P&L per closed position. |
| Maximum drawdown | Largest peak-to-trough decline in the selected cumulative realized P&L series, measured from a zero starting value in account currency. Positions with the same recorded close timestamp are combined. |
| Average risk : reward | Mean of initial target distance divided by initial stop distance from the recorded fill, shown as 1 to the average reward. Coverage includes positions with both original bracket prices and valid directional distances. |
| Commission and swap | Signed broker charges or credits recorded on the closed positions. |

Zoom or hover on the cumulative P&L, drawdown, periodic returns and win-rate charts to inspect the history. Daily, weekly and monthly realized returns are expressed as net P&L in the account currency. Weeks start on Monday UTC. The profitability breakdown groups the selected positions by instrument, lead strategy, entry session or direction. Each breakdown includes sample sizes, costs, win rate, expectancy and profit factor.

Recorded account equity and balance use actual broker account snapshots. They reflect the full account for the mode and date range, including open-position marks and cash transfers as recorded. The plot retains the first, last, lowest-equity and highest-equity observations in each display interval. Its scale reflects account values. The cumulative P&L chart reflects the selected closed positions.

## Signal accuracy

This view evaluates recorded approved BUY and SELL decisions, including signals with no broker fill. It compares the last completed M5 close at issuance with the recorded close one hour later. The full sequence of 13 consecutive candle closes must be available by the earlier of the report end or the current time. A BUY is correct on a higher close and a SELL on a lower close. Equal closes count as flat. Incomplete observations count as unscored.

Accuracy is correct divided by correct plus incorrect. The dashboard displays flat and unscored counts alongside that denominator. The linked-position count shows how many distinct signals had a same-ledger position with a recorded broker ticket by the cutoff. The signal metrics measure directional movement. Executed Trades reports trading P&L.

## Execution quality and SL/TP management

Execution quality uses recorded broker entry submissions. A retry is another submission. The recorded fill rate counts full and partial fills. Signed slippage is positive when the fill price moved against the entry direction. Spread, quote age, order-check latency and send latency appear when the corresponding telemetry was recorded. Broker checks and local validation remain available in the trade audit.

The SL/TP view shows closed-position results for trades with confirmed management actions and for trades without a recorded confirmation. Each trade counts once per action, and the table also gives the number of confirmed requests. Protection counts verified stop improvements to entry or better. The target-extension measure counts final closes beyond a previous target after the broker confirmed an extension. Actual exits may reflect multiple actions, and the figures describe the outcomes of the observed cohorts.

For entry context, setup evidence, chronology and score calibration, open **Intelligence → Historical learning and calibration** or **Journal → Post-trade reviews**. See [Quantitative learning](quantitative-learning.md) and [Position management](position-management.md).
