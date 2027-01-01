"""One window-local keyboard dispatcher. No Windows/global keyboard hook."""
from collections import defaultdict, deque
from dataclasses import dataclass
from time import monotonic

from PySide6.QtCore import QEvent, QObject, QTimer, Qt, qVersion
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QWidget, QAbstractSpinBox, QLineEdit, QTextEdit, QPlainTextEdit,
    QComboBox, QKeySequenceEdit, QLabel,
)

PORTABLE = QKeySequence.SequenceFormat.PortableText


def canonical(key):
    return QKeySequence(key).toString(PORTABLE)


def event_key(event):
    """Normalize reverse Tab, keypad modifiers and shifted + on real keyboards."""
    modifiers = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
    key = event.key()
    if key == Qt.Key_Backtab:
        key = Qt.Key_Tab
        modifiers |= Qt.ShiftModifier
    if key == Qt.Key_Plus and modifiers == Qt.ShiftModifier:
        modifiers = Qt.NoModifier
    return canonical(int(key) | modifiers.value)


def plain_key(event):
    modifiers = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
    if modifiers == Qt.ShiftModifier and event.key() in (
        Qt.Key_Plus, Qt.Key_Tab, Qt.Key_Backtab
    ):
        return True
    if modifiers:
        return False
    key = event.key()
    return (32 <= key <= 126 or key in (
        Qt.Key_Delete, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Tab, Qt.Key_Backtab,
        Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down,
        Qt.Key_PageUp, Qt.Key_PageDown, Qt.Key_Home, Qt.Key_End,
    ))


@dataclass
class Binding:
    target: object
    tab: int | None
    canvas: QWidget | None = None
    repeat: bool = False

    def active(self, index, focus):
        if self.tab is not None and index != self.tab:
            return False
        if self.canvas is not None:
            return focus is self.canvas and self.canvas.isVisible()
        return self.target.isVisible() if hasattr(self.target, "isVisible") else self.target.parent().isVisible()

    def available(self):
        if isinstance(self.target, QShortcut):
            return self.target.parent().isVisible() and self.target.parent().isEnabled()
        return self.target.isEnabled()

    def invoke(self):
        if isinstance(self.target, QShortcut):
            self.target.activated.emit()
        else:
            self.target.trigger()


class ShortcutMode(QObject):
    """Qt receives keystrokes; we select exactly one command for this window."""
    def __init__(self, owner, display=None):
        super().__init__(owner)
        self.owner = owner
        self.enabled = True
        self.label = QLabel(owner)
        self.display = display or self._display
        self.by_key = defaultdict(list)
        self.tracing = False
        self.trace = deque(maxlen=80)
        self.trace_start = monotonic()
        self.edit_delegated = 0
        self.heartbeat = QTimer(self)
        self.heartbeat.setInterval(250)
        self.heartbeat.timeout.connect(self._heartbeat)
        self.heartbeat_at = monotonic()
        app = QApplication.instance()
        app.focusChanged.connect(self._focus)
        app.installEventFilter(self)
        self._focus(None, app.focusWidget())

    def bind_action(self, action, label, keys=None, tab=None):
        keys = (keys,) if isinstance(keys, str) else tuple(keys or ())
        action.setProperty("keyNames", [canonical(k) for k in keys])
        self.set_action_title(action, label)
        # Display shortcuts in menus, without registering a second native Qt
        # shortcut path. Mouse/menu activation still uses the same QAction.
        action.setShortcuts([])
        binding = Binding(action, tab)
        for key in keys:
            self.by_key[canonical(key)].append(binding)

    @staticmethod
    def set_action_title(action, label):
        action.setProperty("commandTitle", label)
        keys = action.property("keyNames") or []
        action.setText(label + ("\t" + " / ".join(keys) if keys else ""))

    def attach_local(self):
        """Standalone canvases keep Qt shortcuts; hosted canvases have one router."""
        for shortcut in self.owner.findChildren(QShortcut):
            if not shortcut.property("commandLabel") or shortcut.property("managed"):
                continue
            parent = shortcut.parent()
            index = next((i for i in range(self.owner.tabs.count())
                          if self.owner.tabs.widget(i).isAncestorOf(parent)
                          or self.owner.tabs.widget(i) is parent), None)
            if index is None:
                continue
            canvas = parent if shortcut.context() == Qt.WidgetShortcut else None
            binding = Binding(shortcut, index, canvas, shortcut.autoRepeat())
            shortcut.setProperty("managed", True)
            shortcut.setEnabled(False)
            self.by_key[canonical(shortcut.key())].append(binding)

    def _display(self, label, state):
        label.setText({"on": "F8 · Phím đơn bật", "off": "F8 · Phím đơn tắt",
                       "typing": "Đang nhập · F6 về ảnh"}[state])

    @staticmethod
    def _editing(widget):
        while widget is not None:
            if isinstance(widget, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox,
                                   QKeySequenceEdit)):
                return True
            if isinstance(widget, QComboBox) and widget.isEditable():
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

    def toggle_trace(self):
        self.tracing = not self.tracing
        if self.tracing:
            self.trace.clear()
            self.edit_delegated = 0
            self.trace_start = monotonic()
            self.heartbeat_at = self.trace_start
            self.heartbeat.start()
            self.owner.statusBar().showMessage("Chẩn đoán phím bật · thử các phím lỗi rồi chọn Sao chép chẩn đoán.")
        else:
            self.heartbeat.stop()
            self.owner.statusBar().showMessage("Chẩn đoán phím tắt. Có thể sao chép kết quả.")

    def _heartbeat(self):
        now = monotonic()
        gap = now - self.heartbeat_at
        self.heartbeat_at = now
        if self.tracing and gap >= 0.8:
            self.trace.append(f"{now-self.trace_start:6.2f}s | UI delay {gap:.2f}s")

    def _record(self, key, focus, result):
        if not self.tracing:
            return
        # Never record input characters or their sequence when editing a form.
        # Only known application commands, focus type, tab and dispatch result.
        elapsed = monotonic() - self.trace_start
        self.trace.append(f"{elapsed:6.2f}s | tab={self.owner.tabs.currentIndex()+1} | "
                          f"focus={type(focus).__name__} | F8={'on' if self.enabled else 'off'} | "
                          f"{key} | {result}")

    def report(self):
        import platform
        import hashlib
        from pathlib import Path
        try:
            fingerprint = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12]
        except OSError:
            fingerprint = "unavailable"
        return "\n".join([
            f"Crop Print · router {fingerprint} · {platform.system()} {platform.release()} · Qt {qVersion()} · {QApplication.platformName()}",
            "Chỉ ghi lệnh trong ứng dụng, không ghi nội dung nhập liệu. "
            "dispatch = đã gọi lệnh, không khẳng định tác vụ thành công; UI delay = luồng giao diện xử lý chậm.",
            f"Đã nhường nhập liệu (chỉ đếm, không ghi phím): {self.edit_delegated}",
            *self.trace,
        ])

    def copy_trace(self):
        QApplication.clipboard().setText(self.report())
        self.owner.statusBar().showMessage("Đã sao chép chẩn đoán phím.")

    def eventFilter(self, target, event):
        kind = event.type()
        if kind not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            return False
        if not isinstance(target, QWidget) or target.window() is not self.owner:
            return False
        if QApplication.activePopupWidget() or QApplication.activeModalWidget():
            return False
        focused = QApplication.focusWidget()
        focus = focused if focused and focused.window() is self.owner and (
            focused is target or target.isAncestorOf(focused)) else target
        editing = self._editing(focus)
        key = event_key(event)
        plain = plain_key(event)
        mods = event.modifiers() & ~Qt.KeypadModifier
        # A closed picker must not swallow workspace letters. Preserve its
        # native arrow, number, space and popup navigation.
        picker = isinstance(focus, QComboBox) and not editing
        if picker and plain and not (Qt.Key_A <= event.key() <= Qt.Key_Z):
            return False
        native_edit = editing and (plain or
            (mods == Qt.ShiftModifier and 32 <= event.key() <= 126) or
            key in ("Ctrl+Z", "Ctrl+Y", "Ctrl+A", "Ctrl+X", "Ctrl+C", "Ctrl+V",
                    "Ctrl+Up", "Ctrl+Down", "Ctrl+Left", "Ctrl+Right"))
        if native_edit or (plain and not self.enabled):
            if self.tracing and native_edit and kind == QEvent.Type.KeyPress and target is focus:
                self.edit_delegated += 1
            if kind == QEvent.Type.ShortcutOverride and plain:
                # Prevent stray Qt shortcuts, still deliver normal widget input.
                event.accept()
                return True
            if kind == QEvent.Type.KeyPress and key in self.by_key and not editing and target is focus:
                self._record(key, focus, "blocked:F8")
                if 32 < event.key() <= 126 and not event.isAutoRepeat():
                    self.owner.statusBar().showMessage("Phím đơn đang tắt · F8 để bật lại.", 1800)
            return False

        matches = [b for b in self.by_key.get(key, ())
                   if b.active(self.owner.tabs.currentIndex(), focus)]
        if not matches:
            if kind == QEvent.Type.KeyPress and key in self.by_key and not editing and target is focus:
                self._record(key, focus, "blocked:context")
                if not event.isAutoRepeat() and any(
                    b.canvas is not None and b.tab == self.owner.tabs.currentIndex()
                    for b in self.by_key[key]
                ):
                    self.owner.statusBar().showMessage("F6 về vùng ảnh để dùng phím " + key, 2000)
            return False

        # Override is only a reservation; execute exactly once on KeyPress.
        event.accept()
        if kind == QEvent.Type.ShortcutOverride:
            return True
        if len(matches) != 1:
            self._record(key, focus, "blocked:ambiguous")
            self.owner.statusBar().showMessage(f"Trùng phím {key}. Không thực thi.")
            return True
        binding = matches[0]
        if event.isAutoRepeat() and not binding.repeat:
            return True
        if not binding.available():
            self._record(key, focus, "blocked:disabled")
            return True
        self._record(key, focus, "dispatch")
        binding.invoke()
        return True


def bind_local(widget, key, label, callback, *, repeat=False, workspace=False):
    """Define one canvas command; the main window takes ownership at startup."""
    shortcut = QShortcut(QKeySequence(key), widget)
    shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut if workspace else Qt.ShortcutContext.WidgetShortcut)
    shortcut.setAutoRepeat(repeat)
    shortcut.setProperty("commandLabel", label)
    shortcut.activated.connect(callback)
    return shortcut
