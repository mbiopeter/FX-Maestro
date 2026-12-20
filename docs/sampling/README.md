# Sampling and reconciliation audit · 20 December 2026

## Why scans ran late

[Historical counts](historical.json) cover 1,576 completions from December 11 through 14:54:27 Nairobi time on December 20 across worker revisions. Of 1,428 positive adjacent same-day intervals with at least two analyzed symbols at both ends, 525 exceeded 300 seconds. Median gap was 260 seconds, maximum 21,176 and median reported work 88.595 seconds. Only 487 late intervals have work timing. Subtracting the second scan's work leaves 299–301 seconds in 445 and at least 299 in 484. Work itself exceeded 300 seconds in 33 cases. These counts overlap. The scheduled wait after completion explains most timed misses. Restarts, contention and other delays cannot be separated retrospectively for every residual.

## Operational changes

* Linux startup caps the DEMO wait after a scan at 30 seconds by default. FX_MAESTRO_DEMO_SCAN_CAP allows 15–300 seconds. Check the effective startup log. A scan can still run longer than a bar.
* MT5 remains serialized. A blocked position poll signals the scan owner to service reconciliation between work units or on exit. A single blocking request can still delay service. Recovery and broker checks precede skipping expensive analysis for stale quotes. Execution retains fresh safety checks.
* One background intelligence refresh can run at a time. Feed writes are batched and freshness and coverage gates remain in force. During the first deployment 16 refreshes took a median 19.962 seconds and up to 28.060 seconds. Thirty poll completions fell inside estimated refresh windows.
* Exact closed M15 inputs reuse bounded screening results across unchanged bars. Connection generation and instrument identity scope reuse. Spread economics are repriced. Changed frames still require indicator computation. No parallel terminal access or research worker was added.
* Signed PATH1 samples use the existing serialized poll after position work. FX_MAESTRO_PATH_BUDGET_MS defaults to 30 with a maximum of 100 and zero disables collection. FX_MAESTRO_PATH_BATCH defaults to 80 within 1–128. Sampling rotates through recently fresh symbols. Budget checks between calls cannot cancel a slow call.

## Sunday service measurements

All three windows screened 80 symbols. Before and first rollout analyzed the held symbol even with stale data. Final rejected all 80 stale quotes after servicing protection. Compare screen completions here. The historical multi-instrument analysis denominator has **zero** comparable intervals in these windows.

| Metric | Before | First rollout | Final |
|---|---:|---:|---:|
| Nairobi window Dec 20 | 14:49–15:18 | 15:18–19:23 | 19:26:48–19:31:47 |
| Scans | 6 | 456 | 6 |
| Median work seconds | 2.189 | 1.251 | 0.886 |
| Median / max completion gap seconds | 302 / 322 | 31 / 47 | 31 / 31 |
| Gaps over five minutes | 5/5 | 0/455 | 0/5 |
| CHFSGD empty minute / five-minute buckets | 21 / 1 | 0 / 0 | 0 / 0 |
| Polls | unknown | 1,390 | 21 |
| Median / max poll ms | unknown | 420 / 810 | 110 / 196 |
| Max poll start gap seconds | unknown | 20.022 | 10.022 |
| Scan tick mean ms | unknown | 0.362 | 0.545 |
| Scan / poll rates reads | unknown | 3,198 / 5,484 | 0 / 0 |
| CPU % of one logical core | 13.06 | 20.07 | 14.93 |
| Peak sampled cgroup MiB | 690.7 | 552.9 | 952.9 |

See [before](before.csv), [first rollout](first-rollout.csv) and [final](final.csv) for per-symbol completion proxies. Empty buckets count only interior gaps. They cannot measure exact tick arrival, missing bars or active-market confirmation quality. Restart boundaries are excluded. The last pre-restart and first post-restart completions were 146 seconds apart.

The first rollout logged 69 poll deferrals. Scan SQLite scopes averaged 15.425 ms across 28,758 calls compared with 3.671 ms for rates including conversion. Just eight scan indicator misses occurred. Final scan SQLite scopes averaged 19.783 ms across 204 calls. These nested timings include work within connections and cannot be summed as independent latency. The largest observed savings came from skipping redundant stale reads. No evidence establishes faster broker calls.

[Resource samples](resources.json) cover separate 120-second windows at one-second resolution. Final CPU remained above baseline and memory increased substantially. A subsequent cgroup snapshot included 540 MB file pages and 446 MB anonymous memory. Service ages, cache warmth and concurrent work differ. Sustained memory stability and active-market performance remain open.

[Five-symbol mock benchmark](screening.json) preserved results and 60 each of tick and specification requests over 12 unchanged passes. Warm median fell from 143.9 to 10.3 ms, total CPU from 1,729 to 132 ms and SQLite connections from 120 to zero. Cold time rose from 1.81 to 1.93 seconds.

## Validation boundary and recovery

Worker e7d412a+local and the user observer with 613cdf6 observer changes were active and enabled. The worker recovered through two intentional restarts. The observer listened on loopback port 37942 with zero service restarts and about 11 MiB in use. User lingering is off, so observer availability before login remains unverified. Linux was measured. Windows and macOS were not exercised.

The nine-file manifest and policy entry-v1/b0844ab46de83593 matched. Production Reference, Essential Rules, Entry-Location Improvement and Market Context v2 retain their frozen definitions. Supplemental samples are isolated from decisions and real history. At inspection the observer recorded 538 heartbeats and no detected interruptions. The December 21 UTC experiment had zero released weeks, candidates or validated trades. Entry delays, overlap, strategy results, gross and net expectancy, cost, profit factor, drawdown and week-clustered intervals are unavailable. Sampled touches cannot prove barrier order. No historical tick repair was performed. Treat paths as incomplete until full tick validation.

MT5 DEMO matched the open CHFSGD SELL to the ledger including stop and target with zero pending orders. Reset preparation stays active. Settlement, exposure and intent clearance, verified encrypted backup, reset, baseline reconciliation, resumption and a new genuine order lifecycle remain pending. No strategy or financial parameters were changed.

## Reproduction

Run against a snapshot with local log timestamps and an exclusive end. The offline profiler now includes at_least_0 for stale-only scans. Earlier exports retain the original groups. Inspect active-market missing slots and queue gaps before drawing conclusions about M1 or M5.

```sh
python -m fx_trading_platform.backtesting.scan_profile LOG START END --symbols OUT.csv
python -m fx_trading_platform.tests.benchmark_sampling
python -m fx_trading_platform.backtesting.coverage ~/.local/state/fx-maestro-shadow
```
