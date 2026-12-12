"""Settings page: scrollable, structured preferences with live persistence."""

from __future__ import annotations

import os
import platform

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.config import APP_VERSION, SUPPORTED_LOCALES, get_default_db_path
from app.ui.theme import apply_theme, make_card
from app.utils.platform_info import set_start_on_boot
from app.utils.settings import Settings


class SettingsPage(QWidget):
    def __init__(self, settings: Settings, parent=None):
        super().__init__(parent)
        self._settings = settings
        self._main_window = None
        self._dark = True
        self._syncing_ui = False

        self._build_ui()
        self._load_values()
        self._settings.add_change_listener(self._on_settings_changed)

    @staticmethod
    def _make_section_card(title: str, subtitle: str = "") -> tuple[QFrame, QVBoxLayout]:
        card = make_card()
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        hdr = QVBoxLayout()
        hdr.setSpacing(2)
        t_lbl = QLabel(title)
        t_lbl.setObjectName("h2")
        hdr.addWidget(t_lbl)
        if subtitle:
            s_lbl = QLabel(subtitle)
            s_lbl.setObjectName("caption")
            hdr.addWidget(s_lbl)
        layout.addLayout(hdr)

        sep = QFrame()
        sep.setObjectName("separator")
        sep.setFrameShape(QFrame.HLine)
        layout.addWidget(sep)
        return card, layout

    @staticmethod
    def _make_row(label_text: str, control: QWidget, extra: QWidget | None = None) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(12)
        lbl = QLabel(label_text)
        lbl.setMinimumWidth(190)
        row.addWidget(lbl)
        row.addStretch()
        row.addWidget(control)
        if extra is not None:
            row.addWidget(extra)
        return row

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 22, 24, 20)
        outer.setSpacing(14)

        # Page header
        header = QHBoxLayout()
        header_col = QVBoxLayout()
        header_col.setSpacing(2)
        title = QLabel("Settings")
        title.setObjectName("h1")
        subtitle = QLabel("Appearance, monitoring, ISP plan targets, alerts, and backups")
        subtitle.setObjectName("muted")
        header_col.addWidget(title)
        header_col.addWidget(subtitle)
        header.addLayout(header_col)
        header.addStretch()
        outer.addLayout(header)

        # Scrollable centered container
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)

        scroll_host = QWidget()
        scroll_host.setObjectName("scroll_host")
        host_layout = QVBoxLayout(scroll_host)
        host_layout.setContentsMargins(0, 0, 8, 12)

        content = QWidget()
        content.setMaximumWidth(960)
        root = QVBoxLayout(content)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(14)

        # 1. Appearance card
        app_card, al = self._make_section_card("Appearance", "Theme, contrast, and display language")
        self.theme_combo = QComboBox()
        self.theme_combo.addItems(["Dark", "Light"])
        self.theme_combo.setMinimumWidth(140)
        self.btn_apply_theme = QPushButton("Apply")
        self.btn_apply_theme.setCursor(Qt.PointingHandCursor)
        al.addLayout(self._make_row("Theme", self.theme_combo, self.btn_apply_theme))

        self.language_combo = QComboBox()
        for code, name in SUPPORTED_LOCALES.items():
            self.language_combo.addItem(name, code)
        self.language_combo.setMinimumWidth(140)
        al.addLayout(self._make_row("Language", self.language_combo))

        self.high_contrast_chk = QCheckBox("High contrast mode")
        self.high_contrast_chk.setCursor(Qt.PointingHandCursor)
        self.high_contrast_chk.setToolTip("High contrast colors for better visibility")
        al.addWidget(self.high_contrast_chk)
        root.addWidget(app_card)

        # 2. Monitoring & Alerts card
        mon_card, ml = self._make_section_card(
            "Monitoring & Alerts", "Sampling cadence, tray behavior, and notification thresholds"
        )
        self.interval_spin = QDoubleSpinBox()
        self.interval_spin.setRange(0.5, 60.0)
        self.interval_spin.setSingleStep(0.5)
        self.interval_spin.setSuffix(" s")
        self.interval_spin.setMinimumWidth(140)
        ml.addLayout(self._make_row("Sampling interval", self.interval_spin))

        self.alert_latency_spin = QDoubleSpinBox()
        self.alert_latency_spin.setRange(0, 10000)
        self.alert_latency_spin.setSuffix(" ms")
        self.alert_latency_spin.setMinimumWidth(140)
        ml.addLayout(self._make_row("Latency alert threshold", self.alert_latency_spin))

        self.alert_jitter_spin = QDoubleSpinBox()
        self.alert_jitter_spin.setRange(0, 10000)
        self.alert_jitter_spin.setSuffix(" ms")
        self.alert_jitter_spin.setMinimumWidth(140)
        ml.addLayout(self._make_row("Jitter alert threshold", self.alert_jitter_spin))

        self.alert_loss_spin = QDoubleSpinBox()
        self.alert_loss_spin.setRange(0, 100)
        self.alert_loss_spin.setSuffix(" %")
        self.alert_loss_spin.setMinimumWidth(140)
        ml.addLayout(self._make_row("Packet loss alert threshold", self.alert_loss_spin))

        self.notify_chk = QCheckBox("Enable desktop notifications")
        self.tray_chk = QCheckBox("Minimize to system tray when closing")
        self.boot_chk = QCheckBox("Start NetDoctor on Windows boot")
        ml.addWidget(self.notify_chk)
        ml.addWidget(self.tray_chk)
        ml.addWidget(self.boot_chk)
        root.addWidget(mon_card)

        # 3. Speed Test & ISP Plan card
        st_card, sl = self._make_section_card(
            "Speed Test & ISP Plan", "Expected plan targets, endpoint, and scheduled background checks"
        )
        self.isp_dl_spin = QDoubleSpinBox()
        self.isp_dl_spin.setRange(0.0, 10000.0)
        self.isp_dl_spin.setSingleStep(10.0)
        self.isp_dl_spin.setSuffix(" Mbps")
        self.isp_dl_spin.setSpecialValueText("Disabled (0 Mbps)")
        self.isp_dl_spin.setMinimumWidth(160)
        sl.addLayout(self._make_row("Expected ISP download", self.isp_dl_spin))

        self.isp_ul_spin = QDoubleSpinBox()
        self.isp_ul_spin.setRange(0.0, 10000.0)
        self.isp_ul_spin.setSingleStep(5.0)
        self.isp_ul_spin.setSuffix(" Mbps")
        self.isp_ul_spin.setSpecialValueText("Disabled (0 Mbps)")
        self.isp_ul_spin.setMinimumWidth(160)
        sl.addLayout(self._make_row("Expected ISP upload", self.isp_ul_spin))

        self.endpoint_combo = QComboBox()
        self.endpoint_combo.addItems(["speedtest.net (default)"])
        self.endpoint_combo.setEnabled(False)
        self.endpoint_combo.setMinimumWidth(200)
        sl.addLayout(self._make_row("Preferred endpoint", self.endpoint_combo))

        self.sched_interval_spin = QDoubleSpinBox()
        self.sched_interval_spin.setRange(5.0, 1440.0)
        self.sched_interval_spin.setSingleStep(5.0)
        self.sched_interval_spin.setSuffix(" min")
        self.sched_interval_spin.setMinimumWidth(140)
        sl.addLayout(self._make_row("Auto-test interval", self.sched_interval_spin))

        self.auto_run_chk = QCheckBox("Run automatic speed tests in background")
        sl.addWidget(self.auto_run_chk)
        root.addWidget(st_card)

        # 4. Data & Backups card
        data_card, dl = self._make_section_card("Data & Backups", "SQLite storage and recovery")
        self.db_path_label = QLabel(get_default_db_path())
        self.db_path_label.setObjectName("caption")
        self.db_path_label.setWordWrap(True)
        dl.addWidget(QLabel("Database location"))
        dl.addWidget(self.db_path_label)

        db_btn_row = QHBoxLayout()
        db_btn_row.setSpacing(8)
        btn_open_db = QPushButton("Open database folder")
        btn_open_db.setCursor(Qt.PointingHandCursor)
        btn_export_location = QPushButton("Open export folder")
        btn_export_location.setCursor(Qt.PointingHandCursor)
        db_btn_row.addWidget(btn_open_db)
        db_btn_row.addWidget(btn_export_location)
        db_btn_row.addStretch()
        dl.addLayout(db_btn_row)

        backup_btn_row = QHBoxLayout()
        backup_btn_row.setSpacing(8)
        btn_create_backup = QPushButton("Create backup")
        btn_create_backup.setCursor(Qt.PointingHandCursor)
        btn_list_backups = QPushButton("List backups")
        btn_list_backups.setCursor(Qt.PointingHandCursor)
        btn_restore_backup = QPushButton("Restore backup…")
        btn_restore_backup.setCursor(Qt.PointingHandCursor)
        backup_btn_row.addWidget(btn_create_backup)
        backup_btn_row.addWidget(btn_list_backups)
        backup_btn_row.addWidget(btn_restore_backup)
        backup_btn_row.addStretch()
        dl.addLayout(backup_btn_row)

        self.backup_status = QLabel("")
        self.backup_status.setObjectName("caption")
        dl.addWidget(self.backup_status)

        self.app_info_label = QLabel(
            f"NetDoctor {APP_VERSION}  •  Python {platform.python_version()}  •  "
            f"{platform.system()} {platform.release()}"
        )
        self.app_info_label.setObjectName("caption")
        dl.addWidget(self.app_info_label)
        root.addWidget(data_card)

        root.addStretch()

        host_layout.addWidget(content)
        host_layout.addStretch()
        scroll.setWidget(scroll_host)
        outer.addWidget(scroll, 1)

        # Wire all signals cleanly
        self.btn_apply_theme.clicked.connect(self._apply_theme)
        btn_open_db.clicked.connect(self._open_db_folder)
        btn_export_location.clicked.connect(self._open_export_location)
        btn_create_backup.clicked.connect(self._create_backup)
        btn_list_backups.clicked.connect(self._list_backups)
        btn_restore_backup.clicked.connect(self._restore_backup)
        self.auto_run_chk.toggled.connect(self._on_auto_run_toggled)
        self.sched_interval_spin.valueChanged.connect(self._on_sched_interval_changed)
        self.language_combo.currentIndexChanged.connect(self._on_language_changed)
        self.high_contrast_chk.toggled.connect(lambda _: self._apply_theme())
        self.boot_chk.toggled.connect(self._on_boot_toggled)

        # Live settings persistence
        self.interval_spin.valueChanged.connect(self._on_interval_changed)
        self.notify_chk.toggled.connect(self._on_notify_toggled)
        self.tray_chk.toggled.connect(self._on_tray_toggled)
        self.alert_latency_spin.valueChanged.connect(self._on_alert_latency_changed)
        self.alert_jitter_spin.valueChanged.connect(self._on_alert_jitter_changed)
        self.alert_loss_spin.valueChanged.connect(self._on_alert_loss_changed)
        self.isp_dl_spin.valueChanged.connect(self._on_isp_dl_changed)
        self.isp_ul_spin.valueChanged.connect(self._on_isp_ul_changed)

    def set_main_window(self, main_window) -> None:
        self._main_window = main_window

    def _apply_model_to_widgets(self, model) -> None:
        self._syncing_ui = True
        try:
            self.theme_combo.setCurrentIndex(0 if model.appearance.theme == "dark" else 1)
            self.interval_spin.setValue(model.monitoring.interval_seconds)
            self.notify_chk.setChecked(model.monitoring.notifications_enabled)
            self.tray_chk.setChecked(model.monitoring.minimize_to_tray)
            self.boot_chk.setChecked(model.monitoring.start_on_boot)
            self.alert_latency_spin.setValue(model.alerts.latency_ms)
            self.alert_jitter_spin.setValue(model.alerts.jitter_ms)
            self.alert_loss_spin.setValue(model.alerts.packet_loss_percent)
            self.auto_run_chk.setChecked(model.speedtest.auto_run)
            self.isp_dl_spin.setValue(model.speedtest.isp_plan_download_mbps)
            self.isp_ul_spin.setValue(model.speedtest.isp_plan_upload_mbps)
            lang_code = model.appearance.language
            for i in range(self.language_combo.count()):
                if self.language_combo.itemData(i) == lang_code:
                    self.language_combo.setCurrentIndex(i)
                    break
            self.high_contrast_chk.setChecked(model.appearance.high_contrast)
        finally:
            self._syncing_ui = False

    def _load_values(self) -> None:
        m = self._settings.model
        self._apply_model_to_widgets(m)
        self._syncing_ui = True
        try:
            self.sched_interval_spin.setValue(60.0)
            try:
                from app.utils.platform_info import is_start_on_boot_enabled
                registry_state = is_start_on_boot_enabled()
                if registry_state != m.monitoring.start_on_boot:
                    self.boot_chk.setChecked(registry_state)
                    m.monitoring.start_on_boot = registry_state
                    self._settings.sync()
            except Exception:
                pass
        finally:
            self._syncing_ui = False

    def _on_settings_changed(self, model) -> None:
        """Refresh UI when settings change from elsewhere."""
        if not self._syncing_ui:
            self._apply_model_to_widgets(model)

    def _on_interval_changed(self, val: float) -> None:
        if not self._syncing_ui:
            self._settings.monitoring_interval = val

    def _on_notify_toggled(self, checked: bool) -> None:
        if not self._syncing_ui:
            self._settings.notifications_enabled = checked

    def _on_tray_toggled(self, checked: bool) -> None:
        if not self._syncing_ui:
            self._settings.minimize_to_tray = checked

    def _on_alert_latency_changed(self, val: float) -> None:
        if not self._syncing_ui:
            self._settings.alert_latency_ms = val

    def _on_alert_jitter_changed(self, val: float) -> None:
        if not self._syncing_ui:
            self._settings.alert_jitter_ms = val

    def _on_alert_loss_changed(self, val: float) -> None:
        if not self._syncing_ui:
            self._settings.alert_packet_loss_percent = val

    def _on_isp_dl_changed(self, val: float) -> None:
        if not self._syncing_ui:
            self._settings.isp_plan_download_mbps = val
            if self._main_window is not None and "dashboard" in self._main_window._pages:
                self._main_window._pages["dashboard"].refresh()

    def _on_isp_ul_changed(self, val: float) -> None:
        if not self._syncing_ui:
            self._settings.isp_plan_upload_mbps = val
            if self._main_window is not None and "dashboard" in self._main_window._pages:
                self._main_window._pages["dashboard"].refresh()

    def _apply_theme(self) -> None:
        if self._syncing_ui:
            return
        dark = self.theme_combo.currentIndex() == 0
        high_contrast = self.high_contrast_chk.isChecked()
        self._dark = dark
        apply_theme(QApplication.instance(), dark=dark, high_contrast=high_contrast)
        self._settings.theme = "dark" if dark else "light"
        self._settings.high_contrast = high_contrast
        self._settings.sync()
        if self._main_window is not None:
            self._main_window.apply_theme_to_pages(dark, high_contrast)

    def apply_theme(self, dark: bool, high_contrast: bool = False) -> None:
        self._dark = dark

    def _open_db_folder(self) -> None:
        folder = os.path.dirname(get_default_db_path())
        self._open_folder(folder)

    def _open_export_location(self) -> None:
        folder = self._settings.db_export_dir or os.path.dirname(get_default_db_path())
        self._open_folder(folder)

    def _create_backup(self) -> None:
        try:
            path = self._main_window.create_backup()
            self.backup_status.setText(f"Backup created: {os.path.basename(path)}")
        except Exception as exc:
            QMessageBox.critical(self, "Backup failed", str(exc))

    def _list_backups(self) -> None:
        try:
            backups = self._main_window.list_backups()
        except Exception as exc:
            QMessageBox.critical(self, "Backup list failed", str(exc))
            return
        if not backups:
            QMessageBox.information(self, "Backups", "No backups found.")
            return
        names = "\n".join(f"{b['name']}  ({b['size_bytes']} bytes)" for b in backups[:10])
        QMessageBox.information(self, "Backups", f"Recent backups:\n{names}")

    def _restore_backup(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select backup to restore",
            "",
            "Backup files (*.db);;All files (*)",
        )
        if not path:
            return
        reply = QMessageBox.question(
            self,
            "Confirm restore",
            "This will replace the current database with the backup. "
            "A pre-restore backup will be created automatically. Continue?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            try:
                self._main_window.restore_backup(path)
                QMessageBox.information(
                    self,
                    "Restore complete",
                    "Database restored. Please restart NetDoctor to apply.",
                )
            except Exception as exc:
                QMessageBox.critical(self, "Restore failed", str(exc))

    def _on_auto_run_toggled(self, checked: bool) -> None:
        if self._syncing_ui or self._main_window is None:
            return
        self._settings.speedtest_auto_run = checked
        if checked:
            self._main_window.start_scheduler(self.sched_interval_spin.value())
        else:
            self._main_window.stop_scheduler()

    def _on_sched_interval_changed(self, value: float) -> None:
        if self._syncing_ui or self._main_window is None:
            return
        self._settings.speedtest_auto_run = self.auto_run_chk.isChecked()
        if self.auto_run_chk.isChecked():
            self._main_window.start_scheduler(value)

    def _on_language_changed(self, index: int) -> None:
        if self._syncing_ui or self._main_window is None:
            return
        lang_code = self.language_combo.itemData(index)
        if lang_code:
            self._settings.language = lang_code
            self._settings.sync()
            self._main_window.apply_language(lang_code)

    def _on_boot_toggled(self, checked: bool) -> None:
        """Enable/disable NetDoctor starting on Windows boot."""
        if self._syncing_ui:
            return
        try:
            success = set_start_on_boot(checked)
            if not success:
                self.boot_chk.blockSignals(True)
                self.boot_chk.setChecked(not checked)
                self.boot_chk.blockSignals(False)
                QMessageBox.warning(
                    self,
                    "Startup setting failed",
                    "Could not update Windows startup registry. "
                    "You may need to run NetDoctor as administrator.",
                )
        except Exception as exc:
            QMessageBox.warning(self, "Startup setting failed", str(exc))

    def _open_folder(self, folder: str) -> None:
        if not folder or not os.path.isdir(folder):
            QMessageBox.warning(self, "Not found", f"Folder not found:\n{folder}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
