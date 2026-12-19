"""Explicit, one-time ledger reset with a verified private SQLite recovery copy."""

from contextlib import ExitStack, closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3

from fx_trading_platform.application.lease import try_lease
from fx_trading_platform.mt5.client import MT5Client


HOLD_KEY = "operational_reset_pending"
RESET_KEY = "strategy_learning_reset"
CLEAR_TABLES = (
    "technical_analysis", "fundamental_analysis", "currency_strength", "market_data",
    "news_articles", "economic_events", "system_logs",
    "financial_shadow_decisions", "shadow_setups", "financial_exit_observations",
    "financial_outcome_availability", "financial_trade_reviews", "financial_thesis_events",
    "position_management_events", "position_management_intents", "position_intelligence",
    "screenshots", "trade_executions", "entry_intents", "financial_snapshot_availability",
    "financial_analysis_snapshots", "financial_model_versions", "strategy_performance", "trades", "signals",
)


def inventory(db_path, *, operational=False):
    """Count affected rows without invoking schema upgrades or connecting to MT5."""
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("BEGIN")
        check_integrity(conn)
        counts = {table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in CLEAR_TABLES}
        if operational:
            counts["account_snapshots"] = conn.execute("SELECT count(*) FROM account_snapshots").fetchone()[0]
            counts["risk_events"] = conn.execute("SELECT count(*) FROM risk_events WHERE event_type <> 'DRAWDOWN_ACTIVATED'").fetchone()[0]
        return counts


def check_integrity(connection):
    if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise RuntimeError("SQLite backup integrity verification failed")
    if connection.execute("PRAGMA foreign_key_check").fetchone():
        raise RuntimeError("SQLite backup has foreign-key violations")


def recovery_copy(source, destination: Path):
    """SQLite online backup preserves every persisted field, including private settings."""
    if destination.exists():
        raise FileExistsError(destination)
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    os.close(fd)
    with closing(sqlite3.connect(destination)) as restore:
        source.backup(restore)
        check_integrity(restore)
        if source.execute("PRAGMA user_version").fetchone() != restore.execute("PRAGMA user_version").fetchone():
            raise RuntimeError("SQLite recovery copy schema version mismatch")
        for table in (*CLEAR_TABLES, "bot_configuration", "account_guard", "risk_events", "account_snapshots"):
            if source.execute(f"SELECT count(*) FROM {table}").fetchone() != restore.execute(
                f"SELECT count(*) FROM {table}"
            ).fetchone():
                raise RuntimeError(f"Recovery copy count mismatch for {table}")


def recent_loss_streak(connection, mode):
    rows = connection.execute(
        """SELECT profit + commission + swap FROM trades WHERE mode=? AND status='CLOSED'
           ORDER BY closed_at DESC, rowid DESC LIMIT 20""", (mode,),
    )
    count = 0
    for (net,) in rows:
        if net >= 0:
            break
        count += 1
    return count


def validate_empty_ledger(connection):
    if connection.execute("SELECT 1 FROM trades WHERE status<>'CLOSED' LIMIT 1").fetchone():
        raise RuntimeError("Reset deferred while the ledger has active trades")
    if connection.execute("SELECT 1 FROM entry_intents WHERE state IN ('SENDING','UNCERTAIN','UNPROTECTED')").fetchone():
        raise RuntimeError("Reset deferred while an entry intent requires reconciliation")
    if connection.execute("SELECT 1 FROM position_management_intents WHERE status IN ('PENDING','UNCERTAIN')").fetchone():
        raise RuntimeError("Reset deferred while a management intent requires reconciliation")


def validate_broker(connection, client):
    account = client.get_account_info()
    bindings = connection.execute("SELECT login, server, trade_mode FROM account_guard").fetchall()
    if account is None or not bindings or any(tuple(binding) != (account.login, account.server, account.trade_mode) for binding in bindings):
        raise RuntimeError("Reset deferred until every ledger binding can be verified against MT5")
    if client.get_positions() or client.get_pending_orders(require_available=True):
        raise RuntimeError("Reset deferred while broker positions or pending orders exist")
    final = client.get_account_info()
    if final is None or (final.login, final.server, final.trade_mode) != (account.login, account.server, account.trade_mode):
        raise RuntimeError("Reset deferred because the MT5 account changed or became unavailable")


def operational_baseline(connection, client, stamp):
    """Retain financial safety history but start performance measurement at verified equity."""
    from fx_trading_platform.config.settings import RiskSettings
    from fx_trading_platform.risk_management.drawdown import reconcile

    account = client.get_account_info()
    if not account or account.equity <= 0:
        raise RuntimeError("Broker valuation unavailable")
    mode = "LIVE" if account.is_real else "DEMO"
    saved = connection.execute("SELECT value_json FROM bot_configuration WHERE key='risk_settings'").fetchone()
    risk = RiskSettings.model_validate_json(saved[0]) if saved else RiskSettings()
    connection.row_factory = sqlite3.Row
    try:
        guard = connection.execute("SELECT * FROM account_guard WHERE mode=?", (mode,)).fetchone()
        if not guard or tuple(guard)[1:5] != account.ledger_identity:
            raise RuntimeError("Account identity or currency mismatch")
        history = client.get_history_deals(datetime(1970, 1, 1, tzinfo=timezone.utc), stamp, strict=True)
        if not history:
            raise RuntimeError("Missing broker history")
        levels, losses = reconcile(connection, mode, guard, account, history, stamp.date().isoformat(), risk)
        if abs(levels.settlements["net_external"] + levels.settlements["net_realized"]
               - account.balance - account.credit) > .005:
            raise RuntimeError("Incomplete broker history")
        if levels.drawdown_locked and levels.breach.startswith("legacy"):
            raise RuntimeError("Unverified legacy risk hold needs review before reset")
        if client.get_account_info() != account:
            raise RuntimeError("Broker valuation changed during reset")
        return {"equity": account.equity, "balance": account.balance, "currency": account.currency,
                "guard_drawdown": losses[1], "guard_daily": losses[0], "deals": len(history)}
    finally:
        connection.row_factory = None


def reset_learning(db_path: Path, backup_path: Path, client: MT5Client, *, encrypted_export=None):
    """Requires stopped FX-Maestro workers and a read-only check of the signed-in account."""
    with ExitStack() as stack:
        for purpose in ("terminal", "engine", "cycle"):
            lease = try_lease(db_path.with_name(f"{db_path.name}.{purpose}.lock"))
            if lease is None:
                raise RuntimeError(f"Stop the FX-Maestro {purpose} before resetting historical learning")
            stack.enter_context(lease)
        connection = stack.enter_context(closing(sqlite3.connect(db_path.as_uri() + "?mode=rw", uri=True)))
        connection.execute("PRAGMA foreign_keys=ON")
        if connection.execute("SELECT 1 FROM bot_configuration WHERE key=?", (RESET_KEY,)).fetchone():
            raise RuntimeError("This ledger already has a strategy learning reset timestamp")
        validate_empty_ledger(connection)
        if encrypted_export:
            validate_broker(connection, client)
        version = connection.execute("PRAGMA data_version").fetchone()
        if encrypted_export:
            encrypted_export()
        recovery_copy(connection, backup_path)
        validate_broker(connection, client)
        connection.execute("BEGIN IMMEDIATE")
        if connection.execute("PRAGMA data_version").fetchone() != version:
            raise RuntimeError("Ledger changed while preparing the reset")
        validate_empty_ledger(connection)
        validate_broker(connection, client)
        stamp = datetime.now(timezone.utc).isoformat()
        state = {"at": stamp, "loss_streaks": {mode: recent_loss_streak(connection, mode) for mode in ("DEMO", "LIVE")}}
        counts = {}
        if encrypted_export:
            state["baseline"] = operational_baseline(connection, client, datetime.fromisoformat(stamp))
            counts["account_snapshots"] = connection.execute("DELETE FROM account_snapshots").rowcount
            counts["risk_events"] = connection.execute(
                "DELETE FROM risk_events WHERE event_type <> 'DRAWDOWN_ACTIVATED'").rowcount
        for table in CLEAR_TABLES:
            counts[table] = connection.execute(f"DELETE FROM {table}").rowcount
        connection.execute(
            "INSERT INTO bot_configuration(key,value_json,updated_at,updated_by) VALUES(?,?,?,?)",
            (RESET_KEY, json.dumps(state), stamp, "learning-reset"),
        )
        check_integrity(connection)
        validate_broker(connection, client)
        if encrypted_export:
            latest = client.get_account_info()
            if not latest or latest.balance != state["baseline"]["balance"] or latest.equity != state["baseline"]["equity"]:
                raise RuntimeError("Broker capital changed before reset commit")
        if encrypted_export:
            connection.execute("DELETE FROM bot_configuration WHERE key=?", (HOLD_KEY,))
        connection.commit()
        return stamp, counts


def main():
    import argparse
    from contextlib import suppress

    from fx_trading_platform.config.settings import load_settings

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recovery_db", type=Path, help="New private SQLite recovery copy")
    parser.add_argument("--ledger", type=Path, required=True, help="Exact account ledger")
    parser.add_argument("--prepare", action="store_true", help="Persist an entry hold without deleting history")
    parser.add_argument("--confirm-reset", action="store_true", help="Authorize removal of the listed history")
    args = parser.parse_args()
    client = None
    try:
        from getpass import getpass
        from fx_trading_platform.database.backup import DatabaseBackups
        from fx_trading_platform.database.repository import TradingRepository

        ledger = args.ledger.resolve(strict=True)
        if args.prepare:
            if args.confirm_reset:
                parser.error("Prepare and confirm are separate operations")
            with closing(sqlite3.connect(ledger)) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                if conn.execute("SELECT 1 FROM bot_configuration WHERE key=?", (RESET_KEY,)).fetchone():
                    raise RuntimeError("Reset already completed")
                conn.execute("INSERT OR IGNORE INTO bot_configuration(key,value_json,updated_by) VALUES(?,?,?)",
                             (HOLD_KEY, "true", "reset-preparation"))
        print(json.dumps({"removal_inventory": inventory(ledger, operational=True)}))
        if not args.confirm_reset:
            return 0
        settings = load_settings()
        client = MT5Client(settings.mt5.model_copy(update={"login": None, "password": None, "server": None}))
        if not client.connect():
            raise RuntimeError("MT5 is unavailable for read-only position and order verification")
        password = getpass("Encrypted backup passphrase: ")
        if password != getpass("Repeat passphrase: "):
            raise RuntimeError("Passphrases differ")
        backups = DatabaseBackups(TradingRepository(ledger))
        def export_and_verify():
            export = backups.export(password)
            destination = args.recovery_db.resolve().with_suffix(".fxbackup")
            with destination.open("xb") as output:
                output.write(export.data)
                output.flush()
                os.fsync(output.fileno())
            preview = backups.preview(destination.read_bytes(), password, export.source_fingerprint)
            if preview.issues or preview.conflicts or preview.new:
                raise RuntimeError("Encrypted recovery verification failed")
            print(json.dumps({"encrypted_backup": str(destination), "fingerprint": export.source_fingerprint}))
        stamp, counts = reset_learning(ledger, args.recovery_db.resolve(), client, encrypted_export=export_and_verify)
        print(json.dumps({"reset_at": stamp, "recovery_copy": str(args.recovery_db.resolve()), "deleted": counts}))
        return 0
    except (RuntimeError, OSError, ImportError, sqlite3.Error) as exc:
        parser.exit(1, f"{exc}\n")
    finally:
        if client:
            with suppress(Exception):
                client.disconnect()


if __name__ == "__main__":
    raise SystemExit(main())
