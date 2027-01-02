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
        assert d.edges[2].suffix() == " cm"
        d.edges[2].setValue(0.15)  # 1.5 mm in the shared display unit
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


@pytest.mark.parametrize("mode,space,expected", [
    ("total", 100, 5), ("total", 65, 3), ("total", 64, 2), ("auto", 100, 38)
])
def test_total_distance(mode, space, expected):
    # 1 mm outer edges, 1+1 mm inside. Width excludes the two paper margins.
    options = {"mode":mode, "border":[1]*4}
    if mode == "total":
        options["caps"] = [5,5]
    s = Settings(slot_unit="mm", slot_w=30, slot_h=40, count=2, cols=2, dpi=254,
                 cv_w=space+20, margin=10, spacing=options)
    g = checked_grid(s)
    assert g.rect(1)[0]-g.rect(0)[2] == expected*10
    assert g.rect(0)[0] >= 110 and g.rect(1)[2] <= (space+9)*10
    assert g.rect(1)[2]-g.rect(1)[0] == 300


def test_distinct_borders_and_colors(tmp_path):
    from studio.layout.render import save_sheet
    s = Settings(slot_unit="mm", slot_w=30, slot_h=40, count=3, cols=3, dpi=254,
                 cv_w=130, cv_h=60, margin=5,
                 spacing={"mode":"total","caps":[5,5],"border":[1]*4,"color":"#ff0000",
                          "slots":{"B1":[2,1,3,1],"C1":[1]*4},
                          "styles":{"B1":{"color":"#0000ff"},"C1":{"color":"transparent"}}})
    g = checked_grid(s)
    assert [g.rect(i+1)[0]-g.rect(i)[2] for i in range(2)] == [50,50]
    with pytest.raises(ValueError, match="Trần"):
        checked_grid(replace(s, spacing={**s.spacing, "caps":[3,5]}))
    im = Image.new("RGB",(16,16),"black")
    path = tmp_path/"tile.png"
    im.save(path)
    paths = [path]*3
    w,h = canvas_px(s)
    preview, _ = compose_preview(paths,g,w,h,1,s.fit,s.bg,{},lambda _:im)
    out = render_sheet(paths,g,w,h,s.bg,s.fit)
    a,b,c = [g.rect(i) for i in range(3)]
    y = a[1] + 100
    for img in (preview,out):
        assert img.getpixel((a[2]+9,y))[:3] == (255,0,0)
        assert img.getpixel((a[2]+10,y))[:3] == (255,255,255)
        assert img.getpixel((b[0]-20,y))[:3] == (0,0,255)
        assert img.getpixel((b[0]+15,y))[:3] == (0,0,0)
    save_sheet(out, tmp_path/"sheet.png","PNG",254,95)
    with Image.open(tmp_path/"sheet.png") as png:
        assert png.getpixel((c[0]-1,y))[3] == 0
        assert png.getpixel((c[0]-11,y))[3] == 255
    rotated = render_sheet(paths,g,w,h,s.bg,s.fit,layout_rot_deg=90)
    assert rotated.getpixel((h-1-y,a[2]+9))[:3] == (255,0,0)


def test_percent_repeat_and_capacity():
    s = Settings(slot_unit="mm", slot_w=40, slot_h=60, dpi=254, count=2, cols=2,
                 spacing={"unit":"%","border":[2.5]*4,"mode":"total","caps":[5,5]})
    g = checked_grid(s)
    assert g.borders[0] == (10,10,10,10)
    assert max_slots(1250,2000,g)[0] == 2
    mixed = checked_grid(replace(s,formula="A1=(40*60);B1=(20*30)",repeat_design=True))
    assert mixed.borders == ((10,)*4,(5,)*4)
    assert mixed.rect(2)[0]-mixed.rect(1)[2] == 50
    assert mixed.rect(1)[0]-mixed.rect(0)[2] == 15


def test_edit_style_and_old_caps():
    from studio.ui.spacing_dialog import SpacingDialog
    app = QApplication.instance() or QApplication([])
    settings = Settings(spacing={"caps":[6,6],"border":[1]*4})
    d = SpacingDialog(None, settings, "A1")
    assert d.mode.currentData() == "legacy"
    d.accept()
    assert make_grid(replace(settings, spacing=d.result_spacing)).rect(1) == make_grid(settings).rect(1)
    d.mode.setCurrentIndex(1)
    d.common_style[0].setChecked(True)
    d.common[0].setValue(2.5)
    d.common_style[1].setCurrentIndex(2)
    d.accept()
    assert d.result_spacing["mode"] == "auto" and "caps" not in d.result_spacing
    assert d.result_spacing["color"] == "#000000"
    assert d.result_spacing["border"] == [2.5]*4
    d.close()
    app.processEvents()
