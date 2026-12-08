# FX & Gold Automated Trading Platform — Implementation Report

## 1. Executive Summary

This report documents the architecture, implemented modules, analytical models, safety controls, verification results, and known limitations of the `fx_trading_platform` automated Forex and Gold (`XAUUSD`) trading system.

- **Environment**: Windows, Python 3.14.10 (`.venv`), `MetaTrader5==5.0.6231`, `pandas==3.1.2`, `numpy==2.5.5`, `pydantic==2.14.4`, `streamlit==1.68.0`, `plotly==7.2.0`, `mplfinance==0.12.10b0`, `matplotlib==3.11.2`, `apscheduler==3.11.3`, `pytest==9.2.0`.
- **Execution Safety**: `TradingMode.DEMO` is strictly the default. When connected to the live `ExnessKE-MT5Real9` terminal (`trade_mode=2`), `OrderExecutor` enforces a hard `SAFETY BLOCK` preventing any order submission unless `TRADING_MODE=LIVE` and `LIVE_TRADING_CONFIRMATION=I_CONFIRM_LIVE_TRADING` are both explicitly set.

---

## 2. Layered Software Architecture

The codebase separates responsibilities cleanly across 8 layers without circular imports:

1. **Configuration & Infrastructure (`config/`, `notifications/`)**
   - `config/instruments.py`: Canonical registry covering 7 Major Forex pairs, 19 Minor Forex pairs, Precious Metals (`XAUUSD`, `XAGUSD`), and 4 Exotic pairs (`USDZAR`, `USDMXN`, `USDTRY`, `EURTRY` — disabled by default).
   - `config/settings.py`: Pydantic-validated settings (`AppSettings`, `MT5Settings`, `RiskSettings`, `SignalSettings`, `SessionSettings`, `NewsSettings`, `NotificationSettings`, `DashboardSettings`).
   - `config/logging_config.py`: Rotating file logger (`logs/trading_platform.log`) + `SQLiteLogHandler` sink into `system_logs`.
   - `notifications/notifier.py`: Non-blocking desktop alerts and optional Telegram Bot HTTP notifications.
2. **Data & Persistence (`database/`)**
   - `database/schema.py` & `database/repository.py`: Thread-safe SQLite repository with WAL mode, `PRAGMA foreign_keys = ON`, `PRAGMA integrity_check`, parameterized queries, and 15 relational tables (`market_data`, `technical_analysis`, `fundamental_analysis`, `news_articles`, `economic_events`, `currency_strength`, `signals`, `trades`, `trade_executions`, `screenshots`, `account_snapshots`, `risk_events`, `strategy_performance`, `system_logs`, `bot_configuration`) plus `schema_migrations`.
3. **Execution Connectivity & Market Data (`mt5/`, `market_data/`)**
   - `mt5/models.py` & `mt5/client.py`: `MT5BackendProtocol`, `RealMT5Backend`, and `MT5Client` wrapping `initialize`, `shutdown`, `terminal_info`, `account_info`, `symbols_get`, `symbol_select`, `symbol_info`, `symbol_info_tick`, `copy_rates_from_pos`, `copy_ticks_from`, `positions_get`, `orders_get`, `history_deals_get`, `order_check`, and `order_send`.
   - `mt5/symbol_mapper.py`: Discovers broker symbols and resolves suffixes/prefixes cleanly (`EURUSDm`, `XAUUSDm` prioritized over `XAUUSD247m`).
   - `market_data/data_service.py`: Incremental SQLite OHLCV synchronization across `D1`, `H4`, `H1`, `M30`, `M15`, `M5`, `M1`, active-candle exclusion (`closed_only=True`), gap detection, and live tick staleness validation.
4. **Intelligence Layer (`technical_analysis/`, `gold_analysis/`, `news_intelligence/`, `economic_calendar/`, `fundamental_analysis/`, `currency_strength/`, `strategies/`)**
   - `indicators.py`: EMA 20/50/100/200, SMA 20/50, Wilder RSI(14), MACD(12,26,9), ATR(14) & ATR baseline ratio, ADX(14)/+DI/-DI, Bollinger Bands, and ATR-normalized EMA slopes.
   - `price_action.py`: Engulfing, pin bars, rejection candles, inside bars, breakout candles, momentum candles, and failed breakouts.
   - `market_structure.py`: Pivot swing highs/lows, `HH`/`HL`/`LH`/`LL` labeling, `BOS`, `CHoCH`, and dealing ranges.
   - `liquidity.py`: Clustered equal highs/lows (`BSL`/`SSL`) and sweep-and-reclaim detection.
   - `supply_demand.py`: Displacement-backed supply/demand zones tracking touches, freshness, and invalidation.
   - `smc.py`: Unfilled Fair Value Gaps (`FVG`), unmitigated Order Blocks (`OB`), and Premium/Discount equilibrium.
   - `mtf_analyzer.py`: Standardized `D1`–`M1` hierarchy classifying 9 market conditions (`STRONGLY_BULLISH` through `ABNORMAL_VOLATILITY`).
   - `gold_analysis/gold_engine.py`: Dedicated `XAUUSD` analysis profile evaluating session (`ROLLOVER`, `ASIAN`, `LONDON`, `LONDON_NY_OVERLAP`, `NEW_YORK`), ATR regime, `$0.55` spread limit, USD/yield/safe-haven/inflation news context, and mandatory price-action confirmation.
   - `news_intelligence/news_service.py`: Public central-bank & market RSS parser (Fed, ECB, BoE, BoJ, SNB, BoC, RBA, RBNZ, BLS, BEA, FXStreet, Yahoo Finance) with SHA256/title deduplication, age filtering, credibility weighting, conflict detection, and explicit `has_coverage=False` handling.
   - `economic_calendar/calendar_service.py`: Public Faireconomy/ForexFactory weekly calendar JSON parser, actual-vs-forecast surprise scoring, and currency/Gold blackout window detection.
   - `fundamental_analysis/fundamental_engine.py` & `currency_strength/strength_engine.py`: Synthesizes currency outlooks (`UNAVAILABLE` when no data exists) and ranks the 8 major FX currencies (`1..8`), excluding `XAUUSD` from Forex ranking.
   - `strategies/`: 6 independent strategies (`trend_following`, `breakout_retest`, `support_resistance`, `supply_demand`, `smc`, `reversal_trading`) returning standardized `StrategyResult` objects.
5. **Decision Layer (`signals/`)**
   - `entry_confirmation.py`: Standardized `M5`/`M1` confirmation & spread validation.
   - `sl_tp_calculator.py`: Structure/zone/ATR SL & TP1/TP2 normalized to broker `trade_tick_size` & `digits`, rejecting stops that violate `trade_stops_level` without arbitrarily widening stops.
   - `signal_engine.py`: Unified 100-point explainable scorer (default weights `15+15+15+15+10+10+10+5+5`, default threshold `75/100`, countertrend/fundamental-conflict threshold `85/100`) classifying `BUY`, `SELL`, `WAIT`, `REJECT`.
6. **Risk & Execution (`risk_management/`, `execution/`, `trade_monitoring/`)**
   - `risk_manager.py`: Broker-exact equity sizing (`loss_per_lot = (sl_dist / trade_tick_size) * trade_tick_value`), aggregate risk (`2%`), max positions (`5`), daily loss (`3%`), max drawdown (`8%`), consecutive losses (`4`), correlated currency (`1.5%`) & Gold (`1.0%`) caps, margin level (`200%`), and session limits.
   - `order_executor.py`: 15-step execution pipeline with duplicate prevention, `order_check()`, `order_send()`, broker verification, magic number isolation, and DEMO/LIVE safety guard.
   - `position_monitor.py`: Startup/periodic reconciliation against `positions_get()` & `history_deals_get()`, break-even & partial-TP management, and closure R-multiple accounting.
7. **Charting, Backtesting, Reporting & Presentation (`charting/`, `backtesting/`, `reporting/`, `application/`, `dashboard/`)**
   - `chart_generator.py`: Dark-theme `mplfinance` charts annotated with EMAs, zones, FVGs, sweeps, Entry/SL/TP1/TP2, score, and news/fundamental context.
   - `backtest_engine.py`: Strictly causal bar-by-bar simulator with spread, commission, slippage, swap, and chronological train/validation/test walk-forward split.
   - `analytics.py`: Mode-separated (`DEMO` vs `LIVE` vs `BACKTEST`) performance metrics.
   - `orchestrator.py` & `dashboard/`: APScheduler orchestrator and 10-page dark-theme Streamlit workstation.

---

## 3. Observed Verification & Test Results

### Automated Test Suite (`pytest -v`)
Executed after final code edits on `Python 3.14.10`:
- **22 passed in 13.33s** (`0 failed`, `0 skipped`):
  - `test_config_and_db.py` (4 tests): Instrument defaults, DEMO/LIVE guard, SQLite CRUD & integrity check, optional Telegram notifications.
  - `test_mt5_and_market_data.py` (3 tests): MT5 connection/account info, suffix symbol discovery (`XAUUSDm` vs `XAUUSD247m`), closed-candle slicing & stale-tick detection.
  - `test_technical_and_gold.py` (4 tests): Indicators, price action patterns, structure/liquidity/zones/SMC, MTF + Gold analysis.
  - `test_news_fundamental_strength.py` (3 tests): RSS dedup/age/unavailable handling, economic calendar surprise & blackout, fundamental & 8-currency strength ranking.
  - `test_signals_risk_execution.py` (3 tests): All 6 strategies & SignalEngine, distinct Forex vs XAUUSD lot sizing, REAL-account safety block + DEMO execution/monitoring/closure.
  - `test_charting_backtesting_dashboard.py` (3 tests): Annotated PNG chart generation & DB linking, causal walk-forward backtest, orchestrator & dashboard helpers + emergency stop.
  - `test_e2e_integration.py` (2 tests): Full 17-step E2E acceptance + restart/recovery on mock DEMO; live read-only integration against running MT5 terminal (`ExnessKE-MT5Real9`).

### Live Terminal Healthcheck & Scan (`--healthcheck` and `--once`)
- **MT5 Connection**: Connected to `ExnessKE-MT5Real9` (`trade_mode=REAL`), mapped **28/28** configured instruments (`EURUSDm`, `GBPUSDm`, `XAUUSDm`, `XAGUSDm`, etc.).
- **Public Feeds**: `news_coverage: true`, `calendar_ok: true`, `db_ok: true`, `errors: []`.
- **Single Scan Cycle (`--once`)**: Scanned 28 instruments across D1–M1, generated 28 evaluations with 2 actionable signals (`AUDCAD SELL 75.5/100`, `CADJPY BUY 77.5/100`), generated charts, and safely blocked order submission via `SAFETY BLOCK` because the terminal is on a `REAL` account while the bot is in `DEMO` mode.

### Empirical Walk-Forward Backtest Observation (`--backtest XAUUSD`, 800 H1 bars from Exness)
- **Train**: 26 trades, 26.92% win rate, profit factor 0.70, net profit -$226.92, max drawdown 4.29%.
- **Validation**: 6 trades, 0.0% win rate, net profit -$227.70.
- **Test**: 1 trade, net profit -$48.99.
- *Conclusion*: Raw unoptimized H1-only baseline signals without full D1/H4/M5/M1 confirmation and empirical threshold calibration are **not yet profitable** on recent XAUUSD H1 data; DEMO forward-testing and parameter validation are mandatory before considering LIVE deployment.

---

## 4. Known Limitations & Notes

1. **Public News/Calendar Feed Reliability**: Free public RSS/JSON feeds can occasionally rate-limit or fail DNS/TLS checks depending on network conditions. The platform isolates per-source errors and marks missing coverage `UNAVAILABLE`.
2. **MT5 Demo Order Execution**: Because the locally logged-in MT5 terminal (`ExnessKE-MT5Real9`) is a REAL account (`$2.62` balance), live order submission to an actual MT5 DEMO server could not be executed directly without switching terminal login to a DEMO account; the complete 15-step execution, monitoring, partial-TP, and closure lifecycle was verified end-to-end using `MockMT5Backend` configured with exact Exness broker specifications.
3. **Python Packaging Manifest**: `fx_trading_platform/requirements.txt` was omitted because file-creation permission for that filename was declined during setup; dependencies are documented in the Operations Manual (`MetaTrader5`, `pandas`, `numpy`, `pydantic`, `pydantic-settings`, `streamlit`, `plotly`, `mplfinance`, `matplotlib`, `APScheduler`, `pytest`, `requests`, `beautifulsoup4`, `lxml`, `feedparser`, `python-dotenv`, `six`).
4. **Historical News in Backtester**: The causal backtester supports passing historical `news_blackout_windows`, while historical broker candles alone do not include past RSS headlines.
