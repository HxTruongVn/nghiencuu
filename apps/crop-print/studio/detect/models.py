"""Compatibility API for Crop Print. Inference and registration live in studio.vision."""
from pathlib import Path
import numpy as np

from studio.resources.manager import CATALOG, WEIGHTS, ready
from studio.vision import Model, Registry, read_manifest
from studio.vision import adapters
from studio.vision.adapters import ADAPTERS, infer, probe, segment, u2net320
from studio.vision.runtime import session, _isnet_net, clear_sessions

BUILTINS = Registry.from_catalog(CATALOG, WEIGHTS)
DOCUMENT_MODELS = BUILTINS.select("detection") + BUILTINS.select("corners")
REGISTRY = BUILTINS.select("segmentation", include_trials=True)
extra = None
trial = None


def isnet1024(rgb, path):
    """Preserve the original entry point and its replaceable runtime loaders."""
    return adapters.isnet1024(rgb, path, load_dnn=_isnet_net, load_session=session)


def document_models():
    return {m.adapter: m for m in DOCUMENT_MODELS if ready(m)}


def attach_manifest(path):
    """Validate before publishing. Local packages never enter active() or voting."""
    global trial
    candidate = read_manifest(path, BUILTINS.entries)
    clear_sessions()
    probe(candidate)
    trial = candidate
    return candidate


def detach():
    global extra, trial
    extra = trial = None
    clear_sessions()


def attach(path):
    """One optional, session-only fallback. Never auto-import scripts."""
    global extra
    path=Path(path).resolve(strict=True)
    if path.suffix.lower()!='.onnx' or not path.is_file():
        raise ValueError('Chỉ nhận tệp ONNX')
    if any(path.samefile(m.path) for m in REGISTRY if m.path.exists()):
        raise ValueError('Mô hình đã có trong danh sách tích hợp.')
    legacy=Model('local_'+path.stem,path,review_only=True)
    segment(np.full((320,320,3),100,np.uint8),legacy)
    extra=legacy

def active():
    local=extra
    return tuple(m for m in REGISTRY if ready(m))+((local,) if local else ())
