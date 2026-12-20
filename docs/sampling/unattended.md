# Unattended service audit · 20 December 2026

## Memory attribution

The [earlier measurements](README.md) recorded cgroup peaks of 691 and 953 MiB. The earlier baseline lacks component counters. The 262 MiB difference cannot be assigned retrospectively. At 16:37 UTC the same final worker used 952.3 MiB including 425.3 MiB anonymous and 515.3 MiB file pages, of which 505.2 MiB were inactive. Shared memory is included in file pages. Two minutes later total was 943.7 MiB and anonymous was 425.4 MiB. File pages accounted for the short-term decline. No cgroup high, max or OOM events were recorded. Inactive pages are potentially reclaimable. The sample gives no basis to flush caches or cap the worker.

At the first timer sample, Linux proportional set size was 246.5 MiB for Wine Python processes, 168.1 for terminal process main, 16.3 for Xvfb and 48.0 for remaining worker processes. Observer Python measured 13.2 separately. PSS and cgroup charging use different accounting. Never add these figures to cgroup usage. SQLite, feeds, indicators and data caches share Python memory. Separate live heap attribution would require additional instrumentation. File cache cannot be assigned exclusively to SQLite or Wine. The single-flight feed and bounded data caches remain unchanged.

[Isolated measurements](retention.jsonl) replay five mock symbols on unchanged frames. RSS went from 188132 KiB to 193300 after 500 passes and 193316 after 1000. Logical payload remained 39060 bytes closed bars, 169320 screening, 434080 latest frames and 434080 completed indicator inputs. These counts include possible sharing and exclude Python overhead. The completed-frame cache keeps a comparison copy to detect mutations. Closed and screening caches each cap at 256 keys and completed analysis at 4096. This workload shows a plateau. It cannot exclude leaks under changing bars, sustained news, disconnections or portfolio churn.

## Timing evidence

Historical weekday logs from December 14–18 cover several earlier builds. Session bins use 08–17 local weekdays in Europe/London and America/New_York, with overlap isolated. These are time windows without holiday adjustment. Gaps use adjacent positive same-day completion intervals within a bin, including stalls. Work timing was available for fewer scans.

| Earlier session | Gaps | Median s | P95 s | Maximum s | Timed scans | Maximum work s |
|---|---:|---:|---:|---:|---:|---:|
| London only | 240 | 360 | 603 | 1199 | 174 | 897.985 |
| Overlap | 180 | 378 | 601 | 1534 | 125 | 1233.152 |
| New York only | 150 | 347 | 883 | 1741 | 86 | 1153.983 |

No comparable current-build weekday sample exists yet. Historical logs lack matching per-symbol, request, CPU, memory and poll series. Sunday December 20 from 16:26:48 to 16:39:16 UTC included 20 completed scans. All 1600 screens were stale across 80 symbols. No fresh decision ages or valid trading observations were available. Median / nearest-rank P95 scan start intervals were 30.833 / 31.208 seconds. Maximum work was 1099 ms. Per-symbol scan diagnostics gaps reached 31 seconds without empty interior minute or five-minute buckets. Median / P95 of scan-level mean tick request times were 0.483 / 0.716 ms. Two minute-scale worker CPU deltas averaged 9.39% of one core. Regression tests overlapped this window.

For 65 polls, median / P95 work was 90 / 208 ms. The slowest took 694 ms including 613 ms across seven inclusive database scopes. This cannot isolate lock waits. For 64 start intervals median / P95 / maximum were 10.000 / 10.011 / 10.111 seconds. The longest interval ended at an 82 ms poll. The previous 10.022 seconds likewise reflects a 10-second scheduler with small jitter. No polling acceleration was warranted. Polls coalesce with one instance and a three-second misfire grace. Existing serialized priority handoff remains active.

## Deployment and limits

The system worker remained enabled and running at e7d412a+local. Network-online ordering, virtual display initialization, Wine and the 30-second restart policy were retained. The observer remains an enabled user unit with a 30-second restart on failure. User lingering changed from no to yes for mbiopeter, allowing all enabled user units to run without login. Both services stayed active and the observer had no automatic restarts. Reboot and broker interruption were deliberately avoided with open exposure. Regression tests cover disconnected polls, account identity on reconnect, restart recovery and uncertain execution. A real cold boot and network outage remain unverified.

The new user timer runs once per minute and is enabled. One successful invocation used 439 ms CPU and peaked at 9.7 MiB. Its low-priority process reads cgroups, a 256 KiB local log tail and a read-only heartbeat. It has no broker API. It keeps 14 UTC days of private daily JSON lines in ~/.local/state/fx-maestro-health. Journal warnings cover missing services, heartbeat age above 90 seconds, scan or poll gaps above 60 or 15 seconds, reconnect messages, unverified policy and anonymous growth over 128 MiB against a roughly hour-old same-generation sample. Thresholds apply to diagnostics only. Stale counts are recorded separately. Tail parsing can miss bursts and assumes worker log time matches host time. Use the offline report for full log windows. The timer depends on this host's cgroup paths and process names. Linux-specific probes are isolated from cross-platform worker code.

All nine manifest hashes matched entry-v1/b0844ab46de83593. The DEMO reference recomputes without strategy history when supplied. The four experiment arms, policy and observer source were unchanged. At inspection 555 heartbeats showed zero detected interruptions, zero released weeks and zero tick-validated outcomes. No inference about correlated exposures, costs, profitability or path completeness is available yet. Preserve incomplete classifications until full paths exist.

Broker recheck matched one DEMO CHFSGD SELL including volume and protection with zero pending orders. Reset preparation remains active. Settlement, exposure and intent clearance, refreshed verified encrypted backup, reset, reconciled baselines, resumption and a genuine lifecycle remain pending.

## Reproduce

Run the report with explicit offsets over a bounded log window. It reads retained timer files separately. Per-symbol gaps measure diagnostic events. The coverage command reports independent shadow observations. For another Ubuntu host review user-wide lingering before enabling it.

```sh
python -m fx_trading_platform.tests.benchmark_retention
python -m fx_trading_platform.backtesting.service_report fx_trading_platform/logs/trading_platform.log 2026-12-14T00:00:00+00:00 2026-12-19T00:00:00+00:00
python -m fx_trading_platform.backtesting.coverage ~/.local/state/fx-maestro-shadow
systemctl --user status fx-maestro-health.timer fx-maestro-shadow
journalctl --user -u fx-maestro-health.service
loginctl show-user "$USER" -p Linger
```
