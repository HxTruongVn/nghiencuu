from pathlib import Path
import cv2
import numpy as np
import pytest
from studio.detect.pipeline import _detect_job, can_auto_save, gather_candidates
from studio.detect.geometry import quad_iou
from studio.imaging.files import crop_and_warp, write_image
from tools.synthetic_cases import cases

@pytest.mark.parametrize("name,image,truth",list(cases()),ids=[x[0] for x in cases()])
def test_synthetic(name,image,truth):
    cands,notes=gather_candidates(image,"CCCD","auto")
    auto=can_auto_save(cands[0] if cands else None)
    if truth is None:
        assert not auto, (name, cands)
    else:
        assert cands and quad_iou(cands[0].quad,truth) > .95
        if name=="low_contrast":
            assert not auto
        else:
            assert auto


def test_explicit_full_and_no_ratio_override(tmp_path):
    p=tmp_path/"ratio.png"
    im=np.full((540,856,3),120,np.uint8)
    write_image(p,im)
    cands,_=_detect_job(p,"CCCD","auto")
    assert not cands
    cands,_=_detect_job(p,"CCCD","auto",full=True)
    assert can_auto_save(cands[0])
    assert quad_iou(cands[0].quad,np.float32([[0,0],[855,0],[855,539],[0,539]]))>.999


def test_output_ratio_and_resize():
    _,image,q=next(cases())
    scaled=cv2.resize(image,(1931,1448))
    expected=q*np.float32([1931/960,1448/720])
    cands,_=gather_candidates(scaled,"CCCD","auto")
    assert cands and quad_iou(cands[0].quad,expected)>.95
    out=crop_and_warp(scaled,cands[0].quad,"CCCD",300)
    assert out.shape[:2]==(638,1011)
    out=crop_and_warp(image,q,"CCCD",300,target_size=(301,182))
    assert out.shape[:2]==(182,301)


def test_registry():
    from studio.detect import models
    assert [m.key for m in models.REGISTRY]==['silueta','u2netp','isnet']


def test_invalid_image():
    cands,notes=gather_candidates(np.zeros((10,10),np.uint8),"A4","auto")
    assert not cands and notes
