"""HxVision contracts, trial isolation, compatibility and UI smoke tests."""
import hashlib
import json
import cv2
import numpy as np
import pytest

from studio.detect import models
from studio.detect.pipeline import gather_candidates, can_auto_save
from studio.vision import Model, Registry, read_manifest
from studio.vision import adapters


def manifest(folder, **updates):
    p = folder / "manifest.json"
    weights = folder / "model.onnx"
    if not weights.exists():
        weights.write_bytes(b"test")
    data = dict(schema=1, id="sample", version="1.0", runtime="onnx",
                adapter="boxes", capability="detection", file=weights.name,
                sha256=hashlib.sha256(weights.read_bytes()).hexdigest())
    p.write_text(json.dumps(dict(data, **updates)), encoding="utf8")
    return p


def test_catalog():
    assert [m.key for m in models.DOCUMENT_MODELS] == ["doc_yolo", "doc_corners"]
    assert [m.key for m in models.REGISTRY] == ["silueta","u2netp","isnet"]
    assert models.BUILTINS.select("segmentation") == models.REGISTRY[:2]
    assert models.REGISTRY[-1].review_only
    with pytest.raises(ValueError):
        Registry(models.REGISTRY * 2)


@pytest.mark.parametrize("bad", [
    {"id":"silueta"}, {"file":"../model.onnx"}, {"file":"D:\\abc.onnx"},
    {"adapter":"external"}, {"capability":"corners"}, {"entrypoint":"x.py"},
    {"review_only":False}, {"runtime":"python"}, {"schema":True}, {"sha256":"0"*64}
])
def test_reject_before_load(tmp_path, bad):
    with pytest.raises(ValueError):
        read_manifest(manifest(tmp_path, **bad), models.BUILTINS.entries)


def test_bad_package_does_not_replace_trial(tmp_path, monkeypatch):
    previous = Model("before", tmp_path/"before.onnx", review_only=True)
    monkeypatch.setattr(models, "trial", previous)
    def reject(model):
        raise ValueError("bad output")
    monkeypatch.setattr(models,"probe",reject)
    with pytest.raises(ValueError, match="bad output"):
        models.attach_manifest(manifest(tmp_path))
    assert models.trial is previous


def make_fixture(tmp_path, adapter):
    onnx = pytest.importorskip("onnx")
    pytest.importorskip("onnxruntime")
    from onnx import helper, numpy_helper
    if adapter == "boxes":
        side = 960
        out = np.float32([[[480],[480],[480],[480],[.95]]])
        capability = "detection"
    elif adapter == "corners":
        side = 256
        out = np.zeros((1,4,side,side),np.float32)
        for ch, pos in zip(out[0], [(32,32),(224,32),(224,224),(32,224)]):
            cv2.circle(ch,pos,4,1.,-1)
        capability = "corners"
    else:
        side = 320
        out = np.zeros((1,1,side,side),np.float32)
        out[:,:,40:280,40:280] = 1.
        capability = "segmentation"
    node = helper.make_node("Constant", [], ["out"], value=numpy_helper.from_array(out))
    graph = helper.make_graph([node], "trial",
        [helper.make_tensor_value_info("images", onnx.TensorProto.FLOAT, [1,3,side,side])],
        [helper.make_tensor_value_info("out", onnx.TensorProto.FLOAT, out.shape)])
    onnx.save(helper.make_model(graph, opset_imports=[helper.make_opsetid("",13)], ir_version=9),
              tmp_path/"model.onnx")
    return manifest(tmp_path, adapter=adapter, capability=capability)


@pytest.mark.parametrize("adapter", ["boxes","corners","u2net320"])
def test_session_trials(tmp_path, monkeypatch, adapter):
    monkeypatch.setattr(models,"trial",None)
    monkeypatch.setattr(models,"ready",lambda m:False)
    model = models.attach_manifest(make_fixture(tmp_path,adapter))
    assert model.review_only and model not in models.active() and not models.document_models()
    im = np.zeros((320,320,3),np.uint8)
    im[40:280,40:280] = 220
    cs, notes = gather_candidates(im,"Original ratio","trial")
    assert cs, notes
    assert all(c.source == "trial" and not can_auto_save(c,0) and not c.proposals for c in cs)
    if adapter == "boxes":
        assert np.allclose(cs[0].quad[0], [80,80])
    if adapter == "corners":
        assert np.allclose(cs[0].quad[0], [40,40],atol=2)
    if adapter == "u2net320":
        mask = adapters.infer(im,model)
        assert mask.shape == im.shape[:2] and mask.dtype == np.uint8
    models.detach()
    assert not gather_candidates(im,"Original ratio","trial")[0]


def test_trial_menu(tmp_path,monkeypatch):
    from PySide6.QtWidgets import QApplication,QFileDialog,QMessageBox
    from studio.ui.crop_tab import CropTabWidget
    path = make_fixture(tmp_path,"boxes")
    monkeypatch.setattr(models,"trial",None)
    monkeypatch.setattr(models,"extra",None)
    monkeypatch.setattr(QFileDialog,"getOpenFileName",lambda *args:(str(path),""))
    monkeypatch.setattr(QMessageBox,"question",lambda *a,**kw:QMessageBox.StandardButton.Yes)
    app = QApplication.instance() or QApplication([])
    tab = CropTabWidget()
    try:
        tab.cb_model.setCurrentIndex(tab.cb_model.findData("manage"))
        assert tab._model_key() == "trial"
        assert not tab.btn_auto.isEnabled()
        tab.cb_model.setCurrentIndex(tab.cb_model.findData("manage"))
        assert models.trial is None and tab.cb_model.findData("trial") == -1
    finally:
        tab.shutdown()
        tab.close()
        app.processEvents()


def test_isnet_adapter_fallback(tmp_path, monkeypatch):
    class Network:
        def run(self, names, feeds):
            assert names == ["output"] and feeds["input"].shape == (1,3,1024,1024)
            return [np.ones((1,1,1024,1024),np.float32)]

    def unavailable(path):
        raise ValueError("unsupported precision")

    monkeypatch.setattr(adapters,"_isnet_net",unavailable)
    monkeypatch.setattr(adapters,"session",lambda path:Network())
    model = read_manifest(manifest(tmp_path,adapter="isnet1024",capability="segmentation"))
    mask = adapters.infer(np.zeros((150,300,3),np.uint8),model)
    assert mask.shape == (150,300) and mask.min() == 255


def test_unavailable_and_incompatible_trials(monkeypatch,tmp_path):
    monkeypatch.setattr(models,"trial",None)
    image = np.full((150,300,3),180,np.uint8)
    assert not gather_candidates(image,"A4","trial")[0]
    monkeypatch.setattr(models,"trial",read_manifest(manifest(tmp_path)))
    def fail(*args):
        raise RuntimeError("bad inference")
    monkeypatch.setattr(models,"infer",fail)
    cs,notes = gather_candidates(image,"A4","trial")
    assert not cs and "bad inference" in notes[0]
