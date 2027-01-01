from concurrent.futures import ThreadPoolExecutor
import struct

import pytest
from PIL import Image
from studio.detect.pipeline import _detect_job, can_auto_save
from studio.detect.types import DocumentScanError
from studio.imaging.files import full_quad, read_image, read_rotated, write_image
from studio.imaging.readers import decode, pages


def sample(tmp_path, ext):
    path = tmp_path / ("Tài liệu." + ext)
    Image.new("RGB", (120, 80), "red").save(
        path, save_all=True, append_images=[Image.new("RGB", (120, 80), "blue")],
        resolution=300)
    return path


@pytest.mark.parametrize("ext", ["pdf", "tiff"])
def test_pages(tmp_path, ext):
    path = sample(tmp_path, ext)
    first, last = pages(path)
    assert first.suffix == "_p001" and last.suffix == "_p002"
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(read_image, [first, last])
    assert a[30, 30, 2] > 220 and b[30, 30, 0] > 220
    assert read_rotated(last, 90).shape[:2] == b.shape[1::-1]
    cs, _ = _detect_job(last, "Original ratio", "auto", full=ext == "tiff")
    assert (cs[0].quad == full_quad(b.shape)).all()
    if ext == "pdf":
        assert not can_auto_save(cs[0], 0)
        assert decode(last).dpi == (300, 300)
    with pytest.raises(DocumentScanError):
        write_image(tmp_path / "new.pdf", a)


@pytest.mark.parametrize("ext", ["png", "jpg", "bmp", "webp", "gif", "avif", "heic"])
def test_single(tmp_path, ext):
    path = tmp_path / ("Ảnh." + ext)
    if ext == "heic":
        import pillow_heif
        pillow_heif.from_pillow(Image.new("RGB", (128, 96), "blue")).save(str(path))
    else:
        Image.new("RGB", (128, 96), "blue").save(path)
    src, = pages(path)
    assert src.suffix == "" and read_image(src)[32, 32, 0] > 220


def test_psd_composite(tmp_path):
    path = tmp_path / "test.psd"
    path.write_bytes(struct.pack(">4sH6xHIIHHIIIH", b"8BPS", 1, 3, 64, 64, 8, 3, 0, 0, 0, 0)
                     + bytes([255])*4096 + bytes(8192))
    assert read_image(path)[32, 32].tolist() == [0, 0, 255]


def test_alpha(tmp_path):
    path = tmp_path / "transparent.png"
    Image.new("RGBA", (32, 32), (0, 0, 0, 0)).save(path)
    assert decode(path).alpha.getextrema() == (0, 0)
    assert read_image(path).min() == 255


def test_queue(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from studio.ui.crop_tab import CropTabWidget
    app = QApplication.instance() or QApplication([])
    tab = CropTabWidget()
    monkeypatch.setattr(tab, "request_detect", lambda *a, **kw: None)
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"invalid")
    try:
        tab.set_items([bad, sample(tmp_path, "tif")], tmp_path, reset_output=True)
        assert len(tab.items) == 3 and tab.items[0].state == "error"
        tab.goto(2)
        assert tab.cur_img[30, 30, 0] > 220
        assert "2/2" in tab.cur.display_name
        out = tab._save_item(tab.cur, tab.cur_img, full_quad(tab.cur_img.shape))
        assert out.name.endswith("_p002_cropped.jpg") and out.exists()
    finally:
        tab.shutdown()
        tab.close()


def test_folder_and_labels(tmp_path):
    from types import SimpleNamespace
    from studio.app import open_inputs
    from studio.data.training import log_training_sample
    paths = []
    window = SimpleNamespace(crop_tab=SimpleNamespace(
        set_items=lambda files, *a, **kw: paths.extend(files)))
    pdf = sample(tmp_path, "pdf")
    tif = sample(tmp_path, "tif")
    open_inputs(window, [str(tmp_path), str(pdf)])
    assert paths == [pdf, tif]
    labels = []
    for src in pages(tif):
        image = read_image(src)
        labels.append(log_training_sample(tmp_path, tif, image, full_quad(image.shape),
            template="Original ratio", touched=True, cands=[], model_key="manual",
            page_number=src.index+1))
    assert len(set(labels)) == 2 and all(p.exists() for p in labels)


def test_limit(tmp_path, monkeypatch):
    from studio.imaging import readers
    monkeypatch.setattr(readers, "MAX_PAGES", 1)
    for ext in ("tiff", "pdf"):
        with pytest.raises(DocumentScanError):
            pages(sample(tmp_path, ext))


def test_raw(tmp_path):
    import numpy as np
    import sys
    path = tmp_path / "camera.dng"
    path.touch()
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(sys.modules, "rawpy", None)
        with pytest.raises(DocumentScanError, match="requirements-raw"):
            read_image(path)
    pytest.importorskip("rawpy")
    tifffile = pytest.importorskip("tifffile")
    tifffile.imwrite(path,np.full((128,160),2000,dtype='uint16'),photometric=32803,metadata=None,extratags=[
 (50706,'B',4,(1,4,0,0),False),(50707,'B',4,(1,1,0,0),False),
 (50708,'s',0,'TestCamera',False),(33421,'H',2,(2,2),False),
 (33422,'B',4,(0,1,1,2),False),(50717,'I',1,4095,False),
 (50721,'2i',9,(1,1,0,1,0,1,0,1,1,1,0,1,0,1,0,1,1,1),False),
 (50778,'H',1,21,False)])
    assert read_image(path).shape == (128, 160, 3)
