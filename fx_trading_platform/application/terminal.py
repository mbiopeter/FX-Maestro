"""Own the shared engine and Streamlit server for the Windows terminal launcher."""

from pathlib import Path

from fx_trading_platform.application.lease import try_lease
from fx_trading_platform.application.orchestrator import TradingOrchestrator
from fx_trading_platform.config import AppSettings, TradingMode

SCAN_INTERVAL_SECONDS = 240
active_orchestrator: TradingOrchestrator | None = None


def launch_terminal(settings: AppSettings) -> int:
    from streamlit.web import bootstrap

    global active_orchestrator
    if settings.trading_mode == TradingMode.LIVE and not settings.is_live_explicitly_confirmed():
        raise RuntimeError("LIVE mode requires explicit confirmation. Use DEMO or check your configuration.")

    db_path = settings.resolved_db_path
    lease = try_lease(db_path.with_suffix(db_path.suffix + ".terminal.lock"))
    if lease is None:
        raise RuntimeError("The terminal is already running for this database.")

    with lease:
        orch = TradingOrchestrator(settings=settings)
        try:
            if not orch.repository.health_check()["ok"]:
                raise RuntimeError(f"SQLite integrity check failed for {db_path}.")
            if not orch.start(interval_seconds=SCAN_INTERVAL_SECONDS):
                raise RuntimeError(orch.start_error or "The trading engine failed to start.")
            active_orchestrator = orch
            print(
                f"FX terminal ready for dashboard startup | {settings.trading_mode.value} | "
                f"{len(orch.symbol_mapper.mapped_symbols)} mapped instruments | "
                f"scans every {SCAN_INTERVAL_SECONDS} seconds",
                flush=True,
            )
            app_path = Path(__file__).resolve().parent.parent / "dashboard" / "app.py"
            options = {
                "server_address": "127.0.0.1",
                "server_fileWatcherType": "none",
                "browser_gatherUsageStats": False,
                "theme_base": "dark" if settings.dashboard.dark_theme else "light",
                "theme_primaryColor": "#56d9ab" if settings.dashboard.dark_theme else None,
                "theme_backgroundColor": "#0b1622" if settings.dashboard.dark_theme else None,
                "theme_secondaryBackgroundColor": "#142433" if settings.dashboard.dark_theme else None,
                "theme_textColor": "#e3edf5" if settings.dashboard.dark_theme else None,
            }
            bootstrap.load_config_options(flag_options=options)
            bootstrap.run(str(app_path), False, [], options)
        finally:
            try:
                if active_orchestrator is orch:
                    orch.stop(wait=True)
            finally:
                active_orchestrator = None
                orch.mt5_client.disconnect()
    return 0
