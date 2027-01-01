"""Full-width pages and common false positives. Synthetic images only."""
import time

import cv2
import numpy as np
import pytest

from studio.detect.geometry import Candidate, quad_iou
from studio.detect.pipeline import can_auto_save
from studio.detect.refinement import refine
from studio.imaging.files import full_quad, write_image


def page():
    image = np.full((620, 300, 3), (30, 40, 70), np.uint8)
    image[60:100] = (200, 220, 220)
    image[100:520] = (115, 130, 165)
    cv2.rectangle(image, (35, 230), (263, 450), (15,)*3, 2)
    for y in range(130, 200, 20):
        cv2.line(image, (50, y), (210, y), (50,)*3)
    return image


@pytest.mark.parametrize("rotated", [False, True])
@pytest.mark.parametrize("table", [False, True])
def test_recover_paper(rotated, table):
    image = page()
    q = np.float32([[35,230],[263,230],[263,450],[35,450]]) if table else full_quad(image.shape)
    truth = np.float32([[0,100],[299,100],[299,519],[0,519]])
    if rotated:
        image = np.rot90(image).copy()
        q = np.column_stack((q[:,1],299-q[:,0]))
        truth = np.column_stack((truth[:,1],299-truth[:,0]))
    before = [Candidate(q, .53, "weak", adj=.53)], []
    found, notes = refine(image, "Original ratio", before)
    assert found[0].source == "page"
    assert quad_iou(found[0].quad, truth) > .975
    assert not can_auto_save(found[0], 0)
    assert notes.previous is before


def test_keep_card_and_confident_result():
    im = np.full((620, 470, 3), 80, np.uint8)
    im[180:430, 30:430] = 180
    before = [Candidate(full_quad(im.shape), .72, "card", adj=.72)], []
    assert refine(im, "Original ratio", before, force=True) is before
    im = page()
    before = [Candidate(full_quad(im.shape), .96, "confident", adj=.96)], []
    assert refine(im, "Original ratio", before) is before


def test_review_and_restore(tmp_path):
    from PySide6.QtWidgets import QApplication
    from studio.ui.crop_tab import CropTabWidget
    app = QApplication.instance() or QApplication([])
    tab = CropTabWidget()
    try:
        tab.cb_model.setCurrentIndex(tab.cb_model.findData("opencv"))
        tab.cb_tmpl.setCurrentText("Original ratio")
        tab.depth_mode.setCurrentIndex(tab.depth_mode.findData("always"))
        p = tmp_path / "page.png"
        write_image(p, page())
        tab.load_path(str(p))
        limit = time.monotonic() + 20
        while tab.cur.detecting and time.monotonic() < limit:
            app.processEvents()
            time.sleep(.02)
        assert tab.deep_button.isEnabled()
        assert tab.cur.state == "review"
        original = tab.cur.notes.previous[0]
        tab.deep_button.click()
        assert tab.cur.cands is original
    finally:
        tab.close()
        app.processEvents()
