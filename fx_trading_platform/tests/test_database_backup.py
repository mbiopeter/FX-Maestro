import json
import math
import sqlite3

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from fx_trading_platform.database import backup, backup_crypto
from fx_trading_platform.database.backup import DatabaseBackups, RestoreFailed
from fx_trading_platform.database.backup_crypto import BackupError, fingerprint, open_backup, seal, signing_key
from fx_trading_platform.database.repository import TradingRepository
from fx_trading_platform.database.schema import SCHEMA_VERSION

PASSPHRASE = "glacier paperwork lantern asphalt"
STAMP = "2026-12-12T10:00:00Z"


@pytest.fixture
def ledgers(tmp_path):
    return (TradingRepository(tmp_path / "source" / "trading.db"),
            TradingRepository(tmp_path / "destination" / "trading.db"))


def _insert(conn, table, **values):
    fields = ", ".join(values)
    conn.execute(f"INSERT INTO {table} ({fields}) VALUES ({', '.join('?' for _ in values)})", tuple(values.values()))


def _recorded_history(repo):
    with repo.connection() as conn:
        _insert(conn, "signals", signal_id="s1", symbol="EURUSD", broker_symbol="EURUSD",
                direction="BUY", decision="BUY", score=85.0, confidence=0.8, strategy_name="trend_following",
                timeframe="M5", reason="Confirmed", created_at=STAMP)
        _insert(conn, "trades", trade_id="t1", signal_id="s1", ticket=100, magic_number=109,
                symbol="EURUSD", broker_symbol="EURUSD", direction="BUY", volume=0.1, entry_price=1.1,
                sl_price=1.09, tp_price=1.12, status="CLOSED", strategy_name="trend_following",
                opened_at=STAMP, closed_at=STAMP, profit=50.0)
        _insert(conn, "trade_executions", id=5, trade_id="t1", signal_id="s1", action_type="OPEN_DEAL",
                symbol="EURUSD", direction="BUY", requested_volume=0.1, retcode=10009, status="FILLED")
        _insert(conn, "screenshots", signal_id="s1", trade_id="t1", symbol="EURUSD",
                stage="ENTRY", timeframe="M5", file_path=r"C:\FX-Maestro\data\screenshots\entry.png")
        _insert(conn, "position_intelligence", trade_id="t1", entry_json="{}", observed_at=STAMP)
        _insert(conn, "position_management_events", id=12, trade_id="t1", observed_at=STAMP,
                state="ACTIVE", action="TIGHTEN_STOP", evidence_json="{}")
        _insert(conn, "position_management_intents", intent_id="m1", trade_id="t1", opportunity="t1-step-1",
                action="TIGHTEN_STOP", status="CONFIRMED", created_at=STAMP, updated_at=STAMP, request_json="{}")
        _insert(conn, "financial_analysis_snapshots", signal_id="s1", symbol="EURUSD", mode="DEMO",
                observed_at=STAMP, document_json='{"score":85}')
        _insert(conn, "financial_snapshot_availability", signal_id="s1", available_at=STAMP)
        _insert(conn, "financial_trade_reviews", trade_id="t1", mode="DEMO", closed_at=STAMP, review_json="{}")
        _insert(conn, "financial_outcome_availability", trade_id="t1", available_at=STAMP)
        _insert(conn, "financial_model_versions", model_id="fit-1", mode="DEMO", fitted_as_of=STAMP, report_json="{}")
        _insert(conn, "shadow_setups", mode="DEMO", setup="setup-1", symbol="EURUSD", strategy="trend_following",
                origin="signal", side=1, detected=1.0, last_tick=2.0, state="ACTIVE", anchor=1.1, atr=0.002,
                stop=1.09, target=1.12)
        _insert(conn, "financial_shadow_decisions", signal_id="s1", mode="DEMO", setup="setup-1",
                observed_at=STAMP, reason="Setup evidence")
        _insert(conn, "strategy_performance", strategy_name="trend_following", symbol="EURUSD", mode="DEMO",
                profit_factor=math.inf)
        _insert(conn, "system_logs", id=50, level="INFO", module="engine", message="Old audit record")
        conn.execute("DELETE FROM system_logs WHERE id=50")


def _export(repo):
    return DatabaseBackups(repo).export(PASSPHRASE)


def _preview(backups, exported):
    return backups.preview(exported.data, PASSPHRASE, exported.source_fingerprint)


def _restore(backups, exported, preview):
    return backups.restore(exported.data, PASSPHRASE, exported.source_fingerprint, preview)


def _tables(repo):
    with repo.connection() as conn:
        names = backup._active_tables(conn)
        return {
            name: [tuple(row) for row in conn.execute(f"SELECT * FROM {name} ORDER BY rowid")]
            for name in names
        }


def test_cross_device_roundtrip_preserves_relationships_and_repeated_imports(ledgers):
    source, target = ledgers
    _recorded_history(source)
    source.set_config("signal_settings", {"min_signal_score": 91})
    # Match the actual schema retained by upgrades from earlier releases.
    with source.connection() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS financial_replay_research_runs (
    run_id TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    report_json TEXT NOT NULL
)""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_financial_replay_recorded "
                     "ON financial_replay_research_runs(recorded_at DESC)")
        conn.execute("INSERT INTO financial_replay_research_runs VALUES ('archive', 'EURUSD', ?, '{}')", (STAMP,))

    exported = _export(source)
    backups = DatabaseBackups(target)
    preview = _preview(backups, exported)
    assert (preview.new, preview.duplicates, preview.conflicts, preview.issues) == (17, 0, 0, ())
    assert all(not rows for rows in _tables(target).values())
    steps = []
    restored = backups.restore(exported.data, PASSPHRASE, exported.source_fingerprint, preview,
                               lambda percent, message: steps.append((percent, message)))
    assert restored.safety_fingerprint != exported.source_fingerprint
    assert restored.safety_path.is_file()
    assert steps[-1][0] == 100
    assert [percent for percent, _ in steps] == sorted(percent for percent, _ in steps)
    assert _tables(source) == _tables(target)
    with target.connection() as conn:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert tuple(conn.execute("SELECT trade_id, net_pnl FROM financial_quantitative_observations").fetchone()) == ("t1", 50.0)
        assert conn.execute("SELECT seq FROM sqlite_sequence WHERE name='system_logs'").fetchone()[0] == 50

    repeated = _preview(backups, exported)
    assert (repeated.new, repeated.duplicates, repeated.conflicts) == (0, 17, 0)
    assert _restore(backups, exported, repeated).safety_path is None
    assert len(list(restored.safety_path.parent.glob("*.fxbackup"))) == 1


def test_credentials_are_filtered_without_overwriting_destination_secrets(ledgers):
    source, target = ledgers
    running_secret = "unstructured-runtime-secret"
    value = {"limits": {"leverage": 10, "AWSAccessKeyId": "aws-access-id", "password": "nested-pass"},
             "standalone": running_secret}
    source.set_config("preferences", value)
    source.set_config("MT5_PASSWORD", "direct-secret")
    source.set_config("telegram_bot_token", "telegram-secret")
    with source.connection() as conn:
        _insert(conn, "system_logs", id=1, level="INFO", module="engine",
                message=f"Known={running_secret}, was telegram-secret before Authorization: Bearer unknown-bearer-value",
                details_json=json.dumps({"endpoint": "https://alice:remote-secret@example.com/api?api_key=query-secret",
                                         "apiToken": "json-token", "ok": True}))
    exported = DatabaseBackups(source, (running_secret,)).export(PASSPHRASE)
    plaintext = open_backup(exported.data, PASSPHRASE, exported.source_fingerprint)
    for secret in ("telegram-secret", "direct-secret", "query-secret", "nested-pass", running_secret,
                   "json-token", "unknown-bearer-value", "remote-secret", "aws-access-id"):
        assert secret.encode() not in plaintext
    target.set_config("MT5_PASSWORD", "local-only")
    backups = DatabaseBackups(target)
    preview = _preview(backups, exported)
    _restore(backups, exported, preview)
    assert target.get_config("preferences") == {"limits": {"leverage": 10}, "standalone": "[REDACTED]"}
    assert target.get_config("MT5_PASSWORD") == "local-only"
    assert target.get_config("telegram_bot_token") is None
    with source.connection() as conn:
        assert running_secret in conn.execute("SELECT message FROM system_logs").fetchone()[0]


def test_identical_business_keys_are_skipped_and_conflicts_never_overwrite(ledgers):
    source, target = ledgers
    bar = dict(symbol="EURUSD", timeframe="M5", timestamp=STAMP, open=1.0, high=1.1, low=0.9, close=1.0)
    with source.connection() as conn:
        _insert(conn, "market_data", id=4, **bar)
        _insert(conn, "market_data", id=5, **{**bar, "symbol": "XAUUSD"})
    with target.connection() as conn:
        _insert(conn, "market_data", id=10, **bar)
        _insert(conn, "market_data", id=11, **{**bar, "symbol": "XAUUSD", "close": 1.05})
    source.set_config("new-setting", True)
    exported = _export(source)
    backups = DatabaseBackups(target)
    existing = _tables(target)
    preview = _preview(backups, exported)
    assert (preview.new, preview.duplicates, preview.conflicts) == (1, 1, 1)
    with pytest.raises(BackupError, match="resolve"):
        _restore(backups, exported, preview)
    assert _tables(target) == existing
    assert not (target.db_path.parent / "backups").exists()


@pytest.mark.parametrize("key", ["primary", "broker-ticket", "partial-unique"])
def test_trade_and_pending_intent_identifiers_block_conflicts(ledgers, key):
    source, target = ledgers
    _recorded_history(source)
    _recorded_history(target)
    with target.connection() as conn:
        if key == "primary":
            conn.execute("UPDATE trades SET profit=99 WHERE trade_id='t1'")
        elif key == "broker-ticket":
            # Remove this fixture's references before replacing its trade ID.
            conn.execute("PRAGMA defer_foreign_keys = ON")
            conn.execute("DELETE FROM financial_outcome_availability")
            for table in ("position_management_events", "position_management_intents", "position_intelligence",
                          "financial_trade_reviews", "screenshots", "trade_executions"):
                conn.execute(f"DELETE FROM {table}")
            conn.execute("UPDATE trades SET trade_id='other-trade'")
    if key == "partial-unique":
        for repo, intent in ((source, "a"), (target, "b")):
            with repo.connection() as conn:
                _insert(conn, "entry_intents", mode="DEMO", opportunity=intent,
                        trade_id=f"reserved-{intent}", signal_id="s1", request_json="{}", state="UNCERTAIN")
    preview = _preview(DatabaseBackups(target), _export(source))
    assert preview.conflicts == 1
    assert next(row for row in preview.tables if row.conflicts).table == (
        "entry_intents" if key == "partial-unique" else "trades"
    )


def test_revalidates_concurrent_destination_changes(ledgers):
    source, target = ledgers
    source.set_config("limits", {"value": 1})
    exported = _export(source)
    backups = DatabaseBackups(target)
    preview = _preview(backups, exported)
    # Model a separate process updating the destination after preview.
    TradingRepository(target.db_path).set_config("limits", {"value": 2})
    with pytest.raises(BackupError, match="changed after validation"):
        _restore(backups, exported, preview)
    assert target.get_config("limits") == {"value": 2}
    assert not (target.db_path.parent / "backups").exists()


def test_failed_import_rolls_back_and_safety_backup_is_restorable(ledgers, tmp_path):
    source, target = ledgers
    _recorded_history(source)
    target.set_config("keep", {"local": True})
    exported = _export(source)
    backups = DatabaseBackups(target)
    before = _tables(target)
    preview = _preview(backups, exported)

    def fail_before_commit(percent, _message):
        if percent == 95:
            raise sqlite3.OperationalError("simulated failure after writes")

    with pytest.raises(RestoreFailed) as failure:
        backups.restore(exported.data, PASSPHRASE, exported.source_fingerprint, preview, fail_before_commit)
    assert _tables(target) == before
    safety = failure.value.safety_path
    assert safety.exists()

    recovery = TradingRepository(tmp_path / "recovery" / "database.db")
    recovery_backups = DatabaseBackups(recovery)
    safety_file = backup.BackupFile(safety.read_bytes(), failure.value.safety_fingerprint)
    _restore(recovery_backups, safety_file, _preview(recovery_backups, safety_file))
    assert _tables(recovery) == before
    _restore(backups, exported, preview)
    assert target.get_config("keep") == {"local": True}
    assert target.get_trades()[0]["trade_id"] == "t1"


def test_safety_write_failure_prevents_import(ledgers, monkeypatch):
    source, target = ledgers
    source.set_config("setting", 1)
    backups = DatabaseBackups(target)
    exported = _export(source)
    preview = _preview(backups, exported)

    def fail_write(_path, _data):
        raise OSError("disk full")

    monkeypatch.setattr(backup, "write_atomic", fail_write)
    with pytest.raises(OSError, match="disk full"):
        _restore(backups, exported, preview)
    assert target.get_config("setting") is None


def test_detects_tampering_wrong_passphrases_and_fabricated_signers(ledgers):
    source, target = ledgers
    exported = _export(source)
    backups = DatabaseBackups(target)
    for offset in (backup_crypto.HEADER_SIZE - 1, backup_crypto.HEADER_SIZE + 1, len(exported.data) - 1):
        modified = bytearray(exported.data)
        modified[offset] ^= 1
        with pytest.raises(BackupError, match="signature is invalid"):
            backups.preview(bytes(modified), PASSPHRASE, exported.source_fingerprint)
    with pytest.raises(BackupError, match="authentication failed"):
        backups.preview(exported.data, "a different long passphrase", exported.source_fingerprint)
    with pytest.raises(BackupError, match="valid FX-Maestro backup"):
        backups.preview(b"SQLite format 3\0", PASSPHRASE, exported.source_fingerprint)
    plaintext = open_backup(exported.data, PASSPHRASE, exported.source_fingerprint)
    attacker = Ed25519PrivateKey.generate()
    fabricated = seal(plaintext, PASSPHRASE, attacker)
    with pytest.raises(BackupError, match="differs from the trusted"):
        backups.preview(fabricated, PASSPHRASE, exported.source_fingerprint)
    assert not target.db_path.with_suffix(".db.backup.key").exists()


@pytest.mark.parametrize("change, expected", [
    ("version", "schema compatible"),
    ("manifest", "missing or unsupported"),
    ("fingerprint", "schema fingerprint"),
    ("format", "format version"),
])
def test_reports_compatibility_issues(ledgers, change, expected):
    source, target = ledgers
    exported = _export(source)
    payload = json.loads(open_backup(exported.data, PASSPHRASE, exported.source_fingerprint))
    if change == "format":
        wrong = bytearray(exported.data)
        wrong[len(backup_crypto.MAGIC)] += 1
        file = bytes(wrong)
    else:
        if change == "version":
            payload["schema_version"] = SCHEMA_VERSION + 1
        elif change == "manifest":
            del payload["tables"]["trades"]
        else:
            payload["schema_digest"] = "different-schema-digest"
        file = seal(json.dumps(payload).encode(), PASSPHRASE, signing_key(source.db_path))
    summary = DatabaseBackups(target).preview(file, PASSPHRASE, exported.source_fingerprint)
    assert expected in summary.issues[0]
    assert summary.new == 0


@pytest.mark.parametrize("change, expected", [
    ("orphan", "foreign-key"),
    ("repeated_pk", "duplicate or invalid records"),
    ("type_coercion", "Invalid value type"),
    ("duplicate_manifest_key", "invalid database document"),
    ("credential", "credential data"),
])
def test_rejects_signed_but_invalid_payload(ledgers, change, expected):
    source, target = ledgers
    _recorded_history(source)
    exported = _export(source)
    payload = json.loads(open_backup(exported.data, PASSPHRASE, exported.source_fingerprint))
    trades = payload["tables"]["trades"]
    if change == "orphan":
        trades[0][1] = "missing-signal"
    elif change == "repeated_pk":
        trades.append(trades[0])
    elif change == "type_coercion":
        trades[0][2] = "100"
    elif change == "credential":
        payload["tables"]["bot_configuration"].append(["MT5_PASSWORD", '"secret"', STAMP, "dashboard"])
    encoded = json.dumps(payload) if change != "duplicate_manifest_key" else '{"tables":{},"tables":{}}'
    file = seal(encoded.encode(), PASSPHRASE, signing_key(source.db_path))
    with pytest.raises(BackupError, match=expected):
        DatabaseBackups(target).preview(file, PASSPHRASE, exported.source_fingerprint)
    assert all(not rows for rows in _tables(target).values())


def test_refuses_destination_schema_drift_and_missing_migrations(ledgers):
    source, target = ledgers
    exported = _export(source)
    with target.connection() as conn:
        conn.execute("DROP INDEX idx_trades_status_mode")
    assert "idx_trades_status_mode" in _preview(DatabaseBackups(target), exported).issues[0]
    with source.connection() as conn:
        conn.execute("DELETE FROM schema_migrations WHERE version=?", (SCHEMA_VERSION,))
    with pytest.raises(BackupError, match="migrations are incompatible"):
        _export(source)


def test_fresh_signing_identity_stable_and_passphrase_encryption_randomized(ledgers):
    source, _ = ledgers
    first = _export(source)
    second = _export(source)
    assert first.source_fingerprint == second.source_fingerprint
    assert first.data != second.data
    assert fingerprint(signing_key(source.db_path).public_key().public_bytes_raw()) == first.source_fingerprint
    with pytest.raises(BackupError, match="at least 16"):
        DatabaseBackups(source).export("short")


def test_dashboard_can_validate_and_restore_an_uploaded_backup(ledgers, monkeypatch):
    from io import BytesIO

    import streamlit as st
    from streamlit.testing.v1 import AppTest

    source, target = ledgers
    source.set_config("stored-setting", {"enabled": True})
    exported = _export(source)
    file_uploader = st.file_uploader

    def upload(*args, **kwargs):
        file_uploader(*args, **kwargs)
        return BytesIO(exported.data)

    monkeypatch.setattr(st, "file_uploader", upload)
    app = AppTest.from_string(f"""
from pathlib import Path
from types import SimpleNamespace
import streamlit as st
from fx_trading_platform.config.settings import AppSettings
from fx_trading_platform.dashboard.backup_settings import render_backup_settings
from fx_trading_platform.database.repository import TradingRepository

repository = TradingRepository(Path({str(target.db_path)!r}))
render_backup_settings(st, SimpleNamespace(repository=repository, settings=AppSettings(_env_file=None)))
""", default_timeout=20).run()
    assert not app.exception
    app.text_input(key="backup_restore_fingerprint").set_value(exported.source_fingerprint)
    app.text_input(key="backup_restore_passphrase").set_value(PASSPHRASE)
    next(button for button in app.button if button.label == "Validate backup").click().run()
    assert not app.exception
    assert app.table[0].value.iloc[0]["New records"] == 1
    assert target.get_config("stored-setting") is None
    next(button for button in app.button if button.label == "Restore validated backup").click().run()
    assert not app.exception
    assert "Added 1 records" in app.success[0].value
    assert app.text_input(key="backup_restore_passphrase").value == ""
    assert target.get_config("stored-setting") == {"enabled": True}
