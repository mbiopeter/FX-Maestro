# Architecture and runtime

[Components](#components) · [Lifecycle](#lifecycle) · [Concurrency](#concurrency) · [Data ownership](database.md)

FX-Maestro is a Python application with a broker adapter, an orchestrator, a Streamlit workstation and local SQLite persistence. The installed desktop is a Windows service with a WebView2 client. A source terminal shares its engine with the UI in one process. Research can also run independently with supplied data.

## Components

```mermaid
flowchart LR
  CLI[CLI and service launchers] --> O[TradingOrchestrator]
  UI[Streamlit controls] --> O
  T --> EA[Read-only EA]
  EA --> TCP[Async loopback receiver]
  TCP --> BUS[Priority event bus]
  BUS --> O
  TCP --> WS[WebSocket status]
  WS --> UI
  O --> M[MT5 client and symbol mapper]
  M <--> T[MetaTrader terminal]
  M --> C[Closed candles and quotes]
  C --> A[Technical analysis and currency strength]
  N[News and calendar] --> F[Fundamentals and gold]
  A --> S[Strategies and signal engine]
  F --> S
  S --> D[Advisory director and learning]
  S --> P[Allocation and risk]
  P --> E[Entry executor]
  E --> M
  O --> H[Position monitor]
  H --> G[Management executor]
  G --> M
  D --> R[TradingRepository]
  E --> R
  H --> R
  C --> R
  R <--> DB[(SQLite)]
  R --> UI
  R --> B[Performance analytics]
```

| Boundary | Responsibility and dependencies |
|---|---|
| [main](../fx_trading_platform/main.py), [terminal](../fx_trading_platform/application/terminal.py) | Parse CLI mode, configure settings and start CLI actions or a shared engine. Terminal bootstraps Streamlit after integrity and engine checks. |
| [Orchestrator](../fx_trading_platform/application/orchestrator.py) | Constructs services and passes typed snapshots and decisions in memory. Accepts an injected broker and HTTP getters for tests. Owns scheduler and controls. |
| [MT5](../fx_trading_platform/mt5/client.py), [mapper](../fx_trading_platform/mt5/symbol_mapper.py), [market data](../fx_trading_platform/market_data/data_service.py) | Isolate Windows MT5 calls, normalize account, tick, position, deal and symbol records, resolve aliases and update the bar cache. |
| [Technical](technical-analysis.md), [fundamental](fundamental-analysis.md), [strategies](trading-strategies.md) | pandas and NumPy features, HTTP and RSS sources, economic events, Gold context and directional proposals. |
| [Signals](signal-engine.md), [financial engineering](financial-engineering.md) | Combine evidence, validate the plan, attach explanations, historical estimates and a separate advisory recommendation. |
| [Risk](risk-management.md), [orders](order-execution.md), [management](position-management.md) | Validate exposure, reserve intent, mutate through MT5 and reconcile observed state. |
| [Database](database.md), [learning](quantitative-learning.md), [performance](performance.md) | Transactional records, time-bounded cohorts, review evidence and recorded performance. |
| [Dashboard](dashboard.md), [reporting](../fx_trading_platform/reporting/analytics.py), [charts](../fx_trading_platform/charting/chart_generator.py), [notifications](../fx_trading_platform/notifications/notifier.py) | Streamlit and Plotly views, historical metrics, saved chart files and operator alerts. |

## Lifecycle

1. Load settings and resolve storage. Repository construction initializes schema. Logging and analysis models use the selected database.
2. Connect to MT5, check mode and account ownership, discover broker symbols, reconcile outstanding entries and existing positions, review closures and refresh public intelligence. Health checks also initialize services.
3. A cycle verifies connectivity and account, reloads saved policies, updates equity guards, reconciles positions and refreshes due intelligence. Record the account snapshot. Collect closed frames for mapped symbols before computing cross-market strength.
4. Evaluate signals and advisory context using available history. Persist directional setups and shadow observations. Manage existing positions with current context before attempting ranked candidates. Revalidate each candidate immediately before submission. Record execution outcomes, financial snapshots and reviews.
5. Pause prevents new entries while management can continue. Emergency stop suppresses routine automated mutations. Stop shuts down scheduling. An orderly waiting shutdown drains the worker. Neither action closes positions automatically. See [operator controls](risk-management.md#operator-controls).

## Concurrency

With [streaming](market-stream.md), closed M5 boundaries drive analysis and broker events wake reconciliation. APScheduler interval jobs coalesce missed runs and permit one instance per job. The shared terminal uses 240 seconds for polling fallback. Explicit 60- or 300-second cycles start two seconds past the next corresponding minute boundary. A failed scheduled connection or busy scan can trigger one retry 15 seconds later if it precedes the next regular scan.

A separate job checks equity, pending entries and positions every ten seconds by default. It skips a busy cycle. A long scan services due position checks and urgent stream work between instruments. Both paths use the existing [position management](position-management.md) controls.

The [lease helper](../fx_trading_platform/application/lease.py) coordinates database-adjacent terminal, engine and cycle locks. A nonblocking process lock prevents overlapping manual and scheduled cycles. Broker sends use a process-wide reentrant lock. External terminals and manual trades can still change the account between checks. Scheduled chart rendering and INFO delivery share one worker with 48 slots. Saturation skips reports. Critical delivery can run synchronously. Repository access uses an RLock and short-lived SQLite connections.

[Documentation index](README.md)
