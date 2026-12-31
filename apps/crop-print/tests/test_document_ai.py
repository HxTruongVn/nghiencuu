from types import SimpleNamespace
from threading import Event

import cv2
import numpy as np
import pytest

from studio.detect import models
from studio.detect.document_ai import detect_boxes
from studio.detect.documents import document_group
from studio.detect.geometry import quad_iou
from studio.detect.pipeline import gather_candidates, can_auto_save
from studio.resources import manager as store


class Net:
    def __init__(self, output):
        self.output = output

    def get_inputs(self):
        return [SimpleNamespace(name="images")]

    def run(self, names, inputs):
        side = 960 if self.output.ndim == 3 else 256
        assert inputs["images"].shape == (1, 3, side, side)
        return [self.output]


def boxes(*rows):
    return np.float32(rows).T[None]


def peaks():
    heat = np.zeros((1, 4, 256, 256), np.float32)
    for channel, xy in zip(heat[0], [(25, 36), (231, 36), (231, 219), (25, 219)]):
        cv2.circle(channel, xy, 3, 1., -1)
    return heat


def scene(monkeypatch, count=1, confidence=.96):
    image = np.zeros((960, 960, 3), np.uint8)
    rows = []
    for i in range(count):
        y = 180 + i * 360
        image[y:y+240, 160:560] = 255
        rows.append([360, y+120, 400, 240, confidence+i*.01])
    nets = {"boxes": Net(boxes(*rows)), "corners": Net(peaks())}
    monkeypatch.setattr(models, "document_models", lambda: {k: SimpleNamespace(path=k) for k in nets})
    monkeypatch.setattr(models, "session", nets.__getitem__)
    monkeypatch.setattr(models, "active", lambda: ())
    return image, nets


def test_letterbox_and_duplicates():
    raw = boxes([480, 480, 480, 240, .98], [482, 480, 480, 240, .82],
                [100, 450, 80, 90, .1], [100, 450, np.nan, 90, .8])
    result = detect_boxes(Net(raw), np.zeros((240, 480, 3), np.uint8))
    assert len(result) == 1
    assert result[0][0] == pytest.approx([120, 60, 240, 120])


def test_confirmed_document(monkeypatch):
    image, _ = scene(monkeypatch)
    cs, notes = gather_candidates(image, "Original ratio")
    assert len(cs) == 1 and cs[0].source == "document", notes
    assert quad_iou(cs[0].quad, [[160,180],[560,180],[560,420],[160,420]]) > .97
    assert can_auto_save(cs[0]), (cs[0].issues, cs[0].feats)


@pytest.mark.parametrize("problem", ["low", "ambiguous", "flat", "mismatch", "no_edges", "invalid"])
def test_uncertain_never_saved(monkeypatch, problem):
    image, nets = scene(monkeypatch, confidence=.55 if problem == "low" else .96)
    heat = nets["corners"].output
    if problem == "ambiguous":
        cv2.circle(heat[0,0], (80, 80), 4, 1., -1)
    if problem == "flat":
        heat.fill(1)
    if problem == "mismatch":
        heat[:] = np.roll(heat, 26, axis=3)
    if problem == "no_edges":
        image.fill(0)
    if problem == "invalid":
        heat[0,0].fill(np.nan)
    cs, notes = gather_candidates(image, "Original ratio", "document")
    assert cs and cs[0].source == "document" and not can_auto_save(cs[0], 0), notes


def test_two_with_local_masks(monkeypatch):
    image, _ = scene(monkeypatch, 2)
    calls = []
    monkeypatch.setattr(models, "active", lambda: (models.REGISTRY[0],))
    def mask(rgb, model):
        calls.append(rgb.shape)
        return rgb[:, :, 0].copy()
    monkeypatch.setattr(models, "segment", mask)
    cs, notes = gather_candidates(image, "Original ratio")
    assert calls == [(336,496,3)] * 2
    assert document_group(cs) and len(cs) == 2, notes
    assert cs[0].quad[:,1].mean() < cs[1].quad[:,1].mean()
    assert all("silueta" in c.voters and not can_auto_save(c, 0) for c in cs)


def test_missing_box_and_no_ai(monkeypatch):
    image, nets = scene(monkeypatch, 2)
    nets["boxes"].output = nets["boxes"].output[:, :, :1]
    for installed in (True, False):
        if not installed:
            nets.clear()
        cs, notes = gather_candidates(image, "Original ratio", "document")
        assert document_group(cs) and len(cs) == 2 and notes
        assert all(not can_auto_save(c, 0) for c in cs)


def test_gradient_background(monkeypatch):
    image, nets = scene(monkeypatch, 2)
    nets.clear()
    image = np.maximum(image, np.linspace(0, 180, 960, dtype=np.uint8)[None,:,None])
    cs, _ = gather_candidates(image, "Original ratio", "document")
    assert document_group(cs) and len(cs) == 2


@pytest.mark.parametrize("adapter", ["boxes", "corners"])
def test_install_cpu_onnx(tmp_path, monkeypatch, adapter):
    onnx = pytest.importorskip("onnx")
    pytest.importorskip("onnxruntime")
    helper = onnx.helper
    out = boxes([360,300,400,240,.95]) if adapter == "boxes" else peaks()
    side = 960 if adapter == "boxes" else 256
    node = helper.make_node("Constant", [], ["out"], value=onnx.numpy_helper.from_array(out))
    graph = helper.make_graph([node], "fixture",
        [helper.make_tensor_value_info("images", onnx.TensorProto.FLOAT, [1,3,side,side])],
        [helper.make_tensor_value_info("out", onnx.TensorProto.FLOAT, out.shape)])
    source = tmp_path / "source.onnx"
    onnx.save(helper.make_model(graph, opset_imports=[helper.make_opsetid("",13)], ir_version=9), source)
    model = models.Model("fixture", tmp_path/"target.onnx", adapter)
    monkeypatch.setitem(store.CATALOG, model.key, dict(format="onnx", bytes=2000000,
                                                       model_sha256=store.digest(source)))
    store.install(model, lambda *args: None, Event(), source)
    assert store.ready(model)
    store.enable(model, False)
    assert not store.ready(model)
    model.path.write_bytes(b"bad")
    source.write_bytes(b"bad")
    with pytest.raises(ValueError, match="SHA256"):
        store.install(model, lambda *args: None, Event(), source)


def test_document_controls(monkeypatch):
    from PySide6.QtWidgets import QApplication
    from studio.ui.crop_tab import CropTabWidget
    app = QApplication.instance() or QApplication([])
    image, nets = scene(monkeypatch)
    tab = CropTabWidget()
    try:
        tab.cb_model.setCurrentIndex(tab.cb_model.findData("document"))
        assert tab.btn_auto.isEnabled()
        nets.pop("corners")
        tab.refresh_model_state()
        assert "DocAligner" in tab.document_status.text() and not tab.btn_auto.isEnabled()
        tab.cb_model.setCurrentIndex(tab.cb_model.findData("opencv"))
        assert tab.document_status.isHidden()
    finally:
        tab.close()
        app.processEvents()


def test_real_document_models_when_installed():
    available = models.document_models()
    if len(available) != 2:
        pytest.skip("Install and enable both document weights for this integration test")
    from studio.detect.document_ai import validate
    for adapter, model in available.items():
        validate(models.session(model.path), adapter)
