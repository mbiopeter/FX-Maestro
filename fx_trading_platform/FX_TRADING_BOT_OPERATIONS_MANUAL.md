# FX & Gold Automated Trading Platform — Operations Manual

## 1. Prerequisites & Installation

- **Operating System**: Windows 10/11 (required by the official `MetaTrader5` Python package).
- **MetaTrader 5 Terminal**: Installed (`C:\Program Files\MetaTrader 5\terminal64.exe`) and running.
- **Python**: Python 3.11–3.14 (64-bit; `MetaTrader5==5.0.6231` provides `win_amd64` wheels through Python 3.14).

### Environment Setup

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install MetaTrader5 pandas numpy pydantic pydantic-settings streamlit plotly mplfinance matplotlib apscheduler pytest requests beautifulsoup4 lxml feedparser python-dotenv six
```

Copy `fx_trading_platform/.env.example` to `.env` in your working directory (or `fx_trading_platform/.env`) and review settings. **Never commit `.env` or credentials.**

---

## 2. MetaTrader 5 & Broker Symbol Setup

1. Open MetaTrader 5 and log in to your **DEMO** account first.
2. Enable **Algo Trading** in the MT5 toolbar (`terminal_info().trade_allowed == True`).
3. Keep Market Watch populated or let `SymbolMapper.discover()` automatically enable and map symbols.
4. **Broker Suffixes & Prefixes**: `SymbolMapper` automatically resolves broker conventions such as `EURUSDm`, `EURUSD.a`, `EURUSD.pro`, `GOLD`, and `XAUUSDm` while prioritizing standard symbols (`XAUUSDm` over `XAUUSD247m`).
5. **Broker Specifications**: Lot sizing and price normalization always read live `symbol_info()` attributes (`trade_tick_size`, `trade_tick_value`, `trade_contract_size`, `volume_min`, `volume_max`, `volume_step`, `digits`, `trade_stops_level`).

---

## 3. Running in DEMO Mode (Default)

Run a healthcheck first:
```powershell
.\.venv\Scripts\python.exe -m fx_trading_platform.main --healthcheck
```

Run a single scan/analysis cycle:
```powershell
.\.venv\Scripts\python.exe -m fx_trading_platform.main --once
```

Run continuous automated scanning with APScheduler:
```powershell
.\.venv\Scripts\python.exe -m fx_trading_platform.main --run --interval 60
```

Launch the dark-theme Streamlit workstation:
```powershell
.\.venv\Scripts\python.exe -m fx_trading_platform.main --dashboard
```

Run historical walk-forward backtesting:
```powershell
.\.venv\Scripts\python.exe -m fx_trading_platform.main --backtest XAUUSD
```

---

## 4. Dashboard Workstation Guide

The Streamlit dashboard provides 10 pages in the left sidebar:
- **A. Trading Overview**: Balance, Equity, Floating P/L, Today's Realized P/L, Daily Drawdown, Margin Level, Bot/MT5 Status, recent signals and risk events.
- **B. Live Market Monitor**: Separate tables for **Precious Metals** (`XAUUSD`, `XAGUSD`) and **Forex Pairs**, showing Bid/Ask, Spread, D1/H4 & H1/M15 bias, Market Condition, Fundamental summary, Currency Strength, and Signal Confidence.
- **C. Trading Signals**: Filterable `BUY`/`SELL`/`WAIT`/`REJECT` signals with full 100-point score breakdowns, rejection explanations, and annotated PNG charts.
- **D. News & Fundamental**: Currency Strength rankings (`1..8`), upcoming/released economic calendar surprises, and financial news feed.
- **E. Open Positions**: Live bot-managed positions (filtered by `MT5_MAGIC_NUMBER`).
- **F. Performance Analytics**: Metrics strictly separated between `DEMO`, `LIVE`, and `BACKTEST` (Win Rate, Profit Factor, Expectancy, Avg R-Multiple, Max Drawdown, Sharpe, Forex vs Gold).
- **G. Strategy Management**: Enable/disable each of the 6 strategies and adjust minimum signal score.
- **H. System Configuration**: Configure risk %, max open risk %, simultaneous positions, drawdown limits, and news blackout windows.
- **I. Trade Journal**: Searchable audit trail linking signals, executions, outcomes, and lifecycle screenshots.
- **J. System Health & Controls**: MT5, news, calendar, DB, and scheduler health, plus **Start**, **Pause**, **Resume**, **Stop**, **EMERGENCY STOP**, and separate confirmed **Close All Bot Positions**.

---

## 5. Risk Settings & Safety Rules

Default conservative risk limits (configurable in `.env` or Page H):
- Risk per trade: `0.5%` of equity
- Max aggregate open risk: `2.0%`
- Max simultaneous positions: `5`
- Daily loss limit: `3.0%`
- Max drawdown: `8.0%`
- Minimum Risk/Reward: `1:2.0`
- Max consecutive losses before guard triggers: `4`
- Gold (`XAUUSD`) trading hours: `01:00–21:00 UTC` (excludes rollover widening) and max spread `$0.55`.

---

## 6. Activating LIVE Trading (Explicit Confirmation Required)

By default, `TRADING_MODE=DEMO`. Even if you set `TRADING_MODE=LIVE`, `OrderExecutor` **refuses** to send orders to a `REAL` MT5 account unless:
1. You have completed empirical backtesting AND DEMO forward-testing validation.
2. In `.env`, you explicitly set BOTH:
   ```ini
   TRADING_MODE=LIVE
   LIVE_TRADING_CONFIRMATION=I_CONFIRM_LIVE_TRADING
   ```
3. Account equity is sufficient for the broker's minimum `0.01` lot risk at the trade's Stop Loss distance (if equity is too small, `PortfolioRiskManager` rejects the trade rather than violating risk %).

---

## 7. Emergency Procedures

- **Emergency Stop**: Click **EMERGENCY STOP** on Page J (or call `orchestrator.emergency_stop()`). This immediately halts all new trade entries and logs a `CRITICAL` event in `risk_events`, while **preserving existing open positions** and manual trades.
- **Closing All Bot Positions**: Kept as a **separate** action on Page J requiring typing the exact token `CONFIRM_CLOSE_ALL_BOT_POSITIONS`. Unrelated manual trades (different magic number) are never touched.
- **MT5 Disconnection**: If MT5 disconnects, the bot immediately halts new entries, preserves existing positions, notifies the user, and retries connection on subsequent cycles.

---

## 8. Troubleshooting

| Symptom | Cause | Resolution |
|---|---|---|
| `SAFETY BLOCK: Connected MT5 account is REAL/LIVE...` | MT5 terminal is logged into a REAL account while bot is in `DEMO` mode | Switch MT5 terminal to a DEMO account for testing, or explicitly confirm LIVE mode only when ready |
| `Account equity too small for min lot 0.01` | Equity * `risk_per_trade_pct` is smaller than 1 micro-lot risk at SL distance | Fund DEMO/LIVE account appropriately or review risk settings |
| `MT5 initialize failed` | MT5 terminal not running or wrong `MT5_TERMINAL_PATH` | Launch `terminal64.exe`, log in, and enable Algo Trading |
| News `UNAVAILABLE` | Public RSS feeds unreachable or offline | Check internet/firewall; bot continues safely without assuming neutral news |
| `pytest` Windows Temp `PermissionError` | Restricted OS temp folder | `pytest.ini` configures `--basetemp=.pytest_tmp` automatically |
