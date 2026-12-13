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
    parser.add_argument("--history-start", help="First UTC decision date for multi-year --backtest validation")
    parser.add_argument("--history-end", help="Exclusive UTC end date for --backtest validation")
    parser.add_argument("--history-cache", type=Path, help="MT5 replay cache directory")
    parser.add_argument("--healthcheck", action="store_true", help="Print system & MT5 health JSON and exit")
    parser.add_argument("--terminal", action="store_true", help="Launch the dashboard with a shared four-minute trading engine")
    args = parser.parse_args()
    if args.backtest and any((args.once, args.run, args.terminal, args.dashboard, args.healthcheck)):
        parser.error("--backtest must run as a separate command")
    if any((args.history_start, args.history_end, args.history_cache)) and not args.backtest:
        parser.error("Historical data options require --backtest")
    return args


def main() -> int:
    args = parse_args()
    linux_wine = os.environ.get("FX_MAESTRO_WINE_LINUX") == "1"
    stop_path = os.environ.get("FX_MAESTRO_STOP_FILE") if linux_wine else None
    stop_file = Path(stop_path) if stop_path else None
    if stop_file and (not (args.run or args.healthcheck)
                      or args.once or args.terminal or args.dashboard or args.backtest):
        print("The Linux service requires --run or --healthcheck.", file=sys.stderr)
        return 2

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
    try:
        settings = load_settings()
    except ValueError:
        if not linux_wine:
            raise
        print("Invalid FX-Maestro settings. Check the project .env and environment.", file=sys.stderr)
        return 1
    if args.mode:
        settings.trading_mode = TradingMode(args.mode)

    if args.dashboard:
        from fx_trading_platform.dashboard.theme import streamlit_theme

        app_path = Path(__file__).resolve().parent / "dashboard" / "app.py"
        cmd = [sys.executable, "-m", "streamlit", "run", str(app_path)]
        for option, value in streamlit_theme().items():
            cmd.extend([f"--{option}", value])
        return subprocess.call(cmd, env={**os.environ, "TRADING_MODE": settings.trading_mode.value})

    if args.backtest:
        from fx_trading_platform.backtesting.cli import run_cli

        try:
            report = run_cli(settings, args.backtest.upper(), args.history_start, args.history_end, args.history_cache)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        print(json.dumps(report, indent=2, default=str))
        return int(bool(report.get("missing_timeframes")))

    follow_mt5_account = linux_wine and args.mode is None and (args.run or args.healthcheck)
    if follow_mt5_account:
        settings.mt5 = settings.mt5.model_copy(update={"login": None, "password": None, "server": None})
    orch = TradingOrchestrator(settings=settings)
    if args.run and not (args.healthcheck or args.backtest or args.once):
        started = False
        try:
            if stop_file and stop_file.exists():
                return 0
            if stop_file and not orch.repository.health_check()["ok"]:
                print("SQLite integrity check failed. See the FX-Maestro application logs.", file=sys.stderr)
                return 1
            started = orch.start(
                interval_seconds=args.interval, follow_mt5_account=follow_mt5_account,
                restore_controls=stop_file is not None,
            )
            if not started:
                print(f"Failed to start orchestrator. {orch.start_error or 'Check MT5 connection.'}", file=sys.stderr)
                return 1
            while stop_file is None or not stop_file.exists():
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            try:
                if started:
                    orch.stop(wait=True, preserve_controls=stop_file is not None)
            finally:
                if started or linux_wine:
                    orch.mt5_client.disconnect()
        return 0

    if args.healthcheck:
        try:
            connected = orch.initialize(
                follow_mt5_account=follow_mt5_account, persist_control_state=not linux_wine,
                require_account_mode=linux_wine,
            )
            health = orch.get_health_status()
            print(json.dumps(health, indent=2, default=str))
            return 0 if connected and (not linux_wine or health["db_ok"]) else 1
        finally:
            if linux_wine:
                orch.mt5_client.disconnect()

    orch.initialize()

    if args.once:
        summary = orch.run_cycle()
        print(json.dumps(summary.__dict__, indent=2, default=str))
        return 0

    # Default: print health status
    print(json.dumps(orch.get_health_status(), indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
