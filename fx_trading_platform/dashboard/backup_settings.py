"""Settings controls for encrypted database migration."""

from __future__ import annotations

import sqlite3
from typing import Any

from fx_trading_platform.dashboard.presentation import label, text
from fx_trading_platform.application.orchestrator import TradingOrchestrator
from fx_trading_platform.database.backup import DatabaseBackups, RestoreFailed
from fx_trading_platform.database.backup_crypto import BackupError, MAX_FILE_MB


def render_backup_settings(st: Any, orch: TradingOrchestrator) -> None:
    settings = orch.settings
    configured = (settings.mt5.password, settings.notifications.telegram_bot_token, settings.stream_token)
    backups = DatabaseBackups(orch.repository, tuple(secret.get_secret_value() for secret in configured if secret))
    state = st.session_state
    if state.pop("backup_clear_password", False):
        state.pop("backup_restore_passphrase", None)

    st.subheader("Export database")
    st.caption("Download one encrypted file containing the trading database. Credentials are excluded.")
    with st.form("backup_export", clear_on_submit=True):
        export_passphrase = st.text_input("New backup passphrase", type="password", help="Use at least 16 characters.")
        confirmation = st.text_input("Confirm backup passphrase", type="password")
        export = st.form_submit_button("Create backup")
    if export:
        state.pop("backup_export_file", None)
        if export_passphrase != confirmation:
            st.error("The backup passphrases differ.")
        else:
            bar = st.progress(0, text="Preparing backup")
            try:
                state.backup_export_file = backups.export(export_passphrase, bar.progress)
            except BackupError as exc:
                bar.empty()
                st.error(text(str(exc)))
            except (OSError, sqlite3.Error):
                bar.empty()
                st.error("Export failed. Check that the database and backup signing key are accessible.")
    if exported := state.get("backup_export_file"):
        st.success("Encrypted backup ready.")
        st.download_button(
            "Download backup", data=exported.data, file_name="fx-maestro.fxbackup",
            mime="application/octet-stream", on_click="ignore",
        )
        st.caption("Save the source fingerprint separately. Enter it on the destination to verify the file.")
        st.code(exported.source_fingerprint, language=None)

    st.subheader("Restore database")
    st.caption("Validate the file before restoring. Matching records are skipped and conflicts block the import.")
    st.caption("The safety backup uses the entered passphrase. Its signing fingerprint comes from this installation.")

    def clear_preview() -> None:
        state.pop("backup_restore_preview", None)
        state.pop("backup_restore_result", None)

    uploaded = st.file_uploader(
        "FX-Maestro backup file", type=["fxbackup"], max_upload_size=MAX_FILE_MB,
        key="backup_restore_upload", on_change=clear_preview,
    )
    source_fingerprint = st.text_input(
        "Source fingerprint", key="backup_restore_fingerprint", on_change=clear_preview,
        help="Enter the fingerprint saved from Settings on the exporting installation.",
    )
    passphrase = st.text_input(
        "Backup passphrase", type="password", key="backup_restore_passphrase", on_change=clear_preview,
    )
    if st.button("Validate backup", disabled=uploaded is None):
        clear_preview()
        bar = st.progress(0, text="Preparing validation")
        try:
            state.backup_restore_preview = backups.preview(
                uploaded.getvalue(), passphrase, source_fingerprint, bar.progress,
            )
        except BackupError as exc:
            bar.empty()
            st.error(text(str(exc)))
        except (OSError, sqlite3.Error):
            bar.empty()
            st.error("Validation failed while reading the database.")

    preview = state.get("backup_restore_preview")
    if preview is not None:
        st.markdown("**Pre-import validation**")
        st.table([{"New records": preview.new, "Identical records": preview.duplicates,
                   "Conflicts": preview.conflicts, "Compatibility or integrity issues": len(preview.issues)}])
        for issue in preview.issues:
            st.error(text(issue))
        if preview.conflicts:
            st.error("Restore blocked by conflicting records. Use an empty destination or resolve conflicts first.")
        if preview.tables:
            with st.expander("Records by table"):
                st.table([{"Table": label(table.table), "New": table.new, "Identical": table.duplicates,
                           "Conflicts": table.conflicts} for table in preview.tables])
        if st.button("Restore validated backup", type="primary", disabled=bool(preview.issues or preview.conflicts)):
            bar = st.progress(0, text="Preparing restore")
            try:
                result = backups.restore(uploaded.getvalue(), passphrase, source_fingerprint, preview, bar.progress)
            except RestoreFailed as exc:
                bar.empty()
                state.backup_restore_result = (False, str(exc), exc.safety_path, exc.safety_fingerprint)
            except BackupError as exc:
                bar.empty()
                st.error(text(str(exc)))
            except (OSError, sqlite3.Error):
                bar.empty()
                st.error("Restore stopped before commit. Check access to the database and safety backup folder.")
            else:
                summary = result.summary
                message = (f"Restore complete. Added {summary.new:,} records and skipped "
                           f"{summary.duplicates:,} identical records.")
                state.backup_restore_result = (True, message, result.safety_path, result.safety_fingerprint)
                state.pop("backup_restore_preview", None)
                if any(table.table == "bot_configuration" and table.new for table in summary.tables):
                    state.backup_reload_settings = True
                state.backup_clear_password = True
                st.rerun()

    if result := state.get("backup_restore_result"):
        success, message, safety_path, safety_fingerprint = result
        (st.success if success else st.error)(text(message))
        if safety_path is not None:
            st.caption("Safety backup saved on this computer")
            st.code(str(safety_path), language=None)
            st.caption("Safety backup source fingerprint")
            st.code(safety_fingerprint, language=None)
