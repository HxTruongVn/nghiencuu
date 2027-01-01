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
