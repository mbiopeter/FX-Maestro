# FX & Gold Terminal Upgrade

## Architecture and operator workflow

Run `.\run.bat` from the repository root. The batch file prepares the project virtual environment, checks the dependency manifest and installed packages, and calls the combined Python launcher. The launcher validates configuration and SQLite integrity, connects to the installed MetaTrader 5 terminal, discovers mapped instruments, reconciles bot positions, and initializes news and calendar services. Streamlit and APScheduler share one orchestrator, so the dashboard controls, risk and strategy settings, and analysis results reflect the running engine.

The automatic cadence is 240 seconds from scheduler startup and remains at 240 seconds after an operator stop and restart. APScheduler coalesces missed runs and permits one running scheduled job. A second launcher or continuous scheduler targeting the same database is rejected by an OS file lease. A separate per-database scan lease and an in-process lock cover manual and scheduled scans, including scans from another CLI process. The OS releases the leases when a process exits.

Startup defaults to DEMO. LIVE startup requires the project's existing explicit confirmation. The existing trade execution checks remain in place. The orchestrator's MT5 adapter also checks account type at order submission, which applies the confirmation requirement to position-management orders and explicitly requested closes. Strategies, signal scoring, position sizing, risk limits, historical simulation, and the SQLite schema retain their existing implementations.

## Dashboard

The ten views use horizontal navigation with wrapping on narrow screens. The overview shows broker bid and ask, movement relative to the last closed daily candle, spreads, hourly ATR, signal decisions, account equity and balance, open positions, exposure by currency or asset, and performance. Gold has a dedicated price panel and an hourly chart. The overview also includes market-session indicators, ranked currency strength, recent signals, and risk events.

Streamlit timed fragments update the quotes, overview, positions, and news/calendar ticker at the configured dashboard refresh interval. The ticker reads the SQLite intelligence records. Existing public-feed ingestion still follows the configured intelligence refresh interval, and existing analysis updates on scans.

## Modified files

| File | Change |
| --- | --- |
| `run.bat` | Windows startup, virtual environment preparation, dependency verification and startup error propagation. |
| `requirements.txt` | Runtime and test dependency manifest. |
| `.gitignore` | Excludes runtime ownership files. |
| `main.py` | Combined terminal entry point and clearer standalone scheduler failure reporting. |
| `application/terminal.py` | Combined lifecycle, dashboard server, shared orchestrator and fixed 240-second interval. |
| `application/lease.py` | Nonblocking OS file leases for runtime ownership. |
| `application/orchestrator.py` | Scheduler ownership, manual/scheduled scan exclusion, shutdown handling and cadence reporting. |
| `config/settings.py` | Reads existing flat overrides from the project environment file, with process variables taking precedence. |
| `mt5/client.py` | Applies LIVE confirmation at the shared orchestrator's broker order boundary. |
| `dashboard/app.py` | Reuses the launcher-managed orchestrator. |
| `dashboard/pages_impl.py` | Horizontal routes, automated refresh, quote and position updates, gold, exposure, sessions, strength and ticker. |
| `dashboard/theme.py` | Dark terminal styling and responsive account cards. |
| `tests/test_terminal.py` | Tests shared startup, competing schedulers and scans, real-account order guard, all ten routes and changing quotes. |
| `README.md`, `FX_TRADING_BOT_OPERATIONS_MANUAL.md` | Startup, configuration, dashboard navigation and operating instructions. |
| `TERMINAL_IMPLEMENTATION_REPORT.md` | Architecture, verification and limitations. |

## Verification

| Check | Result |
| --- | --- |
| Full pytest suite | 26 passed, including the existing historical backtest and end-to-end demo execution tests. A fresh writable pytest base directory was needed on this Windows host. |
| Windows launcher | Dependency check passed. The installed MT5 terminal connected to a demo account, mapped 28 instruments, and the Streamlit localhost health endpoint returned `ok`. |
| Scheduling | Real scan snapshots were written at 12:00:42 and 12:04:42 UTC. Both scans processed 28 mapped instruments. The first scan took about 3½ minutes to populate historical data. |
| Intelligence | The live smoke database recorded eight currency-strength ranks, 44 news articles, and 104 economic events. |
| Dashboard | Streamlit AppTest traversed all ten views, observed a quote update and verified rendered strength, news and calendar entries. |
| Duplicate launch and unconfirmed LIVE | The Windows launcher rejected a competing instance and returned a clear error for a LIVE request without explicit confirmation. |
| Order verification | The isolated real-terminal scheduling test produced zero new execution records. Broker execution and management safety were covered with the existing mock-backed tests and a real-account send rejection test. |

## Remaining limitations

- The browser automation host was unavailable. Streamlit route and widget rendering were tested through AppTest, and the running HTTP server was checked separately. The visual layout at individual browser viewport sizes remains unverified.
- Quotes depend on the connected broker. The dashboard distinguishes stale quotes from live ones. ATR, daily movement and the gold chart can remain unavailable until enough closed candles have been analyzed.
- The initial cold-cache scan can take longer than a warmed scan. When a scan is still running, competing cycles are skipped to keep execution serial.
- The launcher reused a working virtual environment during this test. The clean-install branch requires a supported Python interpreter and access to the package index.
