import numpy as np
import pytest

from studio.detect import feedback
from studio.detect.geometry import Candidate
from studio.detect.pipeline import can_auto_save

Q = np.float32([[30,30],[310,30],[310,200],[30,200]])


def test_final_geometry_not_click():
    assert feedback.similarity(Q[::-1], Q) == pytest.approx(1)
    assert feedback.similarity(Q+1, Q) > feedback.similarity(Q+15, Q)
    for _ in range(2):
        feedback.learn("A4", {"selected":Q+50, "other":Q}, Q)
    assert feedback.weights("A4") == {}
    for _ in range(13):
        feedback.learn("A4", {"selected":Q+50, "other":Q}, Q)
    w = feedback.weights("A4")
    assert .4 <= w["selected"] < 1 < w["other"] <= 1.7
    assert not feedback.weights("CCCD")
    feedback.learn("A4", {"selected":Q}, Q)
    assert feedback.weights("A4")["other"] == w["other"]
    feedback.reset()
    assert not feedback.weights("A4")


def test_save_once_after_success(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from studio.ui.crop_tab import CropTabWidget, CropItem
    from studio.detect.refinement import Suggestions
    app = QApplication.instance() or QApplication([])
    tab = CropTabWidget()
    calls = []
    monkeypatch.setattr(feedback, "learn", lambda *a: calls.append(a))
    try:
        tab.cb_model.setCurrentIndex(tab.cb_model.findData("adaptive"))
        original = Candidate(Q.copy(), .7, "test", proposals={"one":Q.copy(), "two":Q+3})
        item = CropItem(tmp_path/"example.png")
        item.cands = [Candidate(Q.copy(), 0, "refined")]
        item.notes = Suggestions("review", ([original], []))
        item.quad = Q+2
        item.touched = True
        tab.items = [item]
        tab.idx = 0
        tab.cur_img = np.zeros((260,350,3), np.uint8)
        monkeypatch.setattr(tab, "refresh_row", lambda *_: None)
        monkeypatch.setattr(tab, "advance", lambda: None)
        def fail(*args):
            raise OSError("write failed")
        monkeypatch.setattr(tab, "_save_item", fail)
        tab.crop_save()
        assert not calls
        def save(*args):
            item.out = tmp_path/"result.jpg"
            return item.out
        monkeypatch.setattr(tab, "_save_item", save)
        tab.crop_save()
        tab.crop_save()
        assert len(calls)==1
        assert set(calls[0][1]) == {"one","two"}
        assert np.array_equal(calls[0][2], Q+2)
    finally:
        tab.close()
        app.processEvents()


def test_source_snapshots_before_dedup(monkeypatch):
    from studio.detect import voting
    from studio.detect.pipeline import gather_candidates
    monkeypatch.setattr(voting.models, "active", lambda: [])
    monkeypatch.setattr(voting.models, "document_models", lambda: {})
    im = np.full((260,350,3),30,np.uint8)
    im[30:201,30:311]=220
    cs,_ = gather_candidates(im,"Original ratio","adaptive",depth="off")
    assert cs and len(cs[0].proposals) >= 2
    assert not can_auto_save(cs[0],0)
    assert not feedback.weights("Original ratio")


def test_history_only_breaks_close_contests():
    from studio.detect.voting import _Source, _build_candidates

    class Scene:
        prob = None

        def set_masks(self, masks):
            pass

        def refine(self, q):
            return q

        def score(self, q, sc, share):
            return sc, {}, []

    sources = [_Source("outer","Outer",1,"geo",[(Q, .93)]),
               _Source("inner","Inner",1,"ai",[(Q+12, .91)])]
    assert _build_candidates(Scene(),sources,{})[0].method == "Outer"
    history = {"inner":1.6, "outer":.6}
    winner = _build_candidates(Scene(),sources,{},history)[0]
    assert winner.method == "Inner (AI)"
    assert winner.adj == .91
    sources[1].quads = [(Q+12,.7)]
    assert _build_candidates(Scene(),sources,{},history)[0].method == "Outer"
