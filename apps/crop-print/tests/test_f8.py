import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt, QEvent
from PySide6.QtGui import QKeyEvent, QShortcut
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog
from studio.ui.main_window import HxTruongMainWindow


def test_crop_and_grid_f8():
    app = QApplication.instance() or QApplication([])
    win = HxTruongMainWindow()
    win.show()
    win.activateWindow()
    app.processEvents()
    gate = win.shortcut_mode
    fired = []
    canvas = win.crop_tab.canvas
    shortcut = QShortcut("J", win)
    shortcut.activated.connect(lambda: fired.append("J"))
    win.grid_tab.nav = lambda step: fired.append(step)
    try:
        canvas.setFocus()
        QTest.keyClick(canvas, Qt.Key_J)
        assert fired == ["J"]
        QTest.keyClick(canvas, Qt.Key_F8)
        assert not gate.enabled
        app.sendEvent(canvas, QKeyEvent(QEvent.KeyPress, Qt.Key_F8, Qt.NoModifier, "", True))
        assert not gate.enabled
        QTest.keyClick(canvas, Qt.Key_J)
        QTest.keyClick(canvas, Qt.Key_V)
        assert not canvas.drawing and fired == ["J"]
        QTest.keyClick(canvas, Qt.Key_2, Qt.AltModifier)
        assert win.tabs.currentIndex() == 1
        QTest.keyClick(win, Qt.Key_D)
        assert fired == ["J"]
        QTest.keyClick(win, Qt.Key_F8)
        QTest.keyClick(win, Qt.Key_D)
        assert fired == ["J", 1]
        edit = win.destinations.currentWidget()
        edit.setFocus()
        edit.clear()
        QTest.keyClicks(edit, "bad123")
        assert edit.text() == "bad123" and fired == ["J", 1]
        assert "nhập" in gate.label.text()
        QTest.keyClick(edit, Qt.Key_F8)
        assert not gate.enabled
        QTest.keyClick(edit, Qt.Key_F8)
        assert gate.enabled
        dialog = QDialog(win)
        dialog.show()
        dialog.activateWindow()
        app.processEvents()
        QTest.keyClick(dialog, Qt.Key_F8)
        assert gate.enabled
        dialog.close()
    finally:
        win.close()
        app.processEvents()
