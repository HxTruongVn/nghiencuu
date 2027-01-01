import json
import zipfile

import numpy as np
import pytest

from studio.detect.geometry import quad_iou
from tools.card_pair_samples import DATA, samples


def test_pair_references():
    rows = json.loads(DATA.read_text(encoding="utf-8"))["records"]
    assert len(rows) == len({(r["entry"], r["page"]) for r in rows}) == 31
    assert sum(r["pair"] for r in rows) == 2
    for row in rows:
        assert set(row) <= {"entry", "page", "size", "pair", "before", "after", "regions"}
        assert len(row.get("regions", [])) == (2 if row["pair"] else 0)
        for region in row.get("regions", []):
            ref = np.float32(region["reference_xy"])
            assert ref.shape == (4, 2)
            assert (ref >= 0).all() and (ref < row["size"]).all()
            assert quad_iou(ref, region["prediction_xy"]) == pytest.approx(region["iou"], abs=1e-5)


def test_unrelated_archive(tmp_path):
    archive = tmp_path / "other.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("other.jpg", b"")
    with pytest.raises(ValueError, match="ZIP"):
        next(samples(archive))


def test_synthetic_without_archive(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Synthetic data must never open a ZIP or source photo")

    from PIL import Image
    import cv2
    monkeypatch.setattr(zipfile, "ZipFile", forbidden)
    monkeypatch.setattr(Image, "open", forbidden)
    counts = []
    for rgb, pair, qs in samples():
        h, w, channels = rgb.shape
        assert rgb.dtype == np.uint8 and channels == 3
        assert qs.shape == (2 if pair else 1, 4, 2)
        assert (qs >= 0).all() and (qs < [w, h]).all()
        assert all(cv2.isContourConvex(q) and cv2.contourArea(q) > 0 for q in qs)
        counts.append(len(qs))
    assert counts.count(2) == 2 and counts.count(1) == 29
