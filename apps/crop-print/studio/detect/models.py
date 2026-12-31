"""Ordered local registry. Add vetted adapters here without modifying the GUI."""
from dataclasses import dataclass
from pathlib import Path
from functools import lru_cache
import numpy as np
import cv2

from studio.resources.manager import WEIGHTS, ready

@dataclass(frozen=True)
class Model:
    key:str
    path:Path
    adapter:str='u2net320'
    review_only:bool=False

DOCUMENT_MODELS = (
    Model("doc_yolo", WEIGHTS / "yolo_doc_v1.onnx", "boxes"),
    Model("doc_corners", WEIGHTS / "lcnet100_h_e_bifpn_256_fp32.onnx", "corners"),
)


def document_models():
    return {m.adapter: m for m in DOCUMENT_MODELS if ready(m)}


REGISTRY=(
    Model('silueta',WEIGHTS/'silueta.onnx'),
    Model('u2netp',WEIGHTS/'u2netp.onnx'),
    Model('isnet',WEIGHTS/'isnet-fp16.onnx','isnet1024',review_only=True),
    # Future approved model: Model('new_id', WEIGHTS/'new.onnx', 'new_adapter'),
)
extra=None

@lru_cache(maxsize=3)
def session(path):
    import onnxruntime as ort
    ort.disable_telemetry_events()
    opt=ort.SessionOptions()
    opt.intra_op_num_threads=4
    opt.inter_op_num_threads=1
    return ort.InferenceSession(str(path),opt,providers=['CPUExecutionProvider'])

def u2net320(rgb,path):
    net=session(path)
    inputs=net.get_inputs()
    if len(inputs)!=1 or inputs[0].type!='tensor(float)' or inputs[0].shape!=[1,3,320,320]:
        raise ValueError('Cần đầu vào RGB float32 [1,3,320,320]')
    x=cv2.resize(rgb,(320,320),interpolation=cv2.INTER_LANCZOS4).astype('f')
    x/=max(float(x.max()),1.)
    x=(x-np.float32([.485,.456,.406]))/np.float32([.229,.224,.225])
    out=net.run([net.get_outputs()[0].name],{inputs[0].name:x.transpose(2,0,1)[None]})[0]
    if out.shape!=(1,1,320,320) or not np.isfinite(out).all():
        raise ValueError('Cần đầu ra mask [1,1,320,320] hữu hạn')
    raw=out[0,0]
    span=float(np.ptp(raw))
    prob=(raw-raw.min())/span if span>1e-6 else np.zeros_like(raw)
    return cv2.resize(np.uint8(np.clip(prob*255,0,255)),(rgb.shape[1],rgb.shape[0]),interpolation=cv2.INTER_LANCZOS4)

from threading import Lock
_isnet_lock = Lock()

@lru_cache(maxsize=1)
def _isnet_net(path):
    net = cv2.dnn.readNetFromONNX(str(path))
    if net.empty() or 'output' not in net.getUnconnectedOutLayersNames():
        raise ValueError("OpenCV không đọc được IS-Net")
    return net

def isnet1024(rgb,path):
    """IMG.LY 1.4.5 medium. RGB in [0,255], output after sigmoid."""
    x = cv2.dnn.blobFromImage(rgb, 1/256., (1024,1024), (128,128,128), swapRB=False)
    try:
        with _isnet_lock:
            net = _isnet_net(path)
            net.setInput(x)
            out = net.forward('output').copy()
    except (cv2.error,ValueError):
        # Some older OpenCV builds cannot import half precision weights.
        out = session(path).run(['output'],{'input':x})[0]
    if out.shape != (1,1,1024,1024) or not np.isfinite(out).all():
        raise ValueError("Mặt nạ IS-Net không hợp lệ")
    alpha = (255*np.clip(out[0,0],0,1)).astype(np.uint8)
    return cv2.resize(alpha,(rgb.shape[1],rgb.shape[0]),interpolation=cv2.INTER_LINEAR)

ADAPTERS={'u2net320':u2net320, 'isnet1024':isnet1024}

def segment(rgb,model):
    alpha=ADAPTERS[model.adapter](rgb,model.path)
    if alpha.shape!=rgb.shape[:2] or alpha.dtype!=np.uint8:
        raise ValueError('Adapter phải trả mask uint8 H×W cùng cỡ ảnh')
    return alpha

def attach(path):
    """One optional, session-only fallback. Never auto-import scripts."""
    global extra
    path=Path(path).resolve(strict=True)
    if path.suffix.lower()!='.onnx' or not path.is_file():
        raise ValueError('Chỉ nhận tệp ONNX')
    if any(path.samefile(m.path) for m in REGISTRY if m.path.exists()):
        raise ValueError('Mô hình đã có trong danh sách tích hợp.')
    trial=Model('local_'+path.stem,path,review_only=True)
    segment(np.full((320,320,3),100,np.uint8),trial)
    extra=trial

def active():
    local=extra
    return tuple(m for m in REGISTRY if ready(m))+((local,) if local else ())
