"""Session-local F8 policy. Leave normal input, the OS and IME untouched."""
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QWidget, QAbstractSpinBox, QLineEdit, QTextEdit, QPlainTextEdit,
    QComboBox, QKeySequenceEdit, QDialog, QLabel,
)


class ShortcutMode(QObject):
    def __init__(self, owner, display=None):
        super().__init__(owner)
        self.owner = owner
        self.enabled = True
        self.label = QLabel(owner)
        self.display = display or self._display
        app = QApplication.instance()
        app.focusChanged.connect(self._focus)
        app.installEventFilter(self)
        self._focus(None, app.focusWidget())

    def _display(self, label, state):
        label.setText({"on": "F8 · Phím đơn bật", "off": "F8 · Phím đơn tắt",
                       "typing": "F8 · Đang nhập"}[state])

    @staticmethod
    def _editing(widget):
        while widget is not None:
            if isinstance(widget, (QLineEdit, QTextEdit, QPlainTextEdit,
                                   QAbstractSpinBox, QKeySequenceEdit)):
                return True
            if isinstance(widget, QComboBox):
                return True
            widget = widget.parentWidget()
        return False

    def _focus(self, old, now):
        state = "off" if not self.enabled else "typing" if self._editing(now) else "on"
        self.display(self.label, state)

    def toggle(self):
        self.enabled = not self.enabled
        self._focus(None, QApplication.focusWidget())
        self.owner.statusBar().showMessage(self.label.text(), 3000)

    def eventFilter(self, target, event):
        kind = event.type()
        if kind not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            return False
        if not isinstance(target, QWidget) or QApplication.activePopupWidget():
            return False
        window = target.window()
        if window is not QApplication.activeWindow():
            return False
        # Separate workshop windows and editor dialogs may share the owner's policy.
        parent = window
        while parent is not None and parent is not self.owner:
            parent = parent.parentWidget()
        if parent is None or isinstance(target, QKeySequenceEdit):
            return False
        if isinstance(window, QDialog) and not window.property("editingWorkspace"):
            return False
        mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        key = event.key()
        if key == Qt.Key.Key_F8 and not mods:
            if kind == QEvent.Type.KeyPress and not event.isAutoRepeat():
                self.toggle()
            event.accept()
            return True
        # Shift used to type a symbol (e.g. +) or reverse Tab is not an
        # independent application chord. Ctrl/Alt and real Shift chords remain.
        editing = self._editing(target)
        shifted_plain = mods == Qt.KeyboardModifier.ShiftModifier and (
            key in (Qt.Key.Key_Plus, Qt.Key.Key_Tab, Qt.Key.Key_Backtab)
            or (editing and 32 <= key <= 126))
        if mods and not shifted_plain:
            return False
        if kind != QEvent.Type.ShortcutOverride:
            return False
        if self.enabled and not editing:
            return False
        if (32 <= key <= 126 or key in (Qt.Key.Key_Delete, Qt.Key.Key_Return,
                Qt.Key.Key_Enter, Qt.Key.Key_Tab, Qt.Key.Key_Backtab, Qt.Key.Key_Left, Qt.Key.Key_Right,
                Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown)):
            # Accept only ShortcutOverride. Qt still delivers native key events
            # to focus controls (typing, delete, cursor movement, tab traversal).
            event.accept()
            return True
        return False


def bind_local(widget, key, label, callback, *, repeat=False):
    """A canvas command must never consume navigation or typing in another widget."""
    shortcut = QShortcut(QKeySequence(key), widget)
    shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
    shortcut.setAutoRepeat(repeat)
    shortcut.setProperty("commandLabel", label)
    shortcut.activated.connect(callback)
    return shortcut
