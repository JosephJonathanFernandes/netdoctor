"""Clean native-inspired desktop theme and widget helpers for NetDoctor.

Provides dark, light, and high-contrast palettes with crisp 1px borders,
consistent spacing, and theme-aware controls without visual clutter.
"""

from __future__ import annotations

import ctypes
import sys

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QFrame

# ---------------------------------------------------------------------- #
# Palette
# ---------------------------------------------------------------------- #
DARK = {
    "window": "#111317",
    "sidebar": "#16191f",
    "surface": "#1b1f27",
    "surface_alt": "#232833",
    "table_alt": "#1f242e",
    "border": "#2a303c",
    "border_focus": "#3b82f6",
    "text": "#f1f5f9",
    "text_muted": "#8b95a5",
    "accent": "#3b82f6",
    "accent_hover": "#2563eb",
    "accent_glow": "rgba(59, 130, 246, 0.25)",
    "success": "#22c55e",
    "success_bg": "rgba(34, 197, 94, 0.14)",
    "warning": "#f59e0b",
    "warning_bg": "rgba(245, 158, 11, 0.14)",
    "error": "#ef4444",
    "error_bg": "rgba(239, 68, 68, 0.14)",
    "ink": "#ffffff",
    "hover": "rgba(255, 255, 255, 0.05)",
}

LIGHT = {
    "window": "#f3f4f6",
    "sidebar": "#ebedf0",
    "surface": "#ffffff",
    "surface_alt": "#f8fafc",
    "table_alt": "#f8fafc",
    "border": "#e2e8f0",
    "border_focus": "#2563eb",
    "text": "#0f172a",
    "text_muted": "#64748b",
    "accent": "#2563eb",
    "accent_hover": "#1d4ed8",
    "accent_glow": "rgba(37, 99, 235, 0.2)",
    "success": "#16a34a",
    "success_bg": "rgba(22, 163, 74, 0.12)",
    "warning": "#d97706",
    "warning_bg": "rgba(217, 119, 6, 0.12)",
    "error": "#dc2626",
    "error_bg": "rgba(220, 38, 38, 0.12)",
    "ink": "#ffffff",
    "hover": "rgba(15, 23, 42, 0.05)",
}

HIGH_CONTRAST = {
    "window": "#000000",
    "sidebar": "#000000",
    "surface": "#000000",
    "surface_alt": "#1a1a1a",
    "table_alt": "#121212",
    "border": "#ffffff",
    "border_focus": "#ffff00",
    "text": "#ffffff",
    "text_muted": "#cccccc",
    "accent": "#ffff00",
    "accent_hover": "#ffff00",
    "accent_glow": "rgba(255, 255, 0, 0.5)",
    "success": "#00ff00",
    "success_bg": "rgba(0, 255, 0, 0.2)",
    "warning": "#ffaa00",
    "warning_bg": "rgba(255, 170, 0, 0.2)",
    "error": "#ff0000",
    "error_bg": "rgba(255, 0, 0, 0.2)",
    "ink": "#000000",
    "hover": "rgba(255, 255, 255, 0.12)",
}


def palette_dict(dark: bool = True, high_contrast: bool = False) -> dict:
    if high_contrast:
        return HIGH_CONTRAST
    return DARK if dark else LIGHT


# ---------------------------------------------------------------------- #
# Stylesheets
# ---------------------------------------------------------------------- #


def _qss(colors: dict) -> str:
    c = colors
    return f"""
    QMainWindow, QDialog, QWidget#central, QStackedWidget, QWidget#scroll_host {{
        background-color: {c['window']};
        color: {c['text']};
    }}
    QWidget {{
        background-color: transparent;
        color: {c['text']};
        font-size: 13px;
        font-family: 'Segoe UI Variable', 'Segoe UI', 'Inter', sans-serif;
    }}
    QScrollArea {{
        background-color: {c['window']};
        border: none;
    }}
    QScrollArea > QWidget > QWidget {{
        background-color: {c['window']};
    }}
    QLabel {{
        color: {c['text']};
        background-color: transparent;
    }}
    QLabel#muted {{
        color: {c['text_muted']};
    }}
    QLabel#h1 {{
        font-size: 20px;
        font-weight: 700;
        letter-spacing: -0.3px;
        color: {c['text']};
    }}
    QLabel#h2 {{
        font-size: 14px;
        font-weight: 600;
        color: {c['text']};
    }}
    QLabel#caption {{
        font-size: 11px;
        color: {c['text_muted']};
    }}
    QPushButton {{
        background-color: {c['surface_alt']};
        color: {c['text']};
        border: 1px solid {c['border']};
        border-radius: 7px;
        padding: 6px 14px;
        min-height: 32px;
        font-weight: 600;
        font-size: 13px;
    }}
    QPushButton:hover {{
        border-color: {c['border_focus']};
        background-color: {c['surface']};
    }}
    QPushButton:pressed {{
        background-color: {c['surface_alt']};
    }}
    QPushButton:disabled {{
        color: {c['text_muted']};
        background-color: {c['surface']};
        border-color: {c['border']};
    }}
    QPushButton#primary {{
        background-color: {c['accent']};
        color: {c['ink']};
        border: 1px solid {c['accent']};
        font-weight: 600;
    }}
    QPushButton#primary:hover {{
        background-color: {c['accent_hover']};
        border-color: {c['accent_hover']};
    }}
    QPushButton#primary:pressed {{
        background-color: {c['accent_hover']};
    }}
    QPushButton#primary:disabled {{
        background-color: {c['surface']};
        border-color: {c['border']};
        color: {c['text_muted']};
    }}
    QPushButton#danger {{
        background-color: {c['surface_alt']};
        color: {c['error']};
        border: 1px solid {c['border']};
        font-weight: 600;
    }}
    QPushButton#danger:hover {{
        background-color: {c['error_bg']};
        border-color: {c['error']};
    }}
    QPushButton#danger:disabled {{
        color: {c['text_muted']};
        background-color: {c['surface']};
        border-color: {c['border']};
    }}
    QPushButton#ghost {{
        background-color: transparent;
        border: 1px solid {c['border']};
        color: {c['text']};
    }}
    QPushButton#ghost:hover {{
        background-color: {c['hover']};
        border-color: {c['border_focus']};
    }}
    QFrame#sidebar {{
        background-color: {c['sidebar']};
        border-right: 1px solid {c['border']};
    }}
    QFrame#separator {{
        background-color: {c['border']};
        max-height: 1px;
        min-height: 1px;
        border: none;
    }}
    QPushButton#sidebar {{
        background-color: transparent;
        border: none;
        border-left: 3px solid transparent;
        border-radius: 6px;
        padding: 9px 12px;
        min-height: 22px;
        text-align: left;
        font-weight: 500;
        font-size: 13px;
        color: {c['text_muted']};
    }}
    QPushButton#sidebar:checked {{
        background-color: {c['surface']};
        border-left: 3px solid {c['accent']};
        color: {c['text']};
        font-weight: 600;
    }}
    QPushButton#sidebar:hover:!checked {{
        background-color: {c['hover']};
        color: {c['text']};
    }}
    QFrame#card {{
        background-color: {c['surface']};
        border: 1px solid {c['border']};
        border-radius: 8px;
    }}
    QFrame#card_flat {{
        background-color: {c['surface_alt']};
        border: 1px solid {c['border']};
        border-radius: 8px;
    }}
    QFrame#stat_tile {{
        background-color: {c['surface']};
        border: 1px solid {c['border']};
        border-radius: 8px;
    }}
    QFrame#stat_tile:hover {{
        border-color: {c['border_focus']};
    }}
    QTabWidget::pane {{
        border: none;
        background-color: transparent;
        margin-top: 8px;
    }}
    QTabBar::tab {{
        background-color: transparent;
        color: {c['text_muted']};
        border: none;
        border-bottom: 2px solid transparent;
        padding: 8px 16px;
        font-weight: 600;
        font-size: 13px;
        margin-right: 4px;
    }}
    QTabBar::tab:selected {{
        color: {c['text']};
        border-bottom: 2px solid {c['accent']};
    }}
    QTabBar::tab:hover:!selected {{
        color: {c['text']};
    }}
    QListWidget {{
        background-color: {c['surface']};
        border: 1px solid {c['border']};
        border-radius: 8px;
        outline: none;
        padding: 4px;
    }}
    QListWidget::item {{
        border: none;
        border-radius: 6px;
        padding: 8px 10px;
        background-color: transparent;
    }}
    QListWidget::item:selected {{
        background-color: {c['accent']};
        color: {c['ink']};
    }}
    QListWidget::item:hover {{
        background-color: {c['hover']};
    }}
    QHeaderView::section {{
        background-color: {c['surface_alt']};
        color: {c['text_muted']};
        border: none;
        border-bottom: 1px solid {c['border']};
        padding: 8px 10px;
        font-weight: 600;
        font-size: 11px;
        text-transform: uppercase;
        letter-spacing: 0.4px;
    }}
    QTableView, QTableWidget {{
        background-color: {c['surface']};
        alternate-background-color: {c['table_alt']};
        border: 1px solid {c['border']};
        border-radius: 8px;
        gridline-color: transparent;
        selection-background-color: {c['accent']};
        selection-color: {c['ink']};
        outline: none;
    }}
    QTableView::item, QTableWidget::item {{
        border: none;
        border-bottom: 1px solid {c['border']};
        padding: 6px 10px;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 8px;
        margin: 2px 0;
    }}
    QScrollBar::handle:vertical {{
        background: {c['border']};
        border-radius: 4px;
        min-height: 36px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: {c['text_muted']};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: transparent;
        height: 0px;
    }}
    QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QLineEdit {{
        background-color: {c['surface_alt']};
        border: 1px solid {c['border']};
        border-radius: 6px;
        padding: 5px 10px;
        color: {c['text']};
        min-height: 28px;
    }}
    QDateEdit {{
        min-width: 118px;
    }}
    QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover, QDateEdit:hover, QLineEdit:hover {{
        border-color: {c['border_focus']};
    }}
    QComboBox QAbstractItemView {{
        background-color: {c['surface']};
        color: {c['text']};
        border: 1px solid {c['border']};
        selection-background-color: {c['accent']};
        selection-color: {c['ink']};
    }}
    QCheckBox {{
        spacing: 8px;
    }}
    QCheckBox::indicator {{
        width: 18px;
        height: 18px;
        border: 1px solid {c['border']};
        border-radius: 5px;
        background-color: {c['surface_alt']};
    }}
    QCheckBox::indicator:checked {{
        background-color: {c['accent']};
        border-color: {c['accent']};
    }}
    QGroupBox {{
        border: 1px solid {c['border']};
        border-radius: 8px;
        margin-top: 16px;
        padding-top: 12px;
        background-color: {c['surface']};
        color: {c['text']};
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        left: 12px;
        padding: 0 6px;
        color: {c['text_muted']};
        font-size: 11px;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.5px;
    }}
    QStatusBar {{
        background-color: {c['sidebar']};
        color: {c['text_muted']};
        border-top: 1px solid {c['border']};
        font-size: 12px;
    }}
    QProgressBar {{
        background-color: {c['surface_alt']};
        border: none;
        border-radius: 4px;
        text-align: center;
        color: {c['text']};
        max-height: 6px;
        min-height: 6px;
    }}
    QProgressBar::chunk {{
        background-color: {c['accent']};
        border-radius: 4px;
    }}
    QToolTip {{
        background-color: {c['surface']};
        color: {c['text']};
        border: 1px solid {c['border']};
        border-radius: 6px;
        padding: 6px 8px;
        font-size: 11px;
    }}
    """


def dark_stylesheet() -> str:
    return _qss(DARK)


def light_stylesheet() -> str:
    return _qss(LIGHT)


def apply_theme(app: QApplication, dark: bool = True, high_contrast: bool = False) -> None:
    colors = palette_dict(dark=dark, high_contrast=high_contrast)
    app.setStyleSheet(_qss(colors))
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor(colors["window"]))
    palette.setColor(QPalette.WindowText, QColor(colors["text"]))
    palette.setColor(QPalette.Base, QColor(colors["surface"]))
    palette.setColor(QPalette.AlternateBase, QColor(colors["table_alt"]))
    palette.setColor(QPalette.Text, QColor(colors["text"]))
    palette.setColor(QPalette.Button, QColor(colors["surface_alt"]))
    palette.setColor(QPalette.ButtonText, QColor(colors["text"]))
    app.setPalette(palette)


def apply_windows_titlebar_theme(widget, dark: bool) -> None:
    """Apply native Windows 10/11 dark or light title bar via DWM."""
    if sys.platform != "win32" or widget is None:
        return
    try:
        hwnd = int(widget.winId())
        value = ctypes.c_int(1 if dark else 0)
        dwmapi = ctypes.windll.dwmapi
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (Win11 / Win10)
            res = dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)
            )
            if res == 0:
                break
    except Exception:
        pass


# ---------------------------------------------------------------------- #
# Widget helpers
# ---------------------------------------------------------------------- #


def make_card(parent=None) -> QFrame:
    card = QFrame(parent)
    card.setObjectName("card")
    card.setFrameShape(QFrame.NoFrame)
    return card


def make_flat_card(parent=None) -> QFrame:
    card = QFrame(parent)
    card.setObjectName("card_flat")
    card.setFrameShape(QFrame.NoFrame)
    return card


def add_shadow(widget, blur: float = 24, offset_y: float = 6, color_alpha: int = 80) -> None:
    """Kept for API compatibility; modern flat 1px-border cards omit heavy shadows."""
    return None


def status_badge_color(status: str, colors: dict) -> str:
    return {
        "pass": colors["success"],
        "warn": colors["warning"],
        "fail": colors["error"],
        "completed": colors["success"],
        "failed": colors["error"],
        "cancelled": colors["text_muted"],
        "running": colors["accent"],
        "pending": colors["text_muted"],
    }.get(status, colors["text_muted"])
