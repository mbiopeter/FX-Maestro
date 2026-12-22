# Troubleshooting

First check the **actual broker position**. If execution is uncertain, suspend entries and preserve logs, deal IDs, UTC time and the database. Do not submit a second order as a diagnostic.

| Symptom | What to inspect and do |
| --- | --- |
| Python or MetaTrader5 import fails | Check `python -m pip check` and the active interpreter. Broker access requires supported Windows x64 Python. Under Wine use the Windows venv in the same prefix. Native Unix is suitable for mocks. |
| Prefix or executable missing | Check `WINEPREFIX`, `FX_WINE`, `FX_WINE_PYTHON` and the Windows path in `MT5_TERMINAL_PATH`. Confirm the installer completed under the service user. |
| Cannot acquire engine or prefix lock | Check for another dashboard, command or boot service. Stop the owner normally. Never remove leases while an engine may be running. |
| Account mismatch or no symbols | Check saved sign-in, mode, server, permissions and symbol aliases. Use a matching ledger. Do not clear ownership records to bypass the guard. |
| Dashboard shows no new scans | Check bot status separately from service status. Inspect the footer and the last error. The five-minute countdown restarts when each scan finishes. |
| Calendar unavailable or stale | Check network, DNS, time zone, feed shape, current ISO week, refresh timestamps and `NEWS`. A disabled or empty feed blocks new entries. A valid week does not prove comprehensive coverage. |
| Signal but no trade | Trace D1, M5 reclaim, spread, structural R, the experience filter, allocation and final execution message. Review the [decision examples](signal-engine.md#worked-examples). Never lower hard limits to make a test pass. |
| Positions unavailable or fills uncertain | Compare the order, deal and position ticket with [reconciliation rules](order-execution.md). Missing data does not establish closure. |
| Drawdown or loss lock persists | Check the UTC reference, high-water mark and latest closed net outcomes. Restarting does not clear a maximum drawdown lock. See [risk](risk-management.md). |
| Empty Trades calendar | Use the month arrows, check the active ledger and verify a full broker closure in Journal. The calendar uses Nairobi close dates. [Compare UTC reports](performance.md#calendar-and-report-dates). |
| Stale position assessment | Expand **Open position thesis and management** in Positions. Compare the last observation and quote times, check connectivity and look for missing candle history or a pending broker request. [Monitoring guide](position-management.md). |
| Empty Performance panel | Check the ledger, filters, broker close reconciliation and account snapshot history. Signals without a complete M5 observation window appear as unscored. See [Performance](performance.md). |
| Empty calibration | Check that the current policy has enough reviewed outcomes with entry evidence in the selected ledger. |
| SQLite busy or integrity failure | Stop writers, verify disk space and permissions, preserve a consistent copy and follow [restoration](database.md#backup-and-restore). Avoid ad hoc row edits. |
| Ubuntu service loops | Check environment ownership, Xvfb, network availability and the separate service and application journals in [deployment](deployment.md). |
| Windows startup window persists | Check `Get-Service FXMaestro`, WebView2, service account MT5 access and the ProgramData logs. Closing the window does not stop the service. |

The [logger](../fx_trading_platform/config/logging_config.py) writes `trading_platform.log` under the configured logs directory with 5 MiB rotation and five backups. For escalation include OS, launcher, revision, UTC timestamps and redacted health fields. Never attach an unreviewed database or environment dump.

[Documentation index](README.md)
