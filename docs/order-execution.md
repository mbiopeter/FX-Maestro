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
  D -->|Fail| W
  E --> F{Final state unchanged and authorized?}
  F -->|No| G[Abort before send]
  F -->|Yes| H[Send once]
  H --> I{Broker result}
  I -->|Definite rejection| J[REJECTED]
  I -->|Unknown| K[UNCERTAIN]
  I -->|Deal reported| L[Read position and verify bracket]
```

The live path submits market deals. The executor checks duplicates, setup timing, spread, stop and freeze distances, directional SL and TP and remaining reward relative to risk including the Gold floor. Adverse drift is bounded by 20 points and the M5 ATR when available. Leaving a zone originally containing the quote can invalidate the entry. Review the [signal rules](signal-engine.md) before diagnosing a missed fill.

MT5 symbol filling flags differ from order request enums. The adapter prefers IOC (flag 2, request 1), then FOK (flag 1, request 0). Unsupported policies block submission. After reservation the engine checks account, positions, symbol specification, quote, emergency state and calendar restrictions. LIVE mutations require [process authorization](security.md). A known pre-send connection failure can release a reservation. A lost acknowledgement after transmission must be reconciled.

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
