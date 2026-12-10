"""CLI and service entrypoint for FX-Maestro."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from fx_trading_platform.application.orchestrator import TradingOrchestrator
from fx_trading_platform.config import TradingMode, load_settings


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="FX-Maestro")
    parser.add_argument("--mode", choices=["DEMO", "LIVE"], default=None,
                        help="Require the selected account type. The terminal defaults to the signed-in MT5 account.")
    parser.add_argument("--once", action="store_true", help="Run a single scan/analysis/execution cycle and exit")
    parser.add_argument("--run", action="store_true", help="Run continuously using APScheduler")
    parser.add_argument("--interval", type=int, default=60, help="Scheduler cycle interval in seconds")
    parser.add_argument("--dashboard", action="store_true", help="Launch the Streamlit trading workstation")
    parser.add_argument("--backtest", type=str, default=None, help="Run historical backtest on canonical symbol (e.g. XAUUSD)")
    parser.add_argument("--healthcheck", action="store_true", help="Print system & MT5 health JSON and exit")
    parser.add_argument("--terminal", action="store_true", help="Launch the dashboard with a shared four-minute trading engine")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.terminal:
        try:
            from fx_trading_platform.application.terminal import launch_terminal

            settings = load_settings()
            if args.mode:
                settings.trading_mode = TradingMode(args.mode)
            return launch_terminal(settings, follow_mt5_account=args.mode is None)
        except KeyboardInterrupt:
            return 0
        except Exception as exc:
            # Validation errors can contain input values, including credentials.
            from pydantic import ValidationError

            detail = (
                ", ".join(".".join(map(str, error["loc"])) for error in exc.errors())
                if isinstance(exc, ValidationError) else str(exc)
            )
            print(f"ERROR: FX-Maestro startup failed. {detail}", file=sys.stderr)
            return 1
    settings = load_settings()
    if args.mode:
        settings.trading_mode = TradingMode(args.mode)

    if args.dashboard:
        from fx_trading_platform.dashboard.theme import streamlit_theme

        app_path = Path(__file__).resolve().parent / "dashboard" / "app.py"
        cmd = [sys.executable, "-m", "streamlit", "run", str(app_path)]
        for option, value in streamlit_theme().items():
            cmd.extend([f"--{option}", value])
        return subprocess.call(cmd, env={**os.environ, "TRADING_MODE": settings.trading_mode.value})

    orch = TradingOrchestrator(settings=settings)
    if args.run and not (args.healthcheck or args.backtest or args.once):
        if not orch.start(interval_seconds=args.interval):
            print(f"Failed to start orchestrator. {orch.start_error or 'Check MT5 connection.'}")
            return 1
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            orch.stop(wait=True)
            orch.mt5_client.disconnect()
            return 0

    connected = orch.initialize()

    if args.healthcheck:
        print(json.dumps(orch.get_health_status(), indent=2, default=str))
        return 0 if connected else 1

    if args.backtest:
        sym = args.backtest.upper()
        mapped = orch.symbol_mapper.get(sym)
        if not mapped:
            print(f"Symbol {sym} not available on connected broker.")
            return 1
        report = orch.backtest(sym, walk_forward=True)
        print(json.dumps(
            {
                "symbol": sym,
                "missing_timeframes": report.missing_timeframes,
                "historical_context": "Archived calendar windows, price and spread data",
                "train": report.train_metrics.__dict__,
                "validation": report.validation_metrics.__dict__,
                "test": report.test_metrics.__dict__,
            },
            indent=2,
            default=str,
        ))
        return 1 if report.missing_timeframes else 0

    if args.once:
        summary = orch.run_cycle()
        print(json.dumps(summary.__dict__, indent=2, default=str))
        return 0

    # Default: print health status
    print(json.dumps(orch.get_health_status(), indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
