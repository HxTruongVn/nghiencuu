"""Explicit, local model installs. No network requests on import or discovery."""
from pathlib import Path
from functools import lru_cache
from urllib.request import urlopen
from tempfile import TemporaryDirectory
from importlib.util import find_spec
import hashlib
import importlib
import json
import os
import subprocess
import sys
import tarfile

BASE = Path(__file__).resolve().parents[2]
ROOT = Path(os.environ.get('CROP_PRINT_HOME',BASE))
WEIGHTS = ROOT/'weights'
CATALOG = json.loads(Path(__file__).with_name('catalog.json').read_text(encoding='utf-8'))

def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1<<20),b''):
            h.update(chunk)
    return h.hexdigest()

@lru_cache(maxsize=16)
def _checked(path,stamp,size):
    return digest(path)

def matches(path,spec):
    info=path.stat()
    if spec.get("format") == "onnx":
        return (0 < info.st_size <= spec["bytes"] and
                _checked(path, info.st_mtime_ns, info.st_size) == spec["model_sha256"])
    expected=spec['model_sha256'] if info.st_size==spec['size'] else spec.get('legacy',{}).get(str(info.st_size))
    return bool(expected) and _checked(path,info.st_mtime_ns,info.st_size)==expected

def installed(model):
    try:
        return matches(model.path,CATALOG[model.key])
    except (OSError, KeyError):
        return False

def disabled(model):
    return model.path.with_suffix('.disabled').exists()

def enable(model,active):
    flag=model.path.with_suffix('.disabled')
    if active:
        flag.unlink(missing_ok=True)
    else:
        flag.touch()

def has_ai():
    return find_spec('onnxruntime') is not None

def ready(model):
    return installed(model) and not disabled(model) and has_ai()

def check_cancel(stop):
    if stop.is_set():
        raise InterruptedError('Đã hủy thao tác.')

def ensure_ai(report,stop):
    check_cancel(stop)
    if has_ai():
        return
    if sys.prefix==sys.base_prefix:
        raise RuntimeError('Hãy mở bằng Crop_print.exe để cài AI vào môi trường riêng.')
    report(-1,'Đang cài ONNX Runtime vào môi trường riêng…')
    cmd=[sys.executable,'-I','-m','pip','--isolated','install','--only-binary=:all:',
         '--disable-pip-version-check','-r',str(BASE/'requirements-ai.txt')]
    subprocess.run(cmd,check=True,timeout=600)
    importlib.invalidate_caches()
    check_cancel(stop)
    if not has_ai():
        raise RuntimeError('Chưa tìm thấy ONNX Runtime.')

def unpack(archive,dest,spec,stop):
    if archive.stat().st_size!=spec['bytes'] or digest(archive)!=spec['sha256']:
        raise ValueError('Gói tải về không khớp SHA256 hoặc kích thước.')
    parts={}
    total=0
    with tarfile.open(archive,'r|gz') as tar:
        for member in tar:
            check_cancel(stop)
            if member.name not in spec['parts']:
                continue
            total+=member.size
            if not member.isfile() or member.name in parts or total>spec['size']:
                raise ValueError('Thành phần mô hình không hợp lệ.')
            parts[member.name]=tar.extractfile(member).read()
    with dest.open('wb') as f:
        for name in spec['parts']:
            check_cancel(stop)
            f.write(parts.pop(name))
    if total!=spec['size'] or digest(dest)!=spec['model_sha256']:
        raise ValueError('Mô hình không khớp SHA256.')

def download(archive,spec,report,stop):
    check_cancel(stop)
    report(0,'Đang kết nối máy chủ…')
    with urlopen(spec['url'],timeout=30) as response,archive.open('wb') as f:
        for block in iter(lambda:response.read(256*1024),b''):
            check_cancel(stop)
            if f.tell()+len(block)>spec['bytes']:
                raise ValueError('Gói vượt dung lượng công bố.')
            f.write(block)
            total = spec.get("display_mb", spec["bytes"]/1e6)
            report(min(99, int(100*f.tell()/1e6/total)), f"Đang tải {f.tell()/1e6:.1f} / {total:.1f} MB")
    check_cancel(stop)

def install(model,report,stop,local=None):
    from studio.detect import models
    from dataclasses import replace
    import numpy as np
    spec=CATALOG[model.key]
    model.path.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=model.path.parent) as tmp:
        target=Path(tmp)/model.path.name
        if not installed(model):
            if spec.get("format") == "onnx":
                if local:
                    import shutil
                    if not matches(local, spec):
                        raise ValueError("Tệp không đúng phiên bản hoặc sai SHA256.")
                    shutil.copyfile(local, target)
                else:
                    download(target, spec, report, stop)
                if not matches(target, spec):
                    raise ValueError("Sai SHA256 của mô hình tài liệu.")
            elif local:
                import shutil
                shutil.copyfile(local,target)
                if not matches(target,spec):
                    raise ValueError('Tệp ONNX không khớp phiên bản trong danh mục.')
            else:
                archive=Path(tmp)/'model.tgz'
                download(archive,spec,report,stop)
                report(-1,'Kiểm tra SHA256 và ghép trọng số…')
                unpack(archive,target,spec,stop)
        else:
            target=model.path
        ensure_ai(report,stop)
        report(-1,'Đang chạy thử mô hình…')
        try:
            if model.adapter in ("boxes", "corners"):
                from studio.detect.document_ai import validate
                validate(models.session(target), model.adapter)
            else:
                models.segment(np.full((320,320,3),127,np.uint8),replace(model,path=target))
        finally:
            models.session.cache_clear()
            models._isnet_net.cache_clear()
        check_cancel(stop)
        if target!=model.path:
            os.replace(target,model.path)
        enable(model,True)
        _checked.cache_clear()

def remove(model):
    from studio.detect import models
    models.session.cache_clear()
    models._isnet_net.cache_clear()
    model.path.unlink(missing_ok=True)
    enable(model,True)
    _checked.cache_clear()
