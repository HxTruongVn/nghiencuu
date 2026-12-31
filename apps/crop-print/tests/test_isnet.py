import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from pathlib import Path
import cv2
import numpy as np
import pytest
from studio.detect import models
from studio.detect.pipeline import gather_candidates,can_auto_save

@pytest.mark.parametrize('rotation',[0,1,2,3])
@pytest.mark.parametrize('template',['CCCD','Original ratio'])
def test_three(rotation,template,monkeypatch):
    m=np.zeros((960,1280),np.uint8)
    cv2.fillConvexPoly(m,np.int32([[65,90],[1277,99],[1279,868],[32,865]]),255)
    m=np.rot90(m,rotation).copy()
    im=cv2.cvtColor(m,cv2.COLOR_GRAY2BGR)
    monkeypatch.setattr(models,'segment',lambda rgb,model:m)
    cs,notes=gather_candidates(im,template)
    assert len(notes.graph['lines'])==3 and cs,notes
    assert cs[0].feats['inferred'] and cs[0].feats['mask_iou']>.97
    assert not can_auto_save(cs[0],0)

def test_third_fallback(monkeypatch):
    m=np.zeros((500,720),np.uint8)
    m[50:-50,75:-75]=255
    im=cv2.cvtColor(m,cv2.COLOR_GRAY2BGR)
    calls=[]
    def mask(rgb,model):
        calls.append(model.key)
        return m if model.key=='isnet' else m*0
    monkeypatch.setattr(models,'segment',mask)
    cs,_=gather_candidates(im,'A4')
    assert calls==['silueta','u2netp','isnet']
    assert cs[0].source=='isnet' and not can_auto_save(cs[0],0)

def test_model_real():
    img=cv2.imread(str(Path(__file__).resolve().parents[1]/'samples'/'dark_card.jpg'))
    a=models.segment(img[:,:,::-1],models.REGISTRY[2])
    assert a.shape==img.shape[:2] and a.min()<127<a.max()

def test_ui(tmp_path,monkeypatch):
    from studio.ui.crop_tab import CropTabWidget
    from PySide6.QtWidgets import QApplication,QGroupBox
    import time
    from studio.imaging.files import write_image
    monkeypatch.setenv("APPDATA",str(tmp_path))
    app=QApplication.instance() or QApplication([])
    tab=CropTabWidget()
    try:
        m=np.zeros((500,720),np.uint8)
        m[50:-50,75:-75]=255
        monkeypatch.setattr(models,'segment',lambda rgb,model:m)
        p=tmp_path/'a.png'
        write_image(p,cv2.cvtColor(m,cv2.COLOR_GRAY2BGR))
        tab.chk_isnet.parentWidget().setChecked(True)
        tab.chk_isnet.setChecked(True)
        tab.set_items([p],tmp_path)
        for _ in range(150):
            time.sleep(0.02)
            app.processEvents()
            if not tab.cur.detecting:break
        assert tab.cur.cands[0].source=='isnet'
        assert not tab.btn_auto.isEnabled()
        tab.chk_isnet.setChecked(False)
        for _ in range(150):
            time.sleep(0.02)
            app.processEvents()
            if not tab.cur.detecting:break
        assert tab.cur.cands[0].source=='silueta'
        assert tab.btn_auto.isEnabled()
    finally:
        tab.shutdown()
        tab.close()

