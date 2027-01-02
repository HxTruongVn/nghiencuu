"""Test the unified router against real Qt window focus transitions."""
from PySide6.QtCore import Qt, QEvent
from PySide6.QtGui import QKeyEvent, QShortcut
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog
import pytest

from studio.ui.main_window import HxTruongMainWindow


@pytest.fixture
def win():
    app = QApplication.instance() or QApplication([])
    w = HxTruongMainWindow()
    w.show()
    w.activateWindow()
    app.processEvents()
    yield w
    w.close()
    app.processEvents()


def focus(widget):
    widget.setFocus()
    QApplication.processEvents()
    assert QApplication.focusWidget() is widget


def key(k, mods=Qt.NoModifier):
    widget = QApplication.focusWidget()
    assert widget is not None
    QTest.keyClick(widget, k, mods)
    QApplication.processEvents()


def test_one_registered_route_and_repeated_tab_changes(win, monkeypatch):
    crop, grid = win.crop_tab, win.grid_tab
    calls = []
    crop.btn_crop_save.clicked.disconnect()
    crop.btn_crop_save.clicked.connect(lambda: calls.append("crop"))
    grid.btn_export.clicked.disconnect()
    grid.btn_export.clicked.connect(lambda: calls.append("grid"))
    monkeypatch.setattr(crop, "goto", lambda index: calls.append("crop-nav"))
    monkeypatch.setattr(grid, "nav", lambda delta: calls.append("grid-nav"))
    mode = win.shortcut_mode
    assert all(not b.target.shortcuts() for values in mode.by_key.values()
               for b in values if not isinstance(b.target, QShortcut))
    assert all(not b.target.isEnabled() and b.target.property("managed")
               for values in mode.by_key.values() for b in values
               if isinstance(b.target, QShortcut))
    focus(crop.canvas)
    for _ in range(8):
        key(Qt.Key_F2)
        key(Qt.Key_D)
        key(Qt.Key_2, Qt.AltModifier)
        assert win.tabs.currentIndex() == 1
        focus(grid.ed_out_dir)
        key(Qt.Key_F2)  # function keys still work while editing
        key(Qt.Key_F6)
        assert QApplication.focusWidget() is grid.pv_widget
        key(Qt.Key_D)
        key(Qt.Key_1, Qt.AltModifier)
        assert win.tabs.currentIndex() == 0
        key(Qt.Key_F6)
    assert calls == ["crop", "crop-nav", "grid", "grid-nav"] * 8


def test_keystroke_reservation_repeat_and_input_privacy(win, monkeypatch):
    crop = win.crop_tab
    mode = win.shortcut_mode
    calls = []
    crop.btn_crop_save.clicked.disconnect()
    crop.btn_crop_save.clicked.connect(lambda: calls.append("save"))
    monkeypatch.setattr(crop, "goto", lambda index: calls.append("nav"))
    focus(crop.canvas)
    key(Qt.Key_F12)
    assert mode.tracing and mode.heartbeat.isActive()
    mode.heartbeat_at -= 1.0
    mode._heartbeat()
    assert "UI delay" in mode.report()
    c = crop.canvas
    QApplication.sendEvent(c, QKeyEvent(QEvent.ShortcutOverride, Qt.Key_F2, Qt.NoModifier))
    assert not calls
    QApplication.sendEvent(c, QKeyEvent(QEvent.KeyPress, Qt.Key_F2, Qt.NoModifier))
    QApplication.sendEvent(c, QKeyEvent(QEvent.KeyPress, Qt.Key_F2, Qt.NoModifier, "", True))
    assert calls == ["save"]
    key(Qt.Key_F8)
    key(Qt.Key_D)
    assert calls == ["save"]
    assert "D | blocked:F8" in mode.report()
    key(Qt.Key_F8)
    field = crop.ed_out
    focus(field)
    field.clear()
    before = len(mode.trace)
    QTest.keyClicks(field, "privateAdFileName123")
    assert field.text() == "privateAdFileName123"
    assert len(mode.trace) == before
    assert "private" not in mode.report().lower()
    key(Qt.Key_F2)
    assert calls == ["save", "save"]
    assert "F2 | dispatch" in mode.report()
    mode.copy_trace()
    assert QApplication.clipboard().text() == mode.report()
    key(Qt.Key_F12)
    assert not mode.heartbeat.isActive()
    last = len(mode.trace)
    key(Qt.Key_F2)
    assert len(mode.trace) == last


def test_focus_scope_modal_and_native_undo(win, monkeypatch):
    crop = win.crop_tab
    calls = []
    monkeypatch.setattr(crop, "cycle_candidate", lambda d: calls.append(("frame",d)))
    monkeypatch.setattr(crop.canvas, "zoom_center", lambda n: calls.append(("zoom",n)))
    crop.btn_crop_save.clicked.disconnect()
    crop.btn_crop_save.clicked.connect(lambda: calls.append(("save",1)))
    focus(crop.ed_out)
    crop.ed_out.clear()
    QTest.keyClicks(crop.ed_out, "abc")
    key(Qt.Key_Z, Qt.ControlModifier)
    assert crop.ed_out.text() == ""
    import numpy as np
    crop.canvas.cur_img = np.zeros((60,80,3), np.uint8)
    focus(crop.table)
    key(Qt.Key_V)  # task-level drawing works without first clicking canvas
    assert crop.canvas.drawing
    assert QApplication.focusWidget() is crop.canvas
    crop.cancel_or_stop()
    key(Qt.Key_Tab)
    key(Qt.Key_Backtab, Qt.ShiftModifier)
    key(Qt.Key_Plus, Qt.ShiftModifier)
    assert calls == [("frame",1), ("frame",-1), ("zoom",1.25)]
    dialog = QDialog(win)
    dialog.setModal(True)
    dialog.show()
    dialog.activateWindow()
    QApplication.processEvents()
    # Even artificially targeting the owner while modal must not run commands.
    QTest.keyClick(crop.canvas, Qt.Key_F2)
    assert calls[-1] == ("zoom",1.25)
    dialog.close()


def test_trace_inactive_tab_never_dispatches(win, monkeypatch):
    mode = win.shortcut_mode
    focus(win.grid_tab.pv_widget) if win.tabs.currentIndex() == 1 else focus(win.crop_tab.canvas)
    key(Qt.Key_F12)
    key(Qt.Key_2, Qt.AltModifier)
    key(Qt.Key_F6)
    scope = len(mode.trace)
    key(Qt.Key_V)
    assert not win.crop_tab.canvas.drawing
    assert len(mode.trace) >= scope
    assert "V | blocked:context" in mode.report()


def test_navigation_after_picker_and_edit(win, monkeypatch):
    calls = []
    crop, grid = win.crop_tab, win.grid_tab
    monkeypatch.setattr(crop, "goto", lambda i: calls.append(i - crop.idx))
    monkeypatch.setattr(grid, "nav", lambda step: calls.append(step))
    for index, preview in enumerate((crop.canvas, grid.pv_widget)):
        win.tabs.setCurrentIndex(index)
        QApplication.processEvents()
        assert QApplication.focusWidget() is preview
        calls.clear()
        focus(crop.cb_filter if index == 0 else grid.cb_arrange)
        key(Qt.Key_A)
        key(Qt.Key_D)
        assert calls == [-1, 1]
        field = win.destinations.currentWidget()
        focus(field)
        field.clear()
        QTest.keyClicks(field, "ad")
        assert field.text() == "ad" and calls == [-1, 1]
        key(Qt.Key_F8)
        key(Qt.Key_F6)
        assert QApplication.focusWidget() is preview
        key(Qt.Key_D)
        key(Qt.Key_PageDown, Qt.ControlModifier)
        assert calls == [-1, 1, 1]
        key(Qt.Key_F8)
        key(Qt.Key_PageUp)
        assert calls == [-1, 1, 1, -1]


def test_sheet_keys_and_space_scope(win):
    crop, grid = win.crop_tab, win.grid_tab
    saved = []
    crop.btn_crop_save.clicked.disconnect()
    crop.btn_crop_save.clicked.connect(lambda: saved.append(True))
    focus(crop.canvas)
    key(Qt.Key_Space)
    assert saved == [True]
    key(Qt.Key_2, Qt.AltModifier)
    key(Qt.Key_N, Qt.ControlModifier)
    assert grid.extra_blank_sheets == 1
    key(Qt.Key_N, Qt.ControlModifier | Qt.ShiftModifier)
    assert grid.extra_blank_sheets == 0
    assert saved == [True]


def test_help_groups():
    from studio.ui.command_palette import key_group
    assert key_group("Ctrl+PgUp") == "Tổ hợp"
    assert key_group("F6") == "Chức năng"
    assert key_group("F") == key_group("Shift+Tab") == "Phím đơn · F8"


def test_help_filters_live_keys(win):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QComboBox, QListWidget
    results = []

    def inspect():
        dialog = QApplication.activeModalWidget()
        try:
            group = dialog.findChild(QComboBox)
            listing = dialog.findChild(QListWidget)
            for i in (1, 2, 3):
                group.setCurrentIndex(i)
                results.append([listing.item(j).text() for j in range(listing.count())])
        finally:
            dialog.reject()

    QTimer.singleShot(0, inspect)
    key(Qt.Key_F1)
    assert any("F2" in line for line in results[0])
    assert any("Ảnh sau" in line and "PgDown" in line for line in results[1])
    assert not any("Ctrl+" in line for line in results[1])
    assert any("Ctrl+PgDown" in line for line in results[2])
    assert any("Ctrl+K" in line for line in results[2])
