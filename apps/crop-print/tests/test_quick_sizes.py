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
