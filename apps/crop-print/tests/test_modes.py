import shutil
import numpy as np
import pytest
from studio.detect import models
from studio.detect.pipeline import gather_candidates, can_auto_save
from studio.imaging.files import write_image

def test_two_visible_sides(monkeypatch):
    mask=np.zeros((1124,792),np.uint8)
    mask[:,45:751]=255
    im=np.repeat(np.where(mask,225,50).astype('uint8')[:,:,None],3,axis=2)
    monkeypatch.setattr(models,'segment',lambda rgb,m:mask)
    cs,notes=gather_candidates(im,'CCCD')
    assert cs and cs[0].feats['inferred'],notes
    assert not can_auto_save(cs[0],0)
    assert np.allclose(cs[0].quad,[[45,0],[750,0],[750,1123],[45,1123]],atol=3)
    assert not gather_candidates(im,'CCCD',custom=(100,100))[0]

def test_sequence(monkeypatch):
    mask=np.zeros((480,640),np.uint8)
    mask[100:400,60:580]=255
    im=np.repeat(mask[:,:,None],3,axis=2)
    calls=[]
    def segment(rgb,m):
        calls.append(m.key)
        if m.key=='silueta' and fail:raise RuntimeError('test')
        return mask
    monkeypatch.setattr(models,'segment',segment)
    fail=False
    assert gather_candidates(im,'A4')[0]
    assert calls==['silueta']
    fail=True
    assert gather_candidates(im,'A4')[0][0].source=='u2netp'
    assert calls==['silueta','silueta','u2netp']

def test_attachment(tmp_path,monkeypatch):
    monkeypatch.setattr(models,'extra',None)
    p=tmp_path/'bad.onnx'
    p.write_bytes(b'bad')
    with pytest.raises(Exception):
        models.attach(p)
    assert models.extra is None
    p=tmp_path/'trial.onnx'
    shutil.copyfile(models.REGISTRY[1].path,p)
    models.attach(p)
    assert models.active()[-1].review_only
    mask=np.zeros((480,640),np.uint8)
    mask[100:400,60:580]=255
    im=np.repeat(mask[:,:,None],3,axis=2)
    monkeypatch.setattr(models,'segment',lambda rgb,m:mask if m.review_only else mask*0)
    cs,_=gather_candidates(im,'A5')
    assert cs[0].source=='local_trial' and not can_auto_save(cs[0],0)

def test_combo_manual(tmp_path,monkeypatch):
    from PySide6.QtWidgets import QApplication,QFileDialog
    from studio.ui.crop_tab import CropTabWidget
    monkeypatch.setenv('APPDATA',str(tmp_path))
    app=QApplication.instance() or QApplication([])
    tab=CropTabWidget()
    try:
        assert tab.cb_model.count()==8
        assert tab.cb_model.findData("adaptive") >= 0
        assert tab.cb_model.findData("document") >= 0
        tab.cb_model.setCurrentIndex(1)
        monkeypatch.setattr(QFileDialog,'getOpenFileName',lambda *args:('',''))
        tab.cb_model.setCurrentIndex(tab.cb_model.findData("manage"))
        assert tab._model_key()=='manual'
        p=tmp_path/'a.png'
        write_image(p,np.zeros((350,600,3),np.uint8))
        tab.set_items([p],tmp_path)
        tab.start_auto()
        assert not tab.auto_running and not tab.cur.detecting and tab.cur.cands==[]
        assert tab.cur.quad is not None and not tab.btn_auto.isEnabled()
    finally:
        tab.shutdown()
        tab.close()

def test_combo_add_and_remove(tmp_path,monkeypatch):
    from PySide6.QtWidgets import QApplication,QFileDialog,QMessageBox
    from studio.ui.crop_tab import CropTabWidget
    monkeypatch.setenv('APPDATA',str(tmp_path))
    monkeypatch.setattr(models,'extra',None)
    app=QApplication.instance() or QApplication([])
    tab=CropTabWidget()
    p=tmp_path/'mới.onnx'
    shutil.copyfile(models.REGISTRY[1].path,p)
    monkeypatch.setattr(QFileDialog,'getOpenFileName',lambda *args:(str(p),''))
    monkeypatch.setattr(QMessageBox,'question',lambda *a,**k:QMessageBox.StandardButton.Yes)
    try:
        tab.cb_model.setCurrentIndex(1)
        tab.cb_model.setCurrentIndex(tab.cb_model.findData("manage"))
        assert tab._model_key()=='auto' and models.extra.path==p
        tab.cb_model.setCurrentIndex(tab.cb_model.findData("manage"))
        assert models.extra is None and tab._model_key()=='auto'
    finally:
        tab.shutdown()
        tab.close()

def test_faint_edge_with_dark_outline(monkeypatch):
    import cv2
    mask=np.zeros((480,640),np.uint8)
    mask[100:400,60:580]=255
    im=np.repeat(np.where(mask,126,116).astype('uint8')[:,:,None],3,axis=2)
    cv2.rectangle(im,(60,100),(579,399),(50,50,50),1)
    monkeypatch.setattr(models,'segment',lambda rgb,m:mask)
    cs,_=gather_candidates(im,'Original ratio')
    assert cs and not can_auto_save(cs[0],0)
    assert any(k=='weak' for k,_ in cs[0].issues)

