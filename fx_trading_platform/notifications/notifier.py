"""Notification dispatcher supporting desktop alerts and optional Telegram."""

from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass
from typing import Callable

import requests

from fx_trading_platform.config.settings import NotificationSettings

logger = logging.getLogger("fx_trading_platform.notifications")


@dataclass(frozen=True)
class NotificationMessage:
    title: str
    body: str
    severity: str = "INFO"


class NotificationService:
    """Dispatches non-blocking notifications; never crashes core trading loops."""

    def __init__(
        self,
        settings: NotificationSettings,
        telegram_sender: Callable[[str, str, str], bool] | None = None,
    ) -> None:
        self.settings = settings
        self.desktop_toasts_in_dashboard = False
        self._telegram_sender = telegram_sender or self._send_telegram_http
        self.history: list[NotificationMessage] = []
        self.dispatch = None

    def notify(self, title: str, body: str, severity: str = "INFO") -> None:
        msg = NotificationMessage(title=title, body=body, severity=severity)
        self.history.append(msg)
        if len(self.history) > 200:
            self.history = self.history[-200:]

        logger.info("[%s] %s: %s", severity, title, body)

        if self.dispatch and severity == "INFO":
            self.dispatch(self._deliver, title, body, severity)
        else:
            self._deliver(title, body, severity)

    def _deliver(self, title, body, severity):
        if self.settings.desktop_enabled and not self.desktop_toasts_in_dashboard:
            self._send_desktop_toast(title, body)

        if self.settings.telegram_enabled:
            token = self.settings.telegram_bot_token.get_secret_value() if self.settings.telegram_bot_token else ""
            chat_id = self.settings.telegram_chat_id or ""
            if token and chat_id:
                try:
                    self._telegram_sender(token, chat_id, f"[{severity}] {title}\n{body}")
                except Exception as exc:
                    logger.warning("Telegram notification failed: %s", exc)

    def _send_desktop_toast(self, title: str, body: str) -> None:
        """Best-effort Windows balloon notification without extra dependencies."""
        try:
            safe_title = title.replace("'", "''")[:64]
            safe_body = body.replace("'", "''")[:200]
            ps_script = (
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$n = New-Object System.Windows.Forms.NotifyIcon; "
                "$n.Icon = [System.Drawing.SystemIcons]::Information; "
                "$n.Visible = $true; "
                f"$n.ShowBalloonTip(3000, '{safe_title}', '{safe_body}', [System.Windows.Forms.ToolTipIcon]::Info); "
                "$n.Dispose()"
            )
            subprocess.Popen(
                ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            # Desktop toast is purely optional
            pass

    @staticmethod
    def _send_telegram_http(token: str, chat_id: str, text: str) -> bool:
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        resp = requests.post(url, json={"chat_id": chat_id, "text": text}, timeout=5)
        return resp.status_code == 200
