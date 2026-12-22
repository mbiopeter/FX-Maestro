# Deployment and upgrades

Complete the [interactive DEMO check](getting-started.md) first. Read [account isolation and authorization](security.md). Never run overlapping launchers against a shared database.

See [market stream startup](market-stream.md#service-startup) for EA profile setup, Windows and Linux services and the macOS/Wine LaunchAgent.

## Automatic startup on Ubuntu

Run setup from the repository root as the same Linux user who installed MT5. Keep the checkout and Wine prefix on filesystems available at boot. The installer derives the service user from the account invoking `sudo`, and systemd supplies that user's home directory. The unit waits for `network-online.target` and uses a private Xvfb display, so it can run before login on a machine without a desktop session.

```sh
sudo apt-get install xvfb xauth
# If the project uses a .env file, restrict access before starting.
[ ! -e .env ] || chmod 600 .env
sh run.sh --healthcheck --mode DEMO
sudo sh service.sh install
sudo sh service.sh enable --now
sh service.sh status
sudo sh service.sh logs -n 100 --no-pager
```

The health check reports the signed-in account mode, dependencies and database health without scheduling a scan or sending an order. Sign in to the account you want in MT5 and save the sign-in in this Wine prefix. Automatic account selection uses the saved MT5 account. Explicit `--mode DEMO` and `--mode LIVE` still check the requested account mode.

Close interactive FX-Maestro and desktop MT5 before starting the service. The service waits five minutes before its first scan and five minutes after each scan finishes. Ubuntu boot mode defaults to `AUTO`, which follows the signed-in MT5 DEMO or LIVE account. Set `FX_MAESTRO_BOOT_MODE=DEMO` or `LIVE` in a systemd drop-in to require a specific account type. LIVE order submission still requires separate authorization for that broker account. Stop the service before using `sh run.sh` in the same Wine prefix.

The Ubuntu service reuses the configured database when its existing account binding matches the sign-in. Other accounts get separate ledgers in a sibling directory named after the configured database file with an `.accounts` suffix. When the running MT5 terminal switches accounts, systemd restarts FX-Maestro and the new sign-in selects its own ledger and saved controls. The dashboard becomes available again after startup. To switch using desktop MT5 on a headless installation, stop the service, save the new login in the same Wine prefix, close desktop MT5, and start the service again.

| Action | Command |
| --- | --- |
| Install or refresh the unit from this checkout | `sudo sh service.sh install` |
| Start now | `sudo sh service.sh start` |
| Restart after a configuration change | `sudo sh service.sh restart` |
| Enable at boot and start now | `sudo sh service.sh enable --now` |
| Show service state | `sh service.sh status` |
| Follow application and Wine logs | `sudo sh service.sh logs -f` |
| Read the previous boot's application logs | `sudo sh service.sh logs -b -1` |
| Read systemd's service lifecycle messages | `sudo journalctl -u fx-maestro.service -b` |
| Stop, disable and remove the unit | `sudo sh service.sh uninstall` |

### Start the dashboard at boot

The [supervisor](../packaging/linux/start-service.sh) can start the [terminal dashboard](../fx_trading_platform/application/terminal.py) on the private Xvfb display and serve it on loopback.

The service starts in engine-only mode by default. To run the dashboard and engine together before desktop login, install the unit as shown above and run `sudo systemctl edit fx-maestro.service`. Add these lines to the drop-in and save it.

```ini
[Service]
Environment=FX_MAESTRO_BOOT_DASHBOARD=1
```

Enable the service for future boots and restart it to apply the setting now.

```sh
sudo sh service.sh enable
sudo sh service.sh restart
sudo sh service.sh logs -b -n 100 --no-pager
curl --fail http://127.0.0.1:8501/_stcore/health
```

Open `http://127.0.0.1:8501` on the host. The dashboard listens on loopback. From another computer with SSH access to the host, run `ssh -L 8501:127.0.0.1:8501 user@host` and open the same URL in your local browser. Set `FX_MAESTRO_BOOT_DASHBOARD=0` in the drop-in and restart to return to engine-only mode.

### Stop the background service

From the repository root, run `sudo sh service.sh stop` to stop the trading engine now and keep automatic startup enabled for the next boot. Run `sudo sh service.sh disable --now` to stop the engine and disable automatic startup. Check the result with `sh service.sh status`. A stopped service shows `inactive (dead)`.

### Verify MT5 startup

The service starts MetaTrader 5 in its private Wine display if the terminal is closed, then connects to the saved broker account. After starting or restarting the service, run `sudo sh service.sh logs -b -n 100 --no-pager` and look for `Using signed-in MT5 account` and the expected DEMO or LIVE mode.

The service allows a newly opened terminal up to 20 seconds to sign in to the broker after MT5 initializes. It restarts 30 seconds after an unexpected exit. The scheduler retries MT5 connectivity during an outage and reconciles positions when cycles resume. On an orderly stop, it waits for the in-flight cycle and disconnects from MT5. systemd cleans up remaining processes after the supervisor exits or the two-minute stop deadline is reached. Paused and emergency-stopped states in the database are restored by the boot engine. Reinstallation and removal preserve the database, Wine prefix, logs and any administrator drop-ins.

If startup fails, check both journals in the table and the rotating application log in the configured logs directory. Run the service's headless health check while the service is stopped.

```sh
runtime_dir=$(mktemp -d)
RUNTIME_DIRECTORY="$runtime_dir" sh packaging/linux/start-service.sh --healthcheck
rm -f -- "$runtime_dir/xvfb.log" "$runtime_dir/stop"
rmdir "$runtime_dir"
```

- **Missing prefix or Python**. Confirm `$HOME/.mt5/system.reg` and `$HOME/.mt5/drive_c/Python312/python.exe` exist under the service user's home. The launcher checks for x64 Windows Python and creates or repairs the Wine virtual environment's dependencies as needed. Bootstrap can require internet access.
- **Missing MT5 executable**. The launcher checks the standard MetaTrader 5 paths in the prefix. For a broker-branded installation, set `MT5_TERMINAL_PATH` to the Windows path of its `terminal64.exe` in the project `.env`.
- **Unexpected account or trading history**. Check the signed-in broker server and login and the `DATABASE_PATH` on the service. To resume an existing account's history, sign back in to that account using the same configured database path.
- **Incomplete broker catalogue after startup**. Watch the `Broker discovery` and `Scan diagnostics` journal lines. MT5 may load trade tick values asynchronously after selection. A missing contract specification is retried at the next eligible scan while order checks still require the complete current specification. The diagnostics report elapsed wall time, frame coverage, quote age, and setup dispositions. Cold daily and weekly histories can be slow on a fresh ledger. A restart can reuse a complete, current set of closed daily or weekly candles already stored in SQLite. Due position work is serviced between timeframe requests.
- **Custom Wine settings**. The service ignores shell startup files. Use `sudo systemctl edit fx-maestro.service` to set non-secret overrides such as `Environment="WINEPREFIX=/absolute/path"` or `Environment="FX_WINE=/absolute/path/to/wine"` under `[Service]`. For a Windows Python path in a unit file, double each backslash, for example `Environment="FX_WINE_PYTHON=C:\\Python312\\python.exe"`. Restart the service after editing. Override `WINEDEBUG` there when you need additional Wine diagnostics.

### Update a source deployment

Stop the service, [back up state](database.md#backup-and-restore), record the revision and check for local edits. Review the incoming changes and dependency bounds. Update a clean checkout with `git pull --ff-only` from the intended upstream. Repeat the launcher health check under the service identity. Reinstall the unit if its path or template changed, then restart and verify the journal and account. For rollback use the previous checkout and matching database backup with trading stopped. Reconcile intervening broker changes first.

## Windows desktop installer

![FX-Maestro desktop startup animation showing a simulated candlestick chart](screenshots/startup.webp)

### Build and install

From the repository root, run the following command with x64 Python 3.11–3.14 and Inno Setup 6.3 or later available on the build machine.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Build-Installer.ps1
```

The build creates `dist\FX-Maestro-Setup.exe` with Python and the application dependencies bundled. Setup installs the Microsoft Edge WebView2 Runtime if needed and may require internet access for that step. Use `-Python` or `-InnoCompiler` to specify executable paths on your build machine.

1. Run Setup as an administrator. Select **Start the FX-Maestro service automatically after Windows boots** for delayed automatic startup. Leave it unchecked to control the service manually.
2. Create `%ProgramData%\FX-Maestro\.env` using the `.env.example` shipped in the program directory. Set the MT5 terminal path, broker account settings and matching `TRADING_MODE`. The service uses the **Local Service** Windows account, which has its own MT5 profile and configuration.
3. Start or restart **FX-Maestro Trading Service** in Windows Services after configuring the account. For manual startup you can also run `Start-Service FXMaestro` in an administrator PowerShell session.
4. Open FX-Maestro from Start or the desktop. While the dashboard connects, the startup window illustrates how market data flows through signal analysis, risk checks, and trade monitoring. When the dashboard opens, it fills the app window. The engine continues running when you close it.

### Update, migrate, and uninstall

Rebuild after editing the source and run the new EXE over the installed copy. Setup stops the service and points it at the new release. For manual startup, start the service again after updating. For either startup mode, confirm that the desktop opens and **Controls** shows the expected account and trading mode.

The installed configuration, database, screenshots and logs live under `%ProgramData%\FX-Maestro` by default. Updates and uninstall preserve that folder. To migrate from a source checkout, use **Settings → Data Backup & Restore** before starting the destination engine. Configure credentials and machine-specific paths locally and copy any screenshot image files you need. [Backup and restore guide](database.md#backup-and-restore)

### Import closed trades from the browser

To keep the desktop database and add only closed trade history from the browser, run the import from an administrator PowerShell session at the repository root.

```powershell
.\.venv\Scripts\python.exe .\packaging\windows\import_trade_history.py .\fx_trading_platform\data\trading_platform.db
```

The import backs up the installed database before adding closed trades and linked audit records. It skips trade IDs and broker tickets already present. Use `--destination` if your service uses a custom database path. Historical screenshot links retain their original file paths. Open **Journal** and select the original trading mode to view the imported records.

Use the importer only between verified same-owner ledgers. The service terminal binds loopback port 18753 under `/fx-maestro`. Closing the desktop window leaves the service running. Check status and perform planned maintenance from elevated PowerShell.

```powershell
Get-Service FXMaestro
Stop-Service FXMaestro
# Back up and verify the new installation before continuing.
Start-Service FXMaestro
```

See [builder](../Build-Installer.ps1), [service entry](../packaging/windows/service.py), [systemd template](../packaging/linux/fx-maestro.service) and [service command wrapper](../service.sh).

[Documentation index](README.md)
