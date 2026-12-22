# Trade thesis review, 22 December 2026

Snapshot of the primary ledger and its account-specific DEMO ledger. Backups and test databases excluded. UTC throughout. No live broker query. Reproduce the event audit from the repository root with

    python3 fx_trading_platform/reporting/thesis_audit.py fx_trading_platform/data/trading_platform.db fx_trading_platform/data/trading_platform.db.accounts/*.db

## Follow-up on GBPAUD

At 12:59:09 UTC the DEMO ledger still showed the MA exit trigger, HOLD and a spread of 0.0 against a 4.0 limit. The monitor and both broker request checks required a strictly positive spread. This incorrectly blocked valid equal bid and ask quotes. Management now accepts zero when both prices are equal, positive and finite. The earlier observations below describe the behavior before this fix.

## Observations

| Trade and entry regime (H1, normal volatility) | Entry and original evidence | Saved events / distinct bars | Longest event gap including entry | Outcome |
|---|---|---:|---:|---|
| USDJPY long, bullish breakout | Dec 14 09:47, 161.893, breakout retest 87.8, neutral fundamentals, M5 hold/reclaim 161.504, scenario 161.33167 | 153 / 135 | 426.4 s | 91 deteriorating holds. Confirmed opposition plus stalled progress led to time exit 21:05 at 161.77, net −6.48 (−0.24R). |
| AUDUSD short, bearish trend | Dec 15 00:34, 0.64487, breakout retest 89, bearish fundamentals, M5 hold/reclaim 0.64498, scenario 0.646 | 21 / 12 | 301.8 s | Favorable sampled quote 0.64403 later reversed. Two confirmations, opposing sweep, momentum deterioration, volatility expansion and Heikin-Ashi reversal. Thesis exit 01:35 at 0.64516, net −8.16 (−0.31R). |
| CADJPY long, bullish trend | Dec 21 16:04, 112.332, Donchian Turtle M15, hold channel, original boundary 112.24979 | 173 / 59 | 1520.4 s | Break-even, trailing stop and partial confirmed. Dec 22 05:45 opposite 10-bar channel exit at observed bid 112.473. Six invalidated holds citing spread. Broker stop 07:10 at 112.356, net +6.11 (+0.72R) including partial. |
| GBPAUD short, bearish breakout | Dec 21 16:46, 1.96923, MA trend M15, aligned averages and advancing swings, boundary 1.97183 | 81 / 56 | 1708.7 s | Partial confirmed. 12 unavailable events. Dec 22 04:30 three closes through EMA20 with reversed momentum at ask 1.96958. Twelve invalidated holds citing spread. Later sampled ask 1.96541. Still open at last snapshot 07:24:28, invalidated, spread hold. No realized trade outcome assigned. |

The two legacy setups use distinct setup and scenario levels. The current signal engine records the lead strategy's expectation, timeframe, invalidation, strategy parameters, regime, fundamental context, bracket and net reward/risk before execution. On fill, the monitor freezes the signal and analysis with actual entry and initial protection. Recovery uses saved ledger evidence. A missing original stop prevents adaptive action.

## Monitoring and decisions

Held-symbol ticks request a throttled reconciliation of all managed tickets. Scheduled polls (10 seconds in saved settings) and scan servicing supplement ticks. Busy leases, emergency controls, account mismatches, stale quotes, market closure and pending broker recovery can defer management. This is not a guarantee of one assessment per tick. The working tree also contains separate ongoing stream and incomplete-frame handling changes.

The monitor uses executable bid for longs and ask for shorts. A qualifying bar must start at or after entry and finish before assessment. Repeated quotes do not count as extra closed-bar confirmations. Compare structure and direction against the original boundary and setup-specific exit rules. Weakening alone warrants observation. Use existing confirmed break-even, trailing or partial rules only when eligible. A strategy exit or confirmed opposition can justify exit subject to existing spread, broker and risk checks. An invalidation is not a fill. An unavailable assessment is not proof of recovery.

The historical writer retained changes and overwrote the latest snapshot. Thus 428 events covering 262 distinct trade/bar pairs cannot establish actual poll frequency. CADJPY's last event was 07:00, latest assessment 07:09:30. GBPAUD's last event was 07:15, latest assessment 07:24:28. Going forward each accepted assessment gets a row with quote, action and reason. Repeated votes omit bulky market snapshots and settings. This adds storage and review cost. The monitor skips submission when the assessment write loses a race or the trade has closed.

## Chronological comparison and limits

Walk events in observation order. Reject out-of-lifetime events, known future quotes and bars not fully closed after entry. Zero of 428 excluded. Record the first invalidation using only evidence then available. Compare subsequent reasons to that fixed trigger. Of 19 invalidated events, four CADJPY and five GBPAUD events later claimed a confirmed original-level breach instead of the strategy trigger. The old latched-state fallback could generate that explanation without a fresh breach. New records retain the first trigger and record current evidence separately. No historical rows were corrected. This compares attribution, not a simulation of alternative fills. Older events lack complete quote timestamps, exact spreads and intervening ticks.

All seven stored deals across three closed trades matched ticket, instrument, balanced volume, final price/time and profit, commission including fees, and swap. All three had reviews. Only CADJPY had a COMPLETED transition. Future broker closures include a terminal event even without initialized intelligence, with costs, deal count and last eligible assessment if available. Broker comments and full deal history remain authoritative. A closure alert now reports net and skips charts for unrelated signals.

CADJPY gave back some sampled gains, while GBPAUD subsequently moved favorably after invalidation. AUDUSD's reversal suggests studying earlier protection, but USDJPY's observed best bid of 161.977 showed little favorable movement. No defensible estimate of avoidable loss, premature exit or benefit from relaxing spread limits follows from these examples. One or two cases per setup, different policy generations, no LIVE trades and no complete executable post-exit paths preclude optimization. Collect more independent trades and forward observations by instrument, strategy and regime before evaluating threshold changes. No new stop, target or forced-exit policy.
