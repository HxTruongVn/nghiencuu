"""Icons remain local, readable in each theme and linked to actual shortcuts."""
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QPushButton, QAbstractButton
import pytest

from studio.ui.icon_set import ASSETS, themed_icon, set_icon
from studio.ui.main_window import HxTruongMainWindow
from studio.ui.command_palette import commands


@pytest.fixture
def window():
    app=QApplication.instance() or QApplication([])
    win=HxTruongMainWindow();win.show();win.activateWindow()
    app.processEvents()
    yield win
    win.close()
    app.processEvents()


def test_vendored_assets_and_theme_colors(window):
    paths=list(ASSETS.glob("*.svg"))
    assert paths and (ASSETS/"LICENSE").is_file()
    assert all("currentColor" in p.read_text() for p in paths)
    buttons=[b for b in window.findChildren(QAbstractButton) if b.property("uiIconName")]
    assert len(buttons)>=40
    for theme in ("light","dark","ocean","green"):
        window.change_theme(theme)
        assert all(not b.icon().isNull() for b in buttons)
        icon=themed_icon("rotate-ccw",theme)
        assert not icon.pixmap(18,18,QIcon.Mode.Disabled).isNull()
        assert not icon.pixmap(18,18,QIcon.Mode.Normal,QIcon.State.On).isNull()
    light=themed_icon("rotate-ccw","light").pixmap(18,18).toImage()
    dark=themed_icon("rotate-ccw","dark").pixmap(18,18).toImage()
    assert light != dark


def test_tooltips_are_live_and_icon_only_commands_still_searchable(window):
    crop,grid=window.crop_tab,window.grid_tab
    assert crop.draw_button.text()=="" and crop.draw_button.accessibleName()=="Vẽ khung mới"
    assert crop.draw_button.property("uiIconKeys")==["V"]
    assert "(V)" in crop.draw_button.toolTip()
    assert grid.btn_slot_left.property("uiIconKeys")==["X"]
    assert grid.btn_unassign_slot.property("uiIconKeys")==["Del"] or grid.btn_unassign_slot.property("uiIconKeys")==["Delete"]
    assert grid.btn_contents_right.property("uiIconKeys")==["Alt+C"]
    assert grid.btn_sheet_left.property("uiIconKeys")==["Shift+X"]
    assert "Enter" in crop.btn_crop_save.toolTip()
    assert "Enter" not in grid.btn_export.toolTip()
    # Every annotated key must correspond to an actually registered command.
    for button in window.findChildren(QAbstractButton):
        for key in button.property("uiIconKeys") or []:
            assert key in window.shortcut_mode.by_key
    window.tabs.setCurrentIndex(1)
    found=commands(window)
    assert any(c.label=="Điều khiển › Xoay ô chọn trái 90°" for c in found)
    assert any(c.label=="Điều khiển › Gán ảnh vào ô chọn" for c in found)


def test_missing_svg_preserves_text_fallback(window):
    button=QPushButton("Vừa")
    set_icon(button,"not-present","Vừa khung nhìn",only=True)
    assert button.icon().isNull()
    assert button.text()=="Vừa"
    assert button.toolTip()=="Vừa khung nhìn"
