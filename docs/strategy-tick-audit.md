# Exploratory tick audit

See [methods and limitations](strategy-review.md). Baseline technical outcomes before and after instrumentation. No production score filter. E and DD in USD, Sharpe per trade. Stress uses 1.5× costs.

| Strategy | Candidates | N | Win% | MeanR | E | PF | DD | Sharpe | Streak | StressN | StressMeanR | ZeroSpread | RR<1.5 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| compression | 0 | 0 | — | — | — | — | — | — | — | 0 | — | 0 | 0 |
| rsi_reversion | 0 | 0 | — | — | — | — | — | — | — | 0 | — | 0 | 0 |
| ma_trend | 27 | 27 | 29.630 | -0.360 | -17.265 | 0.344 | 494.665 | -0.487 | 7 | 27 | -0.384 | 24 | 0 |
| opening_range | 11 | 11 | 27.273 | -0.657 | -31.933 | 0.104 | 351.262 | -1.124 | 3 | 11 | -0.668 | 8 | 8 |
| mean_reversion | 0 | 0 | — | — | — | — | — | — | — | 0 | — | 0 | 0 |
| fibonacci_trend | 13 | 13 | 69.231 | -0.008 | -1.822 | 0.881 | 150.860 | -0.010 | 3 | 13 | -0.032 | 12 | 12 |
| donchian_turtle | 6 | 6 | 66.667 | 0.049 | 0.325 | 1.022 | 50.479 | 0.061 | 1 | 6 | 0.021 | 6 | 0 |
| time_series_momentum | 4 | 4 | 75.000 | 0.226 | 11.160 | 118.474 | 0.380 | 1.044 | 1 | 4 | 0.184 | 4 | 0 |
| currency_momentum | 12 | 10 | 20.000 | -0.309 | -14.781 | 0.188 | 147.811 | -0.574 | 3 | 10 | -0.315 | 8 | 0 |

## Median excursions and protective exits

| Strategy | Dates | MFE | MAE | Giveback | Capture | Stops | LaterTP |
|---|---|---|---|---|---|---|---|
| compression | 0 | — | — | — | — | 0 | 0 |
| rsi_reversion | 0 | — | — | — | — | 0 | 0 |
| ma_trend | 13 | 0.382 | -0.832 | 0.925 | -0.602 | 13 | 0 |
| opening_range | 7 | 0.258 | -0.994 | 1.016 | -2.973 | 8 | 8 |
| mean_reversion | 0 | — | — | — | — | 0 | 0 |
| fibonacci_trend | 8 | 0.150 | -0.410 | 0.011 | 0.963 | 4 | 0 |
| donchian_turtle | 5 | 1.657 | -0.575 | 1.627 | 0.161 | 2 | 0 |
| time_series_momentum | 4 | 1.123 | -0.540 | 0.753 | 0.129 | 0 | 0 |
| currency_momentum | 8 | 0.168 | -0.638 | 0.682 | -2.341 | 0 | 0 |

## Count and total R

| Strategy | Symbol | Session | Regime |
|---|---|---|---|
| compression | — | — | — |
| rsi_reversion | — | — | — |
| ma_trend | AUDUSD (4) +0.18, EURGBP (3) -3.00, EURUSD (4) -0.58, GBPUSD (6) +0.54, NZDUSD (7) -3.86, XAUUSD (3) -3.00 | London (15) -3.74, London+New York (11) -4.98, New York (1) -1.01 | BEARISH (3) -2.46, BREAKING_OUT (2) +0.74, SIDEWAYS (3) -3.00, STRONGLY_BEARISH (17) -4.34, STRONGLY_BULLISH (2) -0.67 |
| opening_range | AUDUSD (3) -1.63, EURJPY (2) -2.08, XAGUSD (3) -1.75, XAUUSD (3) -1.77 | London (8) -5.45, London+New York (3) -1.78 | BEARISH (2) -0.75, BREAKING_OUT (1) -1.01, BULLISH (1) -1.02, CONSOLIDATING (2) -0.68, SIDEWAYS (2) -0.77, STRONGLY_BEARISH (3) -3.01 |
| mean_reversion | — | — | — |
| fibonacci_trend | AUDUSD (3) +0.41, EURUSD (5) -0.84, GBPUSD (1) -1.03, NZDUSD (2) +0.41, USDJPY (1) +0.09, XAUUSD (1) +0.85 | London (4) -2.95, London+New York (8) +2.76, New York (1) +0.09 | BREAKING_OUT (1) +0.23, POTENTIAL_REVERSAL (3) -0.79, SIDEWAYS (1) +0.85, STRONGLY_BEARISH (4) +0.34, STRONGLY_BULLISH (4) -0.73 |
| donchian_turtle | EURJPY (1) -1.01, EURUSD (1) +0.32, GBPUSD (2) +0.74, XAGUSD (2) +0.24 | London (2) -0.71, London+New York (4) +1.01 | BREAKING_OUT (5) +1.31, CONSOLIDATING (1) -1.01 |
| time_series_momentum | AUDUSD (2) +0.75, EURUSD (1) -0.01, GBPUSD (1) +0.16 | London (2) +0.74, London+New York (2) +0.17 | BREAKING_OUT (2) +0.74, SIDEWAYS (1) +0.17, STRONGLY_BEARISH (1) -0.01 |
| currency_momentum | EURJPY (2) +0.04, EURUSD (1) -0.28, GBPUSD (2) -1.44, XAGUSD (3) +0.09, XAUUSD (2) -1.49 | London (5) -2.04, London+New York (5) -1.04 | BEARISH (1) +0.93, BREAKING_OUT (2) -1.22, BULLISH (1) +0.07, CONSOLIDATING (2) -0.54, POTENTIAL_REVERSAL (3) -1.52, SIDEWAYS (1) -0.80 |

## Matched policy totals in R

| Strategy | Fixed | ATR2 | ATR2.5 | ATR3 | Swing | Swing+extension | MomentumTrail |
|---|---|---|---|---|---|---|---|
| compression | — | — | — | — | — | — | — |
| rsi_reversion | — | — | — | — | — | — | — |
| ma_trend | -9.731 | -9.157 | -10.285 | -10.713 | -10.407 | -10.407 | -9.232 |
| opening_range | -7.229 | -7.229 | -7.229 | -7.229 | -7.229 | -7.229 | -7.229 |
| mean_reversion | — | — | — | — | — | — | — |
| fibonacci_trend | -0.101 | -0.453 | -0.101 | -0.101 | -0.932 | -0.932 | -0.453 |
| donchian_turtle | 0.296 | 0.888 | 1.540 | 1.823 | 0.672 | 0.672 | 0.888 |
| time_series_momentum | 0.905 | 1.259 | 0.897 | 1.689 | 0.685 | 0.685 | 1.252 |
| currency_momentum | -3.085 | -2.695 | -2.735 | -3.160 | -2.900 | -2.900 | -2.695 |

## Unpriced candidates

| UTC | Symbol | Strategy | Status |
|---|---|---|---|
| 2026-10-26T14:00 | XAGUSD | currency_momentum | excluded |
| 2026-11-12T14:00 | XAGUSD | currency_momentum | excluded |

## Losses

| UTC | Pair | Side | Rule | Regime | Bias | TF | Feature | DistanceATR | LostLevel | SpreadATR | RR | R | MFE | MAE | Giveback | Exit | NoCostR | EndR | LaterTP | SevenDayPeak |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-09-15T07:35 | EURJPY | BUY | opening_range | CONSOLIDATING | BULLISH | M1 | London | 0.110 | True | 0.000 | 2.593 | -1.062 | 0.258 | -1.011 | 1.320 | protective | -1.100 | -3.398 | True | 0.000 |
| 2026-09-15T07:45 | AUDUSD | BUY | opening_range | STRONGLY_BEARISH | BEARISH | M5 | London | 1.007 | True | 0.000 | 0.822 | -1.005 | 0.487 | -0.944 | 1.493 | protective | -1.008 | 1.279 | True | 0.487 |
| 2026-09-15T08:00 | EURJPY | BUY | currency_momentum | CONSOLIDATING | NEUTRAL | M15 | strength_gap=0.3886 (prior 0.2422) | — | — | 0.000 | 2.874 | -0.035 | 0.690 | -0.468 | 0.725 | horizon_or_final_stop | -0.002 | -0.030 | False | 6.117* |
| 2026-09-15T08:20 | EURJPY | BUY | donchian_turtle | CONSOLIDATING | BULLISH | M15 | channel_entry=20.0000 | 0.000 | True | 0.000 | 3.134 | -1.011 | 0.123 | -0.981 | 1.135 | protective | -1.014 | 1.999 | False | 0.000 |
| 2026-09-15T08:45 | EURUSD | SELL | fibonacci_trend | POTENTIAL_REVERSAL | BEARISH | M5 | retracement=0.5652 | — | — | 0.000 | 0.762 | -1.004 | 0.150 | -0.981 | 1.154 | protective | -1.005 | -1.408 | False | 0.150 |
| 2026-09-15T08:45 | GBPUSD | SELL | fibonacci_trend | POTENTIAL_REVERSAL | BEARISH | M5 | retracement=0.6016 | — | — | 0.000 | 1.404 | -1.027 | 0.868 | -0.999 | 1.896 | protective | -1.033 | -1.433 | False | 0.868 |
| 2026-09-15T09:00 | XAUUSD | SELL | currency_momentum | POTENTIAL_REVERSAL | BEARISH | M15 | strength_gap=-0.6099 (prior -0.3995) | — | — | 0.001 | 2.989 | -0.755 | 0.028 | -0.909 | 0.783 | horizon_or_final_stop | -0.754 | -0.755 | False | 0.028 |
| 2026-09-15T11:00 | EURUSD | SELL | ma_trend | STRONGLY_BEARISH | BEARISH | M5 | roc_12=-0.0005 | 0.417 | True | 0.000 | 2.321 | -1.019 | 0.000 | -0.989 | 1.019 | protective | -1.022 | -1.314 | False | 0.000 |
| 2026-09-15T11:00 | EURUSD | SELL | fibonacci_trend | STRONGLY_BEARISH | BEARISH | M5 | retracement=0.5652 | — | — | 0.000 | 0.851 | -1.004 | 0.000 | -0.981 | 1.004 | protective | -1.005 | -1.052 | False | 0.000 |
| 2026-09-15T11:10 | EURGBP | SELL | ma_trend | SIDEWAYS | NEUTRAL | M5 | roc_12=-0.0002 | 0.982 | True | 0.000 | 2.297 | -1.001 | 0.323 | -0.964 | 1.323 | protective | -1.001 | -0.239 | False | 0.323 |
| 2026-09-15T11:25 | EURGBP | SELL | ma_trend | SIDEWAYS | NEUTRAL | M5 | roc_12=-0.0005 | 1.041 | True | 0.000 | 2.391 | -1.002 | 0.277 | -0.966 | 1.278 | protective | -1.002 | -0.704 | False | 0.277 |
| 2026-09-15T11:30 | EURGBP | SELL | ma_trend | SIDEWAYS | NEUTRAL | M5 | roc_12=-0.0005 | 1.612 | True | 0.000 | 2.408 | -1.000 | 0.011 | -0.973 | 1.011 | protective | -1.000 | -0.751 | False | 0.011 |
| 2026-09-15T12:20 | XAUUSD | SELL | ma_trend | STRONGLY_BEARISH | BEARISH | M5 | roc_12=0.0030 | 0.802 | True | 0.007 | 2.962 | -1.001 | 0.232 | -1.001 | 1.233 | protective | -1.002 | -1.058 | False | 0.232 |
| 2026-09-15T12:20 | NZDUSD | SELL | ma_trend | STRONGLY_BEARISH | BEARISH | M5 | roc_12=-0.0015 | 2.249 | True | 0.000 | 2.698 | -0.167 | 0.342 | -0.771 | 0.509 | horizon_or_final_stop | -0.087 | -0.151 | False | 1.486 |
| 2026-09-15T12:45 | EURJPY | BUY | opening_range | BULLISH | BULLISH | M5 | New York | 1.430 | True | 0.000 | 0.353 | -1.018 | -0.017 | -1.000 | 1.001 | protective | -1.021 | 0.019 | True | 0.000 |
| 2026-09-15T13:05 | XAUUSD | BUY | opening_range | STRONGLY_BEARISH | BEARISH | M1 | New York | 2.138 | True | 0.014 | 0.153 | -1.002 | 0.015 | -1.002 | 1.016 | protective | -1.014 | -0.199 | True | 0.000 |
| 2026-09-15T13:20 | NZDUSD | SELL | ma_trend | STRONGLY_BEARISH | BEARISH | M5 | roc_12=-0.0016 | 1.784 | True | 0.000 | 2.559 | -1.009 | 0.389 | -0.988 | 1.398 | protective | -1.010 | -0.410 | False | 0.389 |
| 2026-09-15T13:35 | NZDUSD | SELL | ma_trend | STRONGLY_BEARISH | BEARISH | M5 | roc_12=-0.0018 | 2.720 | True | 0.000 | 2.680 | -1.014 | -0.046 | -0.998 | 0.968 | protective | -1.015 | -0.724 | False | 0.000 |
| 2026-09-15T14:15 | NZDUSD | SELL | ma_trend | STRONGLY_BEARISH | BEARISH | M5 | roc_12=-0.0011 | 0.655 | True | 0.000 | 2.558 | -0.279 | 0.523 | -0.651 | 0.802 | horizon_or_final_stop | -0.173 | -0.256 | False | 2.394 |
| 2026-09-15T14:35 | NZDUSD | SELL | ma_trend | STRONGLY_BEARISH | BEARISH | M5 | roc_12=-0.0020 | 1.625 | True | 0.000 | 2.747 | -0.447 | -0.045 | -0.775 | 0.402 | horizon_or_final_stop | -0.398 | -0.432 | False | 1.177 |
| 2026-09-15T15:50 | NZDUSD | SELL | ma_trend | STRONGLY_BEARISH | BEARISH | M5 | roc_12=-0.0005 | 1.004 | True | 0.000 | 2.477 | -1.008 | -0.112 | -0.983 | 0.896 | protective | -1.010 | -0.647 | False | 0.000 |
| 2026-10-12T09:00 | XAGUSD | SELL | currency_momentum | POTENTIAL_REVERSAL | BEARISH | M15 | strength_gap=-0.3273 (prior -0.3142) | — | — | 0.000 | 2.969 | -0.034 | 0.131 | -0.388 | 0.165 | horizon_or_final_stop | -0.026 | -0.031 | False | 8.227* |
| 2026-10-16T09:00 | XAUUSD | BUY | ma_trend | STRONGLY_BULLISH | BULLISH | M5 | roc_12=0.0033 | 1.427 | True | 0.006 | 2.978 | -1.000 | 0.284 | -1.000 | 1.284 | protective | -1.015 | -1.916 | False | 0.284 |
| 2026-10-16T14:00 | EURUSD | BUY | fibonacci_trend | STRONGLY_BULLISH | BULLISH | M5 | retracement=0.4805 | — | — | 0.000 | 0.434 | -1.004 | 0.086 | -0.995 | 1.090 | protective | -1.004 | -1.497 | False | 0.086 |
| 2026-10-19T09:00 | XAGUSD | SELL | opening_range | SIDEWAYS | NEUTRAL | M1 | London | 1.841 | True | 0.000 | 0.212 | -1.005 | 0.189 | -0.994 | 1.194 | protective | -1.005 | 0.127 | True | 0.189 |
| 2026-10-26T14:00 | XAUUSD | SELL | currency_momentum | POTENTIAL_REVERSAL | BEARISH | M15 | strength_gap=-0.3506 (prior 0.1886) | — | — | 0.001 | 2.987 | -0.735 | 0.002 | -0.995 | 0.737 | horizon_or_final_stop | -0.733 | -0.734 | False | 0.099* |
| 2026-10-30T14:00 | XAGUSD | SELL | donchian_turtle | BREAKING_OUT | BEARISH | M15 | channel_entry=20.0000 | 0.448 | True | 0.000 | 3.886 | -1.006 | 0.866 | -1.000 | 1.872 | protective | -1.006 | 0.782 | False | 0.866 |
| 2026-11-02T09:00 | EURUSD | BUY | currency_momentum | BREAKING_OUT | BULLISH | M15 | strength_gap=0.7467 (prior 0.5756) | — | — | 0.000 | 2.887 | -0.284 | 0.342 | -0.516 | 0.626 | horizon_or_final_stop | -0.264 | -0.279 | False | 0.342 |
| 2026-11-04T09:00 | AUDUSD | BUY | opening_range | BREAKING_OUT | NEUTRAL | M1 | London | 0.436 | True | 0.000 | 1.591 | -1.005 | -0.251 | -0.949 | 0.754 | protective | -1.007 | 2.038 | True | 0.000 |
| 2026-11-16T14:00 | XAUUSD | SELL | ma_trend | STRONGLY_BEARISH | BEARISH | M5 | roc_12=-0.0019 | 0.235 | True | 0.005 | 2.957 | -1.000 | 0.368 | -1.000 | 1.369 | protective | -1.004 | 0.793 | False | 0.368 |
| 2026-11-17T09:00 | GBPUSD | SELL | ma_trend | BEARISH | BEARISH | M5 | roc_12=-0.0007 | 0.173 | True | 0.000 | 2.682 | -1.005 | 0.067 | -0.988 | 1.072 | protective | -1.006 | -0.494 | False | 0.067 |
| 2026-11-17T09:00 | AUDUSD | SELL | ma_trend | STRONGLY_BEARISH | BEARISH | M5 | roc_12=-0.0008 | 0.303 | True | 0.000 | 2.533 | -1.008 | 1.070 | -0.984 | 2.078 | protective | -1.010 | -0.074 | False | 1.070 |
| 2026-11-20T09:00 | XAUUSD | BUY | opening_range | STRONGLY_BEARISH | BEARISH | M1 | London | 0.393 | True | 0.004 | 1.730 | -1.003 | 0.264 | -1.002 | 1.266 | protective | -1.006 | -2.120 | True | 0.000 |
| 2026-11-26T14:00 | GBPUSD | BUY | currency_momentum | CONSOLIDATING | BULLISH | M15 | strength_gap=0.4544 (prior 0.2660) | — | — | 0.000 | 2.822 | -0.508 | 0.132 | -0.759 | 0.639 | horizon_or_final_stop | -0.486 | -0.500 | False | 0.132 |
| 2026-12-02T09:00 | GBPUSD | SELL | ma_trend | BEARISH | BEARISH | M5 | roc_12=0.0001 | 0.123 | True | 0.000 | 2.586 | -1.003 | 0.447 | -0.981 | 1.450 | protective | -1.004 | -1.101 | False | 0.447 |
| 2026-12-03T14:00 | EURUSD | SELL | ma_trend | STRONGLY_BEARISH | BEARISH | M5 | roc_12=-0.0019 | 2.013 | True | 0.000 | 2.836 | -0.008 | 0.207 | -0.768 | 0.214 | horizon_or_final_stop | 0.037 | 0.000 | False | 0.865* |
| 2026-12-03T14:00 | EURUSD | SELL | time_series_momentum | STRONGLY_BEARISH | BEARISH | M5 | roc_12=-0.0019 | 0.595 | True | 0.000 | 2.836 | -0.008 | 0.207 | -0.768 | 0.214 | horizon_or_final_stop | 0.037 | 0.000 | False | 0.865* |
| 2026-12-04T09:00 | EURUSD | SELL | ma_trend | STRONGLY_BEARISH | BEARISH | M5 | roc_12=-0.0009 | 1.580 | True | 0.000 | 2.761 | -0.265 | 0.453 | -0.630 | 0.718 | horizon_or_final_stop | -0.221 | -0.255 | False | 0.453 |
| 2026-12-04T09:00 | GBPUSD | SELL | currency_momentum | BREAKING_OUT | BEARISH | M15 | strength_gap=-0.7245 (prior -0.6589) | — | — | 0.000 | 2.921 | -0.933 | 0.204 | -0.940 | 1.138 | horizon_or_final_stop | -0.931 | -0.927 | False | 0.204 |
| 2026-12-08T14:00 | AUDUSD | SELL | ma_trend | BEARISH | BEARISH | M5 | roc_12=-0.0016 | 0.896 | True | 0.000 | 2.584 | -0.452 | 0.732 | -0.832 | 1.184 | horizon_or_final_stop | -0.391 | -0.434 | False | 0.732 |
| 2026-12-14T09:00 | XAGUSD | SELL | opening_range | BEARISH | BEARISH | M1 | London | 1.283 | True | 0.000 | 0.374 | -1.016 | 0.342 | -1.003 | 1.358 | protective | -1.017 | -2.679 | True | 0.342 |
| 2026-12-15T14:00 | XAGUSD | SELL | currency_momentum | SIDEWAYS | BEARISH | M15 | strength_gap=-0.3143 (prior 0.1386) | — | — | 0.000 | 2.992 | -0.804 | 0.095 | -0.897 | 0.899 | horizon_or_final_stop | -0.803 | -0.802 | False | 0.095 |

## Non-losses

| UTC | Pair | Side | Rule | Regime | Bias | TF | Feature | DistanceATR | LostLevel | SpreadATR | RR | R | MFE | MAE | Giveback | Exit | NoCostR | EndR | LaterTP | SevenDayPeak |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-09-15T07:55 | XAGUSD | SELL | opening_range | BEARISH | BEARISH | M5 | London | 1.850 | False | 0.000 | 0.269 | 0.269 | 0.269 | -0.231 | 0.000 | target | 0.286 | -1.608 | True | 0.658 |
| 2026-09-15T12:00 | NZDUSD | SELL | fibonacci_trend | STRONGLY_BEARISH | BEARISH | M15 | retracement=0.4062 | — | — | 0.000 | 0.089 | 0.089 | 0.089 | -0.054 | 0.000 | target | 0.122 | 0.121 | True | 2.086* |
| 2026-09-15T12:10 | NZDUSD | SELL | ma_trend | STRONGLY_BEARISH | BEARISH | M5 | roc_12=-0.0010 | 1.817 | True | 0.000 | 2.611 | 0.065 | 0.565 | -0.732 | 0.501 | horizon_or_final_stop | 0.186 | 0.083 | False | 1.900 |
| 2026-09-15T12:10 | NZDUSD | SELL | fibonacci_trend | STRONGLY_BEARISH | BEARISH | M5 | retracement=0.6122 | — | — | 0.000 | 0.321 | 0.321 | 0.335 | -0.410 | 0.014 | target | 0.413 | 0.061 | True | 4.268* |
| 2026-09-15T13:30 | EURJPY | BUY | currency_momentum | BULLISH | NEUTRAL | M15 | strength_gap=0.3779 (prior 0.2528) | — | — | 0.000 | 2.852 | 0.073 | 0.254 | -0.362 | 0.181 | horizon_or_final_stop | 0.110 | 0.077 | False | 0.784 |
| 2026-09-15T15:50 | USDJPY | BUY | fibonacci_trend | STRONGLY_BULLISH | BULLISH | M5 | retracement=0.5987 | — | — | 0.000 | 0.092 | 0.092 | 0.096 | -0.500 | 0.004 | target | 0.145 | -0.147 | True | 1.230* |
| 2026-09-22T14:00 | EURUSD | SELL | fibonacci_trend | STRONGLY_BEARISH | BEARISH | M5 | retracement=0.5994 | — | — | 0.000 | 0.937 | 0.937 | 0.937 | -0.130 | 0.000 | target | 1.039 | 0.653 | True | 5.991* |
| 2026-09-23T09:00 | EURUSD | SELL | ma_trend | STRONGLY_BEARISH | BEARISH | M5 | roc_12=-0.0007 | 1.283 | False | 0.000 | 2.600 | 0.713 | 1.487 | -0.261 | 0.774 | horizon_or_final_stop | 0.894 | 0.730 | False | 9.136* |
| 2026-09-23T09:00 | GBPUSD | SELL | ma_trend | STRONGLY_BEARISH | BEARISH | M5 | roc_12=-0.0009 | 1.646 | False | 0.000 | 2.746 | 1.471 | 2.253 | -0.139 | 0.781 | horizon_or_final_stop | 1.648 | 1.484 | False | 5.953* |
| 2026-09-23T14:00 | EURUSD | SELL | donchian_turtle | BREAKING_OUT | BEARISH | M15 | channel_entry=20.0000 | 0.374 | True | 0.000 | 3.676 | 0.324 | 1.975 | -0.671 | 1.651 | horizon_or_final_stop | 0.444 | 0.339 | False | 2.812* |
| 2026-09-23T14:00 | GBPUSD | SELL | donchian_turtle | BREAKING_OUT | BEARISH | M15 | channel_entry=20.0000 | 0.176 | True | 0.000 | 3.781 | 0.438 | 2.144 | -0.478 | 1.706 | horizon_or_final_stop | 0.535 | 0.450 | False | 3.245* |
| 2026-09-30T14:00 | XAUUSD | SELL | opening_range | SIDEWAYS | NEUTRAL | M1 | New York | 2.023 | False | 0.011 | 0.236 | 0.236 | 0.246 | -0.125 | 0.010 | target | 0.250 | 3.078 | True | 4.585* |
| 2026-09-30T14:00 | XAUUSD | SELL | fibonacci_trend | SIDEWAYS | BEARISH | M15 | retracement=0.4472 | — | — | 0.001 | 2.202 | 0.847 | 0.989 | -0.209 | 0.142 | horizon_or_final_stop | 0.853 | 0.847 | False | 1.443* |
| 2026-10-08T09:00 | AUDUSD | SELL | ma_trend | STRONGLY_BEARISH | BEARISH | M5 | roc_12=0.0009 | 0.363 | True | 0.000 | 2.582 | 1.054 | 1.979 | -0.527 | 0.925 | horizon_or_final_stop | 1.307 | 1.074 | False | 1.979 |
| 2026-10-14T14:00 | XAGUSD | SELL | donchian_turtle | BREAKING_OUT | BEARISH | M15 | channel_entry=20.0000 | 0.554 | False | 0.000 | 3.992 | 1.250 | 1.411 | -0.140 | 0.161 | horizon_or_final_stop | 1.269 | 1.253 | False | 1.553* |
| 2026-10-15T14:00 | GBPUSD | BUY | ma_trend | STRONGLY_BULLISH | BULLISH | M5 | roc_12=0.0009 | 0.856 | True | 0.000 | 2.874 | 0.333 | 0.382 | -0.544 | 0.048 | horizon_or_final_stop | 0.379 | 0.339 | False | 4.705* |
| 2026-10-16T09:00 | GBPUSD | BUY | ma_trend | BREAKING_OUT | BULLISH | M5 | roc_12=0.0023 | 2.611 | False | 0.000 | 2.779 | 0.159 | 1.006 | -0.202 | 0.847 | horizon_or_final_stop | 0.224 | 0.168 | False | 2.089* |
| 2026-10-16T09:00 | GBPUSD | BUY | donchian_turtle | BREAKING_OUT | BULLISH | M15 | channel_entry=20.0000 | 0.348 | True | 0.000 | 3.472 | 0.301 | 1.904 | -0.383 | 1.603 | horizon_or_final_stop | 0.445 | 0.319 | False | 3.953 |
| 2026-10-16T09:00 | GBPUSD | BUY | time_series_momentum | BREAKING_OUT | BULLISH | M5 | roc_12=0.0023 | 0.348 | True | 0.000 | 2.779 | 0.159 | 1.006 | -0.202 | 0.847 | horizon_or_final_stop | 0.224 | 0.168 | False | 2.089* |
| 2026-10-19T14:00 | AUDUSD | BUY | fibonacci_trend | STRONGLY_BULLISH | BULLISH | M5 | retracement=0.5405 | — | — | 0.000 | 0.101 | 0.101 | 0.101 | -0.287 | 0.000 | target | 0.195 | -0.911 | True | 0.270 |
| 2026-10-21T09:00 | AUDUSD | BUY | fibonacci_trend | STRONGLY_BULLISH | BULLISH | M5 | retracement=0.5819 | — | — | 0.000 | 0.081 | 0.081 | 0.081 | -0.244 | 0.000 | target | 0.135 | 0.351 | True | 0.443 |
| 2026-10-27T09:00 | AUDUSD | BUY | opening_range | CONSOLIDATING | NEUTRAL | M5 | London | 1.569 | False | 0.000 | 0.381 | 0.381 | 0.381 | -0.857 | 0.000 | target | 0.698 | 1.066 | True | 7.728 |
| 2026-11-10T14:00 | AUDUSD | SELL | fibonacci_trend | BREAKING_OUT | BEARISH | M15 | retracement=0.4489 | — | — | 0.000 | 0.231 | 0.231 | 0.231 | -0.208 | 0.000 | target | 0.249 | 0.226 | True | 2.303* |
| 2026-11-13T14:00 | XAGUSD | SELL | currency_momentum | BEARISH | BEARISH | M15 | strength_gap=-0.4120 (prior -0.3126) | — | — | 0.000 | 2.995 | 0.929 | 1.299 | -0.421 | 0.370 | horizon_or_final_stop | 0.945 | 0.932 | False | 13.150* |
| 2026-11-30T09:00 | AUDUSD | SELL | ma_trend | BREAKING_OUT | BEARISH | M5 | roc_12=-0.0027 | 2.691 | False | 0.000 | 2.644 | 0.581 | 1.240 | -0.395 | 0.659 | horizon_or_final_stop | 0.729 | 0.597 | False | 1.999 |
| 2026-11-30T09:00 | AUDUSD | SELL | time_series_momentum | BREAKING_OUT | BEARISH | M5 | roc_12=-0.0027 | 0.298 | True | 0.000 | 2.644 | 0.581 | 1.240 | -0.395 | 0.659 | horizon_or_final_stop | 0.729 | 0.597 | False | 1.999 |
| 2026-12-11T14:00 | AUDUSD | SELL | time_series_momentum | SIDEWAYS | NEUTRAL | M5 | roc_12=-0.0017 | 0.439 | True | 0.000 | 2.706 | 0.173 | 1.731 | -0.684 | 1.558 | horizon_or_final_stop | 0.297 | 0.190 | False | 12.976* |
| 2026-12-15T09:00 | GBPUSD | SELL | ma_trend | STRONGLY_BEARISH | BEARISH | M5 | roc_12=-0.0011 | 0.454 | True | 0.000 | 2.744 | 0.580 | 1.244 | -0.671 | 0.665 | horizon_or_final_stop | 0.693 | 0.592 | False | 1.244 |
| 2026-12-16T14:00 | EURUSD | SELL | fibonacci_trend | POTENTIAL_REVERSAL | BEARISH | M5 | retracement=0.6062 | — | — | 0.000 | 1.240 | 1.240 | 1.250 | -0.690 | 0.011 | target | 1.516 | 4.160 | True | 4.570 |
