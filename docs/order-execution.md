# Broker execution and reconciliation

[Order executor](../fx_trading_platform/execution/order_executor.py) · [MT5 adapter](../fx_trading_platform/mt5/client.py) · [Repository](../fx_trading_platform/database/repository.py)

## Entry sequence

```mermaid
flowchart TD
  A[Ranked candidate] --> B{Account and portfolio verified?}
  B -->|No| W[Defer or reject]
  B -->|Yes| C{Quote and bracket still valid?}
  C -->|No| W
  C -->|Yes| D[Broker order check]
  D -->|Pass| E[Reserve SENDING intent]
  D -->|Temporary failure| R{Retry permitted?}
  D -->|Other failure| W
  E --> F{Final state verified and order current?}
  F -->|Recoverable change| R
  F -->|Unsafe change| W
  F -->|Yes| H[Send once]
  H --> I{Broker result}
  I -->|Explicit requote or temporary rejection with no fill| R
  I -->|Other definite rejection| J[REJECTED]
  I -->|Unknown| K[UNCERTAIN]
  I -->|Deal reported| L[Read position and verify bracket]
  R -->|Within attempt and validity limits| B
  R -->|Limit reached| W
```

DEMO and LIVE use the same entry checks and retain their account authorization and risk limits. When either side of the quote moves within tolerance, the executor refreshes the market data and rechecks the original strategy, closed-candle structure, M5 reclaim, spread, and entry quality. It recalculates reward to risk and position size from the current quote and original structural stop and target, repeats portfolio checks, and submits a fresh MT5 `order_check`. The configured budget is measured in broker trade ticks from the analyzed quote. The existing adverse drift limit of 20 broker points, original entry zone, and M5 ATR still apply. The order request uses the remaining quote budget, in broker points, capped at 20. [Execution settings](configuration.md#execution) · [Signal rules](signal-engine.md)

After reservation the engine checks account, positions, symbol specification, quote, expiry, trading controls, and calendar restrictions. An account or portfolio change stops the dispatch. MT5 symbol filling flags differ from order request enums. The adapter prefers IOC (flag 2, request 1), then FOK (flag 1, request 0). LIVE mutations require [process authorization](security.md).

A stale or missing quote and temporary failures before submission can use the remaining attempts. After submission, a retry requires an explicit broker requote, price change, unavailable price, or throttling response with zero order, deal, and reported volume. An ambiguous acknowledgement or partial fill prevents resubmission. Each attempt records its outcome, quotes, deviations, and available broker responses in the application log, in `trade_executions` under `ENTRY_VALIDATION`, and in the signal's `execution_attempts` evidence.

## Trade lifecycle

```mermaid
stateDiagram-v2
  [*] --> Reserved
  Reserved --> Rejected
  Reserved --> Uncertain
  Uncertain --> Verified: matched broker evidence
  Reserved --> Verified: full or partial fill
  Reserved --> Unprotected: bracket mismatch
  Verified --> Open
  Open --> Open: verified reduction or amendment
  Open --> AwaitHistory: ticket disappears
  AwaitHistory --> Closed: balanced entry and exit deals
  Closed --> [*]
```

These are conceptual stages. `entry_intents` keys include mode and the symbol plus signal creation hour in UTC. A retained rejection can consume that key. An unresolved SENDING, UNCERTAIN or UNPROTECTED record can block further entries for the mode. Return codes 10009 and 10010 require position identification through broker order or deal evidence and actual volume read-back. Record the filled size, without resending a remainder. A mismatched bracket is a critical incident. Inspect the position immediately in MT5. Automatic repair is unsafe to assume.

## Restart recovery

```mermaid
flowchart LR
  A[Bind ledger to broker account] --> B{Position query available?}
  B -->|No| C[Block entries and retry observation]
  B -->|Yes| D[Match pending intents to positions]
  D --> E{Unique fill and verified protection?}
  E -->|Yes| F[Recover actual volume]
  E -->|No| G[Keep unresolved for investigation]
  B -->|Yes| H[Reconcile tracked tickets and deals]
  H --> I[Refresh trade and management records]
```

Check symbol, magic number, direction and `FXAI:<trade_id>` comment against the stored signal, volume and bracket. A unique match can become RECOVERED or RECOVERED_PARTIAL. An orphan position, changed tag or fill already closed offline can leave insufficient evidence. Keep entries paused, compare broker history to the [ledger](database.md) and retain logs. There is no general dashboard override for an unresolved submission.

A failed position query differs from a successful empty list. For a missing tracked ticket the [monitor](../fx_trading_platform/trade_monitoring/position_monitor.py) needs entry and exit history with zero signed remaining volume before recording closure. Sum profit, commission and swap across deals and normalize by original monetary risk when available. See [management recovery](position-management.md#broker-confirmation-and-recovery) for in-flight changes.

[Documentation index](README.md)
