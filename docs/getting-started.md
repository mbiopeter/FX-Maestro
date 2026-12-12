# First run on a DEMO account

[Windows](#windows) · [Linux](#linux) · [macOS](#macos) · [Health check](#health-check) · [Launch modes](#launch-modes)

For offline development, skip the broker installation and use [the test environment](testing.md). For broker access install a desktop MT5 terminal, x64 Windows Python 3.11–3.14, pip and Git. Examples use Python 3.12. Clone the repository using its GitHub **Code** URL, enter the checkout and run commands from the directory containing `requirements.txt`. Keep internet access available for installation, terminal login and public feeds.

1. Sign in to a dedicated DEMO account. Verify the account type, login, server and deposit currency in MT5. Check that the intended instruments have current quotes and history. The mapper resolves many broker suffixes.
2. Use a fresh, writable data directory for this account. The first initialization can migrate SQLite and bind the ledger. Back up any previous installation [before startup](database.md#backup-and-restore).
3. Optionally copy [the example](../fx_trading_platform/.env.example) to **the checkout root** as `.env`. Do not overwrite an existing file. Check its explicit 2.0 reward-to-risk setting. Leave credentials empty for an existing session. See [configuration](configuration.md).
4. Leave automated trading disabled while checking the connection. For intentional DEMO orders enable algorithmic trading and clear **Disable automated trading through the external Python API** in MT5. A started engine can place orders without prompting.

## Windows

Install Windows x64 Python with the Python launcher. Install MT5 and open the intended terminal. In PowerShell prepare a local environment and check connectivity before starting the scheduler.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m fx_trading_platform.main --healthcheck --mode DEMO
```

After checking the result, run `.\.venv\Scripts\python.exe -m fx_trading_platform.main --terminal --mode DEMO`. The alternative [run.bat](../run.bat) creates or reuses `.venv`, checks requirements and starts the terminal **following the signed-in account**. For a desktop package see [deployment](deployment.md#windows-desktop-installer).

## Wine prerequisites

FX-Maestro uses MetaQuotes' Windows x64 Python package for broker access. Run Windows x64 Python and the MT5 desktop terminal in the same Wine prefix. [MetaTrader5 package files](https://pypi.org/project/metatrader5/5.0.6231/#files)

Download the Windows x64 Python installer for Python 3.11–3.14. The examples use Python 3.12. In the installer, select a custom installation path of `C:\Python312` and include pip. If you choose a different directory, export `FX_WINE_PYTHON` with the Windows path to its `python.exe`. [Python downloads for Windows](https://www.python.org/downloads/windows/)

## Linux

Install MT5 using the MetaQuotes Linux installer and sign in to the account you want FX-Maestro to use. Its standard Wine prefix is `$HOME/.mt5`. Run the Python installer in that prefix, then run the health check and start the terminal from the repository root. Replace the installer path with your download's actual path. [MT5 on Linux](https://www.metatrader5.com/en/terminal/help/start_advanced/install_linux)

```sh
export WINEPREFIX="$HOME/.mt5"
wine /path/to/python-3.12-amd64.exe
sh run.sh --healthcheck --mode DEMO
sh run.sh --terminal --mode DEMO
```

The [launcher](../run.sh) needs a populated prefix, Wine, and Linux `flock`. It holds an exclusive prefix lock. Stop any boot instance first. For unattended operation see [Ubuntu deployment](deployment.md#automatic-startup-on-ubuntu).

## macOS

Install the macOS edition of MT5 and sign in to a demo account. Use the Wine prefix created by that installer and set `FX_WINE` to the path to its Wine executable, or to an x64-capable Wine executable that can use the same prefix. On Apple Silicon, Wine must be able to run both MT5 and Windows Python as x64 applications. Run these commands from the repository root with your actual Wine executable and Python installer paths. [MT5 on macOS](https://www.metatrader5.com/en/terminal/help/start_advanced/install_mac)

```sh
export WINEPREFIX="$HOME/Library/Application Support/net.metaquotes.wine.metatrader5"
export FX_WINE="/path/to/wine"
"$FX_WINE" /path/to/python-3.12-amd64.exe
sh run.sh --healthcheck --mode DEMO
sh run.sh --terminal --mode DEMO
```

Re-export the prefix and executable in each shell. Both Wine launch paths create `.venv-wine` with **Windows** Python, install missing dependencies and run pip checks. A native Unix Python environment is suitable for offline tests.

## Health check

Run the health command alone first, even when shown beside a launch command. Look for a connected terminal, expected mode, symbols, database integrity, calendar health and fresh quotes in the application logs and Controls. The health command initializes services, writes local data, reconciles positions and requests news. It does not schedule trades. Do not point it at a production ledger for a casual test. A successful process exit alone does not confirm market readiness.

Open the interactive terminal at `http://127.0.0.1:8501` unless Streamlit reports another port. Check **Controls**, **Markets**, **Intelligence** and **Positions** before allowing orders. Stop an interactive process with Ctrl+C. Stopping the program leaves broker positions open.

## Launch modes

Pass one action to [main.py](../fx_trading_platform/main.py) with `python -m fx_trading_platform.main` in an activated Windows environment or append flags to `sh run.sh` under Wine.

| Action | Effect |
| --- | --- |
| `--terminal --mode DEMO` | Combined interface and automatic 240-second scheduler, explicitly DEMO |
| `--dashboard` | Separate Streamlit interface, no shared terminal bootstrap. Controls can start trading. Restrict network access. |
| `--run --interval 240 --mode DEMO` | Continuous engine only. The CLI interval defaults to 60 seconds. |
| `--once --mode DEMO` | **Order-capable** single cycle, including management |
| `--backtest XAUUSD --mode DEMO` | Initialize broker mapping, run chronological replay and print JSON |
| `--healthcheck --mode DEMO` | Initialize and print health without a trading cycle |

Omitting the mode from `--terminal` follows the signed-in account and clears configured login fields for the connection. Linux Wine also follows it for unqualified `--run` and `--healthcheck`. With no arguments `run.sh` chooses `--terminal` on Linux and explicitly selects DEMO on macOS. Running the Python module without flags initializes and prints health. Always restart after switching accounts. Read [LIVE authorization](security.md) before any real-account connection.

[Documentation index](README.md)
