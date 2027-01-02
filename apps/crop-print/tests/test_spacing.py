from dataclasses import replace

import pytest
from PIL import Image
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer

from studio.layout.render import render_sheet, compose_preview, render_template
from studio.layout.settings import Settings, make_grid, canvas_px, max_slots
from studio.ui.grid_tab import SlotGridTabWidget
from studio.ui.nested_editor import checked_grid


@pytest.mark.parametrize("right,gap,left", [(0,0,0),(1,0,1),(2,0,0),(0,3,0),(1,3,2)])
def test_contact_and_pixels(right, gap, left, tmp_path):
    s = Settings(slot_unit="mm", slot_w=30, slot_h=40, count=2, cols=2, dpi=254,
                 gap_x=gap, spacing={"slots":{"A1":[0,0,right,0], "B1":[left,0,0,0]}})
    g = checked_grid(s)
    a, b = g.rect(0), g.rect(1)
    assert b[0]-a[2] == (right+gap+left)*10
    assert a[2]-a[0] == b[2]-b[0] == 300
    im = Image.new("RGB",(16,16),"black")
    path = tmp_path/"tile.png"
    im.save(path)
    paths = [path,path]
    preview, boxes = compose_preview(paths,g,900,500,1,s.fit,s.bg,{},lambda _:im)
    assert boxes == [a,b]
    output = render_sheet(paths,g,900,500,s.bg,s.fit)
    template = render_template(g,900,500)
    for image in (output,template):
        white = (255,255,255)
        assert image.getpixel((a[2]-1,200)) != white
        assert image.getpixel((b[0],200)) != white
        assert all(image.getpixel((x,200)) == white for x in range(a[2], b[0]))


def test_flexible_limits():
    s = Settings(slot_unit="mm", slot_w=62, slot_h=40, dpi=254, margin=10,
                 count=3, cols=3, gap_x=3, spacing={"caps":[5,5]})
    g = make_grid(s)
    assert max_slots(*canvas_px(s), g)[0] == 3
    assert g.gap_x == 20 and g.extent()[0] == 2100
    spread = make_grid(replace(s, count=2, cols=2, spread_x=True))
    assert spread.rect(1)[0]-spread.rect(0)[2] == 50
    assert spread.rect(0)[0] == 405
    bordered = make_grid(replace(s, spacing={"border":[1,0,1,0],"caps":[5,5]}))
    assert max_slots(*canvas_px(s),bordered)[0] == 2
    assert bordered.gap_x == 0 and bordered.rect(1)[0]-bordered.rect(0)[2] == 20


def test_repeat_and_mixed():
    s = Settings(formula="A1=(3*4);B1=(3*4)", gap_x=.3, gap_y=.3, dpi=254,
                 repeat_design=True, spacing={"border":[.5,1,.5,2],"caps":[5,5]})
    g = checked_grid(s)
    assert g.copies == (3,6)
    assert g.rect(1)[0]-g.rect(0)[2] == 10
    assert g.rect(2)[0]-g.rect(1)[2] == 30
    assert g.rect(6)[1]-g.rect(0)[3] == 60
    stepped = checked_grid(replace(s, repeat_limit=2))
    assert stepped.copy_count == 2 and stepped.rect(2)[0]-stepped.rect(1)[2] == 40
    mixed = checked_grid(replace(s, formula="", edits=(("template",[1],1,1),),repeat_design=False))
    assert mixed.rect(1)[0]-mixed.rect(0)[2] == 40
    assert mixed.rect(3)[1]-mixed.rect(0)[3] == 60


def test_saved_spacing_and_reset():
    app = QApplication.instance() or QApplication([])
    tab = SlotGridTabWidget()
    tab.redraw()
    tab.pv_widget.select_slot(0)
    def edit():
        d = app.activeModalWidget()
        d.local.click()
        d.edges[2].setValue(1.5)
        d.flex.click()
        d.accept()
    QTimer.singleShot(0,edit)
    tab.btn_spacing.click()
    assert tab.spacing["slots"]["A1"][2] == 1.5
    tab.ed_preset_name.setText("Viền")
    tab.save_preset()
    tab.close()
    other = SlotGridTabWidget()
    other.cb_preset.setCurrentText("Viền")
    assert other.spacing["slots"]["A1"][2] == 1.5
    other.presets["old"] = {"count": 2, "cols": 2}
    other.cb_preset.addItem("old")
    other.cb_preset.setCurrentText("old")
    assert other.spacing is None
    other.close()


def test_split_merge_and_unequal_rows():
    s = Settings(slot_w=12.6, slot_h=4, count=2, cols=1, gap_x=.3, gap_y=0,
                 dpi=254, edits=(("wide", [0,1], 1,3),),
                 spacing={"border":[1,2,1,2], "slots":{"A1/A1/B1":[2,0,1,0]}})
    g = checked_grid(s)
    assert g.rect(1)[0]-g.rect(0)[2] == 60
    assert g.rect(3)[1]-g.rect(0)[3] == 40
    merged = checked_grid(replace(s, edits=s.edits+(("merge",[1,2],1,1),)))
    assert merged.count == 5
    assert merged.rect(1)[0]-merged.rect(0)[2] == 50
    assert merged.rect(1)[2]-merged.rect(1)[0] == 630
    with pytest.raises(ValueError):
        checked_grid(replace(s, spacing={"slots":{"?":[0,0,0,0]}}))
