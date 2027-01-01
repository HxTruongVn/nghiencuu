"""Bounded, lazy CPU sessions. Importing this module does not load ONNX Runtime."""
from functools import lru_cache
from threading import Lock
import cv2

@lru_cache(maxsize=3)
def session(path):
    import onnxruntime as ort
    ort.disable_telemetry_events()
    opt=ort.SessionOptions()
    opt.intra_op_num_threads=4
    opt.inter_op_num_threads=1
    return ort.InferenceSession(str(path),opt,providers=['CPUExecutionProvider'])

_isnet_lock = Lock()

@lru_cache(maxsize=1)
def _isnet_net(path):
    net = cv2.dnn.readNetFromONNX(str(path))
    if net.empty() or 'output' not in net.getUnconnectedOutLayersNames():
        raise ValueError("OpenCV không đọc được IS-Net")
    return net


def clear_sessions():
    session.cache_clear()
    _isnet_net.cache_clear()
