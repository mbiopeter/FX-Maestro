"""Consistent, credential-filtered backups and conflict-free SQLite restores."""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from fx_trading_platform.config.settings import RiskSettings, SignalSettings, TradeManagementSettings
from fx_trading_platform.database.backup_crypto import (
    BackupError, CompatibilityError, fingerprint, open_backup, seal, signing_key, write_atomic,
)
from fx_trading_platform.database.backup_privacy import BackupPrivacy
from fx_trading_platform.database.repository import TradingRepository
from fx_trading_platform.database.schema import SCHEMA_VERSION, install_schema

# Earlier releases retained these tables when upgrading. Preserve them as data.
_ARCHIVE_SQL = {
    "financial_configuration_proposals": (
        """CREATE TABLE financial_configuration_proposals (
    proposal_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL,
    approved_at TEXT,
    proposal_json TEXT NOT NULL
)""",
    ),
    "financial_replay_research_runs": (
        """CREATE TABLE financial_replay_research_runs (
    run_id TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    report_json TEXT NOT NULL
)""",
        "CREATE INDEX idx_financial_replay_recorded ON financial_replay_research_runs(recorded_at DESC)",
    ),
    "financial_holdouts": (
        """CREATE TABLE financial_holdouts (
    symbol TEXT NOT NULL, start_at REAL NOT NULL, end_at REAL NOT NULL, protocol TEXT NOT NULL,
    recorded_at TEXT NOT NULL, PRIMARY KEY(symbol,start_at,end_at)
)""",
    ),
    "financial_policy_comparisons": (
        """CREATE TABLE financial_policy_comparisons (
    run_id TEXT PRIMARY KEY, symbol TEXT NOT NULL, recorded_at TEXT NOT NULL, report_json TEXT NOT NULL
)""",
    ),
}
_CONFIG_MODELS = {
    "risk_settings": RiskSettings,
    "signal_settings": SignalSettings,
    "trade_management": TradeManagementSettings,
}
Progress = Callable[[int, str], None]


def _no_progress(_percent: int, _message: str) -> None:
    pass


@dataclass(frozen=True)
class TableSummary:
    table: str
    new: int
    duplicates: int
    conflicts: int


@dataclass(frozen=True)
class RestorePreview:
    file_digest: bytes
    tables: tuple[TableSummary, ...] = ()
    issues: tuple[str, ...] = ()
    plan_digest: bytes = b""

    @property
    def new(self) -> int:
        return sum(table.new for table in self.tables)

    @property
    def duplicates(self) -> int:
        return sum(table.duplicates for table in self.tables)

    @property
    def conflicts(self) -> int:
        return sum(table.conflicts for table in self.tables)


@dataclass(frozen=True)
class BackupFile:
    data: bytes
    source_fingerprint: str


@dataclass(frozen=True)
class RestoreResult:
    summary: RestorePreview
    safety_path: Path | None = None
    safety_fingerprint: str | None = None


class RestoreFailed(BackupError):
    def __init__(self, safety_path: Path, safety_fingerprint: str) -> None:
        super().__init__("Restore failed and was rolled back. The safety backup is available.")
        self.safety_path = safety_path
        self.safety_fingerprint = safety_fingerprint


@dataclass(frozen=True)
class Column:
    name: str
    kind: str
    required: bool
    primary_order: int


@dataclass(frozen=True)
class Table:
    name: str
    columns: tuple[Column, ...]
    primary: tuple[str, ...]
    unique: tuple[tuple[str, ...], ...]
    protected_columns: frozenset[str]
    sequence: bool

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(column.name for column in self.columns)

    @property
    def insert(self) -> str:
        return f"INSERT INTO {_quote(self.name)} VALUES ({', '.join('?' for _ in self.columns)})"


@dataclass
class Snapshot:
    rows: dict[str, list[tuple]]
    sequences: dict[str, int]


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _schema(conn: sqlite3.Connection) -> dict[tuple[str, str, str], str]:
    return {
        (kind, name, table): sql for kind, name, table, sql in conn.execute(
            """SELECT type, name, tbl_name, sql FROM sqlite_schema
               WHERE sql IS NOT NULL AND substr(name, 1, 7) != 'sqlite_'"""
        )
    }


def _table(conn: sqlite3.Connection, name: str, sql: str) -> Table:
    columns = tuple(
        Column(column, kind, bool(required or primary_order), primary_order)
        for _, column, kind, required, _, primary_order in conn.execute(f"PRAGMA table_info({_quote(name)})")
    )
    primary = tuple(column.name for column in sorted(columns, key=lambda c: c.primary_order) if column.primary_order)
    unique = tuple(sorted(
        tuple(row[2] for row in conn.execute(f"PRAGMA index_info({_quote(index)})"))
        for _, index, is_unique, origin, partial in conn.execute(f"PRAGMA index_list({_quote(name)})")
        if is_unique and origin != "pk" and not partial
    ))
    foreign = {row[3] for row in conn.execute(f"PRAGMA foreign_key_list({_quote(name)})")}
    protected = frozenset(primary) | foreign | {column for key in unique for column in key}
    return Table(name, columns, primary, unique, protected, "AUTOINCREMENT" in sql)


@lru_cache(maxsize=1)
def _reference() -> tuple[dict, dict[str, Table]]:
    with closing(sqlite3.connect(":memory:")) as conn:
        install_schema(conn)
        for statements in _ARCHIVE_SQL.values():
            for statement in statements:
                conn.execute(statement)
        schema = _schema(conn)
        tables = {
            name: _table(conn, name, sql) for (kind, name, _), sql in schema.items()
            if kind == "table" and name != "schema_migrations"
        }
    return schema, dict(sorted(tables.items()))


def _active_tables(conn: sqlite3.Connection) -> set[str]:
    reference, tables = _reference()
    actual = _schema(conn)
    archives = {name for name in _ARCHIVE_SQL if ("table", name, name) in actual}
    expected = {key: sql for key, sql in reference.items() if key[2] not in _ARCHIVE_SQL or key[2] in archives}
    if actual != expected:
        differences = sorted({key[1] for key in actual.keys() | expected.keys() if actual.get(key) != expected.get(key)})
        raise CompatibilityError(f"Database schema differs from the supported FX-Maestro schema ({', '.join(differences)}).")
    versions = [row[0] for row in conn.execute("SELECT version FROM schema_migrations ORDER BY version")]
    if versions != list(range(1, SCHEMA_VERSION + 1)):
        raise CompatibilityError(f"Database migrations are incompatible with schema version {SCHEMA_VERSION}.")
    return set(tables) - (set(_ARCHIVE_SQL) - archives)


def _schema_digest(names: set[str]) -> str:
    schema, _ = _reference()
    objects = [
        (key, value) for key, value in sorted(schema.items())
        if key[0] == "view" or key[2] in names or key[2] == "schema_migrations"
    ]
    return hashlib.sha256(json.dumps(objects, ensure_ascii=True).encode("ascii")).hexdigest()


def _check_integrity(conn: sqlite3.Connection) -> None:
    if [row[0] for row in conn.execute("PRAGMA integrity_check")] != ["ok"]:
        raise BackupError("SQLite integrity validation failed.")
    if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise BackupError("Database contains invalid foreign-key relationships.")


def _config_valid(row: tuple) -> None:
    if model := _CONFIG_MODELS.get(row[0]):
        model.model_validate_json(row[1])


def _clean_row(privacy: BackupPrivacy, table: Table, row: tuple) -> tuple | None:
    try:
        clean = privacy.row(table.name, table.names, row)
        if clean is not None:
            for column, source, result in zip(table.columns, row, clean, strict=True):
                if column.name in table.protected_columns and source != result:
                    raise BackupError(f"Credential filtering would modify a record identifier in {table.name}.")
            if table.name == "bot_configuration":
                _config_valid(clean)
        return clean
    except (ValueError, RecursionError) as exc:
        raise BackupError(f"Invalid configuration or JSON data in {table.name}.") from exc


def _json_row(row: tuple) -> tuple:
    return tuple(
        ("+Infinity" if item > 0 else "-Infinity") if type(item) is float and math.isinf(item) else item
        for item in row
    )


def _decode_row(table: Table, raw: list) -> tuple:
    if type(raw) is not list or len(raw) != len(table.columns):
        raise BackupError(f"Invalid record layout in {table.name}.")
    row = []
    for column, value in zip(table.columns, raw, strict=True):
        if value is None and not column.required:
            row.append(value)
            continue
        infinity = column.kind == "REAL" and value in ("+Infinity", "-Infinity")
        if infinity:
            value = float(value)
        valid = (
            column.kind == "TEXT" and type(value) is str and (not column.primary_order or bool(value.strip()))
            or column.kind == "INTEGER" and type(value) is int and -(2**63) <= value < 2**63
            or column.kind == "REAL" and type(value) is float and (math.isfinite(value) or infinity)
        )
        if not valid:
            raise BackupError(f"Invalid value type in {table.name}.{column.name}.")
        row.append(value)
    return tuple(row)


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON member")
    return result


def _reject_constant(_value: str) -> None:
    raise ValueError("Invalid JSON number")


def _encode(conn: sqlite3.Connection, names: set[str], privacy: BackupPrivacy, progress: Progress) -> bytes:
    _, tables = _reference()
    privacy = privacy.with_configuration(conn.execute("SELECT key, value_json FROM bot_configuration"))
    rows = {}
    for table in (table for name, table in tables.items() if name in names):
        records = []
        for record in conn.execute(
            f"SELECT * FROM {_quote(table.name)} ORDER BY {', '.join(map(_quote, table.primary))}"
        ):
            row = _clean_row(privacy, table, tuple(record))
            if row is not None:
                encoded = _json_row(row)
                _decode_row(table, list(encoded))
                records.append(encoded)
        rows[table.name] = records
    sequences = dict(conn.execute("SELECT name, seq FROM sqlite_sequence"))
    document = {"schema_version": SCHEMA_VERSION, "schema_digest": _schema_digest(names),
                "tables": rows, "sequences": sequences}
    _validate_sequences(sequences, rows)
    progress(60, "Encrypting and signing the backup")
    return json.dumps(document, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode("ascii")


def _validate_sequences(sequences: dict, rows: dict) -> None:
    _, tables = _reference()
    if type(sequences) is not dict:
        raise BackupError("Invalid database sequence metadata.")
    for name, seq in sequences.items():
        if name not in rows or not tables[name].sequence or type(seq) is not int or not 0 <= seq < 2**63:
            raise BackupError("Invalid database sequence metadata.")
    for name, records in rows.items():
        if tables[name].sequence and max((row[0] for row in records), default=0) > sequences.get(name, 0):
            raise BackupError(f"Invalid database sequence for {name}.")


def _decode(data: bytes) -> Snapshot:
    try:
        document = json.loads(data, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    except (ValueError, RecursionError) as exc:
        raise BackupError("The authenticated backup contains an invalid database document.") from exc
    if type(document) is not dict or set(document) != {"schema_version", "schema_digest", "tables", "sequences"}:
        raise BackupError("The authenticated backup has an invalid database manifest.")
    version = document["schema_version"]
    if type(version) is not int or version != SCHEMA_VERSION:
        raise CompatibilityError(f"This backup requires a database schema compatible with version {SCHEMA_VERSION}.")
    raw_tables = document["tables"]
    _, tables = _reference()
    if type(raw_tables) is not dict or not set(tables) - set(_ARCHIVE_SQL) <= raw_tables.keys() <= tables.keys():
        raise CompatibilityError("The backup has missing or unsupported database tables.")
    if document["schema_digest"] != _schema_digest(set(raw_tables)):
        raise CompatibilityError("The backup schema fingerprint differs from this application release.")
    rows = {}
    privacy = BackupPrivacy()
    for name, records in raw_tables.items():
        if type(records) is not list:
            raise BackupError(f"Invalid table records in {name}.")
        table = tables[name]
        clean_records = []
        for raw in records:
            row = _decode_row(table, raw)
            if _clean_row(privacy, table, row) != row:
                raise BackupError(f"The backup contains credential data in {name}.")
            clean_records.append(row)
        rows[name] = clean_records
    snapshot = Snapshot(rows, document["sequences"])
    _validate_sequences(snapshot.sequences, rows)
    _validate_snapshot(snapshot)
    return snapshot


def _add_archives(conn: sqlite3.Connection, names: set[str]) -> None:
    for name in sorted(names & _ARCHIVE_SQL.keys()):
        for statement in _ARCHIVE_SQL[name]:
            conn.execute(statement)


def _validate_snapshot(snapshot: Snapshot) -> None:
    """Validate all relationships and unique constraints independently of the destination."""
    _, tables = _reference()
    with closing(sqlite3.connect(":memory:")) as conn:
        install_schema(conn)
        conn.execute("BEGIN")
        conn.execute("PRAGMA defer_foreign_keys = ON")
        _add_archives(conn, set(snapshot.rows))
        for name, rows in snapshot.rows.items():
            try:
                conn.executemany(tables[name].insert, rows)
            except (sqlite3.IntegrityError, UnicodeError) as exc:
                raise BackupError(f"The backup contains duplicate or invalid records in {name}.") from exc
        _check_integrity(conn)


def _existing(conn: sqlite3.Connection, table: Table, key: tuple[str, ...], row: tuple) -> tuple | None:
    values = tuple(row[table.names.index(column)] for column in key)
    if None in values:
        return None
    where = " AND ".join(f"{_quote(column)} = ?" for column in key)
    match = conn.execute(f"SELECT * FROM {_quote(table.name)} WHERE {where}", values).fetchone()
    return tuple(match) if match is not None else None


def _duplicate(conn: sqlite3.Connection, table: Table, row: tuple, privacy: BackupPrivacy) -> bool:
    match = _existing(conn, table, table.primary, row)
    if match is not None:
        return _clean_row(privacy, table, match) == row
    # These unique business keys use local surrogate IDs with no incoming FK.
    if table.sequence:
        for key in table.unique:
            match = _existing(conn, table, key, row)
            if match is not None:
                clean = _clean_row(privacy, table, match)
                return clean is not None and clean[1:] == row[1:]
    return False


def _raise_sequences(conn: sqlite3.Connection, sequences: dict[str, int]) -> None:
    existing = dict(conn.execute("SELECT name, seq FROM sqlite_sequence"))
    for name, seq in sequences.items():
        if name not in existing:
            conn.execute("INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)", (name, seq))
        elif existing[name] < seq:
            conn.execute("UPDATE sqlite_sequence SET seq = ? WHERE name = ?", (seq, name))


def _merge(
    conn: sqlite3.Connection, snapshot: Snapshot, names: set[str], privacy: BackupPrivacy, file_digest: bytes,
) -> tuple[RestorePreview, bool]:
    _, tables = _reference()
    privacy = privacy.with_configuration(conn.execute("SELECT key, value_json FROM bot_configuration"))
    missing = snapshot.rows.keys() - names
    _add_archives(conn, missing)
    existing_sequences = dict(conn.execute("SELECT name, seq FROM sqlite_sequence"))
    sequence_changes = {
        name: seq for name, seq in snapshot.sequences.items() if seq > existing_sequences.get(name, -1)
    }
    plan = hashlib.sha256(json.dumps([sorted(missing), sorted(sequence_changes.items())]).encode("ascii"))
    summaries = []
    conn.execute("PRAGMA defer_foreign_keys = ON")
    for name, rows in sorted(snapshot.rows.items()):
        if not rows:
            continue
        table = tables[name]
        counts = [0, 0, 0]
        outcomes = bytearray()
        insert = table.insert + " ON CONFLICT DO NOTHING"
        for row in rows:
            if conn.execute(insert, row).rowcount:
                outcome = 0
            else:
                outcome = 1 if _duplicate(conn, table, row, privacy) else 2
            counts[outcome] += 1
            outcomes.append(outcome)
        plan.update(name.encode("ascii") + b"\0")
        plan.update(outcomes)
        summaries.append(TableSummary(name, *counts))
    issues = ()
    foreign_error = conn.execute("PRAGMA foreign_key_check").fetchone()
    if foreign_error is not None:
        issues = (f"The proposed merge would leave an unresolved relationship in {foreign_error[0]}.",)
    _raise_sequences(conn, sequence_changes)
    preview = RestorePreview(file_digest, tuple(summaries), issues, plan.digest())
    return preview, bool(preview.new or missing or sequence_changes)


def _plan(
    repository: TradingRepository, snapshot: Snapshot, privacy: BackupPrivacy, file_digest: bytes,
) -> tuple[RestorePreview, bool]:
    # SQLite's online backup copies a consistent view while the runtime ledger
    # stays untouched. During restore the outer write reservation freezes that view.
    with closing(sqlite3.connect(":memory:")) as sandbox:
        with repository.connection() as source:
            source.backup(sandbox)
        sandbox.execute("PRAGMA foreign_keys = ON")
        names = _active_tables(sandbox)
        _check_integrity(sandbox)
        sandbox.execute("BEGIN")
        return _merge(sandbox, snapshot, names, privacy, file_digest)


class DatabaseBackups:
    def __init__(self, repository: TradingRepository, secrets: tuple[str, ...] = ()) -> None:
        self.repository = repository
        self.privacy = BackupPrivacy(secrets)

    def export(self, passphrase: str, progress: Progress = _no_progress) -> BackupFile:
        progress(10, "Reading a consistent snapshot of the database")
        key = signing_key(self.repository.db_path)
        with self.repository.connection() as conn:
            conn.execute("BEGIN")
            names = _active_tables(conn)
            _check_integrity(conn)
            data = _encode(conn, names, self.privacy, progress)
        result = BackupFile(seal(data, passphrase, key), fingerprint(key.public_key().public_bytes_raw()))
        progress(100, "Backup ready to download")
        return result

    def preview(
        self, file: bytes, passphrase: str, source_fingerprint: str, progress: Progress = _no_progress,
    ) -> RestorePreview:
        digest = hashlib.sha256(file).digest()
        try:
            progress(10, "Verifying the source signature and decrypting the backup")
            data = open_backup(file, passphrase, source_fingerprint)
            progress(35, "Checking the backup schema and database integrity")
            snapshot = _decode(data)
            progress(65, "Checking for duplicates and conflicts")
            result, _ = _plan(self.repository, snapshot, self.privacy, digest)
        except CompatibilityError as exc:
            result = RestorePreview(digest, issues=(str(exc),))
        progress(100, "Validation complete")
        return result

    def restore(
        self, file: bytes, passphrase: str, source_fingerprint: str, preview: RestorePreview,
        progress: Progress = _no_progress,
    ) -> RestoreResult:
        digest = hashlib.sha256(file).digest()
        if preview.file_digest != digest or preview.issues or preview.conflicts:
            raise BackupError("Validate this backup and resolve any reported issues before restoring.")
        progress(10, "Verifying and validating the selected backup")
        snapshot = _decode(open_backup(file, passphrase, source_fingerprint))
        safety_path = None
        safety_fingerprint = None
        try:
            with self.repository.connection() as conn:
                conn.execute("BEGIN IMMEDIATE")
                names = _active_tables(conn)
                _check_integrity(conn)
                progress(35, "Rechecking the destination database")
                current, changes = _plan(self.repository, snapshot, self.privacy, digest)
                if current != preview:
                    raise BackupError("The destination changed after validation. Validate the backup again.")
                if changes:
                    progress(50, "Creating the pre-restore safety backup")
                    db_path = self.repository.db_path
                    key = signing_key(db_path)
                    safety_data = seal(_encode(conn, names, self.privacy, _no_progress), passphrase, key)
                    folder = db_path.parent / "backups"
                    folder.mkdir(mode=0o700, exist_ok=True)
                    time = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                    path = folder / f"{db_path.name}-before-restore-{time}-{uuid4().hex}.fxbackup"
                    write_atomic(path, safety_data)
                    safety_path = path
                    safety_fingerprint = fingerprint(key.public_key().public_bytes_raw())
                    progress(75, "Restoring records in a single transaction")
                    applied, _ = _merge(conn, snapshot, names, self.privacy, digest)
                    if applied != current:
                        raise BackupError("Restore no longer matches validation.")
                    _check_integrity(conn)
                    progress(95, "Committing the validated restore")
        except Exception as exc:
            if safety_path is not None and safety_fingerprint is not None:
                raise RestoreFailed(safety_path, safety_fingerprint) from exc
            raise
        progress(100, "Restore complete")
        return RestoreResult(current, safety_path, safety_fingerprint)
