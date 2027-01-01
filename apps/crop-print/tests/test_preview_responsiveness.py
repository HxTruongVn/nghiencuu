"""The thumbnail must not allocate the full-resolution export raster."""
import threading
from pathlib import Path

import numpy as np
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from studio.detect.geometry import Candidate
from studio.imaging.files import crop_and_warp, full_quad
from studio.ui.main_window import HxTruongMainWindow


def test_bounded_preview_keeps_export_geometry():
    image = np.full((400, 600, 3), 140, np.uint8)
    quad = full_quad(image.shape)
    for template, size in (("Original ratio", None), ("A4", None), ("A4", (1600, 1100))):
        exported = crop_and_warp(image, quad, template, 300, target_size=size)
        preview = crop_and_warp(image, quad, template, 300, target_size=size, preview_max_side=420)
        assert max(preview.shape[:2]) <= 420
        assert abs(preview.shape[1]/preview.shape[0] - exported.shape[1]/exported.shape[0]) < .02
        again = crop_and_warp(image, quad, template, 300, target_size=size)
        assert np.array_equal(exported, again)
    assert crop_and_warp(image, quad, "Original ratio").shape[:2] == (399,599)


def test_a_d_while_detector_is_running_and_preview_follows_latest(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    started = threading.Event()
    release = threading.Event()

    def slow_detect(source, *_args):
        started.set()
        assert release.wait(15)
        i = int(source.path.stem)
        q = np.float32([[10+i,10],[100+i,10],[100+i,90],[10+i,90]])
        return [Candidate(q, .8, "test")], []

    monkeypatch.setattr("studio.ui.crop_tab._detect_job", slow_detect)

    import studio.ui.crop_tab as crop_module
    calls = []
    real_warp = crop_module.crop_and_warp

    def spy(image, *args, **kwargs):
        calls.append((int(image[0,0,2]), kwargs.get("preview_max_side")))
        return real_warp(image, *args, **kwargs)

    monkeypatch.setattr(crop_module, "crop_and_warp", spy)
    win = HxTruongMainWindow()
    win.show()
    win.activateWindow()
    app.processEvents()
    crop = win.crop_tab
    crop.cb_model.setCurrentIndex(crop.cb_model.findData("opencv"))
    crop._preview_timer.setInterval(300)
    paths = []
    for i in range(3):
        p = tmp_path / f"{i}.png"
        Image.new("RGB", (160,120), (50+i*60,20,20)).save(p)
        paths.append(p)
    try:
        crop.set_items(paths, tmp_path)
        assert started.wait(3)
        assert crop.items[0].detecting
        crop.canvas.setFocus()
        QTest.keyClick(crop.canvas, Qt.Key_D)
        assert crop.idx == 1 and crop.items[0].detecting
        QTest.keyClick(crop.canvas, Qt.Key_D)
        assert crop.idx == 2 and crop.items[0].detecting
        QTest.keyClick(crop.canvas, Qt.Key_D)
        assert crop.idx == 2 and "ảnh cuối cùng" in win.statusBar().currentMessage()
        QTest.keyClick(crop.canvas, Qt.Key_A)
        assert crop.idx == 1 and crop.items[0].detecting
        # The synchronous navigation path never renders a stale or full-size preview.
        assert not calls
        QTest.qWait(380)
        assert calls == [(110,420)]
        release.set()
        for _ in range(200):
            if not any(it.detecting for it in crop.items):
                break
            QTest.qWait(15)
        assert not any(it.detecting for it in crop.items)
        assert crop.idx == 1
        assert crop.cur.quad[0,0] == 11
        assert int(crop.cur_img[0,0,2]) == 110
        QTest.qWait(380)
        assert calls[-1] == (110,420)
    finally:
        release.set()
        win.close()
        app.processEvents()

def test_pending_preview_stops_when_hidden_or_closed(tmp_path, monkeypatch):
    from studio.ui.crop_tab import CropTabWidget, CropItem
    import studio.ui.crop_tab as crop_module
    app = QApplication.instance() or QApplication([])
    tab = CropTabWidget()
    tab.show()
    app.processEvents()
    tab.cur_img = np.full((80,120,3), 100, np.uint8)
    tab.items = [CropItem(tmp_path/"a.png", quad=full_quad(tab.cur_img.shape))]
    tab.idx = 0
    calls = []
    real = crop_module.crop_and_warp
    def spy(*args, **kwargs):
        calls.append("preview")
        return real(*args, **kwargs)
    monkeypatch.setattr(crop_module, "crop_and_warp", spy)
    tab._preview_timer.start()
    tab.hide()
    assert not tab._preview_timer.isActive()
    QTest.qWait(120)
    assert not calls
    tab.show()
    assert tab._preview_timer.isActive()
    tab.close()
    assert not tab._preview_timer.isActive()
    QTest.qWait(120)
    assert not calls
    tab.shutdown()  # idempotent for host/standalone
