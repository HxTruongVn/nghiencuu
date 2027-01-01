"""Synthetic fixtures only. Never commit a photographed identity document."""
import time
import cv2
import numpy as np
import pytest

from studio.detect.documents import document_group
from studio.detect.geometry import Candidate, quad_iou
from studio.detect.pipeline import can_auto_save, gather_candidates, _detect_job
from studio.detect.refinement import refine
from studio.imaging.files import full_quad, write_image


def screen():
    image = np.full((800,420,3), 24, np.uint8)
    cv2.rectangle(image,(30,60),(390,775),(235,)*3,-1)
    cards = []
    for y in (180,425):
        cv2.rectangle(image,(50,y),(370,y+202),(120,)*3,-1)
        cards.append(np.float32([[50,y],[370,y],[370,y+202],[50,y+202]]))
    return image, cards


def weak(image):
    return [Candidate(full_quad(image.shape), .1, "outer", adj=.1)], ["original"]


@pytest.mark.parametrize("shape", ["fold","round"])
def test_edge_intersections(shape):
    im = np.zeros((480,800,3),np.uint8)
    if shape == "round":
        cv2.rectangle(im,(100,90),(700,390),(220,)*3,-1)
        cv2.rectangle(im,(130,60),(670,420),(220,)*3,-1)
        for x in [130,670]:
            for y in [90,390]:
                cv2.circle(im,(x,y),30,(220,)*3,-1)
    else:
        cv2.fillConvexPoly(im,np.int32([[100,60],[630,60],[700,128],[700,420],[100,420]]),(220,)*3)
    found, notes = refine(im,"CCCD",weak(im))
    assert notes.previous[1] == ["original"]
    assert quad_iou(found[0].quad, [[100,60],[700,60],[700,420],[100,420]]) > .98
    assert not can_auto_save(found[0],0)


def test_keep_group_target_and_confident_result():
    image, truth = screen()
    base = weak(image)
    assert refine(image,"A4",base) is base
    assert refine(image,"Original ratio",base) is base
    found, notes = refine(image,"CCCD",base)
    assert document_group(found) and notes.previous is base
    assert all(quad_iou(c.quad,q)>.97 for c,q in zip(found,truth))
    assert refine(image,"CCCD",(found,notes),force=True)[0] is found
    base[0][0].adj = .96
    assert refine(image,"CCCD",base) is base
    assert document_group(refine(image,"CCCD",base,force=True)[0])


@pytest.mark.parametrize("rotation",[0,1])
def test_broken_edges_and_obstruction(rotation):
    image, truth = screen()
    for y in (180,425):
        image[y+55:y+115,34:90] = 235
    image[490:515] = 255
    image = np.rot90(image,rotation).copy()
    found, notes = refine(image,"CCCD",weak(image))
    assert document_group(found) and len(found)==2
    for q in truth:
        if rotation:
            q = np.column_stack((q[:,1],419-q[:,0]))
        assert max(quad_iou(q,c.quad) for c in found) > .92
    assert all(not can_auto_save(c,0) for c in found)


def test_precut_needs_content_and_review():
    im = np.full((540,856,3),220,np.uint8)
    assert not refine(im,"CCCD",([],[]))[0]
    for y in range(60,510,40):
        cv2.putText(im,"SAMPLE DOCUMENT 123456789",(50,y),0,1.5,(0,)*3,2)
    c = refine(im,"CCCD",([],[]))[0][0]
    assert c.feats["precut"] and not can_auto_save(c,0)
    assert np.allclose(c.quad,full_quad(im.shape))
    cv2.rectangle(im,(15,15),(840,520),(0,)*3,3)
    assert not any(x.feats.get("precut") for x in refine(im,"CCCD",([],[]))[0])


def test_full_manual_and_disabled_bypass(tmp_path,monkeypatch):
    import studio.detect.refinement as module
    monkeypatch.setattr(module, "refine", lambda *a,**kw: pytest.fail("unexpected second pass"))
    image, _ = screen()
    p = tmp_path / "screen.png"
    write_image(p,image)
    assert not gather_candidates(image,"CCCD","manual")[0]
    assert _detect_job(p,"CCCD","auto",full=True)[0][0].method == "Cả ảnh"
    assert gather_candidates(image,"CCCD","opencv",depth="off")[0]


def test_ui_restore_and_split(tmp_path):
    from PySide6.QtWidgets import QApplication
    from studio.ui.crop_tab import CropTabWidget
    app = QApplication.instance() or QApplication([])
    tab = CropTabWidget()
    def wait():
        limit = time.monotonic()+20
        while tab.cur.detecting and time.monotonic()<limit:
            app.processEvents()
            time.sleep(.02)
        assert not tab.cur.detecting
    try:
        tab.cb_model.setCurrentIndex(tab.cb_model.findData("opencv"))
        tab.cb_tmpl.setCurrentText("CCCD")
        p = tmp_path / "test.png"
        write_image(p,screen()[0])
        tab.load_path(str(p))
        wait()
        assert document_group(tab.cur.cands)
        outside = tab.cur.notes.previous[0][0].quad.copy()
        tab.deep_button.click()
        assert np.allclose(tab.cur.quad,outside)
        tab.deep_button.click()
        wait()
        tab.split_documents.click()
        assert len(tab.items)==2 and all(it.touched and it.state=="review" for it in tab.items)
    finally:
        tab.close()
        app.processEvents()


def test_weak_pass_does_not_change_existing_card(monkeypatch):
    from studio.detect import models
    from tools.synthetic_cases import cases
    monkeypatch.setattr(models, "document_models", lambda: {})
    for name, image, truth in cases():
        if name not in ("small_card", "paper_clear", "two_documents", "clipped", "ratio_only"):
            continue
        # Reuse one primary result. Independent OpenCV runs can differ by subpixels.
        before = gather_candidates(image, "CCCD", "opencv", depth="off")
        quads = [c.quad.copy() for c in before[0]]
        after = refine(image, "CCCD", before)
        assert after is before, name
        for q,c in zip(quads,after[0]):
            assert np.array_equal(q,c.quad), name
