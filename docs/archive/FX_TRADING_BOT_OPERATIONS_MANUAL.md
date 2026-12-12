> **Historical snapshot.** Commands, metrics and safeguards may have changed. Use the [current guides](../README.md) for operations.

# FX & Gold Automated Trading Platform — Operations Manual

## 1. Prerequisites & Installation

- **Operating System**: Windows 10/11 (required by the official `MetaTrader5` Python package).
- **MetaTrader 5 Terminal**: Installed (`C:\Program Files\MetaTrader 5\terminal64.exe`) and running.
- **Python**: Python 3.11–3.14 (64-bit; `MetaTrader5==5.0.6231` provides `win_amd64` wheels through Python 3.14).

### Configuration

Run the launcher from the repository root. Optional overrides can go in the root `.env` file or in your PowerShell environment. Process variables take precedence over matching file keys. When the MT5 terminal is already signed in, leaving the credential fields empty allows the connector to use the current broker session. For broker-specific configuration, use `MT5_TERMINAL_PATH` and, when needed, `MT5_LOGIN`, `MT5_SERVER`, and `MT5_PASSWORD`. Keep credentials out of Git.

---

## 2. MetaTrader 5 & Broker Symbol Setup

1. Open MetaTrader 5 and log in to your **DEMO** account first.
2. Enable **Algo Trading** in the MT5 toolbar (`terminal_info().trade_allowed == True`).
3. Keep Market Watch populated or let `SymbolMapper.discover()` automatically enable and map symbols.
4. **Broker Suffixes & Prefixes**: `SymbolMapper` automatically resolves broker conventions such as `EURUSDm`, `EURUSD.a`, `EURUSD.pro`, `GOLD`, and `XAUUSDm` while prioritizing standard symbols (`XAUUSDm` over `XAUUSD247m`).
5. **Broker Specifications**: Lot sizing and price normalization always read live `symbol_info()` attributes (`trade_tick_size`, `trade_tick_value`, `trade_contract_size`, `volume_min`, `volume_max`, `volume_step`, `digits`, `trade_stops_level`).

---

## 3. Starting FX-Maestro

Open PowerShell in the project root and run:

```powershell
.\run.bat
```

The launcher creates or reuses `.venv`, checks the dependency manifest and package compatibility, and installs missing dependencies. Python then loads settings, initializes and checks SQLite, connects to MT5, discovers broker instruments, refreshes intelligence, and starts the dashboard and scheduler in the same process. Open the localhost URL printed in the console if the dashboard does not open automatically.

- `run.bat` follows the account signed in to MT5 at launch. It selects **DEMO** or **LIVE** before checking open positions and starting scheduled trading.
- The scheduler starts its first scan after **240 seconds** and repeats every four minutes. Restarting the engine from **Controls** retains the cadence.
- A scan blocked before work begins by an unavailable MT5 connection or an occupied scan lock gets one retry after 15 seconds when it fits before the next regular scan. A scan that already processed instruments is not replayed. The footer clock and countdown update every second while the dashboard is open.
- A second launcher or scheduler targeting the same database fails with an ownership message. If a scan is already running, a competing manual scan reports that it was skipped.
- Close the terminal with **Ctrl+C** in its PowerShell window. Closing the dashboard browser tab leaves the engine running. **Stop** in the dashboard stops scheduled scans and leaves the dashboard available.
- On startup failure, read the console error. For MT5 failures, check that the installed terminal can connect to the broker and that the account is signed in. The terminal's **Controls** page shows MT5, database, intelligence and scheduler status.

Individual commands remain available for diagnostics or standalone use:

```powershell
.\.venv\Scripts\python.exe -m fx_trading_platform.main --healthcheck
.\.venv\Scripts\python.exe -m fx_trading_platform.main --once
.\.venv\Scripts\python.exe -m fx_trading_platform.main --run --interval 240
.\.venv\Scripts\python.exe -m fx_trading_platform.main --dashboard
.\.venv\Scripts\python.exe -m fx_trading_platform.main --backtest XAUUSD
.\.venv\Scripts\python.exe -m pytest -q
```

Use `run.bat` when the dashboard needs to control the continuously running engine. A separately launched dashboard creates its own service instance.

On Ubuntu, run `sudo sh service.sh stop` from the repository root to stop the background trading engine until the next boot or manual start. Use `sudo sh service.sh disable --now` to stop it and turn off automatic startup. Check the service state with `sh service.sh status`. See the [Ubuntu boot service instructions](../deployment.md#automatic-startup-on-ubuntu) for log commands.

---

## 4. Dashboard Workstation Guide

The sticky navigation contains nine workstation views. A combined marquee below it shows currency strength, news, and the economic calendar.

On **Overview**, use **Workspace layout** to choose the Market Watch dock or place the chart above the side panels. The same menu adjusts the chart height. Choose a symbol and timeframe in the chart toolbar. Overview and Positions use TradingView Lightweight Charts with MT5 forming candles, refreshed at the dashboard interval. The Positions view marks the selected position's recorded fill. If the live feed is unavailable, the chart labels any cached candles it displays. The bottom status bar shows the connection, execution mode, engine state, feed availability, and time until the next scheduled scan.

| View | What you can see or do |
| --- | --- |
| Overview | Account equity, balance, realized and floating P/L, exposure and win rate. Monitor forex quotes, spot gold, positions, market sessions, currency strength, signals and risk events. |
| Markets | Inspect live bid/ask, spread, last closed daily move, hourly ATR, multi-timeframe bias, fundamental context and confidence for forex and metals. |
| Signals | Filter decisions, inspect score details and view signal screenshots. |
| Intelligence | Refresh public news and the economic calendar. Inspect rankings, scheduled and released events, and financial headlines. |
| Positions | Track broker updates for bot-managed trades and view recorded open risk. |
| Performance | Inspect DEMO and LIVE ledgers and run historical backtests. |
| Journal | Search and page through trades. Inspect full-width candles around the recorded fill, long or short markers, stop and target levels, and archived analysis screenshots. |
| Settings | Set the maximum simultaneous trades and other portfolio limits, manage strategies, configure news blackouts and session checks, and inspect startup settings. |
| Controls | Inspect system health, start, pause, resume or stop the engine, invoke emergency stop, or explicitly confirm closing bot-managed positions. |

Open dashboard sessions refresh quotes, the overview, positions, and the ticker at the configured dashboard interval, which defaults to 10 seconds. The news refresh interval still controls fetching from external providers. Signals, ATR and currency-strength rankings update when scans provide new analysis. The displayed daily move compares the bid with the last closed daily candle available to the engine. Session labels show indicative regional trading hours. Broker tick freshness is shown separately.

Settings forms apply changes to the running engine. **Apply Risk Settings** also saves a SQLite snapshot for audit. After a full restart, the engine loads startup configuration again.

Use **Prev** and **Next** under tables with multiple pages. The Journal displays one chart for the selected trade with its recorded rationale below. Drag the chart to review up to 600 cached candles and use the layer buttons to toggle available overlays. **Fit history** shows the loaded history. Earlier candles provide context while the archived EMAs start at the original analysis window. Older trades use the saved analysis image when available, or historical candles with the recorded levels.

---

## 5. Risk Settings & Safety Rules

Default conservative risk limits (configurable in `.env` or Settings):
- Risk per trade: `0.5%` of equity
- Max aggregate open risk: `2.0%`
- Max simultaneous positions: `5`
- Daily loss limit: `3.0%`
- Max drawdown: `8.0%`
- Minimum reward-to-risk for entry: `1.5` in the settings model, or `2.0` if you use the supplied `.env.example` value. Instrument rules can require more.
- Max consecutive losses before guard triggers: `4`
- Gold (`XAUUSD`) trading hours: `01:00–21:00 UTC` (excludes rollover widening) and max spread `$0.55`.

---

### Strategies and trade management

Open **Settings > Strategies** and select the strategies to use. Each card shows its conditions, default or saved state, and, for opt-in strategies, its candle lookback. Use **Select all**, **Deselect all**, or **Restore defaults** to edit the selection, then select **Save strategy settings**. The six original strategies are the defaults. Saving an empty selection suspends candidate generation and preserves management of open positions. The next live scan and backtest read the saved selection, lookbacks, and score settings from the same SQLite database.

**Settings > Trade Management** controls break-even, trailing, target expansion, and reversal evidence. Fresh configurations enable these options. Entry stops and targets come from market structure and remain at their absolute prices through fill slippage. The minimum reward-to-risk in Risk Settings filters entries and does not calculate prices.

A favourable move of at least one M5 ATR can arm profitable reversal monitoring. Break-even needs a protected swing or a favourable structure break, while a partial exit requires proximity to a structural objective or confirmed opposition. An intelligent exit defaults to at least 65 points, three evidence types, and two consecutive closed M5 candles. Broker checks, the selected account mode, and spread restrictions still apply. The ledger keeps original risk for realized R after commission and swap.

### Historical replay

Use **Performance > Run Causal Historical Backtest** for a single replay or use the CLI for chronological walk-forward segments. Supply closed D1, H4, H1, M30, M15, and M5 candles. M1 provides optional refinement. The application's broker replay uses downloaded MT5 bid bars, cached high-impact calendar windows, and current broker contract settings. Python callers can supply point-in-time fundamentals, currency strength, and Gold context through the backtest API.

Replay uses the previous M5 spread when present and the broker specification as a fallback. It assumes stops execute first when OHLC touches both stop and target, applies adverse slippage to stops and market orders, and charges commission and prorated swap. It processes management at the next M5 open with information available at that time. It approximates broker margin and does not reproduce an account's changing tick values, bid/ask paths within candles, or order-book fills.

## 6. Account selection and restart recovery

Sign in to the intended MetaTrader account before launching. The same strategies, setup-experience filter, risk checks and management rules apply on demo and real accounts. Fills and account results stay in their respective DEMO and LIVE ledgers.

| Launch method | Account selection |
| --- | --- |
| `.\run.bat` or `python -m fx_trading_platform.main --terminal` | Attaches without sending configured `MT5_LOGIN`, `MT5_PASSWORD` or `MT5_SERVER`. Reads the signed-in account and selects DEMO or LIVE before reconciliation. |
| `--terminal --mode DEMO` or `--terminal --mode LIVE` | Requires an account whose type matches the explicit mode. Uses configured MT5 connection settings. |
| Standalone `--run`, `--once`, `--dashboard` or installed Windows service | Uses its configured connection and mode, with DEMO as the mode default. The installed service uses its separate Windows account and MT5 profile. |

`run.bat` binds the running process to the startup account. If you change accounts in MT5, close FX-Maestro and launch it again. The automatic launcher needs no LIVE confirmation token. The selected MT5 account still needs trading permission for orders.

### Trades that close while FX-Maestro is offline

At startup and on subsequent scans, FX-Maestro compares tracked open trades in the active ledger with MT5 positions. It looks up a missing position by its MT5 position ID and marks the local trade **Closed** once the entry and exit deals account for the full volume. Until the final deal appears, the next reconciliation checks again.

In **Journal**, select the original execution ledger. The trade preserves gross realized P&L, commission, swap, the final exit price and time, and the broker's comment when provided. Earlier partial exits contribute to the totals. Net result and realized R use the recorded costs and original risk where available. Broker-held protection continues to apply while the application is offline. See [broker confirmation and recovery](../position-management.md#broker-confirmation-and-recovery) for pending amendments and [learning from completed trades](../quantitative-learning.md#learning-from-completed-trades) for reviewed outcomes.

---

## 7. Emergency Procedures

- **Emergency Stop**: Click **EMERGENCY STOP** on Page J (or call `orchestrator.emergency_stop()`). This immediately halts all new trade entries and logs a `CRITICAL` event in `risk_events`, while **preserving existing open positions** and manual trades.
- **Closing All Bot Positions**: Kept as a **separate** action on Page J requiring typing the exact token `CONFIRM_CLOSE_ALL_BOT_POSITIONS`. Unrelated manual trades (different magic number) are never touched.
- **MT5 Disconnection**: If MT5 disconnects, the bot immediately halts new entries, preserves existing positions, notifies the user, and retries connection on subsequent cycles.

---

## 8. Troubleshooting

| Symptom | Cause | Resolution |
|---|---|---|
| Account unavailable or `SAFETY BLOCK` after changing MT5 login | The running bot is bound to the account it started with | Restart `run.bat` with the intended account already signed in |
| `SAFETY BLOCK` on an explicitly configured launch | The MT5 account type differs from the selected mode or trading is disabled | Check the login, selected mode and MT5 trading permission |
| Position is absent in MT5 but remains open in Journal | The history lookup has yet to account for the entire position volume | Check MT5 account history and allow the next reconciliation to check the final deal |
| `history_deals_get()` reports missing `date_from` and `date_to` | An older production adapter requires dates for a position-ID lookup | Use `851b0ac` or a later revision and restart |
| `Account equity too small for min lot 0.01` | Equity * `risk_per_trade_pct` is smaller than 1 micro-lot risk at SL distance | Fund DEMO/LIVE account appropriately or review risk settings |
| `MT5 initialize failed` | MT5 terminal not running or wrong `MT5_TERMINAL_PATH` | Launch `terminal64.exe`, log in, and enable Algo Trading |
| News `UNAVAILABLE` | Public RSS feeds unreachable or offline | Check internet/firewall; bot continues safely without assuming neutral news |
| `pytest` Windows Temp `PermissionError` | Restricted OS temp folder | `pytest.ini` configures `--basetemp=.pytest_tmp` automatically |
