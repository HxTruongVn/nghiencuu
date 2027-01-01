"""Frame review is independent of raw recognition, splitting and batch."""
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest

from studio.detect.geometry import Candidate
from studio.imaging.files import full_quad
from studio.ui.crop_tab import CropTabWidget, CropItem
from studio.ui.frames import choices, search_region

Q = np.float32([[30,20],[235,20],[235,175],[30,175]])


@pytest.fixture
def tab(tmp_path):
    app = QApplication.instance() or QApplication([])
    widget = CropTabWidget()
    widget.cb_model.setCurrentIndex(widget.cb_model.findData("manual"))
    widget.cur_img = np.zeros((300,400,3), np.uint8)
    item = CropItem(tmp_path/"sample.png", state="review", quad=Q.copy(), sel=0,
                    cands=[Candidate(Q.copy(), .5, "first"), Candidate(Q+40, .3, "second")])
    item.frames = choices(item.cands, widget.cur_img.shape)
    widget.items = [item]
    widget.idx = 0
    widget.canvas.set_image_data(widget.cur_img, item.quad, item.frames, 0)
    widget.show()
    app.processEvents()
    widget.canvas.refit()
    yield widget
    widget.close()
    app.processEvents()


def test_whole_is_not_a_vote(tab):
    it = tab.cur
    tab.cycle_candidate(-1)
    assert np.array_equal(it.quad, full_quad(tab.cur_img.shape))
    tab.delete_frame()
    assert len(it.frames) == 3
    tab.cycle_candidate(1)
    assert it.sel == 0
    tab.delete_frame()
    assert len(it.frames) == 2 and len(it.cands) == 2
    assert np.array_equal(it.quad, Q+40)
    tab.undo()
    assert len(it.frames) == 3 and np.array_equal(it.quad, Q)
    assert len(choices([it.frames[-1]], tab.cur_img.shape)) == 1


def test_drag_both_directions_and_cancel(tab):
    c = tab.canvas
    def pos(p):
        return QPoint(*[round(v) for v in c.i2c(p)])
    tab.toggle_draw()
    tab.cancel_or_stop()
    assert not c.drawing
    for a,b in [(Q[0],Q[2]),(Q[2],Q[0])]:
        tab.toggle_draw()
        QTest.mousePress(c, Qt.MouseButton.LeftButton, pos=pos(a))
        QTest.mouseRelease(c, Qt.MouseButton.LeftButton, pos=pos(b))
        assert not c.drawing and tab.cur.frames[tab.cur.sel].source == "draw"
        assert np.allclose(tab.cur.quad, Q, atol=1/c.scale)
        tab.undo()
        assert len(tab.cur.frames) == 3


def test_group_and_delete(tab):
    for c in tab.cur.cands:
        c.feats["documents"] = 2
    assert len(tab.group_frames()) == 2
    tab.delete_frame()
    assert len(tab.group_frames()) == 1
    tab.undo()
    assert len(tab.group_frames()) == 2


def test_search_uses_only_region(monkeypatch):
    def detect(image, *args, **kwargs):
        assert image.shape[:2] == (156,206)
        return [Candidate(Q/2, .8, "inner"), Candidate(Q+300, .9, "outside")], []
    monkeypatch.setattr("studio.ui.frames.gather_candidates", detect)
    result = search_region(np.zeros((300,400,3),np.uint8), Q, "Original ratio", "auto", None)
    assert len(result) == 1 and result[0].issues
    assert np.allclose(result[0].quad, Q/2+Q[0])


def test_canvas_keys(tab):
    tab.activateWindow()
    tab.canvas.setFocus()
    QApplication.processEvents()
    QTest.keyClick(tab.canvas, Qt.Key.Key_Tab)
    assert tab.cur.sel == 1
    QTest.keyClick(tab.canvas, Qt.Key.Key_Delete)
    assert len(tab.cur.frames) == 2 and len(tab.cur.cands) == 2
    QTest.keyClick(tab.canvas, Qt.Key.Key_V)
    assert tab.canvas.drawing
    QTest.mouseClick(tab.canvas, Qt.MouseButton.RightButton)
    assert not tab.canvas.drawing
    tab.ed_out.setText("abcdef")
    tab.ed_out.setFocus()
    tab.ed_out.setCursorPosition(0)
    QTest.keyClick(tab.ed_out, Qt.Key.Key_Delete)
    assert tab.ed_out.text() == "bcdef" and len(tab.cur.frames) == 2
