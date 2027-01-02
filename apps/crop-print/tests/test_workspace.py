import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from studio.ui.main_window import HxTruongMainWindow
from studio.data.storage import load_session


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    app = QApplication.instance() or QApplication([])
    win = HxTruongMainWindow()
    win.resize(1040, 660)
    win.show()
    win.activateWindow()
    app.processEvents()
    yield win
    win.close()
    app.processEvents()


def test_crop_to_sheet(window, tmp_path):
    source = tmp_path / "ảnh.png"
    Image.new("RGB", (360, 480), "teal").save(source)
    crop, grid = window.crop_tab, window.grid_tab
    crop.load_path(str(source))
    crop.use_full_image()
    grid.ed_out_dir.setText(str(tmp_path / "sheets"))
    assert window.destinations.currentWidget() is crop.ed_out
    QTest.keyClick(window, Qt.Key.Key_F2)
    assert len(window.cropped_list) == 1, window.statusBar().currentMessage()
    output = window.cropped_list[0]
    assert output.parent == tmp_path / "cropped"
    window.send_button.click()
    assert grid.images == [output]
    assert window.destinations.currentWidget() is grid.ed_out_dir
    QTest.keyClick(window, Qt.Key.Key_R, Qt.KeyboardModifier.ControlModifier)
    for _ in range(500):
        if not grid.working:
            break
        QTest.qWait(20)
    assert not grid.working and grid.last_saved, window.statusBar().currentMessage()
    assert not grid._print_after
    for sheet in grid.last_saved:
        assert sheet.parent == tmp_path / "sheets"
        with Image.open(sheet) as image:
            image.verify()
    window.tabs.setCurrentIndex(0)
    assert crop.ed_out.text() == str(output.parent)


def test_context(window):
    grid = window.grid_tab
    window.tabs.setCurrentIndex(1)
    grid.cancel_event.clear()
    QTest.keyClick(window, Qt.Key.Key_Escape)
    assert grid.cancel_event.is_set()
    window.tabs.setCurrentIndex(0)
    grid.cancel_event.clear()
    QTest.keyClick(window, Qt.Key.Key_Escape)
    assert not grid.cancel_event.is_set()
    window.status_action.trigger()
    assert not load_session()["show_status"]
    assert window.statusBar().isHidden()
    window.send_button.click()
    assert window.tabs.currentIndex() == 0
    assert window.notice_timer.isActive()


@pytest.mark.parametrize("choice", ["Hủy", "Thêm ảnh mới", "Thay danh sách"])
def test_transfer(window, tmp_path, choice):
    grid = window.grid_tab
    a, b = tmp_path / "a.jpg", tmp_path / "b.jpg"
    for path in (a, b):
        Image.new("RGB", (60, 80)).save(path)
    grid.load_images([b])
    grid.sheet_rotations[0] = 90
    window.cropped_list = [a, b, tmp_path / "missing.jpg"]

    def choose():
        box = QApplication.activeModalWidget()
        assert isinstance(box, QMessageBox)
        next(button for button in box.buttons() if button.text() == choice).click()

    QTimer.singleShot(0, choose)
    window.send_button.click()
    assert window.tabs.currentIndex() == int(choice != "Hủy")
    assert grid.images == {"Hủy": [b], "Thêm ảnh mới": [b, a], "Thay danh sách": [a, b]}[choice]
    assert grid.sheet_rotations == ({} if choice == "Thay danh sách" else {0: 90})


def test_destination_and_shortcuts(window, monkeypatch):
    crop, grid = window.crop_tab, window.grid_tab
    opened = []
    monkeypatch.setattr(crop, "pick_out", lambda: opened.append("crop"))
    monkeypatch.setattr(grid, "pick_out", lambda: opened.append("grid"))
    QTest.mouseDClick(crop.ed_out, Qt.MouseButton.LeftButton)
    window.tabs.setCurrentIndex(1)
    QTest.mouseDClick(grid.ed_out_dir, Qt.MouseButton.LeftButton)
    assert opened == ["crop", "grid"]
    calls = []
    monkeypatch.setattr(grid, "start_export", lambda print_after: calls.append(print_after))
    QTest.keyClick(window, Qt.Key.Key_F2)
    QTest.keyClick(window, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    grid.btn_export.setEnabled(False)
    QTest.keyClick(window, Qt.Key.Key_F2)
    assert calls == [False, False]


def test_missing_and_busy(window, tmp_path):
    window.cropped_list = [tmp_path / "missing.jpg"]
    window.send_button.click()
    assert window.tabs.currentIndex() == 0
    window.grid_tab.working = True
    window.send_button.click()
    assert window.tabs.currentIndex() == 0
    window.grid_tab.working = False
    window.grid_tab.ed_out_dir.clear()
    with pytest.raises(ValueError, match="Lưu vào"):
        window.grid_tab.prepare_job()



def test_external_layout_and_programs(window, tmp_path, monkeypatch):
    from studio.app import open_inputs
    from studio.data.storage import save_session
    from unittest.mock import Mock
    folder = tmp_path / "Ảnh mới"
    folder.mkdir()
    paths = [folder / "1.jpg", folder / "2.jpg"]
    for path in paths:
        Image.new("RGB", (70, 90)).save(path)
    open_inputs(window, ["--layout", str(paths[1]), str(folder)])
    grid = window.grid_tab
    assert window.tabs.currentIndex() == 1
    assert grid.images == paths[::-1] and not window.crop_tab.items
    grid.list_widget.selectAll()
    program = tmp_path / "Photo Master.exe"
    program.touch()
    save_session({"photo_master": str(program), "external_editor": str(program)})
    spawn = Mock()
    monkeypatch.setattr("studio.ui.external_apps.subprocess.Popen", spawn)
    menu = window.external_apps
    menu.refresh()
    menu.actions()[0].trigger()
    assert spawn.call_args.args[0] == [str(program), "--standalone"]
    assert QApplication.clipboard().text() == " ".join(f'"{p}"' for p in paths[::-1])
    menu.open_editor()
    assert spawn.call_args.args[0] == [str(program), *map(str, paths[::-1])]
    assert not spawn.call_args.kwargs["shell"]
    menu.forget()
    assert not load_session()["photo_master"]


def test_external_cancel(window, tmp_path, monkeypatch):
    from studio.app import open_inputs
    path = tmp_path / "mẫu.png"
    Image.new("RGB", (120, 150)).save(path)
    open_inputs(window, [str(path)])
    assert window.crop_tab.cur.path == path
    menu = window.external_apps
    monkeypatch.setattr(menu, "choose", lambda key: "")
    QApplication.clipboard().setText("keep")
    menu.open_master()
    assert QApplication.clipboard().text() == "keep"


def test_workspace_modes_theme_and_panels(window):
    from PySide6.QtWidgets import QScrollArea
    from studio.ui.theme import THEMES
    for key in THEMES:
        window.change_theme(key, remember=True)
        assert window.theme_choices.checkedAction().data() == load_session()["theme"] == key
    window.modes.button(1).click()
    assert window.tabs.currentIndex() == 1
    QApplication.processEvents()
    assert window.grid_tab.findChild(QScrollArea).horizontalScrollBar().maximum() == 0
    QTest.keyClick(window, Qt.Key.Key_1, Qt.KeyboardModifier.AltModifier)
    assert window.modes.checkedId() == 0
    QTest.keyClick(window, Qt.Key.Key_F3)
    assert window.crop_tab.sources.isHidden() and window.grid_tab.sources.isHidden()
    crop = window.crop_tab
    crop.advanced.click()
    assert crop.ed_margin.isVisible()
    crop.ed_margin.setText("3")
    window._reset_layout()
    assert not crop.sources.isHidden()
    assert not crop.ed_margin.isVisible() and crop.ed_margin.text() == "3"
    assert not load_session()["section_advanced"]


def test_manager_cancel(window):
    from PySide6.QtWidgets import QDialog
    from studio.data.storage import save_session
    save_session({"photo_master": "original"})
    def cancel():
        dialog = QApplication.activeModalWidget()
        assert isinstance(dialog, QDialog)
        dialog.reject()
    QTimer.singleShot(0, cancel)
    window.external_apps.manage()
    assert load_session()["photo_master"] == "original"


def test_menu_paths_and_workspace_scope(window):
    from studio.ui.command_palette import commands, title

    def paths():
        return {cmd.label: cmd for cmd in commands(window, include_buttons=False)}

    assert "Đơn vị" not in [title(a.text()) for a in window.menuBar().actions()]
    crop = paths()
    assert "Hiển thị › Khôi phục bố cục" in crop
    assert "Ứng dụng ngoài › Quản lý liên kết…" in crop
    assert "Tệp › Thêm ảnh" not in crop
    assert "Cắt ảnh › Vẽ khung mới" in crop
    assert not window.grid_tab.btn_export_print.isVisible()
    crop["Hiển thị › Phân tích khung"].invoke()
    assert window.crop_tab.details.isChecked()
    crop["Hiển thị › Đơn vị › mm"].invoke()
    assert window.grid_tab.unit == window.crop_tab.unit == "mm"
    window.tabs.setCurrentIndex(1)
    grid = paths()
    assert "Hiển thị › Phân tích khung" not in grid
    assert "Hiển thị › Đơn vị › cm" in grid
    assert "Điều hướng › Ô phôi sau" in grid
    assert "Tệp › Thêm ảnh" in grid
    assert "Xếp phôi › Ảnh nguồn › Hoàn tác thứ tự" in grid
    assert "Xếp phôi › Xoay › Xoay cả tờ trái" in grid
    assert window.grid_tab.btn_export_print.isVisible()
    grid["Hiển thị › Giao diện › Tối"].invoke()
    assert window.theme_choices.checkedAction().data() == "dark"
    window.tabs.setCurrentIndex(0)
    assert not any(k.startswith("Xếp phôi ›") for k in paths())
