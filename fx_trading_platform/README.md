# FX-Maestro

A modular, layered automated Forex and Gold (`XAUUSD`) trading platform built with Python 3.14, MetaTrader 5 (`MetaTrader5`), SQLite, Pandas, NumPy, Pydantic, Streamlit, Plotly, `mplfinance`, Matplotlib, APScheduler, and Pytest.

## Key Capabilities

- **Broker-Native MT5 Integration**: Automatic terminal detection, reconnection, broker symbol discovery with suffix/prefix resolution (e.g., `EURUSDm`, `XAUUSDm`, `EURUSD.a`, `GOLD`), and live contract specification retrieval (`trade_tick_size`, `trade_tick_value`, `trade_contract_size`, `volume_min/max/step`, `digits`, `trade_stops_level`).
- **Multi-Timeframe Analysis (`D1`, `H4`, `H1`, `M30`, `M15`, `M5`, `M1`)**: Closed-candle processing to prevent repainting, market condition classification, and higher-timeframe bias enforcement.
- **Technical, Structure, Liquidity, Supply/Demand & SMC Engines**: Vectorized EMA 20/50/100/200, SMA, ADX, RSI, MACD, ATR, Bollinger Bands, candlestick price action, HH/HL/LH/LL swing structure, BOS/CHoCH, BSL/SSL liquidity sweeps, fresh/tested Supply & Demand zones, and Fair Value Gaps / Order Blocks / Premium-Discount zones.
- **Dedicated XAUUSD Gold Intelligence**: Session awareness (`ASIAN`, `LONDON`, `LONDON_NY_OVERLAP`, `NEW_YORK`, `ROLLOVER`), ATR volatility regime, spread filters, USD/yield/safe-haven news parsing, and Gold-specific SL buffer & sizing rules.
- **News, Economic Calendar, Fundamental & Currency Strength Engines**: Keyless public central bank & financial RSS ingestion, deduplication, timestamp/staleness filtering, economic surprise tracking, event blackout windows, and 8-currency strength rankings (`USD`, `EUR`, `GBP`, `JPY`, `CHF`, `CAD`, `AUD`, `NZD`). Missing news is explicitly marked `UNAVAILABLE` and never treated as neutral.
- **Unified 100-Point Signal Engine & 19 Strategies**: Independent strategies (`trend_following`, `breakout_retest`, `support_resistance`, `supply_demand`, `smc`, `reversal_trading`) remain enabled by default. Thirteen additional strategies are opt-in under **Settings > Strategies**. Enabled strategies feed a single explainable scoring engine with standardized `M5`/`M1` entry confirmation and structure/ATR SL/TP calculation.
- **Centralized Portfolio Risk & Safe Execution**: Equity-based broker-spec lot sizing, aggregate open risk cap, currency/Gold exposure limits, drawdown & consecutive-loss guards, duplicate prevention, magic-number isolation, **DEMO-by-default** mode, and a mandatory safety block preventing real-money execution without explicit confirmation.
- **Trade Management**. New targets use the signal score and the actual distance between the fill and initial stop. Defaults are 1.5R for weak setups, 2.25R for medium setups, and 3R for strong setups, subject to portfolio and instrument minimums. At 1R the bot can protect break-even and evaluate confirmed reversal evidence. Live monitoring and replay share the decision policy.
- **Local TradingView-Style Chart Screenshots & SQLite Audit Trail**: Dark-theme annotated PNG charts stored in `data/screenshots/{SYMBOL}/{YYYY}/{MM}/` and linked across 15 relational SQLite tables.
- **Causal Backtesting & 10-Page Streamlit Workstation**: Zero-look-ahead simulator with walk-forward split and a dark-theme financial terminal dashboard.

## How the bot makes trading decisions

The [Strategies and Decision Guide](STRATEGIES_AND_DECISIONS.md) lists all 19 strategies and explains how the bot combines their setups with fundamentals, news, currency strength, and risk checks.

## Quick Start

From the project root in Windows PowerShell, with 64-bit Python 3.11–3.14 and MetaTrader 5 installed:

```powershell
.\run.bat
```

The launcher prepares the project virtual environment, verifies dependencies, loads configuration, connects to MT5, initializes SQLite, and starts the local dashboard and trading engine together. The engine schedules the first automatic scan after four minutes and continues every 240 seconds. Use **Controls** to pause or stop the engine. In **Settings → Portfolio Risk**, set **Max Simultaneous Trades** and select **Apply Risk Settings** to apply the cap to the running engine. Press **Ctrl+C** in the launcher console to shut down the terminal.

The default mode is **DEMO**. Sign in to an MT5 demo account for demo execution. Real-account orders still require the existing explicit LIVE confirmation.

### Individual commands

```powershell
# 1. Activate environment
.\.venv\Scripts\Activate.ps1

# 2. Check MT5, symbol discovery, public news, and DB health
python -m fx_trading_platform.main --healthcheck

# 3. Run a single DEMO-safe scan cycle
python -m fx_trading_platform.main --once

# 4. Run causal walk-forward backtest on XAUUSD
python -m fx_trading_platform.main --backtest XAUUSD

# 5. Launch the Streamlit trading workstation
python -m fx_trading_platform.main --dashboard

# 6. Run automated test suite
python -m pytest -v
```

See [FX_TRADING_BOT_IMPLEMENTATION_REPORT.md](FX_TRADING_BOT_IMPLEMENTATION_REPORT.md) and [FX_TRADING_BOT_OPERATIONS_MANUAL.md](FX_TRADING_BOT_OPERATIONS_MANUAL.md) for complete technical and operational documentation.

See [Financial Engineering in FX-Maestro](FINANCIAL_ENGINEERING.md) for the intelligence, research, execution quality, and review workflows, and the [upgrade report](FINANCIAL_ENGINEERING_REPORT.md) for verification results and limitations.

See [Open-position intelligence](OPEN_POSITION_MANAGEMENT.md) for thesis monitoring, adaptive management, broker confirmation, recovery, and validation.
## Windows desktop installer

From the repository root, with x64 Python 3.11–3.14 and Inno Setup 6.3 or later installed, run:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Build-Installer.ps1
```

The build creates `dist\FX-Maestro-Setup.exe`. It includes Python and the application dependencies. The installer uses the Microsoft Edge WebView2 Runtime and may need internet access to install it. Use `-Python` or `-InnoCompiler` to specify executable paths if the defaults differ on your build machine.

Run the installer as an administrator. Select **Start the FX-Maestro service automatically after Windows boots** for delayed automatic startup. Leave it unchecked for manual startup, then use **Start service** in the desktop app. The Start menu and desktop shortcuts open the dashboard in its own window. The trading engine continues running when you close that window. You can stop the background process in Windows Services under **FX-Maestro Trading Service**.

The installed service reads `%ProgramData%\FX-Maestro\.env` and stores its database, logs and generated output under that directory by default. The installation includes `.env.example` in the program directory. To move an existing source installation, stop both copies, then copy your `.env` and the contents of `fx_trading_platform\data` into the installed data layout. Adjust any absolute paths in your configuration and restart the service.

MetaTrader 5 must be installed and able to connect under the Windows service account. The installer uses **Local Service** by default. Set an explicit terminal path and broker credentials in the installed `.env`, and check the service logs before relying on automatic startup. MT5 settings saved under your signed-in Windows profile are separate from the service profile. Desktop alerts appear inside the open FX-Maestro window. Telegram alerts still work while the window is closed. Use a Windows machine whose local users are trusted to access the loopback dashboard.

After editing the source, run the same build command and install the newly generated EXE over the existing installation. Setup stops the old service and switches it to the new application files. The installed data directory is preserved, including when uninstalling.
