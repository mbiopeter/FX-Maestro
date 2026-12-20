# Forward opportunity protocol v1

Freeze on 20 December 2026 before first collection. First full UTC week starts 21 December. First eight weeks are development, next eight walk-forward, following eight sealed until completion. Require 100 completed positions and 30 distinct UTC decision weeks per arm and strategy before any recommendation, so this first cycle alone cannot authorize promotion. Extend prospectively with new sealed blocks. No automatic tuning. No live or DEMO execution by this study.

Three independent hypothetical portfolios consume the same fresh DEMO scan snapshots.

* Production reference mirrors the selected native BUY or SELL decision with its original bracket and expiry. This measures signal selection ahead of actual order authorization. No assumption of a broker fill.
* Essential uses the first closed M15 event defined below, then the next fresh observed executable side.
* Location uses the same event and frozen levels. For breaks require a subsequent closed M5 hold beyond the broken boundary. For trends wait for a quote back to the signal close or better while the direction remains intact. For fades require a subsequent M5 close continuing toward equilibrium. Reject contrary covered macro, blackout, exhausted movement (three same-direction bars expanding beyond twice the previous twenty-bar average range), failed boundary or loss of half the original target room. Missing coverage stays unknown and available for technical-only comparison. No agreement count.

Use only completed contiguous bars. Invalidation is the adverse six-bar extreme, buffered by 0.15 prior average range for the stop unless specified. Trend targets project three gross stop distances. Supporting context includes maturity, recent range expansion, macro direction and coverage. Contradictions never earn points.

|Family|Event and essential trigger|Objective / invalidation|
|---|---|---|
|MA|EMA20 slope and close reclaim|Trend|
|Time series|Twelve-bar signed change crosses one prior average range|Trend|
|Currency|Intraday rank direction with positive signed gap and directional candle|Trend, lost rank contradicts|
|Pullback|Directional 20-bar move and correction into middle 38.2–61.8%|Prior extreme / far edge|
|Donchian|Close beyond previous 20 bars|Trend / breakout bar|
|Compression|Last four ranges each below prior average and close beyond prior twelve bars|Trend / opposite channel|
|Opening|Close crosses first local 08:00 M15 range within two hours, London or NY|One range beyond edge / breakout bar|
|Bollinger|Close back inside two population deviations after outside close|20-bar mean|
|RSI|Wilder RSI14 recovers through 32 or 68|20-bar mean|

Deduplicate per event and direction, freeze levels for at most 15 minutes, use distinct subsequent timestamps, stop first, mark gaps above five minutes unresolved, time exit after four hours. Model two points adverse slippage per side and seven account units per round lot, stress incremental half of spread and friction. Require positive net potential covering four times costs, spread at most 20% of range, valid broker side, tick grid, distances and volume. Risk budget 50 account units per position. One open position per currency per portfolio, three positions maximum. This is sampled shadow research. Unknown margin, financing, unobserved ticks and incomplete data preclude broker validation.

Compare net R per candidate including abstentions, net R per sampled exit, win rate, profit factor, drawdown, delay, occupancy, excursions and stress. Use paired decision-week differences across policies and simultaneous intervals across nine families. Keep the 2020–24 archive exploratory. On existing priceable execution passes partition realized outcomes by planned net R below 1, 1–1.5, 1.5–2 and at least 2. Separate movement from modeled costs and apply chronological occupancy. Do not select a winning floor from this sample.
