from dataclasses import replace

from PySide6.QtWidgets import QApplication

from studio.layout.settings import Settings, make_grid
from studio.ui.nested_editor import FormulaDialog, checked_grid
from studio.ui.spacing_dialog import SpacingDialog


def original(**changes):
    return replace(Settings(slot_w=6, slot_h=4, cols=2, count=14,
                            gap_x=.2, gap_y=.2, margin=0, cv_w=130, cv_h=300), **changes)


def labels(grid):
    return [grid.display_address(i) for i in range(grid.count)]


def test_split_b1_and_undo():
    app = QApplication.instance() or QApplication([])
    dialog = FormulaDialog(None, original(), lambda grid: None)
    try:
        dialog.preview.selected = {1}
        dialog.selection()
        dialog.divide.click()
        g = dialog.preview.grid
        assert labels(g) == ["A1", "B1", "C1"] + [
            f"{col}{row}" for row in range(2, 8) for col in "AB"
        ]
        assert g.address(2) == "A1/B1/B1"
        dialog.preview.selected = {1,2}
        dialog.selection()
        assert "B1, C1" in dialog.summary.text()
        dialog.join.click()
        assert labels(dialog.preview.grid) == labels(make_grid(original()))
        dialog.undo.click()
        assert labels(dialog.preview.grid)[2] == "C1"
        dialog.redo.click()
        assert len(labels(dialog.preview.grid)) == 14
    finally:
        dialog.close()
        app.processEvents()


def test_borders_keep_paths_and_repeats_keep_labels():
    app = QApplication.instance() or QApplication([])
    s = original(count=2, repeat_design=True, repeat_limit=2, edits=(("split",[1],1,2),),
                 spacing={"slots":{"A1/B1/B1":[1,0,0,0]}})
    g = checked_grid(s)
    assert labels(g) == ["P1/A1","P1/B1","P1/C1","P2/A1","P2/B1","P2/C1"]
    assert g.borders[2][0] > 0 and g.borders[1][0] == 0
    dialog = SpacingDialog(None, s, g.base_addresses[2], "C1")
    assert "ô C1" in dialog.local.text() and dialog.local.isChecked()
    dialog.accept()
    assert list(dialog.result_spacing["slots"]) == ["A1/B1/B1"]
    dialog.close()
    app.processEvents()


def test_repeated_splits_both_axes_and_after_z():
    s = original(edits=(("split",[1],1,2), ("split",[2],2,1)))
    g = checked_grid(s)
    assert labels(g)[:6] == ["A1","B1","C1","C2","A3","B3"]
    assert len(set(labels(g))) == g.count
    wide = make_grid(original(count=2, gap_x=0, edits=(("split",[1],1,26),)))
    assert labels(wide)[-1] == "AA1"
