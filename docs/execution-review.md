# Execution and entry review, 20 December 2026

## Decision

Keep the existing nine production strategies, settings, trade management and risk limits. No production-equivalent outcome or new independent holdout supports tuning. The previous technical replay materially overstated eligibility. **No strategy is cleared for LIVE.**

- [Previous metrics and individual outcomes](strategy-tick-audit.md) cover 71 priced observations from 73 setups.
- [Rechecked metrics, exclusions, cohorts and matched exits](decision-audit.md) cover 1,360 candidates. All 11 surviving technical observations were XAUUSD. Results are highly selected by data availability.
- [All decision records](decision-audit.csv) identify the source, timestamps, symbol, side, confirmation context, spread, projected RR, blockers, modeled original monetary risk, realized R, USD net, excursions, giveback and stress. Empty fields mean unavailable or inapplicable. The production column explicitly flags unavailable evidence.

### Before and after on identical candidates

|Strategy|Original candidates|Old N|Old total R|Rechecked N|Rechecked total R|
|---|---:|---:|---:|---:|---:|
|Momentum Pullback Continuation|13|13|−0.101|1|+0.847|
|Donchian Channel Breakout|6|6|+0.296|0|—|
|Time-Series Momentum|4|4|+0.905|0|—|
|Moving-Average Trend Following|27|27|−9.731|3|−3.001|
|Currency Strength Momentum|12|10|−3.085|2|−1.490|
|Opening Range Breakout|11|11|−7.229|0|—|
|Volatility Compression Breakout|0|0|—|0|—|
|Bollinger Band Mean Reversion|0|0|—|0|—|
|RSI Mean Reversion|0|0|—|0|—|

Original total −18.946R. The six remaining technical trades lost 3.644R, or −0.607R apiece. The smaller aggregate loss reflects exclusions. The original mean was −0.267R. The separate 764-candidate expansion contributed five more losses totaling −4.380R. The additional 523 opening-range candidates contributed no eligible trades. The pooled technical sample lost 8.024R over 11 observations, with one win. The very large negative per-trade Sharpe values reflect tiny denominators on nearly identical losses. They have no useful precision. Drawdown is realized USD on independent opportunities, excluding portfolio overlap.

## Where zero spread originated

A fresh read from the connected DEMO terminal returned exactly the archived millisecond timestamp, bid and ask arrays for all 66 distinct four-hour windows behind the 73 original setups. The new export retained the broker tick flags. Of 66 first ticks, 58 had equal positive sides. Of those, 37 had flag value 134 and 21 had 130. Several entire paths had equal prices on both sides. All 64 equal-side candidate openings also had zero M5 spread in the bar export. Two of these had already been excluded for size, giving the previously reported 62 of 71.

The zero is present in the broker history for the selected z-suffixed contracts before conversion. It survives re-export and occurs beyond the first tick. This rules out loader arithmetic or selecting a single anomalous tick as the general explanation. Whether the broker offered zero spread at those moments or stored the two sides identically remains unresolved. A positive spread on another broker would not establish execution on this account.

The simulator previously rejected crossed quotes while accepting equality. It now rejects absent fields, nonfinite or nonpositive prices, crossed markets, zero opening spread, a later zero spread, timestamp errors, late starts, incomplete ends and gaps over five minutes. It never searches forward to replace an invalid opening quote. Rejecting the entire zero-contaminated window is an additional retrospective data-quality exclusion, not an entry signal. The M5 bar proxy also excludes nonpositive spread. Bid-only movement can still be inspected separately.

### How eligibility differs from execution

Re-evaluation uses closed bars, the first actual quote midpoint for the same setup and side, broker tick rounding, the shared production bracket check, executable-side invalidation, reclaim, confirmation expiry, abnormal volatility and the gold session, spread, volatility, RR and price-action checks. Two original opening-range results failed to reconfirm at the midpoint. The third positive-spread opening-range result failed gold RR and price action. Size rounds down by lot step under the historical USD 50 budget (0.5% of USD 10,000), USD 7 per lot commission, two points of adverse slippage on entry and non-target exit, 400× leverage and the existing USD 5,000 modeled margin ceiling. Realized losses can exceed initial risk through slippage or gaps. No stop on an open position is changed.

The archived specifications are snapshots. Short-term FX conversion uses closed M5 prices. CHFSGD lacks the synchronized SGD conversion series. Positive quotes do not prove historical market availability, account exposure, freeze and margin terms at the time, order acceptance or portfolio controls. Production also requires sufficient contemporaneous macro evidence, calendar status, signal score, competing strategy adjudication and risk approval. No simulation issues an order. All results remain technical-only.

The available local news and fundamental histories begin in December 2026. For December 11 AUDUSD, December 15 GBPUSD and December 16 EURUSD there were preceding currency analyses, but complete as-observed news quality and blackout histories were unavailable. Both late XAGUSD decisions lacked a preceding silver analysis. Mutable economic-event fields do not establish a vintage. No current headline classification, later revision, estimated neutral macro score or transplanted feed was used.

## The 764 expanded candidates

The September 2025 through August 2026 screens reproduced all original counts and closed-bar setup keys. Candidate identity uses the first eligible confirmation per direction and setup. Expensive checks follow vectorized prerequisites. The two range rules share a stable-boundary precheck. Continuous-history exponential prefilters can miss borderline candidates. The two reversal lists can overlap.

|Strategy|Candidates|Missing ticks|Zero at open|Other exclusions|Technical prices|Net R|
|---|---:|---:|---:|---:|---:|---:|
|Compression|723|600|93|25|5|−4.380|
|RSI|24|17|6|1|0|—|
|Bollinger|17|11|5|1|0|—|

Of 136 recovered windows, 104 opened at zero spread, two later contained zeros and one had incomplete coverage. Of the remaining 29, one failed quote-time reconfirmation, eleven failed the gold session, eleven failed gold price action and one failed sizing or fill constraints. The five remaining gold compression trades all lost. No positive expectancy can be inferred for any of the three strategies. The other 628 have no defensible tick price. The archive distinguishes missing paths from failures of the technical rule. Bulk retrieval was stopped after delayed worker reconciliation. Subsequent collection was restricted to cached months with a latency cutoff.

The range strategies already aim first at the tested range midpoint and invalidate beyond the excursion or boundary. At the preceding close, before any execution costs, ten of seventeen Bollinger and eleven of twenty-four RSI targets offered less than 1.5R. Median gross RR was 0.991 and 1.575 respectively. This further limits executability after the previously documented ADX and boundary filters. No contradiction was demonstrated. Moving targets beyond equilibrium to pass a floor would change the thesis.

## Opening range path reconstruction

The eight original protective exits replayed at exactly the archived stop timestamps. Six began with equal bid and ask. The two positive-spread gold entries failed the additional checks above. These paths describe price behavior only. All times below are elapsed minutes from the original UTC decision. Depth is entry-to-stop distance divided by pre-open ATR. Excursions use historical entry and original risk in price units before exit fees. Negative pre-stop peak means that even the best quote remained adverse.

|UTC date and time|Pair|Stop|Target|ATR|Depth|Pre-stop peak R|Worst R to target|Four-hour peak R|Four-hour worst R|End R|
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|09-15 07:35|EURJPY|4.17|30.10|0.06366|0.42|0.53|−2.92|9.37|−4.06|−3.12|
|09-15 07:45|AUDUSD|16.67|40.84|0.000189|1.26|0.70|−1.95|2.47|−1.95|1.49|
|09-15 12:45|EURJPY|3.60|45.56|0.06013|1.63|0.08|−1.34|1.36|−1.34|0.12|
|09-15 13:05|XAUUSD|2.22|41.99|3.634|2.21|0.02|−1.18|0.94|−2.36|−0.19|
|10-19 09:00|XAGUSD|98.70|236.52|0.08092|2.15|0.20|−1.67|0.41|−1.67|0.14|
|11-04 09:00|AUDUSD|1.98|39.27|0.000321|0.83|−0.06|−0.89|5.25|−0.89|2.23|
|11-20 09:00|XAUUSD|1.21|95.97|9.254|0.47|0.28|−3.56|2.98|−3.83|−2.10|
|12-14 09:00|XAGUSD|17.54|77.94|0.10365|1.45|0.35|−1.02|2.17|−3.53|−2.67|

Five stopped in the first M5 bar. Three had less than one ATR of protection. Four recovered the boundary on the stop bar. The November 4 AUDUSD path is consistent with a shallow sweep. November 20 gold moved 3.56R against the entry before reaching target. Four paths ended adverse. The later bounce alone does not identify the original thesis as correct.

A wick reclaim means an adverse bid excursion through the boundary followed by a close back outside. A structural break here means a close through the previous three completed M5 extremes. Counts cover the full window. Break and reclaim times report the first such close following the stop. These proxies cannot identify liquidity-taking intent.

|UTC decision|Wick reclaims|Reclaim min|Adverse break min|Favorable break min|
|---|---:|---:|---:|---:|
|09-15 07:35|5|20|50|25|
|09-15 07:45|1|30|20|40|
|09-15 12:45|4|10|35|40|
|09-15 13:05|10|5|80|45|
|10-19 09:00|8|100|115|155|
|11-04 09:00|2|5|95|40|
|11-20 09:00|4|10|30|80|
|12-14 09:00|6|20|20|55|

The production rule already requires breakout, retest and renewed confirmation. An additional 523 session setups from the same year had 496 gross objectives below 1.5R. Of 97 retrieved paths, 75 opened at zero spread, 21 failed net RR and one failed the reward-versus-cost check. In a shadow comparison on 25 positive-spread opening windows across the two archives, the first new structural stop, renewed retest, failed-break recovery, three-bar reclaim and volatility displacement generated 25, 4, 2, 5 and 2 evaluations respectively. None passed. The shadow stop used the five-bar extreme plus the existing 0.15 instrument ATR buffer. Each alternate kept the original objective and end time. These are proposed new entries only. The overwhelming constraint was insufficient reward after resizing, with no evidence that widening protection is justified.

## Five-year cross-check

A separate local archive contained paired M5 bid and ask candles on ten symbols in 2020–2024. The opening-range screen processed 3,720,686 nonflat paired bars, reconstructed complete M15 and H1 bars and used weekday local London and New York openings, independent DST clocks and M5 confirmations. No M1 fallback was available. The first setup per opening was frozen before pricing. Missing future bars do not select candidates. The USD conversions use closed prices. The venue differs from the operational account. These are bar proxies with contemporary contract assumptions, no intrabar tick sequence, no calendar or portfolio approval, no full gold context and stop-first treatment of ambiguity.

|Descriptive window|Candidates|Priced|Total R|Stops|Later target|1.5× cost N|Stress R|
|---|---:|---:|---:|---:|---:|---:|---:|
|2020–21 development|792|6|−6.000|6|1|1|−1.000|
|2022 forward|487|3|−0.198|2|1|1|−1.000|
|2023 forward|438|1|−1.000|1|1|1|−1.000|
|2024 previously available|445|4|−4.000|4|1|2|−2.000|

Of 2,162 technical opportunities, 1,078 failed relative spread, 764 failed reward versus costs, 183 failed net RR, 119 failed quote or setup reconfirmation, three failed bracket constraints and one invalidated. Among fourteen priced paths, thirteen stopped and only four of those subsequently touched target. No stop and target shared an ambiguous first-hit bar. London lost 6.198R across nine, New York 5R across five. EURJPY lost 3.198R on six, GBPJPY and USDJPY each lost 3R on three, AUDUSD and EURUSD each lost 1R on one. GBPUSD, NZDUSD, USDCAD, USDCHF and XAUUSD had no priced outcomes. Cost stress changes eligibility. This chronological fixed-rule check is exploratory. No fresh untouched holdout was established.

## Other strategies and management

Of the original 27 protective losses, positive four-hour end marks occurred on two of thirteen MA paths, both Donchian paths, none of four momentum pullbacks and four of eight opening breaks. None outside opening range reached the original target after stopping. Currency and time-series losses ended at the horizon. Of three rechecked MA losses, one ended positive after stopping, two remained adverse and none reached 0.4R before stopping. The two currency losses had almost no favorable movement. A sign flip preceded one. Neither delay nor unstable ranking alone explains all losses. The single surviving pullback was a time exit. No Donchian or time-series observation survived the opening-spread check.

On the eleven rechecked technical observations, fixed brackets lost 8.024R. Two ATR lost 6.711R, delayed two ATR lost 7.100R and checking every third M5 bar lost 7.118R. The delay doubled warmup from six to twelve closed blocks. Structural trailing lost 6.334R and captured more of the brief compression recoveries but sacrificed most of the one winner. Its ranking changed after exclusions. No momentum extension fired. No observation reached 1R before exit. A 1R partial-profit comparison would have zero activations. Actual thesis-driven partial exits were not reproduced. The original 2 ATR improvement is not evidence for a universal policy.

Fresh seven-day exports contained 529,851 ticks for the November 13 XAGUSD sell and 168,436 for the December 11 AUDUSD sell. Gross peaks were 13.15R and 13.04R. Equal-side counts were 529,785 and 164,624. Both opened at zero spread. Silver had a 49.12-hour break and four roughly 64-minute breaks. AUDUSD had a 48.13-hour break. The patterns are consistent with closures but historical session schedules, swap vintages and protective fills through the gaps are unverified. Neither qualifies as a financed or executable 10R observation.

The technical sample cannot calibrate score or establish reliable recurring lessons. No strategy reaches the existing 30-date uncertainty gate or 120 unique calibration times. Original directional error, post-stop recovery, spread, target adequacy and giveback are retained separately. No research outcome trains production. Existing daily clustering, recency weighting, bounded learning and abstention remain unchanged. No new weights, confirmation countdown or autonomous risk changes were introduced.

## Worker and outstanding work

The service confirmed CHFSGDz SELL, SL 1.50639, TP 1.46285 and zero pending orders before and after deployment. A large broker history synchronization delayed reconciliation. The downloader was stopped, then the application shut down cleanly at 06:51:40 UTC. Its old shell emitted an exit-time command error after the launcher file changed. Systemd relaunched the service under the existing always-restart policy. The new boot logged revision 67db639+local, preserving the pre-existing checkout changes. Later commits are offline research, tests and documentation. DEMO startup completed at 06:53:16 with 80 mapped instruments. Dashboard health returned ok. The account database passed quick_check. The 07:03:17 snapshot still showed one position and the hold remained true. Scans after recovery produced zero orders.

No fresh strategy order, broker modification, natural close, settlement, reset backup, reset or post-reset learning lifecycle occurred. The recovered entry intent and open exposure must be reconciled before the [existing reset procedure](engine-upgrade.md#reset-status-and-procedure). The verified preconditions are absent. No scheduled destructive operation exists. No LIVE activation occurred. A separate historical feed or isolated research terminal is needed for the missing windows without blocking the operational MT5 connection. Full nine-strategy multi-year coverage, vintage fundamentals, financed execution, independent validation and DEMO lifecycle verification remain open.

## Reproduction

The private dated archive beside the checkout contains the raw tick exports with flags, contract snapshots, replay input and results, collection logs and checksums. Work from a private output directory. Use the original extended bars for the first command and the separate paired CSV directory for the last. Existing archive files should remain immutable.

```sh
python -m fx_trading_platform.backtesting.entry_audit "$bars" "$archive/replay/input" "$archive" > checked.jsonl
python -m fx_trading_platform.backtesting.decision_report checked.jsonl decisions.csv > decisions.md
python -m fx_trading_platform.backtesting.stop_paths "$archive/replay/original" "$archive" > paths.jsonl
python -m fx_trading_platform.backtesting.paired_sessions "$paired" "$archive/additional.json" --leverage 400 > sessions.jsonl
```

Use the candidates and opening_screen modules with the extended bars and half-open dates 2025-09-01 and 2026-09-01 to recreate the two additional screens. The full suite passed 343 tests, with the optional native MT5 binding skipped. The subsequent focused suite passed 19 tests. The Wine broker checks were read-only and separate from controlled tests.
