"""Search the commands that actually exist in the active workspace.

Do not maintain a second hard-coded shortcut table. Explicit menu/button
activation is independent of F8; Qt still owns ordinary form navigation.
"""
from dataclasses import dataclass
import unicodedata
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractButton, QComboBox, QDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QVBoxLayout,
)


def normalized(text):
    return "".join(ch for ch in unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
                   if not unicodedata.combining(ch))


def title(text):
    return text.replace("&&", "\0").replace("&", "").replace("\0", "&")


@dataclass
class Command:
    label: str
    keys: str
    enabled: Callable[[], bool]
    invoke: Callable[[], None]

    @property
    def display(self):
        return self.label + ("   —   " + self.keys if self.keys else "")


def commands(window, *, include_buttons=True):
    result = []
    window.external_apps.refresh()
    for menu_action in window.menuBar().actions():
        menu = menu_action.menu()
        if not menu or not menu_action.isVisible():
            continue
        for action in menu.actions():
            if action.isSeparator() or not action.isVisible():
                continue
            if include_buttons and action is window.palette_action:
                continue
            seq = " / ".join(action.property("keyNames") or [])
            label = action.property("commandTitle") or action.text()
            result.append(Command(title(menu.title()) + " › " + title(label), seq,
                                  lambda a=action: a.isEnabled() and a.isVisible(),
                                  action.trigger))
    active = window.tabs.currentWidget()
    grouped = {}
    for shortcut in active.findChildren(QShortcut):
        label = shortcut.property("commandLabel")
        if not label or not shortcut.parent().isVisible():
            continue
        key = shortcut.key().toString(QKeySequence.SequenceFormat.NativeText)
        # Multiple aliases must appear as one command.
        if label in grouped:
            grouped[label].keys += " / " + key
        else:
            scope = "Vùng ảnh" if shortcut.context() == Qt.WidgetShortcut else "Cắt ảnh"
            command = Command(scope + " › " + str(label), key,
                              lambda s=shortcut: (s.property("managed") or s.isEnabled()) and s.parent().isVisible() and s.parent().isEnabled(),
                              shortcut.activated.emit)
            result.append(command)
            grouped[label] = command
    if include_buttons:
        # Include actual controls, even those without a dedicated shortcut.
        # Hidden/collapsed controls are accessed by opening their section first.
        for button in active.findChildren(QAbstractButton):
            caption = button.property("uiIconCaption") or button.text()
            if not button.isVisible() or not caption:
                continue
            label = title(caption)
            tip = button.toolTip()
            if len(label) <= 2 and tip:
                label = tip
            result.append(Command("Điều khiển › " + label, "",
                                  lambda b=button: b.isEnabled() and b.isVisible(), button.click))
    return result


class SearchField(QLineEdit):
    def __init__(self, listing):
        super().__init__()
        self.listing = listing

    def keyPressEvent(self, event):
        if not event.modifiers() and event.key() in (Qt.Key_Up, Qt.Key_Down):
            step = -1 if event.key() == Qt.Key_Up else 1
            row = self.listing.currentRow() + step
            while 0 <= row < self.listing.count():
                if self.listing.item(row).flags() & Qt.ItemFlag.ItemIsEnabled:
                    self.listing.setCurrentRow(row)
                    break
                row += step
            event.accept()
            return
        super().keyPressEvent(event)


def key_group(key):
    if key.startswith(("Ctrl+", "Alt+", "Shift+")) and key != "Shift+Tab":
        return "Tổ hợp"
    if key == "Esc" or (key.startswith("F") and key[1:].isdigit()):
        return "Chức năng"
    return "Phím đơn · F8"


def show_commands(window, *, help_only=False):
    all_commands = commands(window, include_buttons=not help_only)
    dialog = QDialog(window)
    dialog.setWindowTitle(("Phím tắt" if help_only else "Tìm chức năng") + " · "
                          + ("Cắt ảnh" if window.tabs.currentIndex() == 0 else "Xếp phôi"))
    dialog.resize(680, 500)
    dialog.setModal(True)
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel("F8 bật/tắt phím đơn · F6 về vùng ảnh. "
                            "Tab và mũi tên điều khiển ô nhập ngoài vùng ảnh."))
    listing = QListWidget()
    edit = SearchField(listing)
    edit.setPlaceholderText("Tìm tên hoặc phím (có dấu hoặc không)…")
    layout.addWidget(edit)
    if help_only:
        group = QComboBox()
        group.addItems(["Tất cả phím", "Chức năng", "Phím đơn · F8", "Tổ hợp"])
        layout.addWidget(group)
    layout.addWidget(listing)
    selected = []

    def refresh():
        listing.clear()
        query = normalized(edit.text())
        for index, command in enumerate(all_commands):
            if help_only and not command.keys and "F8" not in command.label:
                continue
            display = command.display
            if help_only and group.currentIndex():
                keys = [k for k in command.keys.split(" / ") if key_group(k) == group.currentText()]
                if not keys:
                    continue
                display = command.label + "   —   " + " / ".join(keys)
            if query not in normalized(display):
                continue
            item = QListWidgetItem(display)
            item.setData(Qt.ItemDataRole.UserRole, index)
            if not command.enabled():
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
            listing.addItem(item)
        for row in range(listing.count()):
            if listing.item(row).flags() & Qt.ItemFlag.ItemIsEnabled:
                listing.setCurrentRow(row)
                break

    def choose():
        item = listing.currentItem()
        if help_only or item is None:
            return
        command = all_commands[item.data(Qt.ItemDataRole.UserRole)]
        if command.enabled():
            selected.append(command)
            dialog.accept()

    if help_only:
        group.currentIndexChanged.connect(refresh)
    edit.textChanged.connect(refresh)
    edit.returnPressed.connect(choose)
    listing.itemActivated.connect(lambda _item: choose())
    refresh()
    edit.setFocus()
    dialog.exec()
    dialog.deleteLater()
    if selected and selected[0].enabled():
        selected[0].invoke()
