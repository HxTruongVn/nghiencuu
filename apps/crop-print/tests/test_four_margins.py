from dataclasses import asdict

import pytest
from PIL import Image
from PySide6.QtWidgets import QApplication

from studio.layout.settings import (
    Settings, Grid, CUSTOM, BG_WHITE, FIT_COVER, make_grid, max_slots,
)
from studio.layout.render import compose_preview, render_sheet, render_template, rotate_box
from studio.ui.grid_tab import SlotGridTabWidget
from studio.data.storage import load_presets


def settings():
    return Settings(slot_w=30, slot_h=20, slot_unit="px", count=4, cols=2,
                    margin=2, margin_left=11, margin_top=13,
                    margin_right=17, margin_bottom=19, gap_x=5, gap_y=7,
                    paper=CUSTOM, cv_unit="px", cv_w=128, cv_h=120)


def test_legacy_margin_and_asymmetric_maximum():
    legacy = make_grid(Settings(slot_w=30, slot_h=20, slot_unit="px",
                                count=4, cols=2, margin=2, gap_x=5, gap_y=7))
    old_grid = Grid(30,20,2,4,2,5,7)
    assert legacy.margins() == (2,2,2,2)
    assert legacy.rect(3) == old_grid.rect(3)
    assert legacy.extent() == old_grid.extent()
    g = make_grid(settings())
    assert g.margins() == (11,13,17,19)
    assert g.rect(0) == (11,13,41,33)
    assert g.rect(3) == (46,40,76,60)
    assert g.extent() == (93,79)
    assert max_slots(120,100,g) == (2,2)
    assert max_slots(128,120,g) == (3,3)
    assert max_slots(10,120,g)[0] == 0
    assert g.clearances(120,100) == (11,13,44,40)
    assert g.clearances(120,100,90) == (40,11,13,44)


@pytest.mark.parametrize("angle", [0,90,180,270])
def test_preview_export_and_template_use_same_edges(tmp_path, angle):
    g = make_grid(settings())
    p = tmp_path / "tile.png"
    color = (18,73,130)
    Image.new("RGB", (30,20), color).save(p)
    paths = [p] * g.count
    cw,ch = 128,120
    preview, boxes = compose_preview(paths,g,cw,ch,1,FIT_COVER,BG_WHITE,{},
                                    lambda path: Image.open(path).copy(), layout_rot_deg=angle)
    sheet = render_sheet(paths,g,cw,ch,BG_WHITE,FIT_COVER,layout_rot_deg=angle)
    template = render_template(g,cw,ch,angle)
    assert sheet.size == preview.size == template.size
    left,top = min(b[0] for b in boxes), min(b[1] for b in boxes)
    right,bottom = max(b[2] for b in boxes), max(b[3] for b in boxes)
    assert (left,top,sheet.width-right,sheet.height-bottom) == g.clearances(cw,ch,angle)
    # All four paper clearances are real blank raster, not merely labels.
    for x,y in ((left-1,top), (left,top-1), (right, bottom-1), (right-1,bottom)):
        assert sheet.getpixel((x,y)) == preview.getpixel((x,y)) == (255,255,255)
    for i,(x,y,r,b) in enumerate(boxes):
        center=((x+r)//2,(y+b)//2)
        # Check a sample outside the preview's slot-number annotation.
        _,_,r0,b0 = g.rect(i)
        sample=rotate_box((r0-3,b0-3,r0-2,b0-2),cw,ch,angle)[:2]
        assert sheet.getpixel(sample)==preview.getpixel(sample)==color
        assert template.getpixel(center)==(220,38,38)


@pytest.mark.parametrize("key,value", [("margin_right",-1), ("margin_top",float("nan")),
                                         ("margin_bottom",float("inf"))])
def test_reject_invalid_margins(key,value):
    s=settings()
    setattr(s,key,value)
    with pytest.raises(ValueError):
        make_grid(s)


def test_ui_preset_migration_equal_and_fill_max(tmp_path):
    app=QApplication.instance() or QApplication([])
    tab=SlotGridTabWidget()
    tab.show()
    app.processEvents()
    try:
        legacy=asdict(settings())
        for key in ("margin_left","margin_top","margin_right","margin_bottom"):
            legacy.pop(key)
        legacy["margin"]=9
        current=asdict(settings())
        bad=dict(current,margin_right=-1,auto_rotate=True)
        tab.presets={"legacy":legacy,"current":current,"bad":bad}
        tab.cb_preset.blockSignals(True)
        tab.cb_preset.clear()
        tab.cb_preset.addItems(["legacy","current","bad"])
        tab.cb_preset.blockSignals(False)
        tab.cb_preset.setCurrentText("legacy")
        tab.apply_preset()
        assert tab.settings().margins() == (9,9,9,9)
        tab.cb_preset.setCurrentText("current")
        assert tab.settings().margins() == (11,13,17,19)
        tab.cb_preset.setCurrentText("bad")
        assert tab.settings().margins() == (11,13,17,19)
        assert not tab.chk_auto_rotate.isChecked()
        assert tab.margin_section.text()=="Lề giấy · px"
        tab.fill_max()
        assert (tab.settings().cols,tab.settings().count)==(3,9)
        tab.ed_out_dir.setText(str(tmp_path))
        _, g, cw, ch, _ = tab.prepare_job()
        assert g.extent() == (128,106)
        assert g.clearances(cw,ch)==(11,13,17,33)  # 14 unused pixels at bottom
        tab._set_val("margin_left","6")
        tab.btn_equal_margins.click()
        assert tab.settings().margins() == (6,6,6,6)
        # Not locked: each edge can still be edited after equality action.
        tab._set_val("margin_bottom","8")
        assert tab.settings().margins() == (6,6,6,8)
        tab.ed_preset_name.setText("four")
        tab.save_preset()
        saved=load_presets()["four"]
        assert (saved["margin_left"],saved["margin_top"],saved["margin_right"],saved["margin_bottom"]) == (6,6,6,8)
    finally:
        tab.close()
        app.processEvents()
