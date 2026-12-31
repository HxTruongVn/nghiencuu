import os
import time
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtWidgets import QApplication
from studio.ui.crop_tab import CropTabWidget
from studio.imaging.files import write_image
from tools.synthetic_cases import cases


def wait_for(app,predicate):
    limit=time.monotonic()+10
    while time.monotonic()<limit:
        app.processEvents()
        if predicate():
            return
        time.sleep(.01)
    raise AssertionError("Timed out waiting for automatic processing")


def test_single_image_auto_save(tmp_path, monkeypatch):
    # Don't read or write a user's real session.
    monkeypatch.setenv("APPDATA",str(tmp_path/"settings"))
    app=QApplication.instance() or QApplication([])
    tab=CropTabWidget()
    try:
        assert tab._model_key()=="auto"
        tab.cb_tmpl.setCurrentText("CCCD")
        tab.ed_out.setText(str(tmp_path/"out"))
        tab.ed_thr.setText(".90")
        tab.chk_full.setChecked(False)
        _,image,_=next(cases())
        p=tmp_path/"photo.png"
        write_image(p,image)
        tab.set_items([p],tmp_path)
        assert tab.idx==0
        tab.start_auto()
        wait_for(app,lambda:not tab.auto_running)
        assert tab.items[0].state=="auto"
        assert tab.items[0].out.is_file()
        assert p.is_file()
        from PIL import Image
        with Image.open(tab.items[0].out) as out:
            assert out.size==(1011,638)
    finally:
        tab.shutdown()
        tab.close()


def test_manual_edit_not_auto_saved(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA",str(tmp_path/"settings"))
    app=QApplication.instance() or QApplication([])
    tab=CropTabWidget()
    try:
        assert tab._model_key()=="auto"
        tab.ed_out.setText(str(tmp_path/"out"))
        _,image,_=next(cases())
        p=tmp_path/"photo.png"
        write_image(p,image)
        tab.set_items([p],tmp_path)
        tab._mark_touched()
        tab.start_auto()
        wait_for(app,lambda:not tab.auto_running)
        assert tab.items[0].state=="review"
        assert tab.items[0].out is None
    finally:
        tab.shutdown()
        tab.close()

