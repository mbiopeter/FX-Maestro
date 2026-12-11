# FX-Maestro

<img src="dashboard/assets/fx-maestro.png" alt="FX-Maestro logo" width="96">

A modular, layered automated Forex and Gold (`XAUUSD`) trading platform built with Python 3.14, MetaTrader 5 (`MetaTrader5`), SQLite, Pandas, NumPy, Pydantic, Streamlit, Plotly, `mplfinance`, Matplotlib, APScheduler, and Pytest.

[Install and update](#windows-desktop-installer) · [Dashboard walkthrough](#dashboard-walkthrough) · [Run from source](#quick-start) · [Troubleshooting](#troubleshooting)

## Key Capabilities

- **Broker-Native MT5 Integration**: Automatic terminal detection, reconnection, broker symbol discovery with suffix/prefix resolution (e.g., `EURUSDm`, `XAUUSDm`, `EURUSD.a`, `GOLD`), and live contract specification retrieval (`trade_tick_size`, `trade_tick_value`, `trade_contract_size`, `volume_min/max/step`, `digits`, `trade_stops_level`).
- **Multi-Timeframe Analysis (`D1`, `H4`, `H1`, `M30`, `M15`, `M5`, `M1`)**: Closed-candle processing to prevent repainting, market condition classification, and higher-timeframe bias enforcement.
- **Technical, Structure, Liquidity, Supply/Demand & SMC Engines**: Vectorized EMA 20/50/100/200, SMA, ADX, RSI, MACD, ATR, Bollinger Bands, candlestick price action, HH/HL/LH/LL swing structure, BOS/CHoCH, BSL/SSL liquidity sweeps, fresh/tested Supply & Demand zones, and Fair Value Gaps / Order Blocks / Premium-Discount zones.
- **Dedicated XAUUSD Gold Intelligence**: Session awareness (`ASIAN`, `LONDON`, `LONDON_NY_OVERLAP`, `NEW_YORK`, `ROLLOVER`), ATR volatility regime, spread filters, USD/yield/safe-haven news parsing, and Gold-specific SL buffer & sizing rules.
- **News, Economic Calendar, Fundamental & Currency Strength Engines**: Keyless public central bank & financial RSS ingestion, deduplication, timestamp/staleness filtering, economic surprise tracking, event blackout windows, and 8-currency strength rankings (`USD`, `EUR`, `GBP`, `JPY`, `CHF`, `CAD`, `AUD`, `NZD`). Missing news is explicitly marked `UNAVAILABLE` and never treated as neutral.
- **Unified 100-Point Signal Engine & 19 Strategies**: Independent strategies (`trend_following`, `breakout_retest`, `support_resistance`, `supply_demand`, `smc`, `reversal_trading`) remain enabled by default. Thirteen additional strategies are opt-in under **Settings > Strategies**. Enabled strategies feed a single explainable scoring engine with standardized `M5`/`M1` entry confirmation and structure/ATR SL/TP calculation.
- **Centralized Portfolio Risk & Safe Execution**. Equity-based lot sizing, aggregate open risk and exposure limits, drawdown and consecutive-loss guards, duplicate prevention, magic-number isolation, and an account type check against the selected DEMO or LIVE mode.
- **Trade Management**. Entries use a structural stop and an objective at opposing liquidity, a swing, or a zone. Break-even, trailing, dynamic TP, partial exits and reversal monitoring are enabled for fresh configurations. Reward-to-risk filters entries and measures performance. Live monitoring and replay share the decision policy.
- **Local TradingView-Style Chart Screenshots & SQLite Audit Trail**. Annotated charts under `data/screenshots/` link to the signals and trades stored in SQLite.
- **Causal Backtesting & Trading Workstation**. Run a walk-forward simulator and inspect results alongside the live dashboard, operational controls, and trade journal.

## How the bot makes trading decisions

The [Strategies and Decision Guide](STRATEGIES_AND_DECISIONS.md) lists all 19 strategies and explains how the bot combines their setups with fundamentals, news, currency strength, and risk checks.

## Quick Start

Start MT5, sign in to the intended account, and keep it open. In MT5, enable algorithmic trading and clear **Disable automated trading through the external Python API** if you want FX-Maestro to place orders.

### Windows

Install x64 Python 3.11–3.14 and MetaTrader 5. From the repository root in PowerShell, run:

```powershell
.\run.bat
```

The launcher prepares `.venv`, installs dependencies as needed, and starts the engine and local dashboard. Open `http://127.0.0.1:8501` if the dashboard does not open automatically. Press **Ctrl+C** in PowerShell to stop the terminal. If you installed the packaged desktop app instead, open **FX-Maestro** from the Start menu. [Windows desktop installer](#windows-desktop-installer)

`run.bat` follows the account already signed in to MT5, including real accounts. Sign in to the intended account before launching. Restart FX-Maestro after switching accounts in MT5. Both account types use the same strategy, risk, and management rules. See [account selection and restart recovery](FX_TRADING_BOT_OPERATIONS_MANUAL.md#6-account-selection-and-restart-recovery) for launch variants and how offline closures appear in the journal.

### Linux and macOS

FX-Maestro uses MetaQuotes' Windows x64 Python package for broker access. Run Windows x64 Python and the MT5 desktop terminal in the same Wine prefix. [MetaTrader5 package files](https://pypi.org/project/metatrader5/5.0.6231/#files)

Download the Windows x64 Python installer for Python 3.11–3.14. The examples use Python 3.12. In the installer, select a custom installation path of `C:\Python312` and include pip. If you choose a different directory, export `FX_WINE_PYTHON` with the Windows path to its `python.exe`. [Python downloads for Windows](https://www.python.org/downloads/windows/)

#### Linux

Install MT5 using the MetaQuotes Linux installer and sign in to the account you want FX-Maestro to use. Its standard Wine prefix is `$HOME/.mt5`. Run the Python installer in that prefix, then run the health check and start the terminal from the repository root. Replace the installer path with your download's actual path. [MT5 on Linux](https://www.metatrader5.com/en/terminal/help/start_advanced/install_linux)

```sh
export WINEPREFIX="$HOME/.mt5"
wine /path/to/python-3.12-amd64.exe
sh run.sh --healthcheck
sh run.sh
```

##### Automatic startup on Ubuntu

Run setup from the repository root as the same Linux user who installed MT5. Keep the checkout and Wine prefix on filesystems available at boot. The installer derives the service user from the account invoking `sudo`, and systemd supplies that user's home directory. The unit waits for `network-online.target` and uses a private Xvfb display, so it can run before login on a machine without a desktop session.

```sh
sudo apt-get install xvfb xauth
# If the project uses a .env file, restrict access before starting.
[ ! -e .env ] || chmod 600 .env
sh run.sh --healthcheck
sudo sh service.sh install
sudo sh service.sh enable --now
sh service.sh status
sudo sh service.sh logs -n 100 --no-pager
```

The health check reports the signed-in account mode, dependencies and database health without scheduling a scan or sending an order. Sign in to the account you want in MT5 and save the sign-in in this Wine prefix. Automatic account selection uses the saved MT5 account. Explicit `--mode DEMO` and `--mode LIVE` still check the requested account mode.

Close the interactive FX-Maestro and desktop MT5 before starting the service. The service scans every four minutes using the existing risk checks, locks, and position reconciliation. It selects the account at startup and logs whether it is in DEMO or LIVE mode. **A signed-in real account can receive real orders.** To switch accounts, stop FX-Maestro, sign in to the desired account in MT5, and restart FX-Maestro. The service runs without a dashboard. Stop it before opening the interactive terminal in the same prefix. The existing interactive dashboard command is `sh run.sh`.

| Action | Command |
| --- | --- |
| Install or refresh the unit from this checkout | `sudo sh service.sh install` |
| Start now | `sudo sh service.sh start` |
| Restart after a configuration change | `sudo sh service.sh restart` |
| Enable at boot and start now | `sudo sh service.sh enable --now` |
| Show service state | `sh service.sh status` |
| Follow application and Wine logs | `sudo sh service.sh logs -f` |
| Read the previous boot's application logs | `sudo sh service.sh logs -b -1` |
| Read systemd's service lifecycle messages | `sudo journalctl -u fx-maestro.service -b` |
| Stop, disable and remove the unit | `sudo sh service.sh uninstall` |

###### Stop the background service

From the repository root, run `sudo sh service.sh stop` to stop the trading engine now and keep automatic startup enabled for the next boot. Run `sudo sh service.sh disable --now` to stop the engine and disable automatic startup. Check the result with `sh service.sh status`. A stopped service shows `inactive (dead)`.

###### Verify MT5 startup

The service starts MetaTrader 5 in its private Wine display if the terminal is closed, then connects to the saved broker account. After starting or restarting the service, run `sudo sh service.sh logs -b -n 100 --no-pager` and look for `Connected to MT5` and the expected DEMO or LIVE mode.

The service allows a newly opened terminal up to 20 seconds to sign in to the broker after MT5 initializes. It restarts 30 seconds after an unexpected exit. The scheduler retries MT5 connectivity during an outage and reconciles positions when cycles resume. On an orderly stop, it waits for the in-flight cycle and disconnects from MT5. systemd cleans up remaining processes after the supervisor exits or the two-minute stop deadline is reached. Paused and emergency-stopped states in the database are restored by the boot engine. Reinstallation and removal preserve the database, Wine prefix, logs and any administrator drop-ins.

If startup fails, check both journals in the table and the rotating application log in the configured logs directory. Run the service's headless health check while the service is stopped.

```sh
runtime_dir=$(mktemp -d)
RUNTIME_DIRECTORY="$runtime_dir" sh packaging/linux/start-service.sh --healthcheck
rm -f -- "$runtime_dir/xvfb.log" "$runtime_dir/stop"
rmdir "$runtime_dir"
```

- **Missing prefix or Python**. Confirm `$HOME/.mt5/system.reg` and `$HOME/.mt5/drive_c/Python312/python.exe` exist under the service user's home. The launcher checks for x64 Windows Python and creates or repairs the Wine virtual environment's dependencies as needed. Bootstrap can require internet access.
- **Missing MT5 executable**. The launcher checks the standard MetaTrader 5 paths in the prefix. For a broker-branded installation, set `MT5_TERMINAL_PATH` to the Windows path of its `terminal64.exe` in the project `.env`.
- **Wrong account or no broker connection**. Check the retained health output and sign in to the intended account in the same prefix. If networking is slow at boot, check that the wait-online unit for your network manager is active.
- **Custom Wine settings**. The service ignores shell startup files. Use `sudo systemctl edit fx-maestro.service` to set non-secret overrides such as `Environment="WINEPREFIX=/absolute/path"` or `Environment="FX_WINE=/absolute/path/to/wine"` under `[Service]`. For a Windows Python path in a unit file, double each backslash, for example `Environment="FX_WINE_PYTHON=C:\\Python312\\python.exe"`. Restart the service after editing. Override `WINEDEBUG` there when you need additional Wine diagnostics.

#### macOS

Install the macOS edition of MT5 and sign in to a demo account. Use the Wine prefix created by that installer and set `FX_WINE` to the path to its Wine executable, or to an x64-capable Wine executable that can use the same prefix. On Apple Silicon, Wine must be able to run both MT5 and Windows Python as x64 applications. Run these commands from the repository root with your actual Wine executable and Python installer paths. [MT5 on macOS](https://www.metatrader5.com/en/terminal/help/start_advanced/install_mac)

```sh
export WINEPREFIX="$HOME/Library/Application Support/net.metaquotes.wine.metatrader5"
export FX_WINE="/path/to/wine"
"$FX_WINE" /path/to/python-3.12-amd64.exe
sh run.sh --healthcheck --mode DEMO
sh run.sh
```

On Linux and macOS, set the same Wine environment in each new shell. Run the Python installer once. The launcher creates `.venv-wine` on first use and starts the interactive terminal. Linux follows the signed-in account by default. macOS defaults to **DEMO**. Open `http://127.0.0.1:8501` in your browser. Press **Ctrl+C** in the shell to stop FX-Maestro. For other CLI commands, pass the flags after `sh run.sh`.

On all three systems, the terminal schedules its first automatic scan after four minutes and continues every 240 seconds. Use **Controls** in the dashboard to pause or stop scans. Friday follows the normal UTC session windows. Orders still require an open broker market and must pass the same spread, news, and portfolio checks as on other trading days.

### Individual commands

```powershell
# 1. Activate environment
.\.venv\Scripts\Activate.ps1

# 2. Check MT5, symbol discovery, public news, and DB health
python -m fx_trading_platform.main --healthcheck

# 3. Run a single scan and allow orders on a matching demo account
python -m fx_trading_platform.main --once --mode DEMO

# 4. Run causal walk-forward backtest on XAUUSD
python -m fx_trading_platform.main --backtest XAUUSD

# 5. Launch the Streamlit trading workstation
python -m fx_trading_platform.main --dashboard

# 6. Run automated test suite
python -m pytest -v
```

See [FX_TRADING_BOT_IMPLEMENTATION_REPORT.md](FX_TRADING_BOT_IMPLEMENTATION_REPORT.md) and [FX_TRADING_BOT_OPERATIONS_MANUAL.md](FX_TRADING_BOT_OPERATIONS_MANUAL.md) for complete technical and operational documentation.

See [Financial Engineering in FX-Maestro](FINANCIAL_ENGINEERING.md) for the intelligence, research, execution quality, and review workflows, and the [upgrade report](FINANCIAL_ENGINEERING_REPORT.md) for verification results and limitations.

Reviewed DEMO and LIVE trades contribute to the shared setup-experience filter. Consistently adverse evidence can defer marginal entries in either mode when that filter is enabled. Fills, performance reports and score calibration stay separate by ledger. See [Learning from completed trades](FINANCIAL_ENGINEERING.md#learning-from-completed-trades).

See [Open-position intelligence](OPEN_POSITION_MANAGEMENT.md) for thesis monitoring, adaptive management, broker confirmation, recovery, and validation.

## Windows desktop installer

![FX-Maestro desktop startup animation showing a simulated candlestick chart](docs/screenshots/startup.webp)

### Build and install

From the repository root, run the following command with x64 Python 3.11–3.14 and Inno Setup 6.3 or later available on the build machine.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Build-Installer.ps1
```

The build creates `dist\FX-Maestro-Setup.exe` with Python and the application dependencies bundled. Setup installs the Microsoft Edge WebView2 Runtime if needed and may require internet access for that step. Use `-Python` or `-InnoCompiler` to specify executable paths on your build machine.

1. Run Setup as an administrator. Select **Start the FX-Maestro service automatically after Windows boots** for delayed automatic startup. Leave it unchecked to control the service manually.
2. Create `%ProgramData%\FX-Maestro\.env` using the `.env.example` shipped in the program directory. Set the MT5 terminal path, broker account settings and matching `TRADING_MODE`. The service uses the **Local Service** Windows account, which has its own MT5 profile and configuration.
3. Start or restart **FX-Maestro Trading Service** in Windows Services after configuring the account. For manual startup you can also run `Start-Service FXMaestro` in an administrator PowerShell session.
4. Open FX-Maestro from Start or the desktop. While the dashboard connects, the startup window illustrates how market data flows through signal analysis, risk checks, and trade monitoring. When the dashboard opens, it fills the app window. The engine continues running when you close it.

### Update, migrate, and uninstall

Rebuild after editing the source and run the new EXE over the installed copy. Setup stops the service and points it at the new release. For manual startup, start the service again after updating. For either startup mode, confirm that the desktop opens and **Controls** shows the expected account and trading mode.

The installed configuration, database, screenshots, backtests, and logs live under `%ProgramData%\FX-Maestro` by default. Updates and uninstall preserve that folder. To migrate from a source checkout, stop both copies, copy the source `.env` into the installed data directory, copy the contents of `fx_trading_platform\data` into its `data` subfolder, and review any absolute paths in the configuration before restarting.

### Import closed trades from the browser

To keep the desktop database and add only closed trade history from the browser, run the import from an administrator PowerShell session at the repository root.

```powershell
.\.venv\Scripts\python.exe .\packaging\windows\import_trade_history.py .\fx_trading_platform\data\trading_platform.db
```

The import backs up the installed database before adding closed trades and linked audit records. It skips trade IDs and broker tickets already present. Use `--destination` if your service uses a custom database path. Historical screenshot links retain their original file paths. Open **Journal** and select the original trading mode to view the imported records.

### Troubleshooting

| Symptom | What to check |
| --- | --- |
| The startup screen reports that the service is stopped | Open `services.msc`, select **FX-Maestro Trading Service**, and start it. Review its startup type if it should start at boot. |
| The startup animation persists | Inspect `%ProgramData%\FX-Maestro\logs`. Verify that MetaTrader 5 can initialize from the service account and that the installed `.env` points to the intended terminal and broker. |
| `run.bat` reports a history lookup missing `date_from` and `date_to` | Use a checkout containing the production history-adapter fix in `851b0ac` or later. Startup can then look up missing positions by their MT5 position ID. |
| The desktop window reports a WebView2 error | Check that the Microsoft Edge WebView2 Runtime is installed, then reopen FX-Maestro. |
| The trading engine appears paused or stopped inside the dashboard | Open **Controls** and inspect the bot state. Windows service state and bot scanning state are independent. |

Desktop alerts appear inside the open FX-Maestro window. Telegram delivery continues while the window is closed if you configured it. Run the service on a machine whose local users are trusted to access the loopback dashboard.

## Dashboard walkthrough

The screenshots use a mock MetaTrader account and synthetic market data.

### Overview

![Overview showing the price workspace and account summary](docs/screenshots/overview.webp)

Check account and portfolio metrics, select an instrument and chart interval, and read the status strip for MT5 connectivity and the next scheduled scan.

### Markets

![Markets showing Forex and gold instruments](docs/screenshots/markets.webp)

Compare broker symbols, bids and asks, quote freshness, spreads, trends across time frames, and the last signal for each instrument.

### Signals

![Signals showing filters and the signal feed](docs/screenshots/signals.webp)

Filter the recorded decisions and open a signal to inspect the score, strategy, entry reasons, and risk evidence.

### Intelligence

![Intelligence showing market context and calendar views](docs/screenshots/intelligence.webp)

Review the news and economic calendar, currency strength, and financial research. Check availability before interpreting an empty feed.

### Positions

![Positions showing the open-position workspace](docs/screenshots/positions.webp)

Review tracked exposure, position charts, current stops and targets, and management decisions for open positions.

### Performance

![Performance showing the historical backtest controls](docs/screenshots/performance.webp)

Review execution and performance metrics. Select an instrument and run a causal historical backtest to inspect training, validation, and test results.

### Journal

![Journal showing trade history and audit controls](docs/screenshots/journal.webp)

Inspect saved trades and the associated signal, execution, management history, and screenshots where available.

### Settings

![Settings showing strategy and risk configuration](docs/screenshots/settings.webp)

Review the enabled strategies, signal thresholds, position management, and portfolio risk limits. Apply changes from the relevant panel.

### Controls

![Controls showing trading engine actions and system diagnostics](docs/screenshots/controls.webp)

Start, pause, resume, or stop scheduled scans and review diagnostics. The emergency stop blocks new entries. Closing positions is a separate action that requires confirmation.
