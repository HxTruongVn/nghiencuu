from studio.resources import manager as store
from studio.detect import models
from threading import Event
from hashlib import sha256
from io import BytesIO
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from studio.ui.crop_tab import CropTabWidget
from studio.ui.model_manager import ModelManager
import pytest,tarfile,numpy as np

@pytest.fixture
def sandbox(tmp_path,monkeypatch):
    model=models.Model('dummy',tmp_path/'model.onnx')
    data=BytesIO()
    with tarfile.open(fileobj=data,mode='w:gz') as t:
        for name in ['b','a']:
            member=tarfile.TarInfo(name)
            member.size=1
            t.addfile(member,BytesIO(name.encode()))
    raw=data.getvalue()
    spec=dict(name='Sample',bytes=len(raw),size=2,parts=['a','b'],sha256=sha256(raw).hexdigest(),
              model_sha256=sha256(b'ab').hexdigest(),url='https://example.invalid/test')
    monkeypatch.setattr(models,'REGISTRY',(model,))
    monkeypatch.setattr(store,'CATALOG',{'dummy':spec})
    monkeypatch.setattr(store,'urlopen',lambda *a,**kw:BytesIO(raw))
    monkeypatch.setattr(store,'has_ai',lambda:True)
    monkeypatch.setattr(models,'segment',lambda im,m:np.zeros(im.shape[:2],np.uint8))
    return model

def test_no_download_or_ai(monkeypatch,tmp_path):
    monkeypatch.setattr(store,'urlopen',lambda *a,**kw:pytest.fail('network'))
    monkeypatch.setattr(store,'has_ai',lambda:False)
    monkeypatch.setattr(store,'ensure_ai',lambda *a:pytest.fail('auto-install'))
    app=QApplication.instance() or QApplication([])
    for _ in range(2):
        tab=CropTabWidget()
        assert tab._model_key()=='opencv'
        assert not tab.btn_auto.isEnabled()
        dialog=ModelManager(tab)
        assert not dialog.job
        dialog.close()
        tab.shutdown()
        tab.close()

def test_install_toggle_remove(sandbox):
    store.install(sandbox,lambda *a:None,Event())
    assert models.active()==(sandbox,)
    store.enable(sandbox,False)
    assert not models.active()
    store.enable(sandbox,True)
    assert models.active()
    store.remove(sandbox)
    assert not sandbox.path.exists()

def test_bad_hash_and_cancel(sandbox):
    stop=Event()
    stop.set()
    with pytest.raises(InterruptedError):store.install(sandbox,lambda *a:None,stop)
    stop.clear()
    store.CATALOG['dummy']['sha256']='bad'
    with pytest.raises(ValueError):store.install(sandbox,lambda *a:None,stop)
    assert not list(sandbox.path.parent.glob('*.onnx'))

def test_existing_file_safe(sandbox,monkeypatch):
    sandbox.path.write_bytes(b'old')
    def fail(im,m):raise ValueError("invalid")
    monkeypatch.setattr(models,'segment',fail)
    with pytest.raises(ValueError):store.install(sandbox,lambda *a:None,Event())
    assert sandbox.path.read_bytes()==b'old'

def test_worker(sandbox):
    app=QApplication.instance() or QApplication([])
    tab=CropTabWidget()
    d=ModelManager(tab)
    d.show()
    d.start(sandbox)
    for _ in range(100):
        if not d.job:break
        QTest.qWait(20)
    assert d.job is None and d.changed and models.active()
    d.toggle(sandbox)
    assert not models.active()
    d.close()
    tab.shutdown()
    tab.close()

