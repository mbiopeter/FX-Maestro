# Hybrid MT5 market stream

The [Expert Advisor](../fx_trading_platform/mt5/FXMaestroBridge.mq5) sends quote and transaction notifications to the [Python receiver](../fx_trading_platform/application/events.py) over local TCP. The engine starts and stops the receiver with its scheduler. The EA has no order functions. Python reads authoritative positions, history, executable quotes and closed candles from the bound terminal.

## Enable on a dedicated DEMO profile

1. Install the current requirements. Generate a private token with `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Put it in `STREAM_TOKEN` in the working directory's private `.env` file. The Windows service reads `%ProgramData%\FX-Maestro\.env`. Keep the token out of source control and exported EA profiles.
2. In the terminal that the engine will use, open **File → Open Data Folder**. Copy `fx_trading_platform/mt5/FXMaestroBridge.mq5` into `MQL5/Experts`. Compile with MetaEditor. In **Tools → Options → Expert Advisors**, allow the loopback address `127.0.0.1` for network connections. See [MQL5 SocketConnect](https://www.mql5.com/en/docs/network/socketconnect).
3. Attach one copy to an active chart. Set **StreamToken** to the same token and **StreamPort** to the configured TCP port. Keep mapped symbols visible in Market Watch. The chart publishes on [OnTick](https://www.mql5.com/en/docs/event_handlers/ontick). Other visible symbols publish changed snapshots every 100 ms, up to **WatchLimit** (64 by default, maximum 512). Intermediate quotes can be coalesced. [OnTradeTransaction](https://www.mql5.com/en/docs/event_handlers/ontradetransaction) wakes reconciliation independently of quotes.
4. Save the MT5 chart profile with the EA attached. Restart the engine. Confirm **STREAM** on the dashboard during active trading and check **Controls → Market stream** for the sequence, gaps, stale messages, recovery attempts and checks. Test a disconnect and reconnect on DEMO. A fresh heartbeat alone cannot indicate active prices. Do not grant LIVE permissions for this check.

| Setting | Default | Behavior |
| --- | --- | --- |
| `STREAM_TOKEN` | empty | Empty keeps the original polling-only engine. Use 24–128 letters, digits, hyphens or underscores for streaming. |
| `STREAM_PORT` | 18754 | EA TCP endpoint on 127.0.0.1 |
| `STREAM_DASHBOARD_PORT` | 18755 | Separate read-only WebSocket endpoint on 127.0.0.1 |
| `STREAM_TIMEOUT_SECONDS` | 12 | Maximum heartbeat, quote and message age, configurable from 5 to 120 seconds |
| `STREAM_MANAGEMENT_MS` | 500 | Minimum interval between tick-triggered portfolio checks, configurable from 200 to 10000 ms |
| `STREAM_FALLBACK` | true | Resume scheduled scans on feed loss. False suspends automatic entry scans during outages. Periodic broker reconciliation remains active. |

Choose distinct unused ports for each engine. Use the same host and clock for MT5 and Python. Keep both ports private. The protocol uses plaintext loopback and authenticates the sender with the token, login and broker server. A random, separate per-run viewer key and a local browser origin are required for dashboard updates. The dashboard sends no commands on that socket. The stream strip receives changed snapshots up to four times per second, including last quote or transaction, open position count and activity counters. Existing Streamlit panels continue their normal refresh. Remote browsers cannot use the local socket directly.

## Scheduling and recovery

- The first fresh mapped quote at least two seconds into a UTC M5 interval requests a portfolio scan of the latest closed bars. This includes a catch-up on startup. A full portfolio scan preserves cross-instrument ranking, currency strength and allocation. Further ticks in that interval do not rerun strategies. The same DEMO and LIVE selector verifies contextual D1 evidence, stronger counter-D1 confirmation, M5 reclaim, current price, fundamentals, structural brackets and risk checks.
- A two-slot event bus coalesces repeated invalidations into one pending risk check and one pending analysis. Risk work goes first. Transactions, gaps, connection changes and ticks for held symbols trigger equity checks, pending-entry recovery and position reconciliation. The existing monitor refreshes expired closed frames and checks momentum and protection using executable broker prices. Long scans service urgent work between instruments. A blocking broker call can still delay processing.
- Heartbeats arrive every two seconds. The EA reconnects with bounded backoff and the listener retries a busy port. Each connection starts with `FX1|token|login|server|session`. Newline-delimited UTF-8 frames carry sequence, UTC seconds and H (heartbeat), Q (symbol, broker milliseconds, bid, ask, age in seconds) or T (symbol, type, order, deal). The receiver retains sequence high-water marks for 16 sessions, rejects repeats and discards stale quotes. A fresh process reconstructs state from MT5. Recovery reconciles the current broker state and deal history. It cannot reconstruct every missed tick and never replays a historical entry order.
- Stale heartbeat, missing quotes or disconnect restore the configured scan interval at the next scheduled opportunity. Position reconciliation stays scheduled at the existing 10-second default even with a healthy feed. One scan lease serializes broker work. Account binding, ledger isolation, LIVE authorization, emergency controls, order preflight and duplicate checks remain in force.

## Service startup

On Windows use the [installed service](deployment.md) and configure the MT5 profile belonging to **Local Service**. On Linux/Wine use the existing [systemd service](deployment.md) and its Wine prefix. Neither needs a second daemon. Confirm the saved chart profile actually reloads in the service session.

On macOS/Wine, first verify `sh run.sh --terminal --mode DEMO` interactively and close it. From the checkout, run `python3 packaging/macos/agent.py install` as the desktop user. This registers a DEMO LaunchAgent at login, captures the current Wine executable and prefix, and restarts abnormal exits. Use `render` to inspect the plist or `uninstall` to remove it. Reinstall after moving the checkout. It does not provision MT5 or enable LIVE. Native macOS and Windows service startup still need host acceptance testing.

## Synthetic benchmark

Run each command in a fresh Linux Python process from the checkout.

```sh
python3 -m fx_trading_platform.tests.benchmark_stream polling
python3 -m fx_trading_platform.tests.benchmark_stream hybrid
```

| Delivery | Median | p95 | CPU, one core | Peak RSS |
| --- | ---: | ---: | ---: | ---: |
| 10-second polling | 5270.70 ms | 9761.90 ms | 0.30% | 151.07 MiB |
| Stream plus periodic polling | 26.20 ms | 69.12 ms | 3.90% | 154.21 MiB |

One run per mode used a temporary ledger, mock MT5 with no open positions, 410 quote opportunities at 20 Hz and 20 synthetic transaction markers. Time runs from marker creation to completion of the next broker reconciliation started after that marker. The hybrid run includes loopback delivery. CPU measures process time during the workload, and peak RSS includes imports. Strategy execution was stubbed to isolate notification and reconciliation overhead. The EA, browser, real broker, fills and network latency were outside this measurement. **Profitability remains unvalidated.**
