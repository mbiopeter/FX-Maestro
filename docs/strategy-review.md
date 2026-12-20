# Strategy review, 20 December 2026

## Scope and decision

Continue DEMO preparation under the existing entry hold. No strategy qualifies for LIVE. The [trade appendix](strategy-tick-audit.md) includes every priced loss and win in the two available replay archives, the two exclusions and per-strategy metrics. No threshold, weight, risk limit, position policy or learning multiplier changed. No replay observations entered the broker ledger.

The original 20 development trades gained 4.627R. The two forward samples lost 1.683R on five trades and 2.432R on eight. The previously examined final eleven lost 2.497R. The earlier September 15 exploratory day lost 16.961R across 27 trades. Pooling these samples describes failure modes and heavily overrepresents one day. It provides no new independent validation. The original archive and grid checksums verified. All 71 fixed-bracket R values reproduced within 1e-10. The before and after technical results therefore share one table. Session attribution now uses the local opening clocks. The production scoring correction has no measured post-change fills.

The fixed replay lost 18.946R, with 42 losses and 29 wins. Removing costs still lost 15.581R. Stress lost 20.436R. Only two losses changed sign without friction, both EURUSD on December 3 at 14:00 UTC, from moving averages and time-series momentum. These are overlapping exposures. Removing costs also changes the sizing denominator. There were 27 protective losses and 15 losses at the window boundary. Nine losing entries had positive terminal marked movement. In 36 losses favorable excursion before exit stayed below 0.5R. Weak follow-through is common. The four-hour cap and stops censor later moves.

## Execution eligibility

The historical technical study prices setups before all account and signal gates. Of 71 entries, 62 had equal first bid and ask. Production requires positive spread. The archive cannot establish whether these are zero-spread contracts or a feed artifact. Twenty projected rewards fell below the default 1.5R floor. Only seven passed both simple screens, totaling −4.647R. This is an upper-level diagnostic using replay RR. Actual approval also needs normalized prices, freeze limits, quote age, execution costs, exposure, portfolio risk, thesis, news and other checks. The two unpriced XAGUSD shorts had more than 1.10 of price risk at 5,000 units per lot. Even 0.01 lot risked more than USD 50 before costs. Do not round up.

The four-hour model uses archived executable sides, USD 7 commission per lot, two points adverse entry and non-target exit slippage, broker stop distances, leverage and lot steps. Cross conversion uses the last closed M5 USD rate at entry. Financing, rollover, variable fills, rejection latency, conversion drift and historical freeze distances are unverified. No synchronized macro archive establishes fundamentals, news quality or blackouts. Missing information remains unknown. The appendix reports independent opportunities with realized USD drawdown and unannualized per-trade R Sharpe. It cannot estimate simultaneous portfolio exposure.

## Strategy evidence

- **Moving-Average Trend Following.** Nineteen losses had median signed distance from the M15 EMA of 1.00 ATR against 1.47 for eight wins. Late displacement alone does not explain the losses. Every loser traded back through the reference versus four winners. This is a subsequent observation, unavailable at entry. No tighter distance cutoff was fitted.
- **Opening Range Breakout.** All eight protective losses crossed back through the range boundary and subsequently touched the original target within four hours. No winner crossed back before exit. Eight of eleven brackets offered less than 1.5R. Seven M1 confirmations lost 5.856R and four M5 confirmations lost 1.373R. The paths support investigating transient breaks, tight stops and small objectives together. Wider stops could change sizing and increase giveback. No widening is justified.
- **Currency Strength Momentum.** Eight losses had median absolute gap 0.421 versus 0.395 for two wins. Two metal losses followed a gap sign flip. Six other losses occurred without one. Gap magnitude and a single prior comparison do not demonstrate persistent ranking. The archive lacks the full peer network and daily position context.
- **Momentum Pullback Continuation.** Nine wins in thirteen still produced −0.101R. The median winning initial objective was only 0.231R. Twelve objectives missed 1.5R. Median retracements of 0.565 on losses and 0.582 on wins provide little separation. Retain the correction zone.
- **Donchian Channel Breakout.** Four wins and two losses produced +0.296R. Median MFE was 1.94R on winners and 0.495R on losers. Three winners also revisited the breakout level. A first-touch invalidation would discard genuine continuations.
- **Time-Series Momentum.** Three wins in four and a tiny single loss account for the high profit factor. All four revisited the reference. All had zero recorded opening spread. There is no basis for increasing its weight.
- **Bollinger Band and RSI Mean Reversion.** On September 15 each had 2,640 directional checks. First failures were M5 confirmation 2,041, range ADX 359, volatility 55 and unstable H1 boundaries 185. None reached the oscillator distinction. Removing the oscillator requirement could not have recovered that day.
- **Volatility Compression Breakout.** The same 2,041 confirmation failures preceded 570 squeeze and 29 ATR contraction failures. Later gates, expiry, fundamentals and RR did not cause the zero technical count. Gate order affects the counts.

## Timing and regimes

A separate five-minute wait experiment used only September 15 and original development. Monitor until the next M5 close. Discard setups touching invalidation or target while waiting. Require a fresh production confirmation for the same side and setup key. Use updated brackets and the original end timestamp. Out of 47, five were invalidated or spent and 35 lacked fresh confirmation. The five dense-day matches deteriorated from −4.294R to −4.473R. The two development matches went from +2.184R to +1.312R. Waiting reduced count and worsened matched outcomes. The experiment does not justify a production delay.

A research overlay separates established trends from counter-directional four-bar M15 corrections holding the H1 swing. It labels otherwise ranging conditions with aligned H1 trend, structure and primary bias as emerging candidates. The primary production classifier is unchanged. Total entries and positive four-hour end marks in trade direction were established 17/7, pullback candidate 4/1, emerging 4/3, range 8/3, reversal 5/0, breakout 6/6, expansion 1/1, accumulation 1/0 and distribution 1/1. This tests continuation of selected trades, not unconditional regime accuracy. No subsequent observation enters the labels.

## Management

Compared with fixed brackets, 2 ATR gained 1.559R. It saved 2.516R on baseline losers and sacrificed 0.957R on winners. Swing trailing saved 1.647R and sacrificed 2.813R. Both exited 21 paths early. Swing cut too much upside in aggregate. This comparison cannot isolate confirmation latency. Momentum extension produced identical results to swing because no extension fired. An exploratory momentum trail switches between the existing 3 and 2 ATR widths according to the three-bar move relative to volatility. It gained 1.477R versus fixed. The replay only tightens above modeled break-even after six completed blocks. Opening range did not benefit from any policy. Donchian and time-series favored wider trails in these tiny cohorts.

Seven-calendar-day M5 travel before the original stop reached 3R on 14 paths, 5R on eight, 8R on four and 10R on two. The 10R candidates were XAGUSD on November 13 and AUDUSD on December 11. Both crossed gaps. Only the October 27 AUDUSD opening-range candidate exceeded 5R without a detected gap, reaching 7.73R. Treat these as research leads. Bars approximate ask from spread, exclude the stop bar, ignore the original target and do not price financing or verify thesis survival. No genuine 10R fill or target extension was established.

## Scoring and learning

A preferred regime previously granted full higher-timeframe alignment even with opposing bias. Directional preferences could also reward the opposite trend. The scorer now assesses these separately, using existing factors, and gives no news-quality points to missing coverage. The production missing-data rejection remains. Strategy agreement still earns no bonus. The raw conviction was 0.88 for every candidate. It contains no ranking information. Complete production scores were unavailable. Further dependencies among momentum, structure and confirmation remain possible.

Learning sessions now use weekday 08:00–16:00 local London and New York windows with independent DST transitions. Stored historical records were not rewritten. No individual strategy has 30 decision dates for the existing clustered expectancy interval. The existing chronological calibration requires at least 120 distinct decision timestamps, purges unavailable outcomes and checks held-forward Brier scores. No new calibration, recency coefficient or autonomous adjustment was supported.

## Reading the appendix

Times are UTC. Distance is signed bid displacement from the strategy reclaim reference in entry ATR. LostLevel measures any subsequent bid breach through exit. Feature reports a decision-time rule input. Spread is relative to ATR. MFE and signed MAE use executable marks net of commission through exit and the initial risk denominator. Giveback is MFE minus realized R. Capture is realized R divided by positive MFE and can be negative. LaterTP denotes a later quote reaching the original target, including repeat touches for winners. EndR marks the last quote even after exit. An asterisk flags a gap or truncation in the seven-day path. None of these outcome fields is used for entry.

## Operations and regression

On December 20 the service encountered an MT5 IPC timeout after boot, restarted once and returned to DEMO. A later reconnect succeeded. The worker reported zero fresh instruments at discovery and a scan with zero actionable signals and zero orders. The 06:33:43 UTC account snapshot showed one position. The DEMO ledger showed CHFSGD SELL open, SL 1.50639, TP 1.46285 and the reset hold true. The last management event observed was DETERIORATING / HOLD on December 18. This is stale evidence. No fresh thesis, modification, natural close or settlement was verified. Monitoring remains with the existing service. No forced close, reset, new encrypted export, restart for deployment or LIVE activation occurred. Follow the [existing gated cutover](engine-upgrade.md#reset-status-and-procedure) only after verified settlement and flat exposure. No autonomous reset was scheduled.

Two older closed DEMO losses belong to retired breakout_retest. The USDJPY buy exited on time after opposing structure, Heikin Ashi reversal and deteriorating momentum (−0.24R). The AUDUSD sell exited after closed M5 invalidation (−0.31R). The event records support defensive exits. They do not identify a unique cause of entry failure or prove that holding would have been better.

The full Linux regression and integration suite passed 336 tests, with the optional MetaTrader5 binding test skipped. Socket integration required local networking. Controlled tests remain separate from results. Real strategy entry, amendment, close, learning and restart after a new fill remain unverified. Pre-existing local changes remain in the checkout. The already running process does not hot-reload these commits.

## Broader screening and reproduction

The exploratory September 1, 2025 through September 1, 2026 interval excludes the ending date. All 11 exported instruments were included. The compression screen found 810,384 M5 decisions with sufficient M15 context, 97,945 with a prior squeeze, 50,431 with contraction, 18,564 with expansion, 5,632 with displacement and 723 distinct confirmed technical setups.

The range screen required H1 as well, yielding 801,475 decisions. Of these 392,580 passed ADX and 7,035 also passed the prior RSI extreme, M15 body and M5 confirmation screen. Production rules confirmed 24 distinct RSI and 17 Bollinger setups. The two lists can overlap. Both screens use continuous-history exponential indicators for shortlisting and 220-bar production rechecks for positives. Near-threshold omissions are possible. These are unpriced technical opportunities. The previously empty samples provide no basis for relaxing safeguards.

Run the following with private paths to the archived bars, signals and matching tick windows. Repeat tick_study for each archive. Use the original replay and the September 15 day file separately. The confirmation study skips labeled forward and holdout rows.

```sh
python -m fx_trading_platform.backtesting.grid "$bars" 2026-09-15T07 2026-09-15T17
python -m fx_trading_platform.backtesting.compression_screen "$bars" 2025-09-01 2026-09-01
python -m fx_trading_platform.backtesting.range_screen "$bars" 2025-09-01 2026-09-01
python -m fx_trading_platform.backtesting.tick_study "$bars" "$signals" "$ticks" > "$priced"
python -m fx_trading_platform.backtesting.confirmation_study "$bars" "$priced" "$ticks"
cat "$original_priced" "$dense_priced" | python -m fx_trading_platform.backtesting.audit
```

Full-market multi-year replay across all nine strategies, synchronized point-in-time news, historical contract terms, financed longer paths and full production eligibility remain outstanding. Freeze the rule version and date boundaries before collecting fresh later periods. Purge overlapping outcomes before each validation boundary. Preserve a final sealed period. Do not use the already reported dates as independent confirmation.
