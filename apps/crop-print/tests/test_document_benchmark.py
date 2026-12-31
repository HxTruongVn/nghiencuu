import numpy as np
from studio.data.training import log_training_sample
from studio.detect.geometry import Candidate, quad_iou
from tools.benchmark import dataset_cases, measure


def test_rotated_group_and_partial_review(tmp_path):
    image = np.zeros((200, 400, 3), np.uint8)
    image[20:90,30:150] = 185
    a = np.float32([[30,20],[150,20],[150,90],[30,90]])
    b = a + [200,0]
    options = dict(template="CCCD", touched=True, cands=[], model_key="document",
                   group_id="test", group_size=2)
    src = tmp_path / "photo.jpg"
    path = log_training_sample(tmp_path, src, image, a, document=1, **options)
    assert not list(dataset_cases(tmp_path))
    rotated = np.column_stack((199-b[:,1], b[:,0]))
    assert path == log_training_sample(tmp_path, src, np.rot90(image,-1), rotated,
                                       document=2, rotation=90, **options)
    [(_, _, truth, _)] = dataset_cases(tmp_path)
    assert quad_iou(truth[0],a) > .999 and quad_iou(truth[1],b) > .999
    cs = [Candidate(q, 1., "test", feats={"documents":2}) for q in truth[::-1]]
    assert measure(cs, truth, 450)["accurate"] == 2
    assert measure([cs[0],cs[0]], truth, 450)["accurate"] == 1
    for c in cs:
        c.feats.clear()
    assert measure(cs, truth, 450)["detected"] == 1


def test_inner_box_does_not_hide_coloured_document(monkeypatch):
    from studio.detect import models, document_ai
    from studio.detect.pipeline import gather_candidates, can_auto_save
    from tools.synthetic_cases import cases
    _, image, truth = next(x for x in cases() if x[0] == "color_same_luma")
    inner = np.float32([[230,198],[383,198],[383,487],[230,487]])
    box = Candidate(inner, .12, "Hộp tạm", voters=["Hộp tạm"], issues=[("box","review")])
    monkeypatch.setattr(models, "document_models", lambda: {"boxes": object()})
    monkeypatch.setattr(document_ai, "recognize", lambda *args: ([box], []))
    found, _ = gather_candidates(image, "CCCD", "document")
    assert quad_iou(found[0].quad, truth) > .95
    assert found[-1] is box and not can_auto_save(found[0], 0)
