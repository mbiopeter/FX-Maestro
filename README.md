<img src="fx_trading_platform/dashboard/assets/fx-maestro.png" width="112" alt="FX-Maestro logo">

# FX-Maestro

![Python](https://img.shields.io/badge/Python-3.11%E2%80%933.14-blue)
![Broker](https://img.shields.io/badge/Broker-MetaTrader%205-315578)
![Storage](https://img.shields.io/badge/Storage-SQLite-036)

FX-Maestro is a Python workstation for analyzing foreign exchange and Gold, managing MetaTrader 5 positions and researching trading decisions. It records why a setup advanced, waited or failed a check so that operators can compare the original thesis with broker outcomes.

[Documentation](docs/README.md) · [Install](docs/getting-started.md) · [Dashboard](docs/dashboard.md) · [Trade calendar](docs/dashboard.md#trades) · [Performance](docs/performance.md) · [Contribute](docs/development.md)

[Hybrid MT5 streaming](docs/market-stream.md) covers the optional EA, WebSocket updates, service startup, polling fallback and benchmark.

**Evaluation release.** See the [worker deployment and broker studies](docs/worker-validation.md). The December 2026 broker tick study had 11 priced holdout observations across all strategies. No strategy qualified for LIVE use. All nine rules can generate analysis. Their orders are blocked on LIVE. DEMO orders require explicit authorization in strategy settings and all ordinary execution checks. See the [implementation and validation report](docs/engine-upgrade.md) before using the new rules or planning a historical reset.

## How a decision becomes a trade

1. The orchestrator collects quotes, completed candles, currency strength and economic context. [Nine independently evaluated strategies](docs/trading-strategies.md) evaluate setups.
2. The [signal engine](docs/signal-engine.md) weighs evidence, checks confirmation and builds structural stops and targets. The workstation distinguishes setup scores from [validated probability estimates](docs/quantitative-learning.md) when available.
3. The engine ranks candidates and checks [portfolio limits](docs/risk-management.md), account identity and execution conditions. A scan can finish without placing an order.
4. The [execution layer](docs/order-execution.md) records intent before sending and checks broker evidence. [Position monitoring](docs/position-management.md) tracks protection, thesis changes and realized outcomes.

[Architecture](docs/architecture.md) covers the Streamlit interface, APScheduler jobs, pandas and NumPy analysis, MT5 adapter and SQLite ledger. [Financial engineering](docs/financial-engineering.md) explains which research outputs influence execution.

## Workstation

| Overview | Performance analytics |
| --- | --- |
| ![Dashboard overview with an open position and its instrument selected in the price chart](docs/screenshots/overview.webp) | ![Performance analytics showing trade metrics and cumulative P&L](docs/screenshots/performance.webp) |

| Trades | Positions |
| --- | --- |
| ![Monthly trade calendar showing signed results by local close date](docs/screenshots/trades.webp) | ![Open position, broker protection and chart](docs/screenshots/positions.webp) |

Open **Trades** for monthly results in Nairobi time. Use **Positions** to check the latest thesis assessment and broker actions, then **Journal** to inspect individual trades.

Performance compares closed trades, signal accuracy, execution quality and stop-loss and take-profit management in a DEMO or LIVE ledger. Settings can export an encrypted database backup and validate it before restoring. The screenshots use synthetic DEMO data. [Dashboard guide](docs/dashboard.md) · [Backup and restore](docs/database.md#backup-and-restore)

## Quick start

**Use a dedicated DEMO account and a fresh ledger.** Install MT5, sign in and leave automated trading disabled during setup. Review [configuration](docs/configuration.md) and [account safety](docs/security.md) first. Run commands from the checkout root.

On Windows with x64 Python 3.12, use PowerShell.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m fx_trading_platform.main --healthcheck --mode DEMO
```

On [Linux](docs/getting-started.md#linux) and [macOS](docs/getting-started.md#macos), install Windows Python in the same Wine prefix as MT5 and run `sh run.sh --healthcheck --mode DEMO`. Native Unix Python supports offline research and tests.

Health checks initialize local storage. Verify the account, quotes and calendar before launching. **Terminal mode starts an order-capable scheduler.** On Windows run `.\.venv\Scripts\python.exe -m fx_trading_platform.main --terminal --mode DEMO` or on Wine run `sh run.sh --terminal --mode DEMO`. Open the Streamlit address shown in the console.

See [deployment](docs/deployment.md) for Ubuntu automatic startup and the Windows installer, [backup and restore](docs/database.md#backup-and-restore) for upgrades and [troubleshooting](docs/troubleshooting.md) for recovery.

## Tests and contributions

In a clean [test environment](docs/testing.md) with dependencies installed, run the offline suite.

```sh
python -m pytest -q -k "not real_mt5_terminal_readonly_integration"
```

Follow the [contribution guide](docs/development.md). Include reproducible tests, document changes to risk and recovery, and keep unvalidated trading ideas in research.

## Trading risk

Leveraged trading can cause substantial losses. Stops can fill beyond their requested price. Historical simulations, DEMO results and calibrated estimates cannot guarantee future returns. LIVE orders require [explicit authorization](docs/security.md). Monitor broker positions independently during outages.

## Trading strategies and broker coverage

FX-Maestro runs eight closed-candle strategies in both DEMO and LIVE. The catalogue covers liquidity and market structure, momentum pullback scalping, London and New York opening ranges, range mean reversion, Fibonacci trend pullbacks, Donchian breakouts, time-series momentum and cross-sectional currency momentum. The connected broker supplies the forex universe, including exotics, plus supported gold and silver contracts.

[Strategy rules and research](docs/trading-strategies.md) · [Discovery and execution](docs/signal-engine.md) · [Learning and one-time reset](docs/quantitative-learning.md)
