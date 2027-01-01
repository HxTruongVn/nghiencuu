"""Distribution and parity masks preserve the same physical numbered lattice."""
from dataclasses import asdict, replace

import pytest
from PIL import Image
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from studio.layout.settings import (
    BG_WHITE, CUSTOM, FIT_COVER, Settings, make_grid, max_slots,
)
from studio.layout.render import compose_preview, render_sheet, render_template
from studio.ui.grid_tab import SlotGridTabWidget


def settings(**kwargs):
    s = Settings(slot_w=20, slot_h=15, slot_unit="px", cols=3, count=8,
                 margin=0, margin_left=5, margin_right=7,
                 margin_top=9, margin_bottom=11, gap_x=4, gap_y=3,
                 paper=CUSTOM, cv_unit="px", cv_w=113, cv_h=100)
    return replace(s, **kwargs)


@pytest.mark.parametrize("x,y", [(False,False),(True,False),(False,True),(True,True)])
def test_distribution_preserves_sizes_with_independent_axes(x, y):
    g = make_grid(settings(spread_x=x, spread_y=y))
    assert g.rect(0) == (5,9,25,24)
    assert g.rect(2)[2] == (106 if x else 73)
    assert g.rect(7)[3] == (89 if y else 60)
    assert g.clearances(113,100) == (5,9,7 if x else 40,11 if y else 40)
    assert g.extent() == (113 if x else 80,100 if y else 71)
    for i in range(g.count):
        l,t,r,b = g.rect(i)
        assert (r-l,b-t) == (20,15)
    if x:
        gaps = [g.rect(i+1)[0]-g.rect(i)[2] for i in range(2)]
        assert max(gaps)-min(gaps) <= 1
        assert sum(gaps) == 41
    if y:
        gaps = [g.rect(i+3)[1]-g.rect(i)[3] for i in (0,3)]
        assert max(gaps)-min(gaps) <= 1
        assert sum(gaps) == 35


def test_partial_row_and_single_slot_and_maximum():
    g = make_grid(settings(count=1, spread_x=True, spread_y=True))
    assert g.rect(0) == (45,41,65,56)
    assert g.clearances(113,100) == (45,41,48,44)
    assert max_slots(113,100,g) == (5,5)
    # Insufficient room never overlaps; extent exceeds canvas and export rejects.
    g = make_grid(settings(cv_w=50, spread_x=True))
    assert g.rect(0)[2] == g.rect(1)[0]
    assert g.extent()[0] == 72
    assert max_slots(50,100,g)[0] == 1


@pytest.mark.parametrize("angle", [0,90,180,270])
def test_parity_mask_preview_export_and_template(tmp_path, angle):
    s = settings(spread_x=True,spread_y=True)
    full = make_grid(s)
    g = make_grid(replace(s, even_cols=False, odd_rows=False))
    assert [i for i in range(g.count) if g.active(i)] == [3,5]
    assert g.active_count == 2
    assert [g.rect(i) for i in range(g.count)] == [full.rect(i) for i in range(full.count)]
    assert g.extent() == full.extent()
    paths = []
    for i in range(g.count):
        p = tmp_path / f"{i}.png"
        Image.new("RGB",(g.slot_w,g.slot_h),(40+i*10,50,80)).save(p)
        paths.append(p)
    seen = []
    def thumb(p):
        seen.append(p)
        return Image.open(p).copy()
    prev,boxes = compose_preview(paths,g,113,100,1,FIT_COVER,BG_WHITE,{},thumb,layout_rot_deg=angle)
    sheet = render_sheet(paths,g,113,100,BG_WHITE,FIT_COVER,layout_rot_deg=angle)
    template = render_template(g,113,100,angle)
    assert seen == [paths[3],paths[5]]
    for i,(l,t,r,b) in enumerate(boxes):
        center = ((l+r)//2,(t+b)//2)
        expected = (40+i*10,50,80) if g.active(i) else (255,255,255)
        assert prev.getpixel(center) == sheet.getpixel(center) == expected
        assert template.getpixel(center) == ((220,38,38) if g.active(i) else (255,255,255))


def test_ui_mask_selection_presets_and_export(tmp_path):
    app = QApplication.instance() or QApplication([])
    tab = SlotGridTabWidget()
    tab.show()
    app.processEvents()
    try:
        data = asdict(settings(spread_x=True,spread_y=True))
        tab.presets = {"base":data, "legacy":{k:v for k,v in data.items() if k not in tab.layout_flags},
                       "bad":dict(data, even_cols="False")}
        tab.cb_preset.addItems(["base","legacy","bad"])
        tab.cb_preset.setCurrentText("base")
        tab.apply_preset()
        assert not tab.inputs["gap_x"].isEnabled() and not tab.inputs["gap_y"].isEnabled()
        assert tab.settings().gap_x == 4
        p = tmp_path/"sample.png"
        Image.new("RGB",(20,15),(19,31,61)).save(p)
        tab.load_images([p])
        tab.custom_slots[(0,1)] = p
        tab.slot_rotations[(0,1)] = 90
        tab.redraw()
        pv = tab.pv_widget
        original = pv._slot_boxes.copy()
        pv.select_slot(1)
        tab.layout_flags["even_cols"].click()
        tab.redraw()
        assert pv.selected_slot == -1
        assert pv._slot_boxes == original
        assert (0,1) in tab.custom_slots and tab.slot_rotations[(0,1)] == 90
        tab.cycle_slot(1)
        assert pv.selected_slot == 0
        tab.cycle_slot(1)
        assert pv.selected_slot == 2
        l,t,r,b = pv._slot_boxes[1]
        pos = QPoint((pv.width()-pv._pixmap.width())//2+(l+r)//2,
                     (pv.height()-pv._pixmap.height())//2+(t+b)//2)
        QTest.mouseClick(pv,Qt.LeftButton,Qt.NoModifier,pos)
        assert pv.selected_slot == -1
        tab.layout_flags["even_cols"].click()
        tab.redraw()
        assert pv._slot_boxes == original
        assert pv.has_image(1)
        tab.layout_flags["even_cols"].setChecked(False)
        tab.layout_flags["odd_cols"].setChecked(False)
        tab.redraw()
        with pytest.raises(ValueError,match="Tất cả ô"):
            tab.prepare_job()
        tab.cb_preset.setCurrentText("bad")
        assert not tab.layout_flags["odd_cols"].isChecked()
        tab.cb_preset.setCurrentText("legacy")
        assert tab.settings().odd_cols and tab.settings().even_cols
        assert tab.inputs["gap_x"].isEnabled() and tab.inputs["gap_y"].isEnabled()
        assert tab.settings().gap_x == 4
        tab.layout_flags["spread_x"].setChecked(True)
        tab.layout_flags["even_rows"].setChecked(False)
        tab.ed_preset_name.setText("new")
        tab.save_preset()
        assert tab.presets["new"]["spread_x"] is True
        assert tab.presets["new"]["even_rows"] is False
        tab.ed_out_dir.setText(str(tmp_path))
        _,g,_,_,_ = tab.prepare_job()
        assert g.active_count == 5
    finally:
        tab.close()
        app.processEvents()
