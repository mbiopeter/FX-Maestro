"""Own the shared engine and Streamlit server for the terminal launcher."""

import asyncio
from pathlib import Path

from fx_trading_platform.application.lease import try_lease
from fx_trading_platform.application.orchestrator import TradingOrchestrator
from fx_trading_platform.config import AppSettings
from fx_trading_platform.dashboard.theme import streamlit_theme

SCAN_INTERVAL_SECONDS = 240
active_orchestrator: TradingOrchestrator | None = None


async def _serve_until_stopped(app_path: Path, stop_file: Path) -> None:
    from streamlit.web.server import Server

    server = Server(str(app_path), False)
    await server.start()
    stopped = asyncio.ensure_future(server.stopped)
    try:
        print("FX-Maestro dashboard: http://127.0.0.1:8501", flush=True)
        while not stop_file.exists():
            done, _ = await asyncio.wait({stopped}, timeout=1)
            if done:
                await stopped
                raise RuntimeError("The dashboard server stopped unexpectedly.")
    finally:
        if not stopped.done():
            server.stop()
            await stopped


def launch_terminal(
    settings: AppSettings, *, service: bool = False, follow_mt5_account: bool = False,
    stop_file: Path | None = None,
) -> int:
    from streamlit.web import bootstrap

    global active_orchestrator
    if stop_file is not None and stop_file.exists():
        return 0
    settings.ensure_directories()
    db_path = settings.resolved_db_path
    lease = try_lease(db_path.with_suffix(db_path.suffix + ".terminal.lock"))
    if lease is None:
        raise RuntimeError("The terminal is already running for this database.")

    with lease:
        if follow_mt5_account:
            settings = settings.model_copy(update={"mt5": settings.mt5.model_copy(update={
                "login": None, "password": None, "server": None,
            })})
        orch = TradingOrchestrator(settings=settings)
        if service or stop_file is not None:
            orch.notifier.desktop_toasts_in_dashboard = True
        try:
            if not orch.repository.health_check()["ok"]:
                raise RuntimeError(f"SQLite integrity check failed for {db_path}.")
            if not orch.start(
                interval_seconds=SCAN_INTERVAL_SECONDS, follow_mt5_account=follow_mt5_account,
                restore_controls=stop_file is not None,
            ):
                raise RuntimeError(orch.start_error or "The trading engine failed to start.")
            active_orchestrator = orch
            print(
                f"FX-Maestro ready for dashboard startup | {orch.settings.trading_mode.value} | "
                f"{len(orch.symbol_mapper.mapped_symbols)} mapped instruments | "
                f"scans every {SCAN_INTERVAL_SECONDS} seconds",
                flush=True,
            )
            app_path = Path(__file__).resolve().parent.parent / "dashboard" / "app.py"
            options = {
                "server_address": "127.0.0.1",
                "server_fileWatcherType": "none",
                "browser_gatherUsageStats": False,
                **{key.replace(".", "_"): value for key, value in streamlit_theme().items()},
            }
            if service:
                options.update(
                    server_headless=True,
                    server_port=18753,
                    server_baseUrlPath="fx-maestro",
                )
            elif stop_file is not None:
                options.update(server_headless=True, server_port=8501, server_baseUrlPath="")
            bootstrap.load_config_options(flag_options=options)
            if stop_file is None:
                bootstrap.run(str(app_path), False, [], options)
            elif not stop_file.exists():
                asyncio.run(_serve_until_stopped(app_path, stop_file))
        finally:
            try:
                if active_orchestrator is orch:
                    orch.stop(wait=True, preserve_controls=stop_file is not None)
            finally:
                active_orchestrator = None
                orch.mt5_client.disconnect()
    return 0
