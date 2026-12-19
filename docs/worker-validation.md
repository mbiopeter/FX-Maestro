# Worker and broker validation, December 19, 2026

## Deployment

The enabled system service runs from the existing checkout as the MT5 user with automatic restart. The launcher invokes the Wine virtual environment and the existing signed-in terminal. This is a working checkout with pre-existing local edits, including launcher and application edits. They remain in place. The service follows the checkout on startup and does not hot-reload Python modules.

A graceful stop exercised the service restart path. Two starts failed before application connection logging. Terminal logs showed authorization around nine to ten seconds after launch. The prior ten-second binding timeout was a plausible cause, though the failed calls did not leave conclusive diagnostics. The Wine boot handshake now allows at least 60 seconds without changing ordinary connection timeouts. The next startup loaded the updated Python 3.12 binding adapter, connected to the DEMO account, discovered instruments and started the trading desk. The dashboard health endpoint responded successfully. Machine reboot, prolonged connection loss and native Windows and macOS deployment remain untested.

## Cutover

The operational DEMO ledger has an explicit strategy opt-in and a separate persistent reset hold. The executor checks the hold during entry validation and immediately before submission. Position management and reconciliation remain available. No risk settings changed. No unvalidated LIVE strategy was enabled.

Use the [reset procedure](engine-upgrade.md#reset-status-and-procedure) with `--prepare` to set the hold and inventory the exact ledger. This is separate from `--confirm-reset`. A failed operational cutover retains the hold. The verified reset transaction clears it on commit. Keep the worker stopped during cutover and verify controls before relaunch. A normal restart alone does not perform a reset.

The terminal confirmed one existing protected position and no pending orders. Its recovered entry intent and management history remain necessary. Both risk flags were clear. The last available quote was from Friday. Saturday supplied no fresh executable price. No forced close, fabricated entry, new order, modification, settlement, deletion or fresh reset backup occurred. There is no scheduled destructive action. Complete broker settlement, verify flat exposure, make a new verified export and check the post-reset baseline before evaluating new DEMO entries. The prior backup remains a pre-reconciliation snapshot.

## Research design

The previous script used two fixed UTC timestamps on 65 weekdays for six USD-quoted instruments, giving 780 decisions. It also required a complete subsequent four-hour path before evaluating the rules. The remaining five instruments provided strength context. No fundamental or execution filter was responsible for the sampling cap. The bar totals include warmup and overlapping timeframes and cannot be added as independent observations.

The new census uses the union of bar closes in a half-open UTC interval, checks closed context at each timestamp and records unique technical setup keys. Repeated confirmations are counted separately. Each instrument uses the same production strategy classes. Insufficient future quotes affect pricing only. The default clock is M5. Use `--clock M1` for one-minute confirmation at each M1 close. The replay prices decisions on the selected clock and checks direction against the archived opportunity. Cross pairs use a decision-time USD conversion from a closed M5 bar, held constant for the short study. Missing conversions are excluded. Session labels use eight hours from each local opening including overlap. The earlier sample used UTC proxies.

Run with private paths outside the application ledger. Tick collection requires the signed-in MT5 binding.

```sh
python -m fx_trading_platform.backtesting.grid bars 2026-09-15T07:00 2026-09-15T17:00 > day.jsonl
python -m fx_trading_platform.backtesting.collect ticks --signals day.jsonl
python -m fx_trading_platform.backtesting.tick_study bars day.jsonl ticks > prices.jsonl
```

The exit comparison uses executable quote bars closed every five minutes after entry. After six bars, the swing policy protects behind the last four lows or highs with a quarter-range buffer. ATR variants use a rolling mean of up to fourteen true ranges and distances of 2, 2.5 and 3 times that mean. The momentum variant extends a nearby target by two ranges on a four-bar breakout with displacement and a simultaneous profitable stop advance. Original brackets take precedence over subsequent changes. These are price-only counterfactuals. They omit broker modification latency, macro confirmations and the production thesis state machine. They cannot establish the performance of live management.

The tables use standalone estimated USD profit per trade, gross gain divided by gross loss, mean net initial-risk multiples, peak-to-trough closed USD loss and unannualized mean R divided by population standard deviation. A dash marks missing or undefined evidence. No overlapping opportunity sums represent a tradable portfolio. The [original cost assumptions](engine-upgrade.md#isolated-broker-study) apply.

## Original broker tick sample including development

Priced 44 of 46 candidates.

| Strategy | N | Win % | E USD | PF | Mean R | DD USD | Sharpe | Loss streak | Stress N | Stress mean R |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| compression | 0 | — | — | — | — | — | — | — | 0 | — |
| rsi_reversion | 0 | — | — | — | — | — | — | — | 0 | — |
| ma_trend | 15 | 46.667 | -2.321 | 0.874 | -0.057 | 240.064 | -0.070 | 4 | 15 | -0.090 |
| opening_range | 6 | 33.333 | -26.840 | 0.152 | -0.569 | 170.894 | -0.915 | 3 | 6 | -0.589 |
| mean_reversion | 0 | — | — | — | — | — | — | — | 0 | — |
| fibonacci_trend | 7 | 85.714 | 14.636 | 3.098 | 0.348 | 48.840 | 0.501 | 1 | 7 | 0.313 |
| donchian_turtle | 5 | 80.000 | 10.486 | 2.326 | 0.261 | 39.540 | 0.361 | 1 | 5 | 0.228 |
| time_series_momentum | 4 | 75.000 | 11.160 | 118.474 | 0.226 | 0.380 | 1.044 | 1 | 4 | 0.184 |
| currency_momentum | 7 | 14.286 | -17.408 | 0.201 | -0.338 | 121.856 | -0.571 | 3 | 7 | -0.343 |

Each cell lists cohort, count and total R.

| Strategy | Instrument | Session | Regime |
|---|---|---|---|
| ma_trend | AUDUSD (4) +0.18, EURUSD (3) +0.44, GBPUSD (6) +0.54, XAUUSD (2) -2.00 | London (11) +0.28, New York (4) -1.13 | BEARISH (3) -2.46, BREAKING_OUT (2) +0.74, STRONGLY_BEARISH (8) +1.54, STRONGLY_BULLISH (2) -0.67 |
| opening_range | AUDUSD (2) -0.62, XAGUSD (2) -2.02, XAUUSD (2) -0.77 | London (5) -3.65, New York (1) +0.24 | BEARISH (1) -1.02, BREAKING_OUT (1) -1.01, CONSOLIDATING (1) +0.38, SIDEWAYS (2) -0.77, STRONGLY_BEARISH (1) -1.00 |
| fibonacci_trend | AUDUSD (3) +0.41, EURUSD (3) +1.17, XAUUSD (1) +0.85 | London (1) +0.08, New York (6) +2.35 | BREAKING_OUT (1) +0.23, POTENTIAL_REVERSAL (1) +1.24, SIDEWAYS (1) +0.85, STRONGLY_BEARISH (1) +0.94, STRONGLY_BULLISH (3) -0.82 |
| donchian_turtle | EURUSD (1) +0.32, GBPUSD (2) +0.74, XAGUSD (2) +0.24 | London (1) +0.30, New York (4) +1.01 | BREAKING_OUT (5) +1.31 |
| time_series_momentum | AUDUSD (2) +0.75, EURUSD (1) -0.01, GBPUSD (1) +0.16 | London (2) +0.74, New York (2) +0.17 | BREAKING_OUT (2) +0.74, SIDEWAYS (1) +0.17, STRONGLY_BEARISH (1) -0.01 |
| currency_momentum | EURUSD (1) -0.28, GBPUSD (2) -1.44, XAGUSD (3) +0.09, XAUUSD (1) -0.73 | London (3) -1.25, New York (4) -1.12 | BEARISH (1) +0.93, BREAKING_OUT (2) -1.22, CONSOLIDATING (1) -0.51, POTENTIAL_REVERSAL (2) -0.77, SIDEWAYS (1) -0.80 |

| Exit | N | R | Stress N | Stress R | Extensions |
|---|---:|---:|---:|---:|---:|
| fixed | 44 | -1.985 | 44 | -3.217 | 0 |
| atr_2 | 44 | -0.543 | 44 | -1.877 | 0 |
| atr | 44 | -1.007 | 44 | -3.734 | 0 |
| atr_3 | 44 | -0.731 | 44 | -2.025 | 0 |
| swing | 44 | -3.306 | 44 | -4.801 | 0 |
| momentum | 44 | -3.306 | 44 | -4.801 | 0 |

## Consecutive M5 decisions on September 15, 2026

Across 11 instruments and 120 consecutive timestamps from 07:00 through 16:55 UTC, the engine evaluated 1,320 symbol-times. Deduplication removed 35 repeated confirmations. The 27 setups used 25 distinct tick windows. The first bid matched the next M5 open for every priced opportunity. This independently examined date predates development and cannot serve as a new chronological holdout.

Priced 27 of 27 candidates.

| Strategy | N | Win % | E USD | PF | Mean R | DD USD | Sharpe | Loss streak | Stress N | Stress mean R |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| compression | 0 | — | — | — | — | — | — | — | 0 | — |
| rsi_reversion | 0 | — | — | — | — | — | — | — | 0 | — |
| ma_trend | 12 | 8.333 | -35.946 | 0.007 | -0.740 | 431.351 | -1.888 | 7 | 12 | -0.752 |
| opening_range | 5 | 20.000 | -38.045 | 0.059 | -0.764 | 190.223 | -1.477 | 3 | 5 | -0.763 |
| mean_reversion | 0 | — | — | — | — | — | — | — | 0 | — |
| fibonacci_trend | 6 | 50.000 | -21.022 | 0.164 | -0.422 | 150.860 | -0.710 | 3 | 6 | -0.436 |
| donchian_turtle | 1 | 0.000 | -50.479 | 0.000 | -1.011 | 50.479 | — | 1 | 1 | -1.010 |
| time_series_momentum | 0 | — | — | — | — | — | — | — | 0 | — |
| currency_momentum | 3 | 33.333 | -8.652 | 0.120 | -0.239 | 29.480 | -0.650 | 2 | 3 | -0.250 |

Each cell lists cohort, count and total R.

| Strategy | Instrument | Session | Regime |
|---|---|---|---|
| ma_trend | EURGBP (3) -3.00, EURUSD (1) -1.02, NZDUSD (7) -3.86, XAUUSD (1) -1.00 | London (4) -4.02, London+New York (7) -3.85, New York (1) -1.01 | SIDEWAYS (3) -3.00, STRONGLY_BEARISH (9) -5.88 |
| opening_range | AUDUSD (1) -1.01, EURJPY (2) -2.08, XAGUSD (1) +0.27, XAUUSD (1) -1.00 | London (3) -1.80, London+New York (2) -2.02 | BEARISH (1) +0.27, BULLISH (1) -1.02, CONSOLIDATING (1) -1.06, STRONGLY_BEARISH (2) -2.01 |
| fibonacci_trend | EURUSD (2) -2.01, GBPUSD (1) -1.03, NZDUSD (2) +0.41, USDJPY (1) +0.09 | London (3) -3.04, London+New York (2) +0.41, New York (1) +0.09 | POTENTIAL_REVERSAL (2) -2.03, STRONGLY_BEARISH (3) -0.59, STRONGLY_BULLISH (1) +0.09 |
| donchian_turtle | EURJPY (1) -1.01 | London (1) -1.01 | CONSOLIDATING (1) -1.01 |
| currency_momentum | EURJPY (2) +0.04, XAUUSD (1) -0.76 | London (2) -0.79, London+New York (1) +0.07 | BULLISH (1) +0.07, CONSOLIDATING (1) -0.03, POTENTIAL_REVERSAL (1) -0.76 |

| Exit | N | R | Stress N | Stress R | Extensions |
|---|---:|---:|---:|---:|---:|
| fixed | 27 | -16.961 | 27 | -17.219 | 0 |
| atr_2 | 27 | -16.844 | 27 | -17.105 | 0 |
| atr | 27 | -16.906 | 27 | -17.166 | 0 |
| atr_3 | 27 | -16.961 | 27 | -17.219 | 0 |
| swing | 27 | -16.806 | 27 | -17.219 | 0 |
| momentum | 27 | -16.806 | 27 | -17.219 | 0 |

## Findings and remaining work

- The original development result of +4.627R reversed to −6.612R across the two forward windows and holdout. Repricing those later windows without friction still lost approximately 5.22R. Spread, fees and slippage explain only part of the deterioration. Removing friction also changes sizing and the initial R denominator.
- The additional day lost 16.961R with fixed brackets and 16.413R without friction. Nine observations involved NZDUSD. A chronological diagnostic accepting only the first opportunity per symbol until its exit, in emitted order, retained 14 observations totaling −7.553R. This remains a concentrated sample. Production exposure controls and macro filters would change selection.
- The original fixed-bracket maximum observed favorable excursion was 2.253R and the dense sample reached only 0.868R. No momentum extension fired. A four-hour horizon censors slow trends. Neither sample answers whether 5R or longer moves improve expectancy. The ATR variants reduced some losses but did not deliver positive aggregate results. The comparison does not justify a production parameter change.
- The observed opening-range and currency-strength losses deserve further investigation across independent days. The pullback and Donchian results reversed on the additional day. The extreme momentum profit factor in the original sample rests on four trades and only USD 0.38 of gross losses. The absence of reversal and compression trades warrants measuring each prerequisite over more regimes before changing their thresholds. These data cannot isolate overfitting, regime errors or late confirmation.
- The full multi-month M1/M5 census, longer holding periods with financing, synchronized macro archive, portfolio simulation, entry-parameter sensitivity and new untouched later dates remain outstanding. Run the grid with three predetermined UTC dates after `--splits` for the start of each forward window and holdout. Unsplit windows are exploratory. Freeze settings before evaluating new dates. None of the strategies qualifies for LIVE.
- Post-reset learning and broker acknowledgement, modification, close and restart with new fills still require a flat cutover and fresh DEMO market conditions. Historical observations remain isolated. No simulated outcomes were inserted into the ledger. Existing bounded learning controls and original financial protections remain unchanged.

## Verification and change inventory

The first completed service scan after restart rejected 79 stale quotes while retaining the held instrument for analysis. It produced zero entries. Existing position intelligence still carries the earlier market timestamp. A live management decision on a fresh quote remains unverified.

The Linux suite passed 326 tests with one optional terminal-binding skip. The subsequent explicit-window change passed all six historical replay tests. Additional focused runs included 31 execution and reset tests, 28 research and strategy tests and 39 passing terminal and MT5 tests with one optional skip. The actual Wine checks were read-only. No real funding transactions were initiated. Regression coverage and the existing clear broker guards support the accounting checks.

- `8e1ef9b` Hold ledger entries through reset preparation and clear the hold only on operational commit
- `009a6e9` Enumerate every available closed decision bar across broker symbols without future-path selection
- `905fad3` Allow a longer Wine IPC handshake during cold broker startup
- `2802372` Compare fixed, ATR, swing and momentum exits on the same historical bid and ask paths
- `ac1aad8` Price broker cross-pair research using contemporaneous closed USD conversion bars
- `2cdaa6d` Measure frictionless counterfactuals and trailing distance sensitivity without tuning entry rules
- `0e99741` Label unsplit research exploratory and accept explicit chronological validation boundaries
