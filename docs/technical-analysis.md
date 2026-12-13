# Technical analysis and time alignment

Start with the [data service](../fx_trading_platform/market_data/data_service.py) and [multi-timeframe analyzer](../fx_trading_platform/technical_analysis/mtf_analyzer.py). MT5 bars carry opening timestamps. A 10:00 UTC M5 bar can first contribute a completed candle at 10:05. A current executable tick is a separate input.

The scanner asks for 260 D1, H4 and H1 bars and 180 bars on other configured frames. It retains frames with at least 25 rows and requires H1. SQLite cache refreshes are incremental when enough rows are available. The orchestrator can reuse a frame until another close is due. The analyzer compares full frames to catch corrections when refreshed. A cached bar does not demonstrate current broker liquidity.

## Direction and timing

| View | Inputs and weights | Use |
|---|---|---|
| Daily | D1 alone | DEMO countertrend context and LIVE baseline filter |
| Higher | D1 0.55, H4 0.45 | Broader trend and countertrend context |
| Primary | H1 0.45, M30 0.30, M15 0.25 | Intraday structure and agreement |
| Entry | M5 0.60, M1 0.40 | Timing context, distinct from the entry score |

For each available frame combine 0.65 times signed indicator trend strength with 0.35 times structural direction (+1, 0, −1). Divide the weighted sum by available weights. At +0.18 or above bias is bullish, at −0.18 or below bearish, otherwise neutral. Alignment separately measures trend agreement across D1 through M15. See [direction selection](signal-engine.md) for how DEMO evaluates intraday conflicts.

## What each feature contributes

| Source | Interpretation and caution |
|---|---|
| [Indicators](../fx_trading_platform/technical_analysis/indicators.py) | EMA 20/50/100/200 and SMA 20/50 describe trend. RSI14 uses smoothed gains and losses. MACD uses EMA12 minus EMA26 and a nine-period signal. ADX14 measures directional strength. Several features derive from the same closes. |
| Volatility | True range is the maximum of high−low and the absolute high/low gaps from prior close. ATR14 uses exponential smoothing with alpha 1/14. ATR ratio compares it with its rolling 50-bar mean. Bollinger bands use a rolling 20-bar center and dispersion. |
| [Structure](../fx_trading_platform/technical_analysis/market_structure.py) | Default swing windows use three bars either side. A pivot is unknowable at its own timestamp. Break of structure (BOS) and change of character (CHoCH) distinguish continuation and potential transition. |
| [Liquidity](../fx_trading_platform/technical_analysis/liquidity.py) | Cluster levels using 0.25 ATR tolerance and inspect sweeps and prospective targets. These infer liquidity from candles without an order book. |
| [Candles](../fx_trading_platform/technical_analysis/price_action.py), [zones](../fx_trading_platform/technical_analysis/supply_demand.py), [SMC](../fx_trading_platform/technical_analysis/smc.py) | Rejection, engulfing, displacement, gaps, order blocks and premium/discount qualify entries and boundaries. Heikin-Ashi is a transformed series, unsuitable as a fill price. |

The local condition checks abnormal volatility first (ATR ratio ≥2.2), then breakouts, CHoCH, directional trends and range conditions. A strong trend requires strength ≥0.72 and matching structural direction. The overall condition normally follows H1. The [Director's regime](financial-engineering.md) is a different classification.

[Documentation index](README.md)
