"""Import closed browser trades into the installed FX-Maestro database."""

from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3

from dotenv import dotenv_values


def installed_database() -> Path:
    data = Path(os.environ["ProgramData"]) / "FX-Maestro"
    config = dotenv_values(data / ".env")
    return data / (config.get("DATABASE_PATH") or "data/trading_platform.db")


def copy_records(
    connection: sqlite3.Connection, table: str, condition: str, *, auto_id: bool = False
) -> None:
    source = connection.execute(f'PRAGMA browser.table_info("{table}")').fetchall()
    target = connection.execute(f'PRAGMA main.table_info("{table}")').fetchall()
    target_names = {column[1] for column in target}
    names = [column[1] for column in source if column[1] in target_names]
    if auto_id and "id" in names:
        names.remove("id")
    if not names:
        return
    columns = ", ".join('"' + name.replace('"', '""') + '"' for name in names)
    connection.execute(
        f'INSERT INTO main."{table}" ({columns}) '
        f'SELECT {columns} FROM browser."{table}" AS record WHERE {condition}'
    )


def import_history(source: Path, destination: Path) -> tuple[int, int, Path | None]:
    if not source.is_file() or not destination.is_file():
        raise FileNotFoundError("Both the browser and installed desktop databases must exist.")
    if source.samefile(destination):
        return 0, 0, None

    with closing(sqlite3.connect(destination.as_uri() + "?mode=rw", uri=True, timeout=30)) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("ATTACH DATABASE ? AS browser", (source.as_uri() + "?mode=ro",))
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            CREATE TEMP TABLE trades_to_import AS
            SELECT trade_id, signal_id FROM browser.trades AS old
            WHERE old.status = 'CLOSED' AND NOT EXISTS (
                SELECT 1 FROM main.trades AS current
                WHERE current.trade_id = old.trade_id OR current.ticket = old.ticket
            ) AND (
                NOT EXISTS (SELECT 1 FROM main.bot_configuration WHERE key='strategy_learning_reset')
                OR julianday(old.opened_at) >= julianday((
                    SELECT json_extract(value_json,'$.at') FROM main.bot_configuration
                    WHERE key='strategy_learning_reset'
                ))
            )
            """
        )
        count = connection.execute("SELECT count(*) FROM trades_to_import").fetchone()[0]
        total = connection.execute("SELECT count(*) FROM browser.trades WHERE status = 'CLOSED'").fetchone()[0]
        if not count:
            return 0, total, None

        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
        backup = destination.with_name(f"{destination.stem}-before-history-import-{stamp}.db")
        with closing(sqlite3.connect(destination.as_uri() + "?mode=ro", uri=True, timeout=30)) as original:
            with closing(sqlite3.connect(backup)) as backup_db:
                original.backup(backup_db)

        selected_trade = "record.trade_id IN (SELECT trade_id FROM trades_to_import)"
        connection.execute(
            """
            CREATE TEMP TABLE signals_to_import AS
            SELECT signal_id FROM trades_to_import
            UNION
            SELECT signal_id FROM browser.trade_executions
            WHERE trade_id IN (SELECT trade_id FROM trades_to_import)
            UNION
            SELECT signal_id FROM browser.screenshots
            WHERE trade_id IN (SELECT trade_id FROM trades_to_import)
            """
        )
        selected_signal = "record.signal_id IN (SELECT signal_id FROM signals_to_import)"
        copy_records(connection, "signals", selected_signal + """
            AND NOT EXISTS (SELECT 1 FROM main.signals AS current WHERE current.signal_id = record.signal_id)
        """)
        copy_records(connection, "trades", selected_trade)
        for table in ("trade_executions", "screenshots", "financial_thesis_events", "position_management_events"):
            copy_records(connection, table, selected_trade, auto_id=True)
        copy_records(connection, "financial_trade_reviews", selected_trade)
        copy_records(connection, "financial_outcome_availability", selected_trade)
        connection.commit()
        return count, total - count, backup


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Path to the browser installation's SQLite database")
    parser.add_argument("--destination", type=Path, help="Override the installed SQLite database path")
    args = parser.parse_args()
    imported, existing, backup = import_history(
        args.source.resolve(), (args.destination or installed_database()).resolve()
    )
    print(f"Imported closed trades: {imported}. Existing closed trade records skipped: {existing}.")
    if backup:
        print(f"Desktop database backup: {backup}")


if __name__ == "__main__":
    main()
