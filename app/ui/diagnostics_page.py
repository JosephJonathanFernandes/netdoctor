"""Diagnostics page: real network checks presented cleanly."""

from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.services.diagnostics import DiagnosticsService
from app.ui.theme import make_card, palette_dict, status_badge_color
from app.ui.widgets import StatusPill


class _DiagnosticsSignals(QObject):
    started = Signal()
    finished = Signal(object)
    error = Signal(str)


class _DiagnosticsWorker(QThread):
    def __init__(self, service: DiagnosticsService, parent=None):
        super().__init__(parent)
        self.service = service
        self.signals = _DiagnosticsSignals()

    def run(self) -> None:
        self.signals.started.emit()
        try:
            result = self.service.run_full_diagnostics()
            self.signals.finished.emit(result)
        except Exception as exc:
            self.signals.error.emit(str(exc))


class DiagnosticsPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._service = DiagnosticsService()
        self._worker: _DiagnosticsWorker | None = None
        self._dark = True
        self._high_contrast = False

        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(16)

        # Header with right-aligned action buttons
        header = QHBoxLayout()
        header.setSpacing(10)
        header_col = QVBoxLayout()
        header_col.setSpacing(2)
        title = QLabel("Diagnostics")
        title.setObjectName("h1")
        subtitle = QLabel("Connectivity, gateway, DNS, traceroute, and Wi-Fi checks")
        subtitle.setObjectName("muted")
        header_col.addWidget(title)
        header_col.addWidget(subtitle)
        header.addLayout(header_col)
        header.addStretch()

        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setObjectName("danger")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.setCursor(Qt.PointingHandCursor)

        self.run_btn = QPushButton("Run Diagnostics")
        self.run_btn.setObjectName("primary")
        self.run_btn.setCursor(Qt.PointingHandCursor)

        header.addWidget(self.cancel_btn)
        header.addWidget(self.run_btn)
        root.addLayout(header)

        self.status_label = QLabel("Ready")
        self.status_label.setObjectName("muted")
        root.addWidget(self.status_label)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        self.findings_container = QWidget()
        self.findings_layout = QVBoxLayout(self.findings_container)
        self.findings_layout.setContentsMargins(0, 0, 4, 0)
        self.findings_layout.setSpacing(10)

        self.empty_state = QLabel(
            "Run Diagnostics to inspect internet reachability, gateway latency, DNS resolution, and Wi-Fi signal."
        )
        self.empty_state.setObjectName("muted")
        self.empty_state.setWordWrap(True)
        self.empty_state.setAlignment(Qt.AlignCenter)
        self.empty_state.setContentsMargins(24, 48, 24, 48)
        self.findings_layout.addWidget(self.empty_state)
        self.findings_layout.addStretch()

        scroll.setWidget(self.findings_container)
        root.addWidget(scroll, 1)

        self.summary_label = QLabel("")
        self.summary_label.setWordWrap(True)
        self.summary_label.setObjectName("muted")
        root.addWidget(self.summary_label)

        self.run_btn.clicked.connect(self.run_diagnostics)
        self.cancel_btn.clicked.connect(self.cancel_diagnostics)

    def run_diagnostics(self) -> None:
        self._clear_findings()
        self.empty_state.hide()
        self.run_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.status_label.setText("Running diagnostics…")
        self.summary_label.setText("")

        self._worker = _DiagnosticsWorker(self._service)
        self._worker.signals.started.connect(self._on_started)
        self._worker.signals.finished.connect(self._on_finished)
        self._worker.signals.error.connect(self._on_error)
        self._worker.finished.connect(self._worker_finished)
        self._worker.start()

    def cancel_diagnostics(self) -> None:
        self.status_label.setText("Cancelling…")
        self.cancel_btn.setEnabled(False)

    def _on_started(self) -> None:
        self.status_label.setText("Running checks…")

    def _on_finished(self, result: dict) -> None:
        self._display_findings(result)
        self._update_controls(running=False)

    def _on_error(self, message: str) -> None:
        self.status_label.setText("Error")
        self.summary_label.setText(f"Diagnostics could not complete: {message}")
        self._update_controls(running=False)

    def _worker_finished(self) -> None:
        self._update_controls(running=False)

    def _update_controls(self, running: bool) -> None:
        self.run_btn.setEnabled(not running)
        self.cancel_btn.setEnabled(running)

    def _clear_findings(self) -> None:
        for i in reversed(range(self.findings_layout.count())):
            item = self.findings_layout.itemAt(i)
            widget = item.widget()
            if widget is not None and widget is not self.empty_state:
                self.findings_layout.takeAt(i)
                widget.deleteLater()

    def _display_findings(self, result: dict) -> None:
        findings = result.get("findings", [])
        summary = result.get("summary", "")
        colors = palette_dict(self._dark, self._high_contrast)
        variant_map = {"pass": "success", "warn": "warning", "fail": "error"}

        for finding in findings:
            card = make_card()
            status = finding.get("status", "fail")
            color = status_badge_color(status, colors)
            card.setStyleSheet(
                f"QFrame#card {{ border: 1px solid {colors['border']}; "
                f"border-left: 3px solid {color}; border-radius: 8px; "
                f"background-color: {colors['surface']}; }}"
            )
            layout = QVBoxLayout(card)
            layout.setContentsMargins(16, 12, 16, 12)
            layout.setSpacing(6)

            header = QHBoxLayout()
            title_lbl = QLabel(finding.get("title", "Check"))
            title_lbl.setStyleSheet("font-size: 14px; font-weight: 600;")
            pill = StatusPill(
                status.upper(),
                variant_map.get(status, "neutral"),
            )
            pill.apply_theme(self._dark, self._high_contrast)
            header.addWidget(title_lbl)
            header.addStretch()
            header.addWidget(pill)
            layout.addLayout(header)

            obs = finding.get("observations", [])
            if obs:
                obs_lbl = QLabel("• " + "\n• ".join(obs))
                obs_lbl.setWordWrap(True)
                obs_lbl.setStyleSheet("font-size: 12px;")
                layout.addWidget(obs_lbl)

            causes = finding.get("possible_causes", [])
            if causes:
                causes_lbl = QLabel("Possible causes: " + " ".join(causes))
                causes_lbl.setWordWrap(True)
                causes_lbl.setObjectName("muted")
                causes_lbl.setStyleSheet("font-size: 11px;")
                layout.addWidget(causes_lbl)

            note = finding.get("note")
            if note:
                note_lbl = QLabel(note)
                note_lbl.setWordWrap(True)
                note_lbl.setObjectName("caption")
                layout.addWidget(note_lbl)

            self.findings_layout.insertWidget(self.findings_layout.count() - 1, card)

        self.summary_label.setText(summary)
        self.status_label.setText(f"{len(findings)} check(s) complete")

    def apply_theme(self, dark: bool, high_contrast: bool = False) -> None:
        self._dark = dark
        self._high_contrast = high_contrast
        colors = palette_dict(dark, high_contrast)
        self.status_label.setStyleSheet(f"color: {colors['text_muted']}; font-size: 12px;")
        self.summary_label.setStyleSheet(f"color: {colors['text_muted']}; font-size: 12px;")
