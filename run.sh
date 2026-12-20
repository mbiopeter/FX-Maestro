#!/bin/sh
set -eu
cd "$(dirname "$0")"

wine_bin=${FX_WINE:-wine}
windows_python=${FX_WINE_PYTHON:-'C:\Python312\python.exe'}
: "${WINEPREFIX:=$HOME/.mt5}"
export WINEPREFIX

linux=false
if [ "$(uname -s)" = Linux ]; then
    linux=true
    # Wine uses fixme-all to disable the class, rather than the -fixme channel filter.
    case "${WINEDEBUG:-}" in
        ''|-fixme) WINEDEBUG=fixme-all,warn-all,err-toolbar ;;
    esac
    export WINEDEBUG
    export FX_MAESTRO_WINE_LINUX=1
    if [ ! -f "$WINEPREFIX/system.reg" ] || [ ! -d "$WINEPREFIX/drive_c" ]; then
        printf 'MT5 Wine prefix not found at %s. Install MT5 there or set WINEPREFIX.\n' "$WINEPREFIX" >&2
        exit 1
    fi
    # Share a lease across interactive launches and the system service. Wine
    # subprocesses must not inherit it, since MT5 can outlive the launcher.
    exec 9>>"$WINEPREFIX/.fx-maestro.lock"
    if ! flock -n 9; then
        printf '%s\n' 'Cannot lock the Wine prefix. Check for another FX-Maestro launcher.' >&2
        exit 1
    fi
fi

run_wine() (
    if [ "$linux" = true ]; then
        exec 9>&-
    fi
    exec "$wine_bin" "$@"
)

if ! command -v "$wine_bin" >/dev/null 2>&1; then
    printf '%s\n' 'Wine is required. Set FX_WINE to the Wine executable if needed.' >&2
    exit 1
fi

if ! run_wine "$windows_python" -c 'import sys, sysconfig; sys.exit(not ((3, 11) <= sys.version_info[:2] <= (3, 14) and sysconfig.get_platform() == "win-amd64"))'; then
    printf '%s\n' 'Install Windows x64 Python 3.11-3.14 in the MT5 Wine prefix and set FX_WINE_PYTHON to its Windows path.' >&2
    exit 1
fi

if [ ! -f .venv-wine/Scripts/python.exe ]; then
    run_wine "$windows_python" -m venv .venv-wine
fi
venv_python='.venv-wine\Scripts\python.exe'
if ! run_wine "$venv_python" -c 'from importlib.metadata import version; from packaging.requirements import Requirement; from pathlib import Path; reqs = map(Requirement, Path("requirements.txt").read_text().splitlines()); sys_ok = all(r.specifier.contains(version(r.name), prereleases=True) for r in reqs if not r.marker or r.marker.evaluate()); raise SystemExit(not sys_ok)' >/dev/null 2>&1; then
    run_wine "$venv_python" -m pip install -r requirements.txt
fi
run_wine "$venv_python" -m pip check

export STREAMLIT_SERVER_HEADLESS=true
if [ "$#" -eq 0 ]; then
    if [ "$linux" = true ]; then
        set -- --terminal
    else
        set -- --terminal --mode DEMO
    fi
fi
if [ "$linux" = true ]; then
    if [ -n "${FX_MAESTRO_STOP_FILE_UNIX:-}" ]; then
        export FX_MAESTRO_DEMO_SCAN_CAP="${FX_MAESTRO_DEMO_SCAN_CAP:-30}"
        # Report the checkout actually used by this boot. Packaged installs can omit Git.
        revision=unversioned
        if command -v git >/dev/null 2>&1 && git rev-parse --verify HEAD >/dev/null 2>&1; then
            revision=$(git rev-parse --verify HEAD)
            if ! git diff-index --quiet HEAD -- run.sh packaging/linux fx_trading_platform; then
                revision="$revision+local"
            fi
        fi
        printf 'FX-Maestro worker revision %s\n' "$revision"
        FX_MAESTRO_STOP_FILE=$(run_wine winepath.exe -w "$FX_MAESTRO_STOP_FILE_UNIX" | tr -d '\r')
        : "${FX_MAESTRO_STOP_FILE:?Wine could not map the service stop file}"
        export FX_MAESTRO_STOP_FILE
    fi
    run_wine "$venv_python" -u -m fx_trading_platform.main "$@"
else
    exec "$wine_bin" "$venv_python" -m fx_trading_platform.main "$@"
fi
