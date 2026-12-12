"""Always-on-top floating Mini Speed HUD showing live throughput and latency."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.ui.theme import palette_dict
from app.utils.formatting import format_bits_per_sec, format_ms


class MiniSpeedHud(QWidget):
    """Compact draggable always-on-top speed & latency pill."""

    restore_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._dark = True
        self._high_contrast = False
        self._drag_pos: QPoint | None = None

        self.setWindowFlags(
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedHeight(42)
        self.setMinimumWidth(285)

        self._build_ui()
        self.set_theme(True, False)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self._frame = QFrame()
        row = QHBoxLayout(self._frame)
        row.setContentsMargins(14, 6, 8, 6)
        row.setSpacing(10)

        self.lbl_down = QLabel("↓ —")
        self.lbl_up = QLabel("↑ —")
        self.lbl_lat = QLabel("• — ms")
        for lbl in (self.lbl_down, self.lbl_up, self.lbl_lat):
            lbl.setStyleSheet("font-size: 12px; font-weight: 600;")

        self.btn_close = QPushButton("×")
        self.btn_close.setFixedSize(24, 24)
        self.btn_close.setCursor(Qt.PointingHandCursor)
        self.btn_close.setToolTip("Hide Mini HUD (Ctrl+M)")
        self.btn_close.clicked.connect(self.hide)

        row.addWidget(self.lbl_down)
        row.addWidget(self.lbl_up)
        row.addWidget(self.lbl_lat)
        row.addStretch()
        row.addWidget(self.btn_close)
        outer.addWidget(self._frame)

    def update_sample(self, sample: dict) -> None:
        down = sample.get("download_bps")
        up = sample.get("upload_bps")
        lat = sample.get("latency_ms")
        self.lbl_down.setText(f"↓ {format_bits_per_sec(down) if down is not None else '—'}")
        self.lbl_up.setText(f"↑ {format_bits_per_sec(up) if up is not None else '—'}")
        self.lbl_lat.setText(f"• {format_ms(lat) if lat is not None else 'drop'}")

    def set_theme(self, dark: bool, high_contrast: bool = False) -> None:
        self._dark = dark
        self._high_contrast = high_contrast
        c = palette_dict(dark, high_contrast)
        self._frame.setStyleSheet(
            f"QFrame {{ background-color: {c['surface']}; border: 1px solid {c['border']}; border-radius: 10px; }}"
        )
        self.lbl_down.setStyleSheet(f"color: {c['accent']}; font-size: 12px; font-weight: 700; border: none;")
        self.lbl_up.setStyleSheet(f"color: {c['success']}; font-size: 12px; font-weight: 700; border: none;")
        self.lbl_lat.setStyleSheet(f"color: {c['text_muted']}; font-size: 11px; font-weight: 600; border: none;")
        self.btn_close.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {c['text_muted']}; border: none; "
            f"border-radius: 6px; font-size: 14px; font-weight: 700; min-height: 20px; padding: 0px; }}"
            f"QPushButton:hover {{ background-color: {c['hover']}; color: {c['text']}; }}"
        )

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_pos is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._drag_pos = None

    def mouseDoubleClickEvent(self, event) -> None:
        self.restore_requested.emit()
