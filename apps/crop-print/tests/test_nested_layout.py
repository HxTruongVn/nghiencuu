import pytest
from PIL import Image
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from studio.layout.nested import EXAMPLE, layout
from studio.layout.render import compose_preview, render_sheet, render_template
from studio.layout.settings import Settings, make_grid, BG_WHITE, FIT_COVER, MODE_SEQUENCE
from studio.ui.main_window import HxTruongMainWindow
from studio.ui.nested_editor import checked_grid


def test_reference_example_and_inheritance():
    result = layout(EXAMPLE, "mm", 254)
    assert (result.width, result.height) == (930, 1150)
    assert result.rects[3] == (480, 500, 880, 1100)
    assert result.addresses[3] == "A1/A2/B1"
    other = layout("B1(AA1=(1*1)[unit=cm];Z1=(10*20))[unit=mm;gap=1]", "px", 254)
    assert other.addresses == ("B1/Z1", "B1/AA1")
    assert other.rects == ((0,0,100,200),(110,0,210,100))


@pytest.mark.parametrize("source", [
    "A1=(0*1)", "A1=(-1*2)", "A1=(2*4);a1=(3*5)", "A1(A1=(2*2)",
    "A1=(1*1)[unit=bad]", "A1(A1=(1*1))[hideSlots=A2]", "A1=(1*1);",
    "A1(A1=(1*1))[gap=2;gap=3]", "A1=(1*2)[pad=1]", "A1=(1*1) extra",
    "A1("*33+"A1=(1*1)"+")"*33, "A1=(0.0001*1)"
])
def test_bad_formula(source):
    with pytest.raises(ValueError):
        layout(source, "cm", 300)


@pytest.mark.parametrize("mode,left", [("collapse",0), ("reserve",33)])
def test_mask_stable_slots(mode, left):
    source = "A1(A1=(30*20);B1=(40*30);A2=(15*20);B2=(25*30))"
    result = layout(source + f"[hideCols=A;hideRows=2;gap=3;hideMode={mode}]", "px", 300)
    assert result.enabled == (False,True,False,False)
    assert result.rects[1] == (left,0,left+40,30)
    assert result.addresses == layout(source, "px", 300).addresses


@pytest.mark.parametrize("rotation", [0,90,180,270])
def test_mixed_sizes_and_cached_image(tmp_path, rotation):
    p = tmp_path/"test.png"
    im = Image.new("RGB",(50,40),"blue")
    im.save(p)
    g = make_grid(Settings(formula="A1(A1=(30*40);B1=(40*60);A2=(10*10))[gap=3;hideRows=2]",
                           slot_unit="px", margin=4))
    assert g.extent() == (81,68)
    paths = [p,p,p]
    preview, boxes = compose_preview(paths,g,100,80,1,FIT_COVER,BG_WHITE,{p:1},lambda _:im,
                                     layout_rot_deg=rotation)
    rendered = render_sheet(paths,g,100,80,BG_WHITE,FIT_COVER,layout_rot_deg=rotation)
    template = render_template(g,100,80,rotation)
    assert preview.size == rendered.size == template.size
    assert dict((c,n) for n,c in rendered.getcolors())[(0,0,255)] == 3600
    for l,t,r,b in boxes[:2]:
        assert rendered.getpixel((r-1,b-1)) == (0,0,255)
        assert rendered.getpixel((r,b-1)) == (255,255,255)
        assert template.getpixel((r-1,b-1)) == (220,38,38)
        assert preview.getpixel((r-3,b-3)) == (0,0,255)


def test_invalid_paper_or_invisible():
    for text in ("A1=(300*40)", "A1(B1=(1*1))[hideSlots=B1]"):
        with pytest.raises(ValueError):
            checked_grid(Settings(formula=text))


def test_formula_ui_and_export(tmp_path):
    app = QApplication.instance() or QApplication([])
    w = HxTruongMainWindow()
    w.show()
    w.activateWindow()
    w.tabs.setCurrentIndex(1)
    grid = w.grid_tab
    app.processEvents()
    try:
        grid._set_val("dpi","100")
        grid._set_val("arrange_mode",MODE_SEQUENCE)
        paths = []
        for i in range(5):
            path = tmp_path/f"{i}.png"
            Image.new("RGB",(80,100),"blue").save(path)
            paths.append(path)
        grid.load_images(paths)
        grid.ed_out_dir.setText(str(tmp_path/"out"))
        def apply():
            dialog = app.activeModalWidget()
            dialog.editor.setPlainText(EXAMPLE)
            dialog.accept()
            if dialog.isVisible():
                dialog.reject()
        QTimer.singleShot(0,apply)
        QTest.keyClick(grid.pv_widget,Qt.Key_G,Qt.ControlModifier)
        assert grid.formula == EXAMPLE
        assert not grid.inputs["cols"].isEnabled()
        QTest.keyClick(grid.pv_widget, Qt.Key_E)
        assert "A1/A1/A1" in grid.center_hint.text()
        grid.ed_preset_name.setText("nested")
        grid.save_preset()
        assert grid.presets["nested"]["formula"] == EXAMPLE
        grid.apply_preset()
        assert grid.formula == EXAMPLE and grid.settings().formula == EXAMPLE
        grid.presets["nested"]["formula"] = "A1=("
        grid.apply_preset()
        assert grid.formula == EXAMPLE
        grid.start_export()
        for _ in range(250):
            if not grid.working:
                break
            QTest.qWait(20)
        assert len(grid.last_saved) == 2, w.statusBar().currentMessage()
        with Image.open(grid.last_saved[0]) as image:
            assert image.getpixel((70,70)) == (0,0,255)
            assert image.getpixel((10,10)) == (255,255,255)
        grid.custom_slots[(0,1)] = paths[1]
        with pytest.raises(ValueError):
            grid._check_links(make_grid(Settings()))
        grid.custom_slots.clear()
        grid.presets["nested"] = {"cols": 3, "count": 6}
        grid.apply_preset()
        assert grid.formula == "" and grid.inputs["cols"].isEnabled()
    finally:
        w.close()
        app.processEvents()


def test_nested_masks_keep_paths_and_page_slots(tmp_path):
    source = "A1(A1=(12*12);B1=(12*12));B1(A1=(15*12);B1=(15*12))"
    masked = source.replace(";B1(A1=", "[hideSlots=A1];B1(A1=")
    paths = []
    for i in range(4):
        path = tmp_path/f"{i}.png"
        Image.new("RGB",(30,30),(20+i,0,0)).save(path)
        paths.append(path)
    grids = [make_grid(Settings(slot_unit="px", margin=0, formula=f)) for f in (source, masked)]
    assert grids[0].nested.addresses == grids[1].nested.addresses
    for g in grids:
        image = render_sheet(paths, g, 80, 30, BG_WHITE, FIT_COVER)
        assert image.getpixel((1,1)) == ((20,0,0) if g.active(0) else (21,0,0))
        assert image.getpixel((g.rect(2)[0]+1,1)) == (22,0,0)
