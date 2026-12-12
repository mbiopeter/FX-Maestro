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

The account guard persists the high-water mark and the first UTC daily baseline using the greater of balance and equity at initialization. Loss percentage is `100 × (reference − equity) / reference`. At 3% daily loss the daily lock lasts until a later UTC day. The 8% peak drawdown lock persists across restarts and day changes. Investigate with the operator before recovery. Restarting or deleting the ledger is unsafe.

The streak check examines up to 20 recent closed trades in reverse closure order, breaking ties by row ID. Four consecutive strictly negative net outcomes block entry by default. Net includes commission and swap. Winning streaks never authorize larger size. Risk gates prevent entries. Do not rely on `close_positions_on_risk_breach` to liquidate the book.

## Operator controls

Pause entries to keep monitoring and management active. Emergency stop also suppresses discretionary management. Explicit emergency closure is a separate confirmed operation. Stopping the engine leaves positions at the broker. During disconnection verify protection directly in MT5. Before restart verify the [account binding and LIVE authorization](security.md) and reconcile [pending requests](order-execution.md#restart-recovery).

[Documentation index](README.md)
