"""Preview click must be inert except selection; edits are explicit tools."""
from PIL import Image
from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import pytest

from studio.ui.main_window import HxTruongMainWindow
from studio.layout.settings import make_grid


@pytest.fixture
def window(tmp_path):
    app=QApplication.instance() or QApplication([])
    win=HxTruongMainWindow(); win.show(); win.activateWindow()
    win.tabs.setCurrentIndex(1)
    paths=[]
    for i in range(10):
        p=tmp_path/f"{i}.png"
        Image.new("RGB",(80,120),(i*20,60,90)).save(p); paths.append(p)
    win.grid_tab.load_images(paths)
    win.grid_tab.redraw()
    app.processEvents()
    yield win
    win.close()
    app.processEvents()


def click_slot(grid, index, button=Qt.LeftButton, mods=Qt.NoModifier):
    pv=grid.pv_widget
    l,t,r,b=pv._slot_boxes[index]
    ox=(pv.width()-pv._pixmap.width())//2
    oy=(pv.height()-pv._pixmap.height())//2
    QTest.mouseClick(pv, button, mods, QPoint(ox+(l+r)//2,oy+(t+b)//2))


def test_mouse_only_selects_and_hover_does_not_render(window, monkeypatch):
    grid=window.grid_tab
    pv=grid.pv_widget
    positions=grid.pv_widget._slot_boxes.copy()
    redraws=[]
    monkeypatch.setattr(grid,"redraw",lambda: redraws.append(1))
    click_slot(grid,0)
    assert pv.selected_slot==0
    assert grid.btn_slot_left.isEnabled()
    assert not grid.btn_unassign_slot.isEnabled()
    click_slot(grid,1,Qt.RightButton)
    assert pv.selected_slot==0
    click_slot(grid,2,Qt.LeftButton,Qt.ControlModifier)
    assert pv.selected_slot==2
    QTest.mouseMove(pv,QPoint(10,10))
    QTest.mouseClick(pv,Qt.LeftButton,Qt.ControlModifier,QPoint(3,3))
    QTest.mouseClick(pv,Qt.RightButton,Qt.NoModifier,QPoint(3,3))
    assert pv.selected_slot==-1
    assert not grid.slot_rotations and not grid.sheet_rotations and not grid.custom_slots
    assert positions==pv._slot_boxes
    assert not redraws


def test_explicit_tools_and_keyboard_actions(window):
    grid=window.grid_tab
    pv=grid.pv_widget
    click_slot(grid,0)
    grid.btn_slot_left.click()
    assert grid.slot_rotations=={(0,0):270}
    assert not grid.sheet_rotations and pv.selected_slot==0
    QTest.keyClick(pv,Qt.Key_C)
    assert not grid.slot_rotations
    grid.btn_contents_right.click()
    assert len(grid.slot_rotations)==make_grid(grid.settings()).count
    assert all(v==90 for v in grid.slot_rotations.values())
    assert not grid.sheet_rotations
    grid.btn_sheet_left.click()
    assert grid.sheet_rotations=={0:270}
    assert all(v==90 for v in grid.slot_rotations.values())
    assert pv.selected_slot==0
    QTest.keyClick(pv,Qt.Key_Tab)
    assert pv.selected_slot==1
    click_slot(grid,0)
    grid.list_widget.setCurrentRow(2)
    grid.btn_assign_slot.click()
    assert grid.custom_slots[(0,0)]==grid.images[2]
    assert grid.btn_unassign_slot.isEnabled()
    grid.btn_unassign_slot.click()
    assert not grid.custom_slots and len(grid.images)==10
    grid.nav(1)
    assert pv.selected_slot==-1
    assert not grid.btn_slot_left.isEnabled() and not grid.btn_assign_slot.isEnabled()


def test_smaller_layout_keeps_but_does_not_export_hidden_assignment(window):
    grid=window.grid_tab
    grid.custom_slots[(0,7)] = grid.images[-1]
    grid._set_val("count","4")
    s=grid.settings()
    g=make_grid(s)
    sheets=grid._build_all_sheets(g,s)
    assert all(len(row)<=4 for row in sheets)
    assert grid.custom_slots[(0,7)]==grid.images[-1]


def test_assign_requires_unambiguous_source_and_busy_blocks(window):
    grid=window.grid_tab
    click_slot(grid,0)
    grid.list_widget.clearSelection()
    grid.assign_selected_slot()
    assert not grid.custom_slots
    grid.list_widget.item(0).setSelected(True)
    grid.list_widget.item(1).setSelected(True)
    grid.assign_selected_slot()
    assert not grid.custom_slots
    grid.working=True
    grid._update_preview_tools()
    assert not grid.btn_slot_right.isEnabled()
    grid.rotate_sheet(90)
    grid.rotate_selected_slot(90)
    assert not grid.sheet_rotations and not grid.slot_rotations
    grid.working=False
    grid._update_preview_tools()
