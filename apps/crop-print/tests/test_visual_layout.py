import json
from dataclasses import asdict, replace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from studio.layout.render import compose_preview, render_sheet, render_template
from studio.layout.settings import BG_WHITE, FIT_COVER, Settings, make_grid
from studio.layout.visual import resolve
from studio.ui.grid_tab import SlotGridTabWidget
from studio.ui.nested_editor import FormulaDialog, checked_grid

EXAMPLE = "A1(A1=(6*4);B1=(3*4);C1=(3*4))[gap=0.3;unit=cm]; A2(A2=(6*4);B2=(3*4);C2=(3*4))[gap=0.3;unit=cm]"


def base(**kwargs):
    return replace(
        Settings(slot_w=12.6, slot_h=4, count=2, cols=1, gap_x=0.3, gap_y=0, dpi=254),
        **kwargs,
    )


def test_manual_and_mouse_same_result():
    source = checked_grid(base(formula=EXAMPLE))
    for op in (("wide", [0, 1], 1, 3), ("template", [1], 1, 1)):
        s = base(edits=(op,))
        grid = checked_grid(s)
        assert grid.nested.rects == source.nested.rects
        assert (grid.nested.width, grid.nested.height) == (1260, 800)
        assert (
            checked_grid(Settings(**json.loads(json.dumps(asdict(s))))).nested
            == grid.nested
        )
        assert checked_grid(base(formula=resolve(s))).nested == grid.nested


def test_global_spacing_and_spread():
    s = base(edits=(("template", [1], 1, 1),))
    grid = checked_grid(replace(s, gap_x=0.5, gap_y=0.2))
    assert grid.rect(1)[0] - grid.rect(0)[2] == 50
    assert grid.rect(3)[1] - grid.rect(0)[3] == 20
    assert grid.rect(0)[2] - grid.rect(0)[0] == 600
    spread = checked_grid(replace(s, spread_x=True, spread_y=True))
    assert spread.extent() == (2100, 2970)
    assert (
        spread.rect(2)[0] - spread.rect(1)[2] == spread.rect(1)[0] - spread.rect(0)[2]
    )
    assert spread.rect(1)[2] - spread.rect(1)[0] == 300
    for gap in (0, 0.2, 0.4):
        grid = checked_grid(base(edits=(("split", [0], 1, 2),), gap_x=gap))
        assert grid.rect(1)[0] - grid.rect(0)[2] == round(gap * 100)
        assert grid.rect(1)[2] == grid.rect(2)[2]


def test_partial_merge_preserves_other_boxes():
    s = base(formula=EXAMPLE)
    before = checked_grid(s)
    after = checked_grid(replace(s, edits=(("merge", [1, 2], 1, 1),)))
    assert after.count == 5
    assert after.nested.rects[1] == (630, 0, 1260, 400)
    assert after.nested.rects[2:] == before.nested.rects[3:]
    assert after.address(2) == "A2"
    assert checked_grid(replace(s, edits=(("merge", [0, 3], 1, 1),))).nested.rects[
        0
    ] == (0, 0, 600, 800)
    for bad in [[0, 2], [1, 3], [0, 1, 3], [88]]:
        with pytest.raises(ValueError):
            checked_grid(replace(s, edits=(("merge", bad, 1, 1),)))


def test_reject_invalid_placement():
    for source in ("A1=(3*4)[x=1]", "A1=(3*4)[x=0;y=0];B1=(3*4)[x=1;y=1]"):
        with pytest.raises(ValueError):
            checked_grid(base(formula=source))


@pytest.mark.parametrize("angle", [0, 90, 180, 270])
def test_empty_label_center_and_print_clean(angle):
    grid = make_grid(
        Settings(slot_unit="px", slot_w=100, slot_h=80, margin=5, cols=2, count=2)
    )
    assert grid.address(1) == "B1"
    image, boxes = compose_preview(
        [None], grid, 220, 100, 1, FIT_COVER, BG_WHITE, {}, None, layout_rot_deg=angle
    )
    output = render_sheet([], grid, 220, 100, BG_WHITE, FIT_COVER, layout_rot_deg=angle)
    template = render_template(grid, 220, 100, angle)
    for l, t, r, b in boxes:
        x, y = (l + r) // 2, (t + b) // 2
        area = (x - 14, y - 12, x + 14, y + 12)
        assert len(image.crop(area).getcolors()) > 1
        assert (
            len(output.crop(area).getcolors())
            == len(template.crop(area).getcolors())
            == 1
        )
    assert make_grid(Settings(count=27, cols=27)).address(26) == "AA1"


def test_mouse_draft_and_preset():
    app = QApplication.instance() or QApplication([])
    tab = SlotGridTabWidget()
    tab.show()
    tab.presets = {"base": asdict(base())}
    tab.cb_preset.addItem("base")
    tab.cb_preset.setCurrentText("base")
    tab.apply_preset()
    tab.redraw()
    tab.pv_widget.select_slot(0)
    d = FormulaDialog(tab, tab.settings(), tab._check_links)
    d.show()
    app.processEvents()
    try:
        assert not d.editor.isVisible()
        view = d.preview
        assert view.selected == {0}
        boxes = view.boxes()
        QTest.mousePress(view, Qt.LeftButton, pos=boxes[0].center().toPoint())
        QTest.mouseRelease(view, Qt.LeftButton, pos=boxes[1].center().toPoint())
        assert view.selected == {0, 1}
        QTest.mouseClick(d.wide, Qt.LeftButton)
        assert view.grid.count == 6
        assert (
            view.grid.nested.rects == checked_grid(base(formula=EXAMPLE)).nested.rects
        )
        boxes = view.boxes()
        QTest.mouseClick(view, Qt.LeftButton, pos=boxes[1].center().toPoint())
        QTest.mouseClick(
            view, Qt.LeftButton, Qt.ControlModifier, boxes[2].center().toPoint()
        )
        assert view.selected == {1, 2}
        d.join.click()
        assert view.grid.count == 5
        d.undo.click()
        assert view.grid.count == 6
        d.redo.click()
        assert view.grid.count == 5
        d.toggle.click()
        assert d.editor.isVisible() and d.editor.toPlainText()
        assert tab.settings().edits == ()
        d.accept()
        tab._set_formula(d.formula, view.grid, d.edits)
        tab.redraw()
        tab.ed_preset_name.setText("new")
        tab.save_preset()
        tab.cb_preset.setCurrentText("base")
        assert make_grid(tab.settings()).count == 2
        tab.cb_preset.setCurrentText("new")
        assert make_grid(tab.settings()).count == 5
        assert tab.inputs["gap_x"].isEnabled()
    finally:
        d.close()
        tab.close()
        app.processEvents()
