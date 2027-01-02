import json
from dataclasses import replace

import pytest
from PySide6.QtCore import QMimeData, Qt
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDoubleSpinBox, QDialogButtonBox

from studio.layout.settings import Settings
from studio.ui.nested_editor import FormulaDialog, checked_grid
from studio.ui.quick_sizes import MIME, SizeButton, SizeLibrary


@pytest.fixture
def draft():
    app = QApplication.instance() or QApplication([])
    s = Settings(cv_w=130, cv_h=300, gap_x=.2, gap_y=.2, margin=.3,
                 count=2, cols=2, slot_w=6, slot_h=4)
    d = FormulaDialog(None, s, lambda g: None)
    d.show()
    d.sample(2)
    app.processEvents()
    yield d
    d.close()
    app.processEvents()


def test_drop_repeat_and_reload(draft):
    d = draft
    v = d.preview
    mime = QMimeData()
    mime.setData(MIME, b"[40,60]")
    p = v.empty_slots(v.boxes())[-1][2].center()
    QApplication.sendEvent(v, QDragEnterEvent(p.toPoint(), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier))
    QApplication.sendEvent(v, QDropEvent(p, Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier))
    assert v.grid.count == 7 and d.sizes[-1] == (4, 6)
    d.append.click()
    d.append.click()
    assert v.grid.display_address(8) == "C3"
    QTest.keyClick(d, Qt.Key_M)
    assert v.grid.count == 15
    saved = json.loads(json.dumps(d.edits))
    assert checked_grid(replace(d.settings, edits=saved)).nested == v.grid.nested
    d.copy_row.click()
    assert v.grid.count == 15 and "Cần" in d.summary.text()
    d.undo.click()
    assert v.grid.count == 9
    d.redo.click()
    assert v.grid.count == 15


def test_size_choice_and_gap(draft):
    d = draft
    v = d.preview
    v.selected = {1, 2}
    d.selection()
    d.library.findChildren(SizeButton)[0].click()
    assert d.sizes[1:3] == [(2, 3)]*2
    d.rotate.click()
    assert d.sizes[1:3] == [(3, 2)]*2
    d.remove.click()
    assert v.grid.count == 4
    rect = v.empty_slots(v.boxes())[0][-1]
    QTest.mouseClick(v, Qt.LeftButton, pos=rect.center().toPoint())
    d.place_size((30, 40))
    assert d.sizes[1] == (3, 4) and v.selected == {1}
    d.select_all()
    d.remove.click()
    assert v.grid.count == 0
    d.undo.click()
    assert v.grid.count == 5
    d.undo.click()
    assert v.grid.count == 4


def test_user_size_and_unit(draft):
    draft.library.custom((30, 40))
    panel = draft.library.inline
    assert panel.window() is draft
    panel.findChildren(QDoubleSpinBox)[0].setValue(3.5)
    panel.findChild(QDialogButtonBox).button(QDialogButtonBox.Save).click()
    lib = SizeLibrary(replace(draft.settings, slot_unit="mm"))
    assert lib.pairs[-1] == (35, 40)
    assert lib.findChildren(SizeButton)[-1].text() == "35 × 40"


def test_repeat_and_links(draft):
    draft.preview.selected = {1}
    draft.selection()
    draft.fill_row.click()
    assert draft.preview.grid.count == 21
    draft.undo.click()
    def blocked(grid):
        raise ValueError("Có gán tay")
    draft.check_links = blocked
    draft.mix.click()
    assert draft.preview.grid.count == 6 and "gán tay" in draft.summary.text()


def test_new_blank_and_undo(draft):
    d = draft
    d.create.click()
    assert d.preview.grid.count == 0 and not d.apply.isEnabled()
    assert d.choices.currentText().startswith("A1")
    d.insert_choice.click()
    assert d.preview.grid.count == 1 and d.apply.isEnabled()
    d.undo.click()
    assert d.empty and not d.apply.isEnabled()
    d.undo.click()
    assert d.preview.grid.count == 6
    d.redo.click()
    d.place_size((30, 40))
    assert d.sizes == [(3, 4)]


def test_suggest_physical_fit(draft):
    d = draft
    # 72 - 2*3 margin - 2*2 borders - 2 gap = 60 mm
    d.settings = replace(d.settings, cv_w=72, cv_h=48, dpi=254,
                         spacing={"border": [1]*4})
    d.create.click()
    d.place_size((30, 40))
    def choices():
        while d._fit_timer.isActive():
            QTest.qWait(10)
        return [d.choices.itemData(i) for i in range(d.choices.count())]
    assert ((30, 40), 0) in choices()
    assert ((40, 30), 0) not in choices()
    assert ((30, 20), 0) in choices()
    assert all(row == 0 for pair, row in choices())
    d.settings = replace(d.settings, margin_right=.4)
    d.render()
    assert ((30, 40), 0) not in choices()
    d.settings = replace(d.settings, margin_right=.3)
    d.render()
    d.choices.setCurrentIndex(choices().index(((30, 40), 0)))
    d.insert_choice.click()
    assert choices() == []
    assert d.preview.grid.count == 2 and not d.insert_choice.isEnabled()
    assert d.preview.grid.extent() == (720, 480)


def test_replace_pending_suggestions(draft, monkeypatch):
    from itertools import count
    from studio.ui import quick_sizes
    ticks = count()
    monkeypatch.setattr(quick_sizes, "monotonic", lambda: next(ticks))
    draft.create.click()
    assert draft._fit_timer.isActive()
    draft.place_size((30, 40))
    while draft._fit_timer.isActive():
        QTest.qWait(10)
    assert draft.choices.count()
    assert all(not draft.choices.itemText(i).startswith("A1") for i in range(draft.choices.count()))


def test_live_count_regular_and_template(draft):
    d = draft
    d.sample(1)
    d.plus.click()
    assert d.quantity.value() == d.preview.grid.count == 3
    d.undo.click()
    assert d.quantity.value() == 2
    d.sample(2)
    d.quantity.setFocus()
    d.quantity.selectAll()
    QTest.keyClicks(d.quantity, "9")
    QTest.keyClick(d.quantity, Qt.Key_Return)
    assert d.isVisible() and d.quantity.value() == d.preview.grid.count == 9
    d.minus.click()
    assert d.quantity.value() == 8
    d.preview.selected = {0, 1}
    d.selection()
    d.preview.setFocus()
    QTest.keyClick(d.preview, Qt.Key_Delete)
    assert d.quantity.value() == 6
    d.quantity.setValue(0)
    assert d.empty
    d.plus.click()
    assert d.quantity.value() == 1


def test_delete_split_and_refill(draft):
    d = draft
    d.sample(1)
    v = d.preview
    v.selected = {0}
    d.selection()
    d.divide.click()
    assert d.quantity.value() == 3
    before = [v.grid.rect(i) for i in range(3)]
    v.selected = {1}
    d.selection()
    w, h = d.sizes[1]
    d.remove.click()
    assert d.quantity.value() == 2
    assert [v.grid.rect(i) for i in range(2)] == [before[0], before[2]]
    d.width_input.setValue(w)
    d.height_input.setValue(h)
    d.append.click()
    assert d.quantity.value() == 3 and v.grid.rect(2) == before[1]
    d.undo.click()
    d.undo.click()
    assert d.edits[-1][0] == "split"


def test_delete_preserves_personal_border(draft):
    d = draft
    d.sample(1)
    d.settings = replace(d.settings, cv_w=150, spacing={"border":[0]*4, "slots":{"B1":[1]*4}})
    d.render()
    d.preview.selected = {0}
    d.selection()
    d.remove.click()
    assert d.quantity.value() == 1
    assert d.settings.spacing["slots"] == {"A1":[1]*4}
    d.undo.click()
    assert d.settings.spacing["slots"] == {"B1":[1]*4}


def test_oversize_draft_can_shrink(draft):
    draft.settings = replace(draft.settings, cv_h=50)
    draft.render()
    assert not draft.apply.isEnabled()
    for n in (5, 4, 3):
        draft.minus.click()
        assert draft.quantity.value() == n
    assert draft.apply.isEnabled()
    draft.plus.click()
    assert draft.quantity.value() == 3


def test_delete_regular_keeps_other_rows(draft):
    draft.sample(1)
    draft.quantity.setValue(4)
    draft.preview.selected = {0}
    draft.selection()
    draft.remove.click()
    assert draft.quantity.value() == 3
    assert [len(r) for r in draft.group_rows()[0]] == [1, 2]
    draft.undo.click()
    assert not draft.edits and draft.quantity.value() == 4


def test_plus_selects_new_slot(draft):
    draft.settings = replace(draft.settings, cv_w=210)
    draft.render()
    draft.plus.click()
    assert draft.preview.selected == {6}
    draft.all.click()
    QTest.keyClick(draft.all, Qt.Key_Delete)
    assert draft.empty
