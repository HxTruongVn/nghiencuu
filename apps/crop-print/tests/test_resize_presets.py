from dataclasses import replace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QInputDialog

from studio.data.storage import load_presets
from studio.layout.settings import Settings, make_grid
from studio.ui.grid_tab import SlotGridTabWidget
from studio.ui.main_window import HxTruongMainWindow
from studio.ui.nested_editor import FormulaDialog, checked_grid

TEMPLATE = ("template", [1], 1, 1)


def test_reflow_and_units():
    s = Settings(dpi=254, edits=(TEMPLATE, ("resize", [0], 75, 45)))
    g = checked_grid(s)
    assert g.nested.rects[:4] == ((0, 0, 750, 450), (800, 0, 1100, 400),
                                  (1150, 0, 1450, 400), (0, 500, 600, 900))
    for spread in (True, False):
        grid = checked_grid(replace(s, spread_x=spread, spread_y=spread))
        assert grid.nested.rects[0][2:] == (750, 450)
    f = "A1(A1=(3*4);B1=(300*500)[unit=px])[unit=cm]"
    g = checked_grid(replace(s, formula=f, edits=(("resize", [0, 1], 42, None),)))
    assert g.nested.rects == ((0, 0, 420, 400), (420, 0, 840, 500))
    for value in (0, -2, None, True, float("nan")):
        with pytest.raises(ValueError):
            make_grid(replace(s, edits=(TEMPLATE, ("resize", [0], value, None))))


def test_partial_last_row():
    s = Settings(dpi=254, formula="A1=(7*5);B1=(1*5)", repeat_design=True, repeat_limit=3)
    g = checked_grid(s)
    assert g.copies == (2, 2) and g.copy_count == 3
    assert g.count == len(g.nested.enabled) == 6
    assert g.address(5) == "P3/B1"
    assert g.base_addresses == ("A1", "B1")
    assert checked_grid(replace(s, repeat_limit=99)).copy_count == 10


def test_reopen_edit_save_as(monkeypatch):
    app = QApplication.instance() or QApplication([])
    tab = SlotGridTabWidget()
    tab._set_formula("", checked_grid(Settings(edits=(TEMPLATE,))), (TEMPLATE,))
    tab.ed_preset_name.setText("Gốc")
    tab.save_preset()
    original = load_presets()["Gốc"]
    tab.close()
    tab = SlotGridTabWidget()
    tab.cb_preset.setCurrentText("Gốc")
    tab.redraw()
    tab.pv_widget.select_slot(0)
    d = FormulaDialog(tab, tab.settings(), tab._check_links)
    assert d.width_input.value() == 6
    d.width_input.setValue(30)
    d.size_button.click()
    assert len(d.edits) == 1 and d.preview.selected == {0}
    d.width_input.setValue(7)
    d.size_button.click()
    assert d.width_input.value() == 7
    d.undo.click()
    assert len(d.edits) == 1
    d.redo.click()
    tab._set_formula(d.formula, d.preview.grid, d.edits)
    d.close()
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **kw: ("Mới", True))
    tab.btn_save_as.click()
    assert load_presets()["Gốc"] == original
    tab.close()
    tab = SlotGridTabWidget()
    tab.cb_preset.setCurrentText("Mới")
    d = FormulaDialog(tab, tab.settings(), tab._check_links)
    d.select_all()
    assert d.width_input.value() == 0
    d.height_input.setValue(5)
    d.size_button.click()
    assert d.sizes[:2] == [(7, 5), (3, 5)]
    d.close()
    tab.close()
    app.processEvents()


def test_step_key_and_preset():
    app = QApplication.instance() or QApplication([])
    w = HxTruongMainWindow()
    w.show()
    w.activateWindow()
    w.tabs.setCurrentIndex(1)
    app.processEvents()
    tab = w.grid_tab
    try:
        tab._set_formula("", checked_grid(Settings(edits=(TEMPLATE,))), (TEMPLATE,))
        tab.redraw()
        tab.repeat_mode.setCurrentIndex(1)
        for n in (2, 3, 3):
            QTest.keyClick(tab.pv_widget, Qt.Key_M)
            assert tab._preview_grid.count == 6 * n
        tab.less.click()
        assert tab._preview_grid.count == 12
        tab.ed_preset_name.setText("Hai")
        tab.save_preset()
        tab.repeat_mode.setCurrentIndex(0)
        assert tab._preview_grid.count == 18
        tab.apply_preset()
        assert tab._preview_grid.count == 12 and tab.repeat_limit == 2
        tab.less.click()
        assert tab._preview_grid.count == 6 and not tab.repeat_design
    finally:
        w.close()
        app.processEvents()
