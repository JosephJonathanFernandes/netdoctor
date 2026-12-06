"""Main window for NetDoctor: sidebar navigation, pages, tray, notifications."""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QLocale, QSize, Qt, QTimer, QTranslator
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from app.config import APP_NAME, APP_VERSION
from app.database.repository import SpeedTestRepository
from app.services.backup import BackupService
from app.services.notifications import NotificationService
from app.services.report_export import ReportService
from app.services.scheduler import SchedulerService
from app.services.speed_test import SpeedTestResult, SpeedTestService
from app.services.updater import UpdaterService
from app.ui.dashboard import DashboardPage
from app.ui.diagnostics_page import DiagnosticsPage
from app.ui.history_page import HistoryPage
from app.ui.monitor_page import MonitorPage
from app.ui.settings_page import SettingsPage
from app.ui.speed_test_page import SpeedTestPage
from app.ui.theme import apply_theme, palette_dict
from app.ui.widgets import make_vector_icon, make_vector_pixmap
from app.utils.logging import configure_logging, get_logger
from app.utils.settings import Settings

logger = get_logger(__name__)


class MainWindow(QMainWindow):
    """Main application window.

    Coordinates the sidebar navigation, stacked pages, system tray, desktop
    notifications, and background workers. Owns the shared services (settings,
    repository, speed-test service) and ensures clean shutdown.
    """

    def __init__(self):
        super().__init__()
        configure_logging()
        logger.info("NetDoctor %s starting", APP_VERSION)

        self.setWindowTitle(self.tr("NetDoctor — Internet Speed Test & Network Health"))
        self.setMinimumSize(1050, 720)
        self.resize(1300, 850)

        # Core services
        self._settings = Settings()
        self._repo = SpeedTestRepository()
        self._service = SpeedTestService()
        self._report_service = ReportService(self._repo)
        self._backup_service = BackupService()
        self._scheduler_service: SchedulerService | None = None
        self._updater_service: UpdaterService | None = None

        # UI state
        self._dark = self._settings.theme == "dark"
        self._pages = {}
        self._tray = None
        self._closing = False
        self._notification_service = None

        # Translator
        self._translator = QTranslator()
        self.apply_language(self._settings.model.appearance.language)

        self._build_ui()
        self._build_tray()

        apply_theme(QApplication.instance(), dark=self._dark, high_contrast=self._settings.high_contrast)
        self.apply_theme_to_pages(self._dark, self._settings.high_contrast)
        self.setWindowIcon(self._create_app_icon())
        self.statusBar().showMessage(self.tr("Ready"))
        logger.info("Main window initialized")

    # ------------------------------------------------------------------ #
    # UI construction
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Sidebar
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(216)
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(12, 16, 12, 14)
        sidebar_layout.setSpacing(4)

        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(6, 2, 6, 10)
        brand_row.setSpacing(10)
        brand_icon = QLabel()
        brand_icon.setFixedSize(26, 26)
        brand_icon.setAlignment(Qt.AlignCenter)
        brand_icon.setStyleSheet("background-color: #3b82f6; border-radius: 6px;")
        brand_icon.setPixmap(make_vector_pixmap("network", "#ffffff", size=16))
        app_label = QLabel(APP_NAME)
        app_label.setStyleSheet("font-size: 16px; font-weight: 700; letter-spacing: -0.2px;")
        brand_row.addWidget(brand_icon)
        brand_row.addWidget(app_label)
        brand_row.addStretch()
        sidebar_layout.addLayout(brand_row)

        sep = QFrame()
        sep.setObjectName("separator")
        sep.setFrameShape(QFrame.HLine)
        sidebar_layout.addWidget(sep)
        sidebar_layout.addSpacing(8)

        self._nav_buttons = []
        self._nav_icon_keys = {
            "dashboard": "dashboard",
            "speed_test": "speed",
            "monitor": "monitor",
            "history": "history",
            "diagnostics": "diagnostics",
            "settings": "settings",
        }
        nav_items = [
            ("dashboard", self.tr("Dashboard")),
            ("speed_test", self.tr("Speed Test")),
            ("monitor", self.tr("Network Monitor")),
            ("history", self.tr("Test History")),
            ("diagnostics", self.tr("Diagnostics")),
            ("settings", self.tr("Settings")),
        ]
        nav_handlers = {
            "dashboard": self._show_dashboard,
            "speed_test": self._show_speed_test,
            "monitor": self._show_monitor,
            "history": self._show_history,
            "diagnostics": self._show_diagnostics,
            "settings": self._show_settings,
        }
        for key, label in nav_items:
            btn = QPushButton(label)
            btn.setObjectName("sidebar")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setAccessibleName(label)
            btn.setAccessibleDescription(f"Navigate to {label} page")
            btn.setIconSize(QSize(16, 16))
            btn.clicked.connect(nav_handlers[key])
            sidebar_layout.addWidget(btn)
            self._nav_buttons.append((key, btn))

        self._refresh_sidebar_icons(self._dark, self._settings.high_contrast)

        sidebar_layout.addStretch()
        ver = QLabel(f"Version {APP_VERSION}")
        ver.setObjectName("caption")
        ver.setContentsMargins(8, 4, 8, 2)
        sidebar_layout.addWidget(ver)

        # Pages
        self._stack = QStackedWidget()
        self._pages["dashboard"] = DashboardPage()
        self._pages["speed_test"] = SpeedTestPage(service=self._service)
        self._pages["monitor"] = MonitorPage(
            interval_seconds=self._settings.monitoring_interval
        )
        self._pages["history"] = HistoryPage()
        self._pages["diagnostics"] = DiagnosticsPage()
        self._pages["settings"] = SettingsPage(settings=self._settings)

        for page in self._pages.values():
            self._stack.addWidget(page)

        # Cross-page wiring
        dashboard: DashboardPage = self._pages["dashboard"]
        dashboard.set_run_handler(self.start_speed_test)

        settings: SettingsPage = self._pages["settings"]
        settings.set_main_window(self)

        speed_page: SpeedTestPage = self._pages["speed_test"]
        speed_page.test_completed.connect(self._on_speed_test_completed)

        # Keyboard shortcuts (accessibility)
        for text, seq, slot in [
            ("Run Speed Test", "Ctrl+R", self.start_speed_test),
            ("Run Diagnostics", "Ctrl+D", self._show_diagnostics),
            ("Show History", "Ctrl+H", self._show_history),
            ("Show Dashboard", "Ctrl+1", self._show_dashboard),
            ("Quit", "Ctrl+Q", self._quit_app),
        ]:
            action = QAction(text, self, shortcut=QKeySequence(seq), triggered=slot)
            self.addAction(action)

        root.addWidget(sidebar)
        root.addWidget(self._stack, 1)

        self._show_dashboard()
        self._nav_buttons[0][1].setChecked(True)

    def _build_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            logger.warning("System tray not available on this system")
            return
        self._tray = QSystemTrayIcon(self._create_app_icon(), self)
        self._tray.setToolTip(APP_NAME)
        self._notification_service = NotificationService(self._tray)
        self._notification_service.set_enabled(self._settings.notifications_enabled)

        menu = QMenu()
        act_show = QAction("Show", self)
        act_show.triggered.connect(self._show_from_tray)
        act_test = QAction("Run Speed Test", self)
        act_test.triggered.connect(self._tray_speed_test)
        act_export = QAction("Export Report (HTML)", self)
        act_export.triggered.connect(self._export_report)
        act_quit = QAction("Quit", self)
        act_quit.triggered.connect(self._quit_app)
        menu.addAction(act_show)
        menu.addAction(act_test)
        menu.addSeparator()
        menu.addAction(act_export)
        menu.addSeparator()
        menu.addAction(act_quit)
        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._on_tray_activated)
        self._tray.show()
        logger.info("System tray initialized")

        # Start background scheduler if enabled
        self._start_scheduler_if_enabled()

        # Check for updates on startup (non-blocking)
        self._check_for_updates()

    # ------------------------------------------------------------------ #
    # Navigation
    # ------------------------------------------------------------------ #
    def _refresh_sidebar_icons(self, dark: bool, high_contrast: bool = False) -> None:
        colors = palette_dict(dark, high_contrast)
        active_key = next((k for k, b in self._nav_buttons if b.isChecked()), "dashboard")
        for key, btn in self._nav_buttons:
            icon_name = self._nav_icon_keys.get(key, "dashboard")
            icon_color = colors["accent"] if key == active_key else colors["text_muted"]
            btn.setIcon(make_vector_icon(icon_name, icon_color, size=16))

    def _set_active_nav(self, key: str) -> None:
        for k, btn in self._nav_buttons:
            btn.setChecked(k == key)
        self._refresh_sidebar_icons(self._dark, self._settings.high_contrast)

    def _show_dashboard(self) -> None:
        self._set_active_nav("dashboard")
        self._stack.setCurrentWidget(self._pages["dashboard"])
        self._pages["dashboard"].refresh()

    def _show_speed_test(self) -> None:
        self._set_active_nav("speed_test")
        self._stack.setCurrentWidget(self._pages["speed_test"])

    def _show_monitor(self) -> None:
        self._set_active_nav("monitor")
        self._stack.setCurrentWidget(self._pages["monitor"])

    def _show_history(self) -> None:
        self._set_active_nav("history")
        self._pages["history"].refresh()
        self._stack.setCurrentWidget(self._pages["history"])

    def _show_diagnostics(self) -> None:
        self._set_active_nav("diagnostics")
        self._stack.setCurrentWidget(self._pages["diagnostics"])

    def _show_settings(self) -> None:
        self._set_active_nav("settings")
        self._stack.setCurrentWidget(self._pages["settings"])

    # ------------------------------------------------------------------ #
    # Theme
    # ------------------------------------------------------------------ #
    def apply_theme_to_pages(self, dark: bool, high_contrast: bool = False) -> None:
        self._dark = dark
        self._refresh_sidebar_icons(dark, high_contrast)
        for page in self._pages.values():
            if hasattr(page, "apply_theme"):
                page.apply_theme(dark, high_contrast)

    def apply_language(self, locale: str) -> None:
        """Load and install QTranslator for the given locale."""
        from app.config import TRANSLATIONS_DIR
        import os

        # Remove previous translator
        QCoreApplication.instance().removeTranslator(self._translator)

        if locale == "en":
            # English is the source language; no translation needed
            return

        qm_path = os.path.join(TRANSLATIONS_DIR, f"netdoctor_{locale}.qm")
        if os.path.exists(qm_path):
            self._translator.load(qm_path)
            QCoreApplication.instance().installTranslator(self._translator)
            logger.info("Loaded translation: %s", qm_path)
        else:
            logger.warning("Translation file not found: %s", qm_path)

    # ------------------------------------------------------------------ #
    # Speed test orchestration
    # ------------------------------------------------------------------ #
    def start_speed_test(self) -> None:
        speed_page: SpeedTestPage = self._pages["speed_test"]
        if speed_page.is_running():
            QMessageBox.information(
                self, self.tr("Test already running"),
                self.tr("A speed test is already in progress. Wait for it to finish or cancel it.")
            )
            return
        self.statusBar().showMessage(self.tr("Starting speed test…"))
        speed_page.start_test()
        self._show_speed_test()

    def cancel_speed_test(self) -> None:
        speed_page: SpeedTestPage = self._pages["speed_test"]
        speed_page.cancel_test()

    def _on_speed_test_completed(self, result: SpeedTestResult) -> None:
        status = result.status
        self.statusBar().showMessage(self.tr(f"Speed test {status}."))

        try:
            self._repo.insert(result.to_dict())
        except Exception as exc:
            logger.exception("Failed to persist speed test result")
            self.statusBar().showMessage(f"Result saved with warning: {exc}")

        self._pages["dashboard"].refresh()
        self._pages["history"].refresh()

        # Threshold-based alerts
        self._check_alerts(result)

        # Desktop notification
        if self._notification_service:
            if status == "completed":
                dl = result.download_mbps
                ul = result.upload_mbps
                msg = (
                    f"Download {dl:.2f} Mbps  •  Upload {ul:.2f} Mbps"
                    if dl is not None and ul is not None
                    else "Test completed."
                )
                self._notification_service.notify("NetDoctor — Speed test complete", msg)
            elif status == "failed":
                self._notification_service.notify(
                    "NetDoctor — Speed test failed",
                    result.error_message or "Unknown error",
                )

    def _check_alerts(self, result: SpeedTestResult) -> None:
        """Emit notifications when measurements cross configured thresholds."""
        ns = self._notification_service
        if not ns:
            return
        settings = self._settings
        alerts = []
        if result.latency_ms is not None and result.latency_ms > settings.alert_latency_ms:
            alerts.append(("latency", result.latency_ms, settings.alert_latency_ms,
                           f"High latency: {result.latency_ms:.0f} ms (threshold {settings.alert_latency_ms:.0f} ms)"))
        if result.jitter_ms is not None and result.jitter_ms > settings.alert_jitter_ms:
            alerts.append(("jitter", result.jitter_ms, settings.alert_jitter_ms,
                           f"High jitter: {result.jitter_ms:.0f} ms (threshold {settings.alert_jitter_ms:.0f} ms)"))
        if result.packet_loss_percent is not None and result.packet_loss_percent > settings.alert_packet_loss_percent:
            alerts.append(("packet_loss", result.packet_loss_percent, settings.alert_packet_loss_percent,
                           f"Packet loss: {result.packet_loss_percent:.1f}% (threshold {settings.alert_packet_loss_percent:.1f}%)"))
        for _metric, _value, _threshold, message in alerts:
            logger.warning("Alert triggered: %s", message)
            ns.notify("NetDoctor alert", message)

    # ------------------------------------------------------------------ #
    # Scheduler (automatic background tests)
    # ------------------------------------------------------------------ #
    def _start_scheduler_if_enabled(self) -> None:
        # Auto-run is controlled via settings; start with default interval if
        # auto_run is enabled.
        if self._settings.speedtest_auto_run:
            self.start_scheduler()

    def start_scheduler(self, interval_minutes: float = 60.0) -> None:
        if self._scheduler_service is not None and self._scheduler_service.isRunning():
            return
        self._scheduler_service = SchedulerService(interval_minutes=interval_minutes)
        self._scheduler_service.signals.test_completed.connect(
            self._on_scheduler_test_completed
        )
        self._scheduler_service.signals.test_failed.connect(
            self._on_scheduler_test_failed
        )
        self._scheduler_service.start()
        logger.info("Automatic scheduler started (%.1f min)", interval_minutes)

    def stop_scheduler(self) -> None:
        if self._scheduler_service is not None:
            self._scheduler_service.stop()
            self._scheduler_service = None

    def _on_scheduler_test_completed(self, result: SpeedTestResult) -> None:
        try:
            self._repo.insert(result.to_dict())
        except Exception:
            logger.exception("Failed to persist scheduled test result")
        self._pages["dashboard"].refresh()
        self._pages["history"].refresh()
        self._check_alerts(result)
        if self._notification_service:
            dl = result.download_mbps
            ul = result.upload_mbps
            msg = (
                f"Auto-test: Download {dl:.2f} Mbps  •  Upload {ul:.2f} Mbps"
                if dl is not None and ul is not None
                else "Automatic speed test completed."
            )
            self._notification_service.notify("NetDoctor — Auto test complete", msg)

    def _on_scheduler_test_failed(self, message: str) -> None:
        logger.warning("Scheduled test failed: %s", message)

    # ------------------------------------------------------------------ #
    # Updater
    # ------------------------------------------------------------------ #
    def _check_for_updates(self) -> None:
        if self._updater_service is not None and self._updater_service.isRunning():
            return
        self._updater_service = UpdaterService()
        self._updater_service.signals.checked.connect(self._on_updater_checked)
        self._updater_service.signals.error.connect(self._on_updater_error)
        self._updater_service.signals.download_finished.connect(
            self._on_updater_downloaded
        )
        self._updater_service.check_for_updates()

    def _on_updater_checked(self, release) -> None:
        if release is None:
            logger.info("No updates available")
            return
        logger.info("Update available: %s", release.version)
        if self._notification_service:
            self._notification_service.notify(
                "NetDoctor — Update available",
                f"Version {release.version} is available. Current: {APP_VERSION}",
            )

    def _on_updater_error(self, message: str) -> None:
        logger.debug("Updater check skipped: %s", message)

    def _on_updater_downloaded(self, file_path: str) -> None:
        logger.info("Update downloaded to %s", file_path)
        if self._notification_service:
            self._notification_service.notify(
                "NetDoctor — Update downloaded",
                "Update ready. Restart NetDoctor to install.",
            )

    # ------------------------------------------------------------------ #
    # Backup / Restore
    # ------------------------------------------------------------------ #
    def create_backup(self) -> str:
        """Create a database backup and return its path."""
        return self._backup_service.create_backup()

    def list_backups(self) -> list[dict]:
        return self._backup_service.list_backups()

    def restore_backup(self, backup_path: str) -> None:
        self._backup_service.restore_backup(backup_path)

    # ------------------------------------------------------------------ #
    # Reports
    # ------------------------------------------------------------------ #
    def _export_report(self) -> None:
        records = self._repo.fetch_all()
        if not records:
            QMessageBox.information(self, "No data", "No speed-test records to export.")
            return
        path, _selected = QFileDialog.getSaveFileName(
            self, "Export Report", "netdoctor_report.html",
            "HTML Report (*.html);;PDF Report (*.pdf)",
        )
        if not path:
            return
        try:
            if path.lower().endswith(".pdf"):
                written = self._report_service.export_pdf(path, records)
            else:
                if not path.lower().endswith(".html"):
                    path += ".html"
                written = self._report_service.export_html(path, records)
            QMessageBox.information(
                self, "Report Exported",
                f"Exported {written} record(s) to {path}.",
            )
        except Exception as exc:
            logger.exception("Report export failed")
            QMessageBox.critical(self, "Export Failed", str(exc))

    # ------------------------------------------------------------------ #
    # Tray
    # ------------------------------------------------------------------ #
    def _show_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _tray_speed_test(self) -> None:
        self._show_from_tray()
        self.start_speed_test()

    def _on_tray_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.DoubleClick:
            self._show_from_tray()

    def _quit_app(self) -> None:
        self.close()

    def _notify_tray(self, title: str, message: str) -> None:
        if self._tray is not None:
            try:
                self._tray.showMessage(title, message, QSystemTrayIcon.Information, 5000)
            except Exception:  # noqa: S110
                logger.debug("Tray notification failed")
                pass

    # ------------------------------------------------------------------ #
    # Shutdown / window events
    # ------------------------------------------------------------------ #
    def _shutdown(self) -> None:
        self._closing = True
        logger.info("Shutting down NetDoctor")
        speed_page = self._pages.get("speed_test")
        if speed_page is not None and speed_page.is_running():
            speed_page.cancel_test()
            worker = getattr(speed_page, "_worker", None)
            if worker is not None and worker.isRunning():
                worker.wait(2000)
        monitor_page = self._pages.get("monitor")
        if monitor_page is not None and getattr(monitor_page, "_worker", None) is not None:
            monitor_page.stop_monitoring()
            worker = getattr(monitor_page, "_worker", None)
            if worker is not None and worker.isRunning():
                worker.wait(2000)
        self.stop_scheduler()
        if self._updater_service is not None and self._updater_service.isRunning():
            self._updater_service.quit()
            self._updater_service.wait(3000)

    def closeEvent(self, event) -> None:
        if self._closing:
            event.accept()
            return
        if self._settings.minimize_to_tray and self._tray is not None:
            event.ignore()
            self.hide()
            self._notify_tray("NetDoctor", "Still running in the system tray")
        else:
            self._shutdown()
            event.accept()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if (
            self.isMinimized()
            and self._settings.minimize_to_tray
            and self._tray is not None
            and not self._closing
        ):
            QTimer.singleShot(0, self.hide)

    # ------------------------------------------------------------------ #
    # Icon
    # ------------------------------------------------------------------ #
    def _create_app_icon(self) -> QIcon:
        size = 256
        pix = QPixmap(size, size)
        pix.fill(QColor(0, 0, 0, 0))
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QColor("#3b82f6"))
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(18, 18, size - 36, size - 36, 40, 40)

        painter.setBrush(Qt.NoBrush)
        arc_pen = painter.pen()
        arc_pen.setColor(QColor("#ffffff"))
        arc_pen.setWidth(10)
        painter.setPen(arc_pen)
        rect = pix.rect().adjusted(55, 55, -55, -55)
        for i in range(3):
            span = int(270 - i * 25)
            painter.drawArc(rect, 45 * 16, span * 16)
            rect = rect.adjusted(14, 14, -14, -14)

        painter.setBrush(QColor("#ffffff"))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(size // 2 - 10, size // 2 - 10, 20, 20)

        painter.end()
        return QIcon(pix)
