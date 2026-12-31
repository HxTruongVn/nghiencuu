import os,time
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtWidgets import QApplication
import numpy as np
import cv2
import pytest
from studio.detect.pipeline import gather_candidates,can_auto_save
from studio.imaging.files import write_image,read_image,crop_and_warp
from studio.ui.main_window import HxTruongMainWindow

corner=[[-105,180],[610,30],[815,525],[180,690]]
missing=[[-200,80],[700,80],[700,620],[-200,620]]
full=[[115,100],[785,100],[785,610],[115,610]]
def photo(q):
    im=np.full((720,960,3),55,np.uint8)
    cv2.fillConvexPoly(im,np.int32(q),(225,225,225))
    for j in range(5):
        cv2.putText(im,'DOCUMENT SAMPLE',(220,240+55*j),cv2.FONT_HERSHEY_SIMPLEX,1,(55,55,55),2)
    return im

@pytest.mark.parametrize('key',['u2netp','silueta'])
def test_missing(key):
    cs,notes=gather_candidates(photo(missing),'A4',key)
    assert len(notes.graph["lines"])==3 and cs and cs[0].feats["inferred"]
    assert not can_auto_save(cs[0],0)

@pytest.mark.parametrize('key',['u2netp','silueta'])
def test_outside(key):
    im=photo(corner)
    cs,notes=gather_candidates(im,'A4',key)
    assert len(cs)==1 and not can_auto_save(cs[0],.5)
    assert np.linalg.norm(cs[0].quad-np.float32(corner),axis=1).max()<6
    crop=crop_and_warp(im,cs[0].quad,'A4',150)
    assert sorted(crop.shape[:2])==[1240,1754]
    assert np.all(crop[0,0]==255)

def test_gui_masklab(tmp_path,monkeypatch):
    monkeypatch.setenv("APPDATA",str(tmp_path/"settings"))
    app=QApplication.instance() or QApplication([])
    win=HxTruongMainWindow()
    win.show()
    tab=win.crop_tab
    def wait(condition):
        start=time.monotonic()
        while not condition():
            app.processEvents()
            time.sleep(.01)
            assert time.monotonic()-start<30
    try:
        assert tab._model_key()=='auto'
        tab.chk_log.setChecked(False)
        tab.cb_tmpl.setCurrentText('A5')
        tab.ed_out.setText(str(tmp_path/'out'))
        files=[]
        for i,quad in enumerate([corner,missing,full]):
            p=tmp_path/f'ảnh{i}.png'
            write_image(p,photo(quad))
            files.append(p)
        tab.set_items(files,tmp_path)
        tab.start_auto()
        wait(lambda:not tab.auto_running)
        assert [it.state for it in tab.items]==['review','review','auto']
        assert len(win.cropped_list)==1
        assert tab.canvas.graph and tab.canvas.quad[0,0]<0
        win.grab()
        tab.chk_edges.setChecked(False)
        tab.sl_bright.setValue(-35)
        tab.crop_save()
        assert len(win.cropped_list)==2
        assert read_image(win.cropped_list[-1])[0,0].min()>250
        tab.goto(1)
        assert tab.cur.cands and not can_auto_save(tab.cur.cands[0],0)
        assert len(win.cropped_list)==2
        tab.canvas._drag=('pt',0)
        tab.canvas._apply_drag(*tab.canvas.i2c((-300,80)))
        tab.canvas._drag=None
        assert tab.cur.quad[0,0]<-290 and tab.cur.touched
        tab.crop_save()
        assert len(win.cropped_list)==3
        win._send_cropped_to_grid()
        assert win.tabs.currentIndex()==1 and len(win.grid_tab.images)==3
    finally:
        win.close()

