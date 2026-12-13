"""Shared UI components, vector icons, status pills, and gauges for NetDoctor."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.ui.theme import palette_dict

VECTOR_ICON_NAMES = {
    "dashboard",
    "speed",
    "monitor",
    "history",
    "diagnostics",
    "settings",
    "download",
    "upload",
    "latency",
    "network",
    "health",
}


def make_vector_pixmap(name: str, color: str, size: int = 18) -> QPixmap:
    """Render a crisp geometric vector icon into a QPixmap."""
    dpr = 2
    px = QPixmap(size * dpr, size * dpr)
    px.setDevicePixelRatio(dpr)
    px.fill(Qt.transparent)

    painter = QPainter(px)
    painter.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)

    s = float(size)
    m = s * 0.16  # margin

    if name == "dashboard":
        gap = s * 0.10
        cell = (s - 2 * m - gap) / 2.0
        for r in range(2):
            for c in range(2):
                x = m + c * (cell + gap)
                y = m + r * (cell + gap)
                painter.drawRoundedRect(QRectF(x, y, cell, cell), 1.6, 1.6)

    elif name == "speed":
        rect = QRectF(m, m + s * 0.06, s - 2 * m, s - 2 * m)
        painter.drawArc(rect, -30 * 16, 240 * 16)
        cx, cy = rect.center().x(), rect.center().y()
        angle = math.radians(45)
        painter.drawLine(
            QPointF(cx, cy),
            QPointF(cx + math.cos(angle) * (s * 0.24), cy - math.sin(angle) * (s * 0.24)),
        )
        painter.setBrush(QColor(color))
        painter.drawEllipse(QPointF(cx, cy), 1.5, 1.5)

    elif name == "monitor":
        pts = [
            QPointF(m, s * 0.54),
            QPointF(s * 0.34, s * 0.54),
            QPointF(s * 0.44, s * 0.24),
            QPointF(s * 0.58, s * 0.78),
            QPointF(s * 0.70, s * 0.46),
            QPointF(s - m, s * 0.46),
        ]
        painter.drawPolyline(pts)

    elif name == "history":
        rect = QRectF(m, m, s - 2 * m, s - 2 * m)
        painter.drawEllipse(rect)
        cx, cy = s / 2.0, s / 2.0
        painter.drawLine(QPointF(cx, cy), QPointF(cx, m + s * 0.18))
        painter.drawLine(QPointF(cx, cy), QPointF(cx + s * 0.18, cy + s * 0.08))

    elif name == "diagnostics":
        # Shield / check mark
        pts = [
            QPointF(s * 0.5, m),
            QPointF(s - m, m + s * 0.14),
            QPointF(s - m, s * 0.54),
            QPointF(s * 0.5, s - m),
            QPointF(m, s * 0.54),
            QPointF(m, m + s * 0.14),
            QPointF(s * 0.5, m),
        ]
        painter.drawPolyline(pts)
        painter.drawPolyline([
            QPointF(s * 0.34, s * 0.52),
            QPointF(s * 0.46, s * 0.64),
            QPointF(s * 0.68, s * 0.38),
        ])

    elif name == "settings":
        # Three horizontal slider lines with ticks
        ys = [s * 0.28, s * 0.50, s * 0.72]
        knobs = [s * 0.38, s * 0.66, s * 0.46]
        for y, kx in zip(ys, knobs, strict=True):
            painter.drawLine(QPointF(m, y), QPointF(s - m, y))
            painter.setBrush(QColor(color))
            painter.drawEllipse(QPointF(kx, y), 1.8, 1.8)
            painter.setBrush(Qt.NoBrush)

    elif name == "download":
        cx = s / 2.0
        painter.drawLine(QPointF(cx, m), QPointF(cx, s * 0.66))
        painter.drawPolyline([
            QPointF(cx - s * 0.18, s * 0.48),
            QPointF(cx, s * 0.66),
            QPointF(cx + s * 0.18, s * 0.48),
        ])
        painter.drawLine(QPointF(m + s * 0.05, s - m), QPointF(s - m - s * 0.05, s - m))

    elif name == "upload":
        cx = s / 2.0
        painter.drawLine(QPointF(cx, s * 0.68), QPointF(cx, m))
        painter.drawPolyline([
            QPointF(cx - s * 0.18, m + s * 0.18),
            QPointF(cx, m),
            QPointF(cx + s * 0.18, m + s * 0.18),
        ])
        painter.drawLine(QPointF(m + s * 0.05, s - m), QPointF(s - m - s * 0.05, s - m))

    elif name == "latency":
        # Bolt / signal response
        pts = [
            QPointF(s * 0.56, m),
            QPointF(s * 0.28, s * 0.52),
            QPointF(s * 0.50, s * 0.52),
            QPointF(s * 0.42, s - m),
            QPointF(s * 0.72, s * 0.46),
            QPointF(s * 0.50, s * 0.46),
            QPointF(s * 0.56, m),
        ]
        painter.drawPolyline(pts)

    elif name == "network":
        # Concentric Wi-Fi / signal arcs + center dot
        cx, cy = s / 2.0, s * 0.74
        for r_scale in (0.48, 0.30):
            r = s * r_scale
            rect = QRectF(cx - r, cy - r, 2 * r, 2 * r)
            painter.drawArc(rect, 40 * 16, 100 * 16)
        painter.setBrush(QColor(color))
        painter.drawEllipse(QPointF(cx, cy), 1.6, 1.6)

    elif name == "health":
        rect = QRectF(m, m, s - 2 * m, s - 2 * m)
        painter.drawEllipse(rect)
        painter.drawPolyline([
            QPointF(s * 0.32, s * 0.52),
            QPointF(s * 0.45, s * 0.64),
            QPointF(s * 0.68, s * 0.38),
        ])

    painter.end()
    return px


def make_vector_icon(name: str, color: str, size: int = 18) -> QIcon:
    """Create a QIcon from a vector icon name."""
    return QIcon(make_vector_pixmap(name, color, size))


class StatCard(QFrame):
    """Compact KPI card: subtle vector icon badge, title, large value, subtitle."""

    def __init__(
        self,
        title: str,
        value: str = "n/a",
        subtitle: str = "",
        icon: str = "",
        parent=None,
    ):
        super().__init__(parent)
        self.setObjectName("stat_tile")
        self.setFrameShape(QFrame.NoFrame)
        self._icon_key = icon if icon in VECTOR_ICON_NAMES else ""
        self._dark = True
        self._high_contrast = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)

        self.icon_label = QLabel()
        self.icon_label.setFixedSize(34, 34)
        self.icon_label.setAlignment(Qt.AlignCenter)

        info = QVBoxLayout()
        info.setSpacing(3)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("muted")
        self.title_label.setStyleSheet(
            "font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.4px;"
        )
        self.value_label = QLabel(value)
        self.value_label.setStyleSheet("font-size: 21px; font-weight: 700;")
        self.sub_label = QLabel(subtitle)
        self.sub_label.setObjectName("muted")
        self.sub_label.setStyleSheet("font-size: 11px;")
        info.addWidget(self.title_label)
        info.addWidget(self.value_label)
        info.addWidget(self.sub_label)

        if self._icon_key:
            layout.addWidget(self.icon_label, 0, Qt.AlignTop)
            self._update_icon()
        else:
            self.icon_label.hide()

        layout.addLayout(info, 1)

    def _update_icon(self) -> None:
        if not self._icon_key:
            return
        colors = palette_dict(self._dark, self._high_contrast)
        self.icon_label.setStyleSheet(
            f"background-color: {colors['surface_alt']}; "
            f"border: 1px solid {colors['border']}; "
            "border-radius: 7px;"
        )
        self.icon_label.setPixmap(
            make_vector_pixmap(self._icon_key, colors["accent"], size=18)
        )

    def apply_theme(self, dark: bool, high_contrast: bool = False) -> None:
        self._dark = dark
        self._high_contrast = high_contrast
        self._update_icon()

    def set_value(self, value: str, subtitle: str | None = None) -> None:
        self.value_label.setText(value)
        if subtitle is not None:
            self.sub_label.setText(subtitle)


class MetricTile(QFrame):
    """A single result tile: title + value + status hint."""

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setObjectName("stat_tile")
        self.setFrameShape(QFrame.NoFrame)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(5)

        self.title_label = QLabel(title)
        self.title_label.setObjectName("muted")
        self.title_label.setStyleSheet(
            "font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.4px;"
        )
        self.value_label = QLabel("—")
        self.value_label.setStyleSheet("font-size: 20px; font-weight: 700;")
        self.hint_label = QLabel("pending")
        self.hint_label.setObjectName("muted")
        self.hint_label.setStyleSheet("font-size: 11px;")
        layout.addWidget(self.title_label)
        layout.addWidget(self.value_label)
        layout.addWidget(self.hint_label)

    def set_value(self, value: str, hint: str = "") -> None:
        self.value_label.setText(value)
        if hint:
            self.hint_label.setText(hint)


class StatusPill(QLabel):
    """Crisp rounded status pill badge."""

    def __init__(self, text: str = "Ready", variant: str = "neutral", parent=None):
        super().__init__(text, parent)
        self._variant = variant
        self._dark = True
        self._high_contrast = False
        self.setAlignment(Qt.AlignCenter)
        self.set_status(text, variant)

    def set_status(
        self,
        text: str,
        variant: str = "neutral",
        dark: bool | None = None,
        high_contrast: bool | None = None,
    ) -> None:
        if dark is not None:
            self._dark = dark
        if high_contrast is not None:
            self._high_contrast = high_contrast
        self._variant = variant
        self.setText(text)
        colors = palette_dict(self._dark, self._high_contrast)
        style_map = {
            "success": (colors["success"], colors["success_bg"]),
            "warning": (colors["warning"], colors["warning_bg"]),
            "error": (colors["error"], colors["error_bg"]),
            "info": (colors["accent"], colors["accent_glow"]),
            "neutral": (colors["text_muted"], colors["surface_alt"]),
        }
        fg, bg = style_map.get(variant, style_map["neutral"])
        self.setStyleSheet(
            f"background-color: {bg}; color: {fg}; "
            f"border: 1px solid {colors['border']}; "
            "border-radius: 10px; padding: 3px 10px; "
            "font-size: 11px; font-weight: 600;"
        )
        self.adjustSize()
        self.updateGeometry()

    def apply_theme(self, dark: bool, high_contrast: bool = False) -> None:
        self.set_status(self.text(), self._variant, dark=dark, high_contrast=high_contrast)


class SpeedGaugeWidget(QWidget):
    """Clean 240-degree radial arc gauge with smooth progress animation."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._progress = 0.0  # 0.0 .. 1.0
        self._target_progress = 0.0
        self._value_text = "—"
        self._unit_text = "Mbps"
        self._subtitle = "Ready to test"
        self._dark = True
        self._high_contrast = False
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._step_animation)
        self.setMinimumSize(210, 175)

    def _step_animation(self) -> None:
        diff = self._target_progress - self._progress
        if abs(diff) <= 0.005:
            self._progress = self._target_progress
            self._anim_timer.stop()
        else:
            self._progress += diff * 0.22
        self.update()

    def set_state(
        self,
        progress: float,
        value_text: str,
        unit_text: str = "Mbps",
        subtitle: str = "",
    ) -> None:
        self._target_progress = max(0.0, min(1.0, float(progress)))
        self._value_text = value_text
        self._unit_text = unit_text
        self._subtitle = subtitle
        if abs(self._target_progress - self._progress) > 0.005:
            if not self._anim_timer.isActive():
                self._anim_timer.start()
        else:
            self._progress = self._target_progress
        self.update()

    def set_theme(self, dark: bool, high_contrast: bool = False) -> None:
        self._dark = dark
        self._high_contrast = high_contrast
        self.update()

    def paintEvent(self, event) -> None:
        colors = palette_dict(self._dark, self._high_contrast)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        w, h = self.width(), self.height()
        diameter = min(w - 24, h - 18)
        if diameter <= 40:
            return
        cx = w / 2.0
        cy = h / 2.0 + 6.0
        radius = diameter / 2.0
        rect = QRectF(cx - radius, cy - radius, diameter, diameter)

        # Background track arc (240 deg sweep from 210 deg clockwise)
        track_pen = QPen(QColor(colors["surface_alt"]), 10, Qt.SolidLine, Qt.RoundCap)
        painter.setPen(track_pen)
        painter.drawArc(rect, 210 * 16, -240 * 16)

        # Active progress arc
        if self._progress > 0.0:
            arc_pen = QPen(QColor(colors["accent"]), 10, Qt.SolidLine, Qt.RoundCap)
            painter.setPen(arc_pen)
            painter.drawArc(rect, 210 * 16, -int(round(240 * 16 * self._progress)))

        # Center value
        painter.setPen(QColor(colors["text"]))
        val_font = QFont(self.font())
        val_font.setPointSize(22)
        val_font.setBold(True)
        painter.setFont(val_font)
        painter.drawText(
            QRectF(cx - radius, cy - 28, diameter, 34),
            Qt.AlignCenter,
            self._value_text,
        )

        # Unit label
        painter.setPen(QColor(colors["text_muted"]))
        unit_font = QFont(self.font())
        unit_font.setPointSize(9)
        unit_font.setBold(True)
        painter.setFont(unit_font)
        painter.drawText(
            QRectF(cx - radius, cy + 6, diameter, 18),
            Qt.AlignCenter,
            self._unit_text,
        )

        # Bottom subtitle
        if self._subtitle:
            sub_font = QFont(self.font())
            sub_font.setPointSize(9)
            sub_font.setBold(False)
            painter.setFont(sub_font)
            painter.drawText(
                QRectF(8, cy + radius * 0.56, w - 16, 22),
                Qt.AlignCenter,
                self._subtitle,
            )

        painter.end()


class HealthRingWidget(QWidget):
    """Compact circular progress ring displaying a 0-100 health score."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._score: int | None = None
        self._dark = True
        self._high_contrast = False
        self.setFixedSize(86, 86)

    def set_score(self, score: int | None) -> None:
        self._score = None if score is None else max(0, min(100, int(score)))
        self.update()

    def set_theme(self, dark: bool, high_contrast: bool = False) -> None:
        self._dark = dark
        self._high_contrast = high_contrast
        self.update()

    def paintEvent(self, event) -> None:
        colors = palette_dict(self._dark, self._high_contrast)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        rect = QRectF(8, 8, self.width() - 16, self.height() - 16)
        track_pen = QPen(QColor(colors["surface_alt"]), 7, Qt.SolidLine, Qt.RoundCap)
        painter.setPen(track_pen)
        painter.drawArc(rect, 0, 360 * 16)

        if self._score is not None:
            if self._score >= 80:
                ring_color = colors["success"]
            elif self._score >= 60:
                ring_color = colors["accent"]
            elif self._score >= 40:
                ring_color = colors["warning"]
            else:
                ring_color = colors["error"]
            arc_pen = QPen(QColor(ring_color), 7, Qt.SolidLine, Qt.RoundCap)
            painter.setPen(arc_pen)
            span = -int(round(360 * 16 * (self._score / 100.0)))
            painter.drawArc(rect, 90 * 16, span)

        painter.setPen(QColor(colors["text"]))
        val_font = QFont(self.font())
        val_font.setPointSize(16)
        val_font.setBold(True)
        painter.setFont(val_font)
        painter.drawText(
            QRectF(0, 18, self.width(), 32),
            Qt.AlignCenter,
            str(self._score) if self._score is not None else "—",
        )

        painter.setPen(QColor(colors["text_muted"]))
        sub_font = QFont(self.font())
        sub_font.setPointSize(8)
        sub_font.setBold(True)
        painter.setFont(sub_font)
        painter.drawText(
            QRectF(0, 48, self.width(), 18),
            Qt.AlignCenter,
            "/ 100" if self._score is not None else "N/A",
        )
        painter.end()
