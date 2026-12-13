"""Desktop notification service for NetDoctor.

Uses PySide6's native QSystemTrayIcon.showMessage(). Never requires network,
user accounts, or unmaintained third-party toast wrappers.
"""

from __future__ import annotations

from PySide6.QtWidgets import QSystemTrayIcon


class NotificationService:
    def __init__(self, tray_icon: QSystemTrayIcon | None = None):
        self._tray = tray_icon
        self._enabled = True

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled

    def notify(self, title: str, message: str, duration: int = 5) -> None:
        if not self._enabled or self._tray is None:
            return
        try:
            self._tray.showMessage(
                title,
                message,
                QSystemTrayIcon.Information,
                max(1000, int(duration * 1000)),
            )
        except Exception:
            pass
