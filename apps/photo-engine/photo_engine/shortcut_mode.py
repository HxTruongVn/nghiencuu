"""Session-local F8 policy. Leave normal input, the OS and IME untouched."""
from PySide6.QtCore import QEvent, QObject, Qt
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
            if isinstance(widget, QComboBox) and widget.isEditable():
                return True
            widget = widget.parentWidget()
        return False

    def _focus(self, old, now):
        state = "off" if not self.enabled else "typing" if self._editing(now) else "on"
        self.display(self.label, state)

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
        if event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier:
            return False
        key = event.key()
        if key == Qt.Key.Key_F8:
            if kind == QEvent.Type.KeyPress and not event.isAutoRepeat():
                self.enabled = not self.enabled
                self._focus(None, QApplication.focusWidget())
            event.accept()
            return True
        if kind != QEvent.Type.ShortcutOverride:
            return False
        if self.enabled and not self._editing(target):
            return False
        if (32 <= key <= 126 or key in (Qt.Key.Key_Delete, Qt.Key.Key_Return,
                Qt.Key.Key_Enter, Qt.Key.Key_Tab, Qt.Key.Key_Left, Qt.Key.Key_Right,
                Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown)):
            # Accept only ShortcutOverride. Qt still delivers native key events
            # to focus controls (typing, delete, cursor movement, tab traversal).
            event.accept()
            return True
        return False
