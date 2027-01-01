import time
from pathlib import Path

import cv2
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from studio.detect.documents import separate_documents
from studio.detect.geometry import quad_iou
from studio.detect.pipeline import gather_candidates, can_auto_save
from studio.imaging.files import read_image, write_image
from studio.ui.main_window import HxTruongMainWindow


def cards():
    image = np.full((650, 1030, 3), 120, np.uint8)
    quads = [
        [[60, 65], [435, 43], [450, 248], [80, 266]],
        [[576, 45], [955, 84], [935, 290], [553, 250]],
        [[310, 362], [659, 388], [651, 605], [291, 576]],
    ]
    for i, quad in enumerate(quads):
        cv2.fillConvexPoly(image, np.int32(quad), (28,)*3 if i == 1 else (225,)*3)
    return image, np.float32(quads)


@pytest.mark.parametrize("model", ["opencv", "auto", "ensemble"])
def test_separate_cards(model):
    image, truth = cards()
    found, _ = gather_candidates(image, "CCCD", model)
    assert len(found) == 3
    for c, q in zip(found, truth):
        assert quad_iou(c.quad, q) > .95
        assert not can_auto_save(c, 0)
    assert not gather_candidates(image, "CCCD", "manual")[0]


def test_one_sheet_with_printed_boxes():
    image, _ = cards()
    cv2.rectangle(image, (30, 15), (1000, 625), (255,)*3, 6)
    assert not separate_documents(image, "opencv")
    assert not separate_documents(np.zeros_like(image), "opencv")


def test_mask_group():
    image, truth = cards()
    mask = np.uint8(image[:, :, 0] != 120) * 255
    found = separate_documents(image, "test", mask)
    assert len(found) == len(truth)
    assert all(quad_iou(c.quad, q) > .95 for c, q in zip(found, truth))


def test_split_review_rotate_save_and_layout(tmp_path):
    app = QApplication.instance() or QApplication([])
    win = HxTruongMainWindow()
    win.show()
    crop = win.crop_tab
    path = tmp_path / "nhiều thẻ.png"
    image, truth = cards()
    write_image(path, image)
    try:
        crop.load_path(str(path))
        for _ in range(250):
            app.processEvents()
            if not crop.cur.detecting:
                break
            time.sleep(.02)
        assert crop.cur.state == "review" and crop.split_documents.isVisible()
        crop.split_documents.click()
        assert len(crop.items) == 3 and not win.cropped_list
        assert all(row.state == "review" for row in crop.items)
        crop.rotate_image(90)
        crop.rotate_image(-90)
        assert quad_iou(crop.cur.quad, truth[0]) > .95
        crop.on_options_changed()
        for i in range(3):
            assert crop.cur.document == i+1
            crop.btn_crop_save.click()
        assert len(set(win.cropped_list)) == 3
        assert read_image(win.cropped_list[1]).mean() < 50
        assert read_image(win.cropped_list[0]).mean() > 200
        win.send_button.click()
        assert win.grid_tab.images == win.cropped_list
        assert np.array_equal(image, read_image(path))
    finally:
        win.close()
        app.processEvents()


def test_two_documents_sample():
    image = read_image(Path(__file__).resolve().parents[1] / "samples/two_documents.jpg")
    found, _ = gather_candidates(image, "Original ratio", "opencv")
    assert len(found) == 2
    for c, (x, y) in zip(found, [(75, 140), (540, 160)]):
        q = np.float32([[x,y], [x+320,y], [x+320,y+400], [x,y+400]])
        assert quad_iou(c.quad, q) > .95
        assert not can_auto_save(c, 0)


def test_low_contrast_does_not_select_image_edges():
    from tools.synthetic_cases import cases
    _, image, truth = next(row for row in cases() if row[0] == "low_contrast")
    found, _ = gather_candidates(image, "CCCD", "opencv")
    assert found and quad_iou(found[0].quad, truth) > .95
    assert not can_auto_save(found[0], 0)


def test_clipped_page_warns():
    image = np.full((480, 640, 3), 60, np.uint8)
    cv2.rectangle(image, (0, 60), (520, 430), (230,)*3, -1)
    found, _ = gather_candidates(image, "Original ratio", "opencv")
    assert found and any(k == "rim" for k, _ in found[0].issues)
    assert not can_auto_save(found[0], 0)


def test_screen_pair():
    image = np.full((960, 440, 3), 42, np.uint8)
    cv2.rectangle(image, (10, 100), (430, 910), (226,)*3, -1)
    for y in (280, 540):
        cv2.rectangle(image, (50, y), (390, y+215), (202,)*3, -1)
        for line in range(5):
            cv2.putText(image, "SAMPLE 12345", (65, y+32+line*33),
                        cv2.FONT_HERSHEY_SIMPLEX, .8, (50,)*3, 2)
    found, _ = gather_candidates(image, "Original ratio", "opencv")
    assert len(found) == 2
    assert all(c.feats.get("documents") == 2 and not can_auto_save(c, 0) for c in found)
    assert found[0].quad[0,1] < found[1].quad[0,1]
    for turns in range(1, 4):
        rotated = np.ascontiguousarray(np.rot90(image, turns))
        assert len(separate_documents(rotated, "opencv")) == 2
    image[510:810, 40:400] = 226
    assert not separate_documents(image, "opencv")
