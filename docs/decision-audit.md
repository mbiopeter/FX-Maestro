# Rechecked MT5 technical opportunities

See [scope and definitions](execution-review.md). No observations are production-validated. Expectancy and drawdown in USD, excursions in R and stress at 1.5×.

| Strategy | Candidates | N | Win% | MeanR | E | PF | Sharpe | DD | Streak | MFE | MAE | Giveback | StressN | StressMeanR |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| compression | 723 | 5 | 0.000 | -0.876 | -28.112 | 0.000 | -3.493 | 140.560 | 5 | 0.572 | -0.940 | 1.448 | 5 | -0.877 |
| rsi_reversion | 24 | 0 | — | — | — | — | — | — | — | — | — | — | 0 | — |
| ma_trend | 27 | 3 | 0.000 | -1.000 | -43.929 | 0.000 | -5726.761 | 131.788 | 3 | 0.295 | -1.000 | 1.295 | 3 | -1.001 |
| opening_range | 534 | 0 | — | — | — | — | — | — | — | — | — | — | 0 | — |
| mean_reversion | 17 | 0 | — | — | — | — | — | — | — | — | — | — | 0 | — |
| fibonacci_trend | 13 | 1 | 100.000 | 0.847 | 25.680 | — | — | 0.000 | 0 | 0.989 | -0.209 | 0.142 | 1 | 0.844 |
| donchian_turtle | 6 | 0 | — | — | — | — | — | — | — | — | — | — | 0 | — |
| time_series_momentum | 4 | 0 | — | — | — | — | — | — | — | — | — | — | 0 | — |
| currency_momentum | 12 | 2 | 0.000 | -0.745 | -27.664 | 0.000 | -72.672 | 55.329 | 2 | 0.015 | -0.952 | 0.760 | 2 | -0.745 |

## First exclusion per candidate

| Strategy | Exclusions |
|---|---|
| compression | missing_ticks (600), zero_opening_spread (93), gold_price_action (11), gold_session (9), zero_path_spread (2), size_margin_or_fill_constraint (1), decision_mismatch (1), incomplete_path (1) |
| rsi_reversion | missing_ticks (17), zero_opening_spread (6), gold_session (1) |
| ma_trend | zero_opening_spread (24) |
| opening_range | missing_ticks (426), zero_opening_spread (83), rr_below_floor (21), decision_mismatch (2), Projected reward is too small relative to execution costs (1), gold_rr (1) |
| mean_reversion | missing_ticks (11), zero_opening_spread (5), gold_session (1) |
| fibonacci_trend | zero_opening_spread (12) |
| donchian_turtle | zero_opening_spread (6) |
| time_series_momentum | zero_opening_spread (4) |
| currency_momentum | zero_opening_spread (10) |

## Count and total R

| Strategy | Instrument | Session | Regime |
|---|---|---|---|
| compression | XAUUSD (5) -4.38 | ASIA (3) -2.38, LONDON (1) -1.00, LONDON_NY_OVERLAP (1) -1.00 | BEARISH (1) -1.00, BULLISH (1) -0.37, SIDEWAYS (3) -3.00 |
| rsi_reversion | — | — | — |
| ma_trend | XAUUSD (3) -3.00 | LONDON (1) -1.00, LONDON_NY_OVERLAP (2) -2.00 | STRONGLY_BEARISH (2) -2.00, STRONGLY_BULLISH (1) -1.00 |
| opening_range | — | — | — |
| mean_reversion | — | — | — |
| fibonacci_trend | XAUUSD (1) +0.85 | LONDON_NY_OVERLAP (1) +0.85 | SIDEWAYS (1) +0.85 |
| donchian_turtle | — | — | — |
| time_series_momentum | — | — | — |
| currency_momentum | XAUUSD (2) -1.49 | LONDON (1) -0.76, LONDON_NY_OVERLAP (1) -0.73 | POTENTIAL_REVERSAL (2) -1.49 |

## Matched management totals in R

| Strategy | Fixed | ATR2 | ATR2.5 | ATR3 | Swing | Swing+extension | MomentumTrail | Delayed2 | Slow2 |
|---|---|---|---|---|---|---|---|---|---|
| compression | -4.380 | -2.716 | -3.228 | -3.173 | -1.859 | -1.859 | -2.805 | -3.105 | -3.101 |
| ma_trend | -3.001 | -3.001 | -3.001 | -3.001 | -3.001 | -3.001 | -3.001 | -3.001 | -3.001 |
| fibonacci_trend | 0.847 | 0.496 | 0.847 | 0.847 | 0.016 | 0.016 | 0.496 | 0.496 | 0.474 |
| currency_momentum | -1.490 | -1.490 | -1.490 | -1.490 | -1.490 | -1.490 | -1.490 | -1.490 | -1.490 |
