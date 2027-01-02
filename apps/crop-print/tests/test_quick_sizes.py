import json
from dataclasses import replace

import pytest
from PySide6.QtCore import QMimeData, Qt, QTimer
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDoubleSpinBox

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
    def save():
        dialog = QApplication.activeModalWidget()
        dialog.findChildren(QDoubleSpinBox)[0].setValue(3.5)
        dialog.accept()
    QTimer.singleShot(0, save)
    draft.library.custom((30, 40))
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
