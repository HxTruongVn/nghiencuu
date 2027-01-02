from dataclasses import asdict

import pytest
from PySide6.QtWidgets import QApplication, QComboBox

from studio.layout.settings import Settings, canvas_px, make_grid, CUSTOM
from studio.ui.main_window import HxTruongMainWindow
from studio.ui.spacing_dialog import SpacingDialog


@pytest.fixture
def window():
    app = QApplication.instance() or QApplication([])
    w = HxTruongMainWindow()
    yield w
    w.close()
    app.processEvents()


def choose(w, unit):
    next(a for a in w.unit_choices.actions() if a.text() == unit).trigger()


def geometry(tab):
    s = tab.settings()
    grid = make_grid(s)
    return canvas_px(s), grid.margins(), [grid.rect(i) for i in range(grid.count)]


def test_shared_conversion_and_reload(window):
    tab, crop = window.grid_tab, window.crop_tab
    assert not any(set(c.itemText(i) for i in range(c.count())) == {"mm", "cm", "px"}
                   for c in window.findChildren(QComboBox))
    crop.cb_dpi.setCurrentText("254")
    crop.ed_tw.setText("8,56")
    crop.ed_th.setText("5,4")
    tab.inputs["slot_w"].setText("6")
    tab.inputs["gap_x"].setText("0,3")
    tab.inputs["margin_top"].setText("0.15")
    before = geometry(tab)
    choose(window, "mm")
    assert tab.inputs["cv_w"].text() == "210"
    assert tab.inputs["slot_w"].text() == "60"
    assert tab.inputs["gap_x"].text() == "3"
    assert tab.inputs["margin_top"].text() == "1.5"
    assert crop.ed_tw.text() == "85.6"
    for unit in ["px","cm","mm"]*3 + ["px"]:
        choose(window, unit)
        assert geometry(tab) == before
        assert crop.read_options()[2] == (856,540)
        assert tab.unit == crop.unit == unit
    assert crop.ed_tw.text() == "856"
    assert tab.settings().slot_w == pytest.approx(6*300/2.54)
    other = HxTruongMainWindow()
    try:
        assert other.grid_tab.unit == other.crop_tab.unit == "px"
    finally:
        other.close()


def test_mixed_preset_and_implicit_formula(window):
    tab = window.grid_tab
    s = Settings(paper=CUSTOM, cv_w=130, cv_h=300, slot_w=6, slot_h=4, margin=0,
                 count=2, cols=2, gap_x=.2, gap_y=.2, formula="A1(A1=(6*4);B1=(3*4))[gap=0.2]",
                 spacing={"border":[1]*4, "slots":{"A1/B1":[2.5]*4},
                          "styles":{"A1/B1":{"unit":"%"}}, "mode":"total","caps":[5,5]})
    choose(window,"mm")
    tab.presets["old"] = asdict(s)
    tab.cb_preset.addItem("old")
    tab.cb_preset.setCurrentText("old")
    assert tab.settings().slot_w == 60 and tab.unit == "mm"
    assert tab.presets["old"] == asdict(s)
    before = geometry(tab)
    assert before[2] == [make_grid(s).rect(i) for i in range(2)]
    for unit in ("cm", "px", "mm"):
        choose(window, unit)
        assert geometry(tab) == before
        d = SpacingDialog(tab, tab.settings(), "A1/B1")
        assert d.common[0].suffix().strip() == unit
        assert d.caps[0].suffix().strip() == unit
        assert d.edges[0].value() == 2.5 and d.edges[0].suffix().strip() == "%"
        d.accept()
        assert d.result_spacing["border"] == [1]*4 and d.result_spacing["caps"] == [5,5]
        d.close()


def test_incomplete_input_cannot_partially_switch(window):
    tab = window.grid_tab
    window.crop_tab.ed_tw.setText("oops")
    choose(window,"mm")
    assert tab.unit == window.crop_tab.unit == window.unit_choices.checkedAction().text() == "cm"
    assert tab.settings().cv_w == 21
    window.crop_tab.ed_tw.clear()
    choose(window,"px")
    tab.inputs["dpi"].setText("254")
    assert canvas_px(tab.settings()) == (2100,2970)
