"""Speed Test page: clean gauge hero, progressive results, and cancellation."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.services.speed_test import (
    SpeedTestResult,
    SpeedTestService,
    format_result_for_display,
)
from app.ui.theme import make_card, palette_dict
from app.ui.widgets import MetricTile, SpeedGaugeWidget
from app.workers.speed_test_worker import SpeedTestWorker


class SpeedTestPage(QWidget):
    test_completed = Signal(object)

    def __init__(self, service: SpeedTestService | None = None, parent=None):
        super().__init__(parent)
        self._service = service or SpeedTestService()
        self._worker: SpeedTestWorker | None = None
        self._running = False
        self._dark = True
        self._high_contrast = False

        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(18)

        # Header with right-aligned action buttons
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

        header.addWidget(self.cancel_btn)
        header.addWidget(self.start_btn)
        root.addLayout(header)

        # Hero gauge card
        hero = make_card()
        hero_layout = QVBoxLayout(hero)
        hero_layout.setContentsMargins(20, 18, 20, 16)
        hero_layout.setSpacing(10)

        self.gauge = SpeedGaugeWidget()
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

        note = QLabel(
            "Jitter and packet loss are estimated via ICMP ping to 1.1.1.1."
        )
        note.setObjectName("caption")
        root.addWidget(note)

        self.start_btn.clicked.connect(self.start_test)
        self.cancel_btn.clicked.connect(self.cancel_test)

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
        self.progress.setValue(4)
        self.stage_label.setText("Starting test…")
        self.gauge.set_state(0.04, "…", "Mbps", "Initializing")
        self._clear_results()
        self.detail_error.setText("")
        self.detail_error.hide()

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
        self.gauge.set_state(pct / 100.0, f"{pct}%", "PROGRESS", message)

    def _on_finished(self, result: SpeedTestResult) -> None:
        self._display_result(result)
        self.test_completed.emit(result)
        self._update_button_states(running=False)

    def _on_error(self, message: str) -> None:
        self.stage_label.setText("Error")
        self.gauge.set_state(0.0, "!", "ERROR", "Test failed")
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

        if disp["status"] == "completed":
            dl_val = f"{result.download_mbps:.1f}" if result.download_mbps is not None else "n/a"
            self.gauge.set_state(1.0, dl_val, "Mbps DOWNLOAD", "Test complete")
            self.stage_label.setText("Test complete.")
        elif disp["status"] == "cancelled":
            self.gauge.set_state(0.0, "—", "CANCELLED", "Test cancelled")
            self.stage_label.setText("Test cancelled.")
        else:
            self.gauge.set_state(0.0, "—", "FAILED", "Test failed")
            self.stage_label.setText("Test failed.")

    def apply_theme(self, dark: bool, high_contrast: bool = False) -> None:
        self._dark = dark
        self._high_contrast = high_contrast
        colors = palette_dict(dark, high_contrast)
        self.gauge.set_theme(dark, high_contrast)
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
