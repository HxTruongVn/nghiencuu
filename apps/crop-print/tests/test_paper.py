"""Regression cases for paper coverage. No customer photos."""
import numpy as np
import pytest

from studio.detect.geometry import Candidate
from studio.detect.pipeline import can_auto_save
from studio.detect.refinement import refine


def frame(y):
    return np.float32([[100,y],[700,y],[700,500],[100,500]])


@pytest.mark.parametrize("offset", [-25, 25])
@pytest.mark.parametrize("channels", [1, 3, 4])
def test_move_only_wrong_edge(offset, channels):
    im = np.full((600,800,channels), 50, np.uint8)
    im[100:501,100:701] = 200
    before = [Candidate(frame(100+offset), .4, "weak")], []
    found, notes = refine(im.squeeze(), "Original ratio", before)
    assert notes.previous is before
    assert np.allclose(found[0].quad, frame(100), atol=3)
    assert np.allclose(found[0].quad[2:], frame(100)[2:], atol=.01)
    assert not can_auto_save(found[0], 0)


def test_no_transition_no_move():
    image = np.full((600,800,3), 210, np.uint8)
    before = [Candidate(frame(100), .4, "weak")], []
    assert refine(image, "Original ratio", before) is before
    image[100:501,100:701] = (100, 120, 200)
    assert refine(image, "Original ratio", before) is before


def test_reuse_corner_estimate_without_ai():
    image = np.full((600,800,3), 55, np.uint8)
    image[100:501,100:701] = 215
    outer = np.float32([[80,80],[720,80],[720,520],[80,520]])
    before = [Candidate(outer,.5,"weak",corner_hint=frame(100))], []
    found, notes = refine(image, "Original ratio", before)
    assert notes.previous is before
    assert np.array_equal(found[0].quad, frame(100))
    assert found[0].feats["paper_after"] > found[0].feats["paper_before"]
    assert not can_auto_save(found[0], 0)
