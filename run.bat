@echo off
setlocal
title FX-Maestro
pushd "%~dp0" || exit /b 1
set "EXIT_CODE=1"

if exist ".venv\Scripts\python.exe" goto activate
echo Creating project virtual environment...
where py >nul 2>&1
if errorlevel 1 goto system_python
for %%V in (3.14 3.13 3.12 3.11) do (
    py -%%V -c "import struct, sys; sys.exit(struct.calcsize('P') != 8)" >nul 2>&1
    if not errorlevel 1 (
        py -%%V -m venv .venv
        if not errorlevel 1 goto activate
    )
)

:system_python
python -m venv .venv
if errorlevel 1 (
    echo ERROR: Could not create .venv. Install 64-bit Python 3.11 through 3.14 and retry.
    goto finish
)

:activate
call ".venv\Scripts\activate.bat"
if errorlevel 1 (
    echo ERROR: Could not activate the project virtual environment.
    goto finish
)
set "FX_PYTHON=%CD%\.venv\Scripts\python.exe"
"%FX_PYTHON%" -c "import struct, sys; sys.exit(not ((3, 11) <= sys.version_info[:2] <= (3, 14) and struct.calcsize('P') == 8))"
if errorlevel 1 (
    echo ERROR: .venv needs 64-bit Python 3.11 through 3.14. Recreate it with a supported interpreter.
    goto finish
)

"%FX_PYTHON%" -c "from importlib.metadata import version; from packaging.requirements import Requirement; from pathlib import Path; reqs = map(Requirement, Path('requirements.txt').read_text().splitlines()); assert all(r.specifier.contains(version(r.name), prereleases=True) for r in reqs if not r.marker or r.marker.evaluate())" >nul 2>&1
if not errorlevel 1 goto verify
echo Installing project dependencies...
"%FX_PYTHON%" -m pip install -r requirements.txt
if errorlevel 1 (
    echo ERROR: Dependency installation failed. Check the Python version and package index access.
    goto finish
)

:verify
"%FX_PYTHON%" -m pip check
if errorlevel 1 (
    echo ERROR: The project virtual environment has conflicting dependencies.
    goto finish
)
"%FX_PYTHON%" -m fx_trading_platform.main --terminal
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" echo ERROR: FX-Maestro exited with code %EXIT_CODE%.

:finish
popd
exit /b %EXIT_CODE%
