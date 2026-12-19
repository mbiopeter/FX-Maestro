# Portfolio and account risk

[Risk manager](../fx_trading_platform/risk_management/risk_manager.py) · [Orchestrator](../fx_trading_platform/application/orchestrator.py) · [Defaults and overrides](configuration.md)

## From a structural stop to legal volume

1. Get account equity and the executable ask for BUY or bid for SELL. Keep the [structural bracket](signal-engine.md). A bad stop, missing conversion or unavailable portfolio snapshot can prevent entry.
2. Compute the budget as `equity × risk_percent / 100` (default 0.5%). The price estimate per lot is `abs(entry − SL) / tick_size × tick_value`. Also price the loss in deposit currency with MT5 at minimum volume, stressing the stop by two adverse points and allowing seven account units per lot for commission by default. Scale to one lot and use the conservative estimate. Points and ticks can differ.
3. Divide budget by loss per lot. Respect the configured and broker maximum, round down to volume step and check both minimums. Reject an unaffordable minimum. A nonzero fixed lot must also satisfy the budget and broker constraints.
4. Check aggregate and instrument exposure, position count, duplicate symbol, margin and trading hours. A pass still requires [final broker checks](order-execution.md).

For example, with 10,000 equity, a 50 budget, 200 ticks to the stop, one currency unit per tick per lot and one tick per point, the stressed estimate is 209 per lot. A 0.01 step gives 0.23 lots and 48.07 budgeted loss. Original price risk is 46. If 0.10 lots remain with 100 ticks from the current quote to protection, the same assumptions give 10.90 remaining exposure. Gaps and unexpected costs can exceed either estimate.

## Portfolio limits

| Fresh default | Scope and interpretation |
| --- | --- |
| 5 positions | Bot count and duplicate guard. Include manual positions in account risk even when the bot cannot manage them. |
| 2% total, 1% Gold, 1.5% per currency | Reprice remaining volume from current price to stressed protective stop. Charge gross risk to each currency leg. Missing protection or unverified valuation blocks entry. |
| 200% margin level | A separate constraint from potential stop loss |
| FX hours 00 through 23, Gold 01 to before 22 UTC | Weekday windows still depend on broker availability and fresh quotes. |

A long EURUSD adds positive EUR and negative USD direction. Long GBPUSD adds another negative USD leg. Signed exposure and doubled-loss stress are diagnostics. Offsetting directions do not release gross budget. See [candidate allocation](financial-engineering.md) for correlation checks.

## Loss locks and restart

The broker supplies balance, equity and free margin in deposit currency. Reconciliation uses balance plus credit for settlement capital and actual broker equity for valuation. External funding F comprises signed balance operations, credits and bonuses. Fees, commissions and swaps remain performance items. Broker corrections and canceled transactions require review. See [MT5 deal properties](https://www.mql5.com/en/docs/constants/tradingconstants/dealproperties).

For every settlement the running capital increases by profit plus commission, swap and fee. Both the UTC daily reference and high-water mark shift by F. At each observation the peak advances to equity if equity is higher. Loss percentage equals `100 × max(reference − equity, 0) / reference_basis`. At a new peak the basis becomes equity. A cash flow at a recovered reference can resize its basis. While below the peak the existing loss basis is retained so depositing capital cannot dilute an outstanding deficit. A nonpositive basis with a deficit fails closed at 100%. The first observation of a new UTC day uses the greater of equity and settlement capital as its daily reference. These are observed guard levels, not a time-weighted investment return series.

The daily hold lasts until the next UTC day. A genuine maximum drawdown hold persists through equity recovery, funding and restart. It requires manual review. Legacy holds are released only with supporting replay evidence. A changed settlement prefix, missing broker response or balance mismatch blocks new entries. See the [limitations](engine-upgrade.md).

## Automatic proposals

Portfolio Risk offers Balanced, Professional / Conservative and Small Account / Aggressive. Starting per-trade budgets are 0.5%, 0.25% and 1% respectively of the smallest positive balance, equity and available margin. USD budgets halve at 1,000. Below USD 100 the position cap is one. USD tiers are not applied to other denominations. These are configurable evaluation assumptions. Check the preview, including any available broker sizing examples, before applying. Aggressive requires a separate checkbox. Manual settings remain editable.

Notional base units equal lots times contract size for ordinary spot FX. Margin utilization is 100 times used margin divided by equity. Margin level is the reciprocal ratio expressed as a percentage. Stop risk is estimated account-currency loss at the stressed protective price. Aggregate risk sums these estimates once per position. Currency exposure charges the full estimate to each involved currency. None of these limits guarantees a fill at the stop price.

The streak check examines up to 20 recent closed trades in reverse closure order, breaking ties by row ID. Four consecutive strictly negative net outcomes block entry by default. Net includes commission and swap. Winning streaks never authorize larger size. Risk gates prevent entries. Do not rely on `close_positions_on_risk_breach` to liquidate the book.

## Operator controls

Pause entries to keep monitoring and management active. Emergency stop also suppresses discretionary management. Explicit emergency closure is a separate confirmed operation. Stopping the engine leaves positions at the broker. During disconnection verify protection directly in MT5. Before restart verify the [account binding and LIVE authorization](security.md) and reconcile [pending requests](order-execution.md#restart-recovery).

[Documentation index](README.md)

The optional gross currency margin limit sums standalone broker margin estimates for each contract involving the currency, charging both legs without offsets. Divide by equity and multiply by 100. Zero disables this extra limit for manual configurations. Profile previews set 15% for conservative, 80% for aggressive USD capital below 100 and 25% otherwise. A USD 10 aggressive example with equal free capital and equity allows USD 8 gross margin per currency. The separate 250% minimum margin level caps total used margin at USD 4 and 1% stop risk allows USD 0.10. All limits apply together. Size down to the volume step after setting structural protection. Reject a minimum lot that exceeds any limit.

Legacy reconciliation checks the original breach against observed equity and the verified settlement prefix even for checkpointed accounts. A zero-value archive marker has no performance contribution. A small current drawdown alone cannot clear a historical breach.
