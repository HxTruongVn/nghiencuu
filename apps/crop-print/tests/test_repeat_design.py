from dataclasses import replace

import pytest
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from studio.layout.settings import Settings, make_grid, CUSTOM, canvas_px
from studio.layout.render import compose_preview, render_sheet, render_template
from studio.ui.main_window import HxTruongMainWindow
from studio.ui.nested_editor import FormulaDialog, checked_grid


def sample(**changes):
    return replace(Settings(slot_w=12.6, slot_h=4, count=2, cols=1, dpi=254,
                            gap_x=.3, gap_y=0, repeat_design=True,
                            edits=(("wide",[0,1],1,3),)), **changes)


def test_repeat_after_split_preserves_source_and_size():
    s = sample()
    g = checked_grid(s)
    assert g.copies == (1,3) and g.count == 18
    original = make_grid(replace(s,repeat_design=False))
    assert g.base_addresses == original.nested.addresses
    for i in range(g.count):
        l,t,r,b = original.rect(i%6)
        dy = (i//6)*800
        assert g.rect(i) == (l,t+dy,r,b+dy)
        assert g.address(i).startswith(f"P{i//6+1}/")
    assert checked_grid(replace(s,gap_y=2)).copies == (1,2)
    merged = checked_grid(replace(s,edits=s.edits+(("merge",[1,2],1,1),)))
    assert merged.count == 15 and merged.copies == (1,3)


@pytest.mark.parametrize("spread", [True,False])
def test_reclaim_distributed_space_without_resizing(spread):
    s = sample(edits=(("template",[1],1,1),), spread_x=spread, spread_y=spread)
    g = checked_grid(s)
    assert g.copies == (1,3)
    assert g.extent()[1] == (2970 if spread else 2600)
    for i in range(18):
        l,t,r,b = g.rect(i)
        assert r-l == (600 if i%3 == 0 else 300) and b-t == 400
        assert 100<=l<r<=2000 and 100<=t<b<=2870
        for j in range(i):
            x,y,u,v = g.rect(j)
            assert l>=u or t>=v or x>=r or y>=b


def test_hidden_slots_asymmetric_edges_and_output(tmp_path):
    s = sample(formula="A1(A1=(20*20);B1=(10*20))[gap=2;hideSlots=B1;hideMode=reserve]",
               edits=(),slot_unit="px",paper=CUSTOM,cv_unit="px",cv_w=79,cv_h=54,
               margin_left=5,margin_top=4,margin_right=7,margin_bottom=6,gap_x=3,gap_y=4)
    g = checked_grid(s)
    assert g.copies == (2,2) and g.active_count==4 and g.count==8
    assert g.extent()==canvas_px(s)
    assert g.rect(6)==(40,28,60,48)
    assert checked_grid(replace(s,cv_w=78)).copies==(1,2)
    assert checked_grid(replace(s,cv_w=78,cv_h=53)).copies==(1,1)
    with pytest.raises(ValueError):
        checked_grid(replace(s,cv_w=30))
    path = tmp_path/"source.png"
    image = Image.new("RGB",(20,20),"blue")
    image.save(path)
    paths = [path]*8
    _,boxes = compose_preview(paths,g,79,54,1,s.fit,s.bg,{},lambda _:image,layout_rot_deg=90)
    output = render_sheet(paths,g,79,54,s.bg,s.fit,layout_rot_deg=90)
    template = render_template(g,79,54,90)
    assert len(set(boxes[i] for i in range(0,8,2)))==4
    for i in range(0,8,2):
        l,t,r,b = boxes[i]
        assert output.getpixel((l+1,t+1))==(0,0,255)
        assert template.getpixel((l+1,t+1))==(220,38,38)
    assert dict((c,n) for n,c in output.getcolors())[(0,0,255)]==1600


def test_toggle_edit_and_preset():
    app = QApplication.instance() or QApplication([])
    w=HxTruongMainWindow()
    w.show()
    w.activateWindow()
    w.tabs.setCurrentIndex(1)
    app.processEvents()
    tab=w.grid_tab
    try:
        s=sample(repeat_design=False)
        tab._set_val("gap_x","0.3")
        tab._set_val("gap_y","0")
        for field in ("slot_w","slot_h","count","cols"):
            tab._set_val(field,str(getattr(s,field)))
        tab._set_formula("",make_grid(s),s.edits)
        tab.redraw()
        assert tab.btn_max.isEnabled() and tab._preview_grid.count==6
        QTest.keyClick(tab.pv_widget,Qt.Key_M)
        assert tab.repeat_design and tab._preview_grid.count==18
        tab.ed_preset_name.setText("repeat")
        tab.save_preset()
        tab.pv_widget.select_slot(13)
        dialog=FormulaDialog(tab,tab.settings(),tab._check_links)
        assert dialog.repeat_design and dialog.preview.grid.count==6
        assert dialog.preview.selected=={1}
        dialog.repeat.click()
        assert not dialog.repeat_design
        dialog.reject()
        tab.btn_max.click()
        assert not tab.repeat_design and tab._preview_grid.count==6
        tab.apply_preset()
        assert tab.repeat_design and tab._preview_grid.count==18
        tab.presets["repeat"].pop("repeat_design")
        tab.apply_preset()
        assert not tab.repeat_design and tab._preview_grid.count==6
    finally:
        w.close()
        app.processEvents()
