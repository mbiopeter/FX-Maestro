#!/bin/sh
set -eu
cd "$(dirname "$0")"

wine_bin=${FX_WINE:-wine}
windows_python=${FX_WINE_PYTHON:-'C:\Python312\python.exe'}
: "${WINEPREFIX:=$HOME/.mt5}"
export WINEPREFIX

if ! command -v "$wine_bin" >/dev/null 2>&1; then
    printf '%s\n' 'Wine is required. Set FX_WINE to the Wine executable if needed.' >&2
    exit 1
fi

if ! "$wine_bin" "$windows_python" -c 'import sys, sysconfig; sys.exit(not ((3, 11) <= sys.version_info[:2] <= (3, 14) and sysconfig.get_platform() == "win-amd64"))'; then
    printf '%s\n' 'Install Windows x64 Python 3.11-3.14 in the MT5 Wine prefix and set FX_WINE_PYTHON to its Windows path.' >&2
    exit 1
fi

if [ ! -f .venv-wine/Scripts/python.exe ]; then
    "$wine_bin" "$windows_python" -m venv .venv-wine
fi
venv_python='.venv-wine\Scripts\python.exe'
if ! "$wine_bin" "$venv_python" -c 'from importlib.metadata import version; from packaging.requirements import Requirement; from pathlib import Path; reqs = map(Requirement, Path("requirements.txt").read_text().splitlines()); sys_ok = all(r.specifier.contains(version(r.name), prereleases=True) for r in reqs if not r.marker or r.marker.evaluate()); raise SystemExit(not sys_ok)' >/dev/null 2>&1; then
    "$wine_bin" "$venv_python" -m pip install -r requirements.txt
fi
"$wine_bin" "$venv_python" -m pip check

export STREAMLIT_SERVER_HEADLESS=true
if [ "$#" -eq 0 ]; then
    set -- --terminal --mode DEMO
fi
exec "$wine_bin" "$venv_python" -m fx_trading_platform.main "$@"
