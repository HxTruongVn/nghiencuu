"""Regression tests exercise the actual window, not a replacement shortcut."""
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import pytest

from studio.ui.main_window import HxTruongMainWindow
from studio.ui.command_palette import commands, normalized


@pytest.fixture
def window():
    app = QApplication.instance() or QApplication([])
    win = HxTruongMainWindow()
    win.show()
    win.activateWindow()
    app.processEvents()
    yield win
    win.close()
    app.processEvents()


def press(widget, key, modifiers=Qt.NoModifier):
    widget.setFocus()
    QApplication.processEvents()
    QTest.keyClick(widget, key, modifiers)
    QApplication.processEvents()


def test_canvas_geometry_does_not_take_form_navigation(window, monkeypatch):
    crop = window.crop_tab
    calls = []
    monkeypatch.setattr(crop, "cycle_candidate", lambda n: calls.append(("frame", n)))
    monkeypatch.setattr(crop.canvas, "nudge", lambda x,y: calls.append(("corner", x, y)))
    # Tab on checkbox must move focus; arrows on combo must not move corners.
    press(crop.chk_full, Qt.Key_Tab)
    assert QApplication.focusWidget() is not crop.chk_full
    press(crop.cb_filter, Qt.Key_Right)
    assert not calls
    press(crop.canvas, Qt.Key_Tab)
    press(crop.canvas, Qt.Key_Right)
    press(crop.canvas, Qt.Key_Left, Qt.ShiftModifier)
    assert calls == [("frame", 1), ("corner", 1, 0), ("corner", -10, 0)]
    press(crop.canvas, Qt.Key_F8)
    calls.clear()
    press(crop.canvas, Qt.Key_Tab, Qt.ShiftModifier)
    assert not calls
    press(crop.canvas, Qt.Key_Right)
    assert not calls
    press(crop.canvas, Qt.Key_F8)


def test_space_and_enter_do_not_save_from_form(window, monkeypatch):
    crop = window.crop_tab
    calls = []
    # Trigger the real save button (same action as F2).
    crop.btn_crop_save.clicked.disconnect()
    crop.btn_crop_save.clicked.connect(lambda: calls.append("save"))
    was = crop.chk_full.isChecked()
    press(crop.chk_full, Qt.Key_Space)
    assert crop.chk_full.isChecked() != was
    press(crop.ed_out, Qt.Key_Return)
    assert not calls
    press(crop.canvas, Qt.Key_Return)
    press(crop.canvas, Qt.Key_S, Qt.ControlModifier)
    press(crop.canvas, Qt.Key_F2)
    assert calls == ["save"] * 3


def test_grid_shortcuts_and_focus(window, monkeypatch):
    grid = window.grid_tab
    calls=[]
    monkeypatch.setattr(grid, "nav", lambda n: calls.append(n))
    monkeypatch.setattr(grid, "print_last", lambda: calls.append("print"))
    press(window, Qt.Key_2, Qt.AltModifier)
    assert window.tabs.currentIndex() == 1
    press(grid.ed_out_dir, Qt.Key_F6)
    assert QApplication.focusWidget() is grid.pv_widget
    press(grid.pv_widget, Qt.Key_D)
    press(grid.pv_widget, Qt.Key_PageUp)
    press(grid.pv_widget, Qt.Key_P, Qt.ControlModifier)
    assert calls == [1, -1, "print"]
    press(grid.pv_widget, Qt.Key_F8)
    press(grid.pv_widget, Qt.Key_D)
    press(grid.pv_widget, Qt.Key_P, Qt.ControlModifier)
    assert calls == [1, -1, "print", "print"]


def test_help_derived_from_active_commands(window):
    crop = commands(window)
    assert any("Khung tiếp theo" in c.label and "Tab" in c.keys for c in crop)
    assert any("Tìm trong khung" in c.label and "B" in c.keys for c in crop)
    assert not any("In các tờ vừa xuất" in c.label for c in crop)
    window.tabs.setCurrentIndex(1)
    grid = commands(window)
    assert any("In các tờ vừa xuất" in c.label and "Ctrl+P" in c.keys for c in grid)
    assert not any("Khung tiếp theo" in c.label for c in grid)
    assert normalized("Xếp phôi Đã cắt") == "xep phoi da cat"


def test_no_duplicate_registered_scope(window):
    # Every visible shortcut should be unique within each tab. Canvas keys
    # may also be used by native widgets but must not compete with menu keys.
    for tab in (0,1):
        window.tabs.setCurrentIndex(tab)
        QApplication.processEvents()
        keys = {}
        for command in commands(window, include_buttons=False):
            for key in command.keys.split(" / ") if command.keys else []:
                assert key not in keys, (tab, key, command.label, keys.get(key))
                keys[key] = command.label

def test_shift_typing_does_not_rotate_sheet(window, monkeypatch):
    grid = window.grid_tab
    calls = []
    monkeypatch.setattr(grid, "on_empty_canvas_clicked", lambda *args: calls.append(args))
    window.tabs.setCurrentIndex(1)
    field = grid.ed_out_dir
    field.clear()
    press(field, Qt.Key_X, Qt.ShiftModifier)
    press(field, Qt.Key_C, Qt.ShiftModifier)
    assert field.text().lower() == "xc" and not calls
    press(grid.pv_widget, Qt.Key_X, Qt.ShiftModifier)
    assert calls == [(True, -90)]


def test_palette_keyboard_selection(window, monkeypatch):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QDialog, QLineEdit, QListWidget
    called = []
    monkeypatch.setattr(window.grid_tab, "nav", lambda n: called.append(n))
    window.tabs.setCurrentIndex(1)

    def choose():
        dialog = QApplication.activeModalWidget()
        assert isinstance(dialog, QDialog)
        edit = dialog.findChild(QLineEdit)
        edit.setText("to sau")
        listing = dialog.findChild(QListWidget)
        assert listing.count() >= 1
        assert "Tờ sau" in listing.currentItem().text()
        QTest.keyClick(edit, Qt.Key_Return)

    window.grid_tab.pv_widget.setFocus()
    QApplication.processEvents()
    QTimer.singleShot(0, choose)
    QTest.keyClick(window.grid_tab.pv_widget, Qt.Key_K, Qt.ControlModifier)
    assert called == [1]
