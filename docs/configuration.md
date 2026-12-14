# Configuration reference

[Loading](#loading-and-precedence) · [Application](#application) · [MT5](#mt5) · [Execution](#execution) · [Risk](#risk) · [Signals](#signals) · [Management](#trade-management) · [Launcher variables](#launcher-variables)

## Loading and precedence

See [settings.py](../fx_trading_platform/config/settings.py), [the shipped example](../fx_trading_platform/.env.example) and [the orchestrator](../fx_trading_platform/application/orchestrator.py).

1. The process starts with the model defaults. Pydantic reads UTF-8 `.env` from the working directory unless a caller supplies an existing alternate file. Process environment overrides matching file keys. Top-level fields are case insensitive. Extra dotenv keys can be ignored silently.
2. Nested groups use JSON objects under the uppercase group name, such as `RISK`. There is no double-underscore nesting convention. The exact uppercase flat aliases below are applied afterwards by `load_settings`, process first then dotenv. A nonempty flat dotenv value can therefore override a JSON field from the process. Flat booleans compare lowercased text to `true`. Flat numeric assignments convert directly and can bypass model bounds. Stay within the documented ranges.
3. Explicit `--mode` overrides configured mode. Automatic account-following clears login, password and server. Otherwise MT5 receives explicit credentials only when all three are populated. See [launch modes](getting-started.md#launch-modes).
4. On initialization and scan reload, SQLite `signal_settings` and `trade_management` replace the corresponding models. Saved `risk_settings` merge over the current risk configuration. These settings are shared by modes in that database. The dashboard saves model values, so a later environment edit may appear ineffective. Boot stop-file launches restore saved PAUSED or EMERGENCY_STOPPED controls.
5. Restart for file, process, path, session, feed, notification or connection changes. Saved dashboard analysis and risk changes can apply on subsequent cycles. Do not switch database, account or magic while managing trades.

The optional [market stream settings](market-stream.md) control the loopback listener, dashboard port, timeout, position check rate and polling fallback.

### Example for an isolated DEMO checkout

```dotenv
TRADING_MODE=DEMO
DATABASE_PATH=data/demo-review.db
RISK='{"commission_per_lot":7,"stop_slippage_points":2}'
RISK_PER_TRADE_PCT=0.5
MIN_RISK_REWARD=2.0
TELEGRAM_ENABLED=false
```

The example file also sets 2.0 for the reward floor. The model alone uses 1.5. Values below are code defaults. A dash in the alias column means use the JSON group, not an invented flat variable. Numeric ranges are inclusive. “Typed” means no additional model bound. For durations use positive values, for UTC hours use 0–23, and for credentials leave unset until provisioned securely. Each group accepts a partial object with omitted fields taking model defaults. Examples are illustrative.

## Application

| Field | Flat variable | Type and bounds | Default | Example | Operational effect |
|---|---|---|---|---|---|
| `trading_mode` | `TRADING_MODE` | DEMO / LIVE | `DEMO` | `DEMO` | Expected ledger and broker type. See [launch overrides](getting-started.md#launch-modes) |
| `enable_exotic_pairs` | `ENABLE_EXOTIC_PAIRS` | boolean | `false` | `false` | Include exotic FX during discovery |
| `base_dir` | `BASE_DIR` | string | `package directory` | `./demo` | Resolve relative storage paths |
| `database_path` | `DATABASE_PATH` | string | `data/trading_platform.db` | `data/trading_platform.db` | SQLite file. Changing it selects a different history and guard |
| `screenshots_dir` | `SCREENSHOTS_DIR` | string | `data/screenshots` | `data/screenshots` | Lifecycle image output |
| `backtests_dir` | `BACKTESTS_DIR` | string | `data/backtests` | `data/backtests` | Reserved backtest output directory |
| `logs_dir` | `LOGS_DIR` | string | `logs` | `logs` | Rotating application log directory |
| `log_level` | `LOG_LEVEL` | string | `INFO` | `INFO` | Filter application logging |

## MT5

JSON environment key `MT5`. Field names below are relative to `mt5`.

| Field | Flat variable | Type and bounds | Default | Example | Operational effect |
|---|---|---|---|---|---|
| `terminal_path` | `MT5_TERMINAL_PATH` | string or null | `null` | `C:\MT5\terminal64.exe` | Windows terminal executable. Linux Wine requires a detectable path |
| `login` | `MT5_LOGIN` | integer or null | `null` | `<numeric login>` | Numeric broker account identifier |
| `password` | `MT5_PASSWORD` | string or null | `null` | `<secret>` | Secret for explicit login |
| `server` | `MT5_SERVER` | string or null | `null` | `<broker server>` | Exact broker server for explicit login |
| `timeout_ms` | `MT5_TIMEOUT_MS` | integer (typed) | `10000` | `10000` | MT5 initialization timeout in milliseconds |
| `magic_number` | `MT5_MAGIC_NUMBER` | integer (typed) | `20261208` | `20261208` | Bot ownership tag. Changing it can orphan existing management |
| `reconnect_interval_seconds` | — | integer (typed) | `15` | `15` | Accepted setting. Scheduler retry is separately fixed at 15 seconds |
| `max_tick_age_seconds` | — | integer (typed) | `60` | `60` | Older ticks fail freshness checks |

## Execution

Set the `EXECUTION` JSON object to configure entry refreshes in DEMO and LIVE. The setting `EXECUTION='{"instrument_deviation_ticks":{"USDJPY":8}}'` sets the USDJPY limit to eight broker trade ticks.

| Field | Bounds | Default | Operational effect |
|---|---|---|---|
| `max_attempts` | 1–5 | 3 | Total attempts per dispatch, including the initial attempt |
| `signal_max_age_seconds` | 1–300 | 300 | Maximum age since approval. The original M5 confirmation can expire sooner |
| `retry_delay_seconds` | 0–1 | 0.15 | Delay before retrying a temporary failure. A quote refresh starts immediately |
| `forex_deviation_ticks` | 0–100 | 10 | Maximum movement of either bid or ask from the analyzed quote for FX |
| `metal_deviation_ticks` | 0–100 | 20 | Maximum movement of either bid or ask from the analyzed quote for metals |
| `instrument_deviation_ticks` | Canonical symbol → integer 0–100 | `{}` | Per-symbol override in broker trade ticks |

The original M5 ATR can tighten these limits. The existing adverse drift check also applies to the planned entry. A tolerance of zero requires the analyzed quote to hold. See [broker execution](order-execution.md) for preflight and retry behavior.

## Risk

JSON environment key `RISK`. Field names below are relative to `risk`.

| Field | Flat variable | Type and bounds | Default | Example | Operational effect |
|---|---|---|---|---|---|
| `risk_per_trade_pct` | `RISK_PER_TRADE_PCT` | number 0.05–5.0 | `0.5` | `0.5` | Maximum equity budget per entry in percent |
| `commission_per_lot` | — | number 0 or more | `7.0` | `7.0` | Deposit-currency reserve per lot |
| `stop_slippage_points` | — | number 0 or more | `2.0` | `2.0` | Additional adverse stop distance in broker points |
| `fixed_lot_size` | — | number 0.0 or more | `0.0` | `0.0` | Zero uses sizing. Positive values still face volume and budget checks |
| `max_aggregate_open_risk_pct` | `MAX_AGGREGATE_OPEN_RISK_PCT` | number 0.25–20.0 | `2.0` | `2.0` | Gross portfolio stop-risk ceiling in equity percent |
| `max_simultaneous_positions` | `MAX_SIMULTANEOUS_POSITIONS` | integer 1–50 | `5` | `5` | Bot position count ceiling |
| `daily_loss_limit_pct` | `DAILY_LOSS_LIMIT_PCT` | number 0.5–25.0 | `3.0` | `3.0` | UTC loss lock threshold in percent |
| `max_drawdown_pct` | `MAX_DRAWDOWN_PCT` | number 1.0–50.0 | `8.0` | `8.0` | Persistent peak-equity loss lock threshold in percent |
| `min_risk_reward` | `MIN_RISK_REWARD` | number 1.0–10.0 | `1.5` | `1.5` | Minimum structural reward per unit of risk |
| `max_consecutive_losses` | `MAX_CONSECUTIVE_LOSSES` | integer 1–20 | `4` | `4` | Closed net loss count that blocks new entries |
| `max_currency_exposure_pct` | — | number 0.5–10.0 | `1.5` | `1.5` | Gross limit for either currency leg in equity percent |
| `max_gold_exposure_pct` | — | number 0.25–10.0 | `1.0` | `1.0` | Gross gold stop-risk limit in equity percent |
| `min_margin_level_pct` | — | number 100.0–5000.0 | `200.0` | `200.0` | Current and projected margin level floor in percent |
| `partial_tp_enabled` | — | boolean | `true` | `true` | Permit partial profit-taking when otherwise eligible |
| `partial_tp_close_ratio` | — | number 0.1–0.9 | `0.5` | `0.5` | Fraction of volume requested for a partial exit |
| `close_positions_on_risk_breach` | — | boolean | `false` | `false` | Reserved field. No automated liquidation path uses this flag |

## Signals

JSON environment key `SIGNALS`. Field names below are relative to `signals`.

| Field | Flat variable | Type and bounds | Default | Example | Operational effect |
|---|---|---|---|---|---|
| `min_signal_score` | `MIN_SIGNAL_SCORE` | number 0.0–100.0 | `75.0` | `75.0` | Ordinary approval score floor |
| `countertrend_min_score` | — | number 50.0–100.0 | `85.0` | `85.0` | Countertrend or fundamental conflict score floor |
| `allow_countertrend` | — | boolean | `true` | `true` | Permit qualified blended-bias conflicts subject to D1 |
| `demo_experience_filter` | — | boolean | `true` | `true` | Defer marginal CAUTION setups in both execution modes |
| `enabled_strategies` | — | ID → bool | `trend_following`, `breakout_retest`, `support_resistance`, `supply_demand`, `smc` and `reversal_trading` all true | `{"smc":true}` | Map registry IDs to switches. Six core IDs on by default |
| `strategy_periods` | — | ID → int 2–120, sessionbreak ≤19, emacross ≥3 | `{}` | `{"nr7":7}` | Optional candle lookbacks by strategy ID |
| `timeframes` | — | array of frame IDs | `["D1","H4","H1","M30","M15","M5","M1"]` | `["D1","H4","H1","M30","M15","M5","M1"]` | Ordered MT5 frames requested during analysis |

## Weights

JSON environment key `SIGNALS`. Field names below are relative to `signals.weights`.

| Field | Flat variable | Type and bounds | Default | Example | Operational effect |
|---|---|---|---|---|---|
| `higher_timeframe_alignment` | — | number (typed) | `15.0` | `15.0` | Points for higher timeframe alignment |
| `market_structure` | — | number (typed) | `15.0` | `15.0` | Points for market structure |
| `strategy_confirmation` | — | number (typed) | `15.0` | `15.0` | Points for strategy confirmation |
| `entry_confirmation` | — | number (typed) | `15.0` | `15.0` | Points for entry confirmation |
| `momentum_volatility` | — | number (typed) | `10.0` | `10.0` | Points for momentum volatility |
| `fundamental_alignment` | — | number (typed) | `10.0` | `10.0` | Points for fundamental alignment |
| `news_quality_impact` | — | number (typed) | `10.0` | `10.0` | Points for news quality impact |
| `currency_strength` | — | number (typed) | `5.0` | `5.0` | Points for currency strength |
| `risk_reward_quality` | — | number (typed) | `5.0` | `5.0` | Points for risk reward quality |

## Trade management

JSON environment key `TRADE_MANAGEMENT`. Field names below are relative to `trade_management`.

| Field | Flat variable | Type and bounds | Default | Example | Operational effect |
|---|---|---|---|---|---|
| `reversal_enabled` | — | boolean | `true` | `true` | Enable evidence-based reversal handling |
| `reversal_confidence` | — | integer 50–100 | `65` | `65` | Weighted reversal evidence threshold |
| `minimum_evidence` | — | integer 2–7 | `3` | `3` | Minimum evidence count for legacy reversal checks |
| `confirmation_bars` | — | integer 2–5 | `2` | `2` | Consecutive confirmation count |
| `breakeven_enabled` | — | boolean | `true` | `true` | Permit moving protection toward entry under policy conditions |
| `adaptive_management_enabled` | — | boolean | `true` | `true` | Enable thesis-aware management |
| `setup_thesis_shadow_enabled` | — | boolean | `true` | `true` | Compare setup-specific exits without sending the candidate |
| `dynamic_management_enabled` | — | boolean | `true` | `true` | Enable dynamic rules inside adaptive management |
| `dynamic_tp_enabled` | — | boolean | `true` | `true` | Permit target changes during continuation |
| `progressive_stop_enabled` | — | boolean | `true` | `true` | Permit progressive stop improvements |
| `early_profit_exit_enabled` | — | boolean | `true` | `true` | Enable dynamic exit checks on profitable positions |
| `early_loss_exit_enabled` | — | boolean | `true` | `true` | Enable dynamic exit checks on losing positions |
| `require_heikin_ashi` | — | boolean | `true` | `true` | Require directional Heikin-Ashi evidence for dynamic opposition |
| `require_momentum` | — | boolean | `true` | `true` | Require momentum evidence for dynamic opposition |
| `expansion_approach_atr` | — | number 0.01–5 | `1.5` | `1.5` | Objective approach distance in ATR units |
| `expansion_step_atr` | — | number 0.01–5 | `0.5` | `0.5` | Expansion increment in ATR units |
| `stop_improvement_atr` | — | number 0.01–5 | `0.5` | `0.5` | Stop improvement distance in ATR units |
| `structure_buffer_atr` | — | number 0.01–3 | `0.5` | `0.5` | Protective structure buffer in ATR units |

## Sessions

JSON environment key `SESSIONS`. Field names below are relative to `sessions`.

| Field | Flat variable | Type and bounds | Default | Example | Operational effect |
|---|---|---|---|---|---|
| `enforce_sessions` | — | boolean | `true` | `true` | Enforce UTC trading windows |
| `forex_utc_start_hour` | — | integer (typed) | `0` | `0` | First eligible FX hour |
| `forex_utc_end_hour` | — | integer (typed) | `23` | `23` | Last eligible FX hour inclusive |
| `gold_utc_start_hour` | — | integer (typed) | `1` | `1` | First eligible gold hour |
| `gold_utc_end_hour` | — | integer (typed) | `21` | `21` | First excluded gold hour |

## News

JSON environment key `NEWS`. Field names below are relative to `news`.

| Field | Flat variable | Type and bounds | Default | Example | Operational effect |
|---|---|---|---|---|---|
| `enabled` | — | boolean | `true` | `true` | Public feed polling. Disabled calendar blocks new entries |
| `refresh_interval_minutes` | — | integer (typed) | `15` | `15` | Polling interval and calendar freshness basis |
| `blackout_before_high_impact_minutes` | — | integer (typed) | `30` | `30` | Minutes blocked before a major event |
| `blackout_after_high_impact_minutes` | — | integer (typed) | `15` | `15` | Minutes blocked after a major event |
| `max_article_age_hours` | — | integer (typed) | `24` | `24` | News age filter in hours |
| `request_timeout_seconds` | — | integer (typed) | `10` | `10` | Feed request timeout |

## Notifications

JSON environment key `NOTIFICATIONS`. Field names below are relative to `notifications`.

| Field | Flat variable | Type and bounds | Default | Example | Operational effect |
|---|---|---|---|---|---|
| `desktop_enabled` | `DESKTOP_NOTIFICATIONS_ENABLED` | boolean | `true` | `true` | Local desktop alert delivery |
| `telegram_enabled` | `TELEGRAM_ENABLED` | boolean | `false` | `false` | Permit external Telegram delivery |
| `telegram_bot_token` | `TELEGRAM_BOT_TOKEN` | string or null | `null` | `<secret>` | Secret Telegram API token |
| `telegram_chat_id` | `TELEGRAM_CHAT_ID` | string or null | `null` | `<chat ID>` | Intended recipient identifier |

## Dashboard

JSON environment key `DASHBOARD`. Field names below are relative to `dashboard`.

| Field | Flat variable | Type and bounds | Default | Example | Operational effect |
|---|---|---|---|---|---|
| `refresh_interval_seconds` | — | integer (typed) | `10` | `10` | Dashboard refresh cadence, separate from trading |
| `dark_theme` | — | boolean | `true` | `true` | Legacy compatibility field. Dashboard follows system appearance |

## Launcher variables

These are process or host settings. Internal variables are set by the launchers. Leave those unset in normal use.

| Name | Type / allowed | Default | Example | Effect |
|---|---|---|---|---|
| `FX_MAESTRO_LIVE_ACCOUNT` | exact string | absent | `<server>/<login>` | Required for real mutations, including closes. [Authorization](security.md) |
| `WINEPREFIX` | directory | `$HOME/.mt5` | `/home/user/.mt5` | Select the same prefix as MT5 |
| `FX_WINE` | executable | `wine` | `/usr/bin/wine` | Wine command |
| `FX_WINE_PYTHON` | Windows path | `C:\Python312\python.exe` | `C:\Python313\python.exe` | Windows interpreter used to create the environment |
| `WINEDEBUG` | Wine filter string | Linux rewrites empty or `-fixme` to `fixme-all,warn-all,err-toolbar` | `+timestamp` | Wine diagnostics |
| `FX_MAESTRO_BOOT_DASHBOARD` | 0 or 1 | 0 | 1 | Ubuntu supervisor option for the combined terminal in checkouts with boot UI support |
| `FX_MAESTRO_WINE_LINUX` | internal flag | set to 1 by Linux launcher | 1 | Linux validation and automatic mode selection |
| `RUNTIME_DIRECTORY` | private directory | systemd supplied | `/run/fx-maestro` | Supervisor state and Xvfb log |
| `FX_MAESTRO_STOP_FILE_UNIX` | internal path | runtime directory plus `/stop` | `/run/fx-maestro/stop` | Orderly service shutdown signal |
| `FX_MAESTRO_STOP_FILE` | internal Windows path | mapped via winepath | `Z:\run\fx-maestro\stop` | Application watches this path under Linux Wine |
| `STREAMLIT_SERVER_HEADLESS` | boolean | Wine launcher sets true | true | Suppress automatic browser opening |
| `ProgramData` | Windows system directory | supplied by OS | `C:\ProgramData` | Packaged service uses its FX-Maestro subdirectory and sets BASE_DIR |
| `HOME` | user directory | supplied by OS | `/home/user` | Default Wine location |
| `XDG_RUNTIME_DIR` | systemd directory | `%t/fx-maestro` in unit | `/run/fx-maestro` | Service runtime isolation |

For instrument-specific spread caps and the exotics switch see [instruments.py](../fx_trading_platform/config/instruments.py). Replay-only parameters are in [backtesting](backtesting.md). Dashboard and CLI controls are in [getting started](getting-started.md).

[Documentation index](README.md)
