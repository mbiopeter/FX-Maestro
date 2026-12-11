"""Exercise the startup import graph in a fresh Python interpreter."""

import subprocess
import sys

import pytest


@pytest.mark.parametrize("first", [
    "fx_trading_platform.financial_engineering.optimization",
    "fx_trading_platform.main",
])
def test_startup_modules_import_in_both_orders(first):
    subprocess.run(
        [
            sys.executable, "-c",
            f"import {first}\n"
            "from fx_trading_platform.main import main\n"
            "from fx_trading_platform.config.settings import AppSettings\n"
            "from fx_trading_platform.financial_engineering.optimization import configuration_baseline\n"
            "assert configuration_baseline(AppSettings())\n",
        ],
        check=True,
        timeout=180,
    )
