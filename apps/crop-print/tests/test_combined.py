from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from studio.detect import models, voting
from studio.detect.pipeline import gather_candidates, can_auto_save
from studio.detect.ai import _docaligner_corners


@pytest.mark.parametrize("name", ["dark_card", "portrait_perspective", "two_documents"])
def test_opencv_without_models(name, monkeypatch):
    monkeypatch.setattr(models, "active", lambda: ())
    monkeypatch.setattr(voting, "_ai_ready", lambda key: pytest.fail("AI probe"))
    image = cv2.imdecode(np.fromfile(Path(__file__).resolve().parents[1] / "samples" / (name + ".jpg"), np.uint8), 1)
    candidates, notes = gather_candidates(image, "A4")
    assert candidates, notes
    assert all(c.source == "opencv" and not can_auto_save(c, 0) for c in candidates)
    assert all(c.quad.shape == (4, 2) and np.isfinite(c.quad).all() for c in candidates)
    assert candidates[0].voters


def test_vote_uses_enabled_model_and_ignores_trial(monkeypatch):
    image = np.zeros((300, 240, 3), np.uint8)
    image[40:260, 30:205] = 230
    calls = []
    monkeypatch.setattr(models, "active", lambda: (models.REGISTRY[0], models.REGISTRY[2]))
    monkeypatch.setattr(voting, "_ai_keys_for", lambda key: [])
    monkeypatch.setattr(voting, "_ai_ready", lambda key: (False, ""))
    def segment(rgb, model):
        calls.append(model.key)
        return np.uint8(rgb[:, :, 0] > 100) * 255
    monkeypatch.setattr(models, "segment", segment)
    candidates, notes = gather_candidates(image, "A4", "ensemble")
    assert calls == ["silueta"]
    assert candidates and "silueta" in candidates[0].voters, notes
    assert not can_auto_save(candidates[0], 0)


def test_docaligner_heatmaps():
    heat = np.zeros((1, 4, 32, 32), np.float32)
    for i, (x, y) in enumerate([(4, 4), (28, 4), (28, 28), (4, 28)]):
        heat[0, i, y, x] = 1
    session = SimpleNamespace(get_inputs=lambda: [SimpleNamespace(name="input")], run=lambda *args: [heat])
    image = np.zeros((128, 128, 3), np.uint8)
    assert _docaligner_corners(session, image).shape == (4, 2)
    heat[0, 2] = 0
    assert _docaligner_corners(session, image) is None


def test_isnet_fallback(monkeypatch):
    monkeypatch.setattr(models, "_isnet_net", lambda path: (_ for _ in ()).throw(ValueError()))
    session = SimpleNamespace(run=lambda *args: [np.ones((1, 1, 1024, 1024), np.float32)])
    monkeypatch.setattr(models, "session", lambda path: session)
    result = models.isnet1024(np.zeros((30, 40, 3), np.uint8), "fake.onnx")
    assert result.shape == (30, 40) and result.min() == 255
