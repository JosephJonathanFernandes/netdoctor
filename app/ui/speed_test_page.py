"""Speed Test page: server selector, animated gauge, progressive results, and copy share."""

from __future__ import annotations

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.services.network_insights import (
    assess_activity_readiness,
    compute_isp_plan_compliance,
)
from app.services.speed_test import (
    SpeedTestResult,
    SpeedTestService,
    format_result_for_display,
    list_nearby_servers,
)
from app.ui.theme import make_card, make_flat_card, palette_dict
from app.ui.widgets import MetricTile, SpeedGaugeWidget, StatusPill
from app.utils.settings import Settings
from app.workers.speed_test_worker import SpeedTestWorker


class _ServerListWorker(QThread):
    loaded = Signal(list)

    def run(self) -> None:
        self.loaded.emit(list_nearby_servers(limit=10))


class SpeedTestPage(QWidget):
    test_completed = Signal(object)

    def __init__(
        self,
        service: SpeedTestService | None = None,
        settings: Settings | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self._service = service or SpeedTestService()
        self._settings = settings
        self._worker: SpeedTestWorker | None = None
        self._server_worker: _ServerListWorker | None = None
        self._last_result: SpeedTestResult | None = None
        self._running = False
        self._dark = True
        self._high_contrast = False

        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(14)

        # Header with right-aligned Copy Result, Cancel, and Start Test
        header = QHBoxLayout()
        header.setSpacing(10)
        header_col = QVBoxLayout()
        header_col.setSpacing(2)
        title = QLabel("Speed Test")
        title.setObjectName("h1")
        subtitle = QLabel("Measure download, upload, latency, jitter, and packet loss")
        subtitle.setObjectName("muted")
        header_col.addWidget(title)
        header_col.addWidget(subtitle)
        header.addLayout(header_col)
        header.addStretch()

        self.copy_btn = QPushButton("Copy Result")
        self.copy_btn.setEnabled(False)
        self.copy_btn.setCursor(Qt.PointingHandCursor)

        self.save_card_btn = QPushButton("Save Card")
        self.save_card_btn.setEnabled(False)
        self.save_card_btn.setCursor(Qt.PointingHandCursor)

        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setObjectName("danger")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_btn.setAccessibleName("Cancel speed test")
        self.cancel_btn.setAccessibleDescription("Cancel the in-progress speed test")

        self.start_btn = QPushButton("Start Test")
        self.start_btn.setObjectName("primary")
        self.start_btn.setCursor(Qt.PointingHandCursor)
        self.start_btn.setAccessibleName("Start speed test")
        self.start_btn.setAccessibleDescription(
            "Run a one-click download, upload and latency speed test"
        )
        self.start_btn.setToolTip("Start a one-click speed test (Ctrl+R)")

        header.addWidget(self.copy_btn)
        header.addWidget(self.save_card_btn)
        header.addWidget(self.cancel_btn)
        header.addWidget(self.start_btn)
        root.addLayout(header)

        # Compact server selector strip
        srv_bar = make_flat_card()
        srv_layout = QHBoxLayout(srv_bar)
        srv_layout.setContentsMargins(14, 8, 14, 8)
        srv_layout.setSpacing(10)
        srv_lbl = QLabel("Test server")
        srv_lbl.setObjectName("muted")
        self.server_combo = QComboBox()
        self.server_combo.addItem("Auto (Best Server)", None)
        self.server_combo.setMinimumWidth(280)
        self.btn_load_servers = QPushButton("Load servers")
        self.btn_load_servers.setCursor(Qt.PointingHandCursor)
        self.plan_badge = StatusPill("", "info")
        self.plan_badge.hide()

        srv_layout.addWidget(srv_lbl)
        srv_layout.addWidget(self.server_combo)
        srv_layout.addWidget(self.btn_load_servers)
        srv_layout.addStretch()
        srv_layout.addWidget(self.plan_badge)
        root.addWidget(srv_bar)

        # Hero gauge card
        hero = make_card()
        hero_layout = QVBoxLayout(hero)
        hero_layout.setContentsMargins(20, 14, 20, 14)
        hero_layout.setSpacing(8)

        self.gauge = SpeedGaugeWidget()
        self.gauge.set_state(0.0, "—", "Mbps", "")
        hero_layout.addWidget(self.gauge, 0, Qt.AlignCenter)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setMaximumWidth(420)
        hero_layout.addWidget(self.progress, 0, Qt.AlignCenter)

        self.stage_label = QLabel("Ready to test")
        self.stage_label.setObjectName("muted")
        self.stage_label.setAlignment(Qt.AlignCenter)
        self.stage_label.setStyleSheet("font-size: 12px; font-weight: 600;")
        hero_layout.addWidget(self.stage_label)

        bloat_row = QHBoxLayout()
        bloat_row.setSpacing(12)
        bloat_row.addStretch()
        self.bufferbloat_pill = StatusPill("Bufferbloat: —", "neutral")
        self.loaded_latency_label = QLabel("Loaded latency: DL — / UL —")
        self.loaded_latency_label.setObjectName("caption")
        bloat_row.addWidget(self.bufferbloat_pill)
        bloat_row.addWidget(self.loaded_latency_label)
        bloat_row.addStretch()
        hero_layout.addLayout(bloat_row)
        root.addWidget(hero)

        # Results grid (3x2)
        results = QGridLayout()
        results.setSpacing(12)
        self.tile_download = MetricTile("Download")
        self.tile_upload = MetricTile("Upload")
        self.tile_latency = MetricTile("Latency")
        self.tile_jitter = MetricTile("Jitter")
        self.tile_loss = MetricTile("Packet loss")
        self.tile_server = MetricTile("Server")
        results.addWidget(self.tile_download, 0, 0)
        results.addWidget(self.tile_upload, 0, 1)
        results.addWidget(self.tile_latency, 0, 2)
        results.addWidget(self.tile_jitter, 1, 0)
        results.addWidget(self.tile_loss, 1, 1)
        results.addWidget(self.tile_server, 1, 2)
        for c in range(3):
            results.setColumnStretch(c, 1)
        root.addLayout(results)

        # Activity readiness strip
        readiness_row = QHBoxLayout()
        readiness_row.setSpacing(8)
        r_lbl = QLabel("Activity readiness:")
        r_lbl.setObjectName("caption")
        readiness_row.addWidget(r_lbl)
        self._activity_pills: dict[str, StatusPill] = {}
        for act in ("Gaming", "4K Streaming", "Video Calls", "Cloud & Work"):
            pill = StatusPill(f"{act}: —", "neutral")
            self._activity_pills[act] = pill
            readiness_row.addWidget(pill)
        readiness_row.addStretch()
        root.addLayout(readiness_row)

        # Compact single-row metadata footer
        meta_row = QHBoxLayout()
        meta_row.setSpacing(16)
        self.detail_status = QLabel("Status: Ready")
        self.detail_status.setObjectName("caption")
        self.detail_timestamp = QLabel("Timestamp: —")
        self.detail_timestamp.setObjectName("caption")
        self.detail_error = QLabel("")
        self.detail_error.setWordWrap(True)
        self.detail_error.setStyleSheet("color: #ef4444; font-size: 11px;")
        self.detail_error.hide()
        meta_row.addWidget(self.detail_status)
        meta_row.addWidget(self.detail_timestamp)
        meta_row.addStretch()
        root.addLayout(meta_row)
        root.addWidget(self.detail_error)

        root.addStretch()

        self.start_btn.clicked.connect(self.start_test)
        self.cancel_btn.clicked.connect(self.cancel_test)
        self.copy_btn.clicked.connect(self._copy_result)
        self.save_card_btn.clicked.connect(self._save_result_card)
        self.btn_load_servers.clicked.connect(self._load_servers)

    def _load_servers(self) -> None:
        if self._server_worker is not None and self._server_worker.isRunning():
            return
        self.btn_load_servers.setEnabled(False)
        self.btn_load_servers.setText("Loading…")
        self._server_worker = _ServerListWorker(self)
        self._server_worker.loaded.connect(self._on_servers_loaded)
        self._server_worker.start()

    def _on_servers_loaded(self, servers: list) -> None:
        self.btn_load_servers.setEnabled(True)
        self.btn_load_servers.setText("Load servers")
        current = self.server_combo.currentData()
        self.server_combo.clear()
        self.server_combo.addItem("Auto (Best Server)", None)
        for srv in servers:
            label = f"{srv.name or 'Server'} — {srv.sponsor or 'ISP'} ({srv.country or ''})"
            self.server_combo.addItem(label, srv.id)
        if current:
            idx = self.server_combo.findData(current)
            if idx >= 0:
                self.server_combo.setCurrentIndex(idx)

    def _copy_result(self) -> None:
        if self._last_result is None:
            return
        disp = format_result_for_display(self._last_result)
        summary = (
            f"NetDoctor Speed Test ({disp['timestamp']})\n"
            f"Download: {disp['download']} | Upload: {disp['upload']}\n"
            f"Latency: {disp['latency']} | Jitter: {disp['jitter']} | Loss: {disp['packet_loss']}\n"
            f"Bufferbloat: {disp['bufferbloat_grade']} (DL {disp['download_latency']} / UL {disp['upload_latency']})\n"
            f"Server: {disp['server']}"
        )
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(summary)
        self.copy_btn.setText("Copied")
        QTimer.singleShot(1500, lambda: self.copy_btn.setText("Copy Result"))

    def _save_result_card(self) -> None:
        if self._last_result is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Save Speed Test Result Card",
            "netdoctor_speedtest.png",
            "PNG Image (*.png)",
        )
        if not path:
            return
        if not path.lower().endswith(".png"):
            path += ".png"
        if self.grab().save(path, "PNG"):
            self.save_card_btn.setText("Saved")
            QTimer.singleShot(1500, lambda: self.save_card_btn.setText("Save Card"))

    def is_running(self) -> bool:
        return self._running or (self._worker is not None and self._worker.isRunning())

    def set_test_running(self, running: bool) -> None:
        self.start_btn.setEnabled(not running and not self._running)
        self.cancel_btn.setEnabled(running and self._worker is not None)

    def start_test(self) -> None:
        if self._running:
            return
        self._running = True
        self.start_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.copy_btn.setEnabled(False)
        self.save_card_btn.setEnabled(False)
        self.progress.setValue(4)
        self.stage_label.setText("Starting test…")
        self.gauge.set_state(0.04, "…", "Mbps", "")
        self._clear_results()
        self.detail_error.setText("")
        self.detail_error.hide()

        self._service.set_preferred_server(self.server_combo.currentData())

        self._worker = SpeedTestWorker(self._service)
        self._worker.signals.started.connect(self._on_started)
        self._worker.signals.progress.connect(self._on_progress)
        self._worker.signals.finished.connect(self._on_finished)
        self._worker.signals.error.connect(self._on_error)
        self._worker.finished.connect(self._worker_finished)
        self._worker.start()

    def cancel_test(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
        self.stage_label.setText("Cancelling…")
        self.cancel_btn.setEnabled(False)

    def _on_started(self) -> None:
        self.stage_label.setText("Test in progress…")

    def _on_progress(self, stage: str, message: str) -> None:
        self.stage_label.setText(message)
        stage_order = {
            "checking_connectivity": 8,
            "finding_server": 18,
            "measuring_latency": 32,
            "downloading": 58,
            "uploading": 82,
            "measuring_jitter": 92,
            "measuring_packet_loss": 96,
        }
        pct = stage_order.get(stage, 50)
        self.progress.setValue(pct)
        self.gauge.set_state(pct / 100.0, f"{pct}%", "PROGRESS", "")

    def _on_finished(self, result: SpeedTestResult) -> None:
        self._last_result = result
        self._display_result(result)
        self.test_completed.emit(result)
        self._update_button_states(running=False)

    def _on_error(self, message: str) -> None:
        self.stage_label.setText("Error")
        self.gauge.set_state(0.0, "!", "ERROR", "")
        self.detail_error.setText(f"Error: {message}")
        self.detail_error.show()
        self._update_button_states(running=False)

    def _worker_finished(self) -> None:
        self._update_button_states(running=False)

    def _update_button_states(self, running: bool) -> None:
        self._running = running
        self.start_btn.setEnabled(not running)
        self.cancel_btn.setEnabled(running)
        if not running:
            self.progress.setValue(0)

    def _clear_results(self) -> None:
        for tile in (
            self.tile_download,
            self.tile_upload,
            self.tile_latency,
            self.tile_jitter,
            self.tile_loss,
            self.tile_server,
        ):
            tile.set_value("—", "pending")
        for act, pill in self._activity_pills.items():
            pill.set_status(f"{act}: —", "neutral", self._dark, self._high_contrast)
        self.bufferbloat_pill.set_status("Bufferbloat: —", "neutral", self._dark, self._high_contrast)
        self.loaded_latency_label.setText("Loaded latency: DL — / UL —")
        self.plan_badge.hide()
        self.detail_timestamp.setText("Timestamp: —")
        self.detail_status.setText("Status: Running")

    def _display_result(self, result: SpeedTestResult) -> None:
        disp = format_result_for_display(result)
        self.tile_download.set_value(
            disp["download"], "Mbps" if disp["download"] != "n/a" else "unavailable"
        )
        self.tile_upload.set_value(
            disp["upload"], "Mbps" if disp["upload"] != "n/a" else "unavailable"
        )
        self.tile_latency.set_value(
            disp["latency"], "measured" if disp["latency"] != "n/a" else "unavailable"
        )
        self.tile_jitter.set_value(
            disp["jitter"], "estimated" if disp["jitter"] != "n/a" else "unavailable"
        )
        self.tile_loss.set_value(
            disp["packet_loss"],
            "ICMP estimate" if disp["packet_loss"] != "n/a" else "unavailable",
        )
        server = disp["server"]
        if disp["server_sponsor"]:
            server = f"{server} ({disp['server_sponsor']})"
        self.tile_server.set_value(server, disp["server_country"] or "selected server")

        self.detail_timestamp.setText(f"Timestamp: {disp['timestamp']}")
        self.detail_status.setText(f"Status: {disp['status'].capitalize()}")
        if disp["error"]:
            self.detail_error.setText(f"Error: {disp['error']}")
            self.detail_error.show()
        else:
            self.detail_error.setText("")
            self.detail_error.hide()

        # Activity readiness pills
        ratings = assess_activity_readiness(
            download_mbps=result.download_mbps,
            upload_mbps=result.upload_mbps,
            latency_ms=result.latency_ms,
            jitter_ms=result.jitter_ms,
            packet_loss_percent=result.packet_loss_percent,
        )
        for rating in ratings:
            pill = self._activity_pills.get(rating.activity)
            if pill is not None:
                pill.set_status(
                    f"{rating.activity}: {rating.status}",
                    rating.variant,
                    self._dark,
                    self._high_contrast,
                )
                pill.setToolTip(rating.detail)

        # ISP plan compliance badge
        if self._settings is not None:
            comp = compute_isp_plan_compliance(
                download_mbps=result.download_mbps,
                upload_mbps=result.upload_mbps,
                plan_download_mbps=self._settings.isp_plan_download_mbps,
                plan_upload_mbps=self._settings.isp_plan_upload_mbps,
            )
            if comp["configured"] and comp["summary"]:
                dl_pct = comp["download_pct"]
                variant = "success" if (dl_pct is None or dl_pct >= 80) else ("warning" if dl_pct >= 50 else "error")
                self.plan_badge.set_status(comp["summary"], variant, self._dark, self._high_contrast)
                self.plan_badge.show()

        grade = result.bufferbloat_grade
        if grade:
            b_var = "success" if grade in ("A+", "A") else ("warning" if grade in ("B", "C") else "error")
            self.bufferbloat_pill.set_status(f"Bufferbloat: {grade}", b_var, self._dark, self._high_contrast)
        else:
            self.bufferbloat_pill.set_status("Bufferbloat: n/a", "neutral", self._dark, self._high_contrast)
        self.loaded_latency_label.setText(
            f"Loaded latency: DL {disp['download_latency']} / UL {disp['upload_latency']}"
        )

        if disp["status"] == "completed":
            self.copy_btn.setEnabled(True)
            self.save_card_btn.setEnabled(True)
            dl_val = f"{result.download_mbps:.1f}" if result.download_mbps is not None else "n/a"
            self.gauge.set_state(1.0, dl_val, "Mbps DOWNLOAD", "")
            self.stage_label.setText("Test complete.")
        elif disp["status"] == "cancelled":
            self.gauge.set_state(0.0, "—", "CANCELLED", "")
            self.stage_label.setText("Test cancelled.")
        else:
            self.gauge.set_state(0.0, "—", "FAILED", "")
            self.stage_label.setText("Test failed.")

    def apply_theme(self, dark: bool, high_contrast: bool = False) -> None:
        self._dark = dark
        self._high_contrast = high_contrast
        colors = palette_dict(dark, high_contrast)
        self.gauge.set_theme(dark, high_contrast)
        self.bufferbloat_pill.apply_theme(dark, high_contrast)
        self.plan_badge.apply_theme(dark, high_contrast)
        for pill in self._activity_pills.values():
            pill.apply_theme(dark, high_contrast)
        self.detail_error.setStyleSheet(f"color: {colors['error']}; font-size: 11px;")
        for tile in (
            self.tile_download,
            self.tile_upload,
            self.tile_latency,
            self.tile_jitter,
            self.tile_loss,
            self.tile_server,
        ):
            tile.hint_label.setStyleSheet(f"color: {colors['text_muted']}; font-size: 11px;")
