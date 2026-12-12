"""Ctrl+K Command Palette for instant keyboard-first navigation and actions."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
)


class CommandPaletteDialog(QDialog):
    """Searchable modal command palette triggered by Ctrl+K."""

    def __init__(
        self,
        actions: list[tuple[str, str, str, Callable[[], None]]],
        parent=None,
    ):
        super().__init__(parent)
        self._actions = actions
        self.setWindowTitle("Quick Actions")
        self.setMinimumWidth(500)
        self.setMaximumHeight(420)
        self.setWindowFlags(Qt.Dialog)
        self.setObjectName("central")

        self._build_ui()
        self._populate("")

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        hint = QLabel("Quick Actions  •  Type to filter, Enter to run, Esc to close")
        hint.setObjectName("caption")
        layout.addWidget(hint)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search actions, tools, or pages…")
        self.search_input.installEventFilter(self)
        layout.addWidget(self.search_input)

        self.action_list = QListWidget()
        layout.addWidget(self.action_list, 1)

        self.search_input.textChanged.connect(self._populate)
        self.action_list.itemActivated.connect(self._run_selected_item)

    def _populate(self, query: str) -> None:
        needle = query.strip().lower()
        self.action_list.clear()
        for idx, (title, category, shortcut, _cb) in enumerate(self._actions):
            hay = f"{title} {category} {shortcut}".lower()
            if needle and needle not in hay:
                continue
            label = f"[{category}]  {title}"
            if shortcut:
                label += f"    ({shortcut})"
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, idx)
            self.action_list.addItem(item)
        if self.action_list.count() > 0:
            self.action_list.setCurrentRow(0)

    def _run_selected_item(self, item: QListWidgetItem | None) -> None:
        if item is None:
            return
        idx = item.data(Qt.UserRole)
        if idx is None or not (0 <= idx < len(self._actions)):
            return
        _title, _cat, _sc, callback = self._actions[idx]
        self.accept()
        callback()

    def eventFilter(self, obj, event) -> bool:
        if obj is self.search_input and isinstance(event, QKeyEvent) and event.type() == QKeyEvent.KeyPress:
            key = event.key()
            if key == Qt.Key_Down:
                row = self.action_list.currentRow()
                if row < self.action_list.count() - 1:
                    self.action_list.setCurrentRow(row + 1)
                return True
            if key == Qt.Key_Up:
                row = self.action_list.currentRow()
                if row > 0:
                    self.action_list.setCurrentRow(row - 1)
                return True
            if key in (Qt.Key_Return, Qt.Key_Enter):
                self._run_selected_item(self.action_list.currentItem())
                return True
            if key == Qt.Key_Escape:
                self.reject()
                return True
        return super().eventFilter(obj, event)
