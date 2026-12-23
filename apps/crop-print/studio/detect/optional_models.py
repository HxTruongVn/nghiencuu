from __future__ import annotations

import os
import importlib.util
import threading
from pathlib import Path
from studio.config import AI_LABELS, DOCALIGNER_FILE, ENSEMBLE_KEYS
from studio.detect.types import DocumentScanError

_MODEL_SESSIONS: dict[str, object] = {}
_MODEL_LOCK = threading.Lock()


def _is_module_available(module_name: str) -> bool:
    try:
        return importlib.util.find_spec(module_name) is not None
    except Exception:
        return False


def _rembg_weight_candidates(model_name: str) -> list:
    """Các vị trí rembg có thể lưu file mô hình (rembg mới: <home>/models/<tên>/<tên>.onnx; rembg cũ: ~/.u2net/<tên>.onnx)."""
    fname = f"{model_name}.onnx"
    xdg = os.getenv("XDG_DATA_HOME")
    homes = []
    if os.getenv("U2NET_HOME"):
        homes.append(Path(os.getenv("U2NET_HOME")).expanduser())
    if os.getenv("REMBG_HOME"):
        homes.append(Path(os.getenv("REMBG_HOME")).expanduser())
    homes.append(Path(xdg).expanduser() / "rembg" if xdg else Path.home() / ".rembg")
    homes.append(Path(xdg).expanduser() / ".u2net" if xdg else Path.home() / ".u2net")
    out = []
    for h in homes:
        out.append(h / "models" / model_name / fname)
        out.append(h / fname)
    return out

def _get_rembg_weight_path(model_name: str) -> Path:
    cands = _rembg_weight_candidates(model_name)
    for p in cands:
        if p.is_file():
            return p
    return cands[0]

def _docaligner_path() -> Path:
    return Path.home() / ".HxTruong" / "models" / DOCALIGNER_FILE

def _ai_ready(key: str) -> tuple[bool, str]:
    if key == "docaligner":
        if not _is_module_available("onnxruntime"):
            return False, "chưa cài onnxruntime"
        if not _docaligner_path().is_file():
            return False, "chưa có file mô hình"
        return True, "sẵn sàng"
    if not _is_module_available("rembg") or not _is_module_available("onnxruntime"):
        return False, "chưa cài rembg/onnxruntime"
    if not _get_rembg_weight_path(key).is_file():
        return False, f"chưa tải file '{key}.onnx'"
    return True, "sẵn sàng"

def _ai_keys_for(model_key: str) -> list:
    """Các mô hình AI sẽ chạy cho lựa chọn `model_key` (chế độ tổng hợp: chỉ những mô hình đã cài)."""
    if model_key == "opencv":
        return []
    if model_key == "auto":
        return ["u2net"]
    if model_key == "ensemble":
        return [k for k in ENSEMBLE_KEYS if _ai_ready(k)[0]]
    return [model_key] if model_key in AI_LABELS else []

def _get_rembg_session(model_name: str = "u2net"):
    try:
        from rembg import new_session
    except ImportError as exc:
        raise DocumentScanError(
            "Chưa cài thư viện AI (rembg). Xem hướng dẫn trong README."
        ) from exc

    cache_key = f"rembg:{model_name}"
    with _MODEL_LOCK:
        if cache_key not in _MODEL_SESSIONS:
            try:
                _MODEL_SESSIONS[cache_key] = new_session(model_name)
            except Exception as exc:
                raise DocumentScanError(
                    f"Không thể tải hoặc khởi tạo mô hình '{model_name}': {exc}"
                ) from exc
        return _MODEL_SESSIONS[cache_key]


def _get_docaligner_session():
    cache_key = "docaligner"
    with _MODEL_LOCK:
        if cache_key not in _MODEL_SESSIONS:
            path = _docaligner_path()
            if not path.is_file():
                raise DocumentScanError(f"Chưa có mô hình DocAligner: {path}")
            try:
                import onnxruntime as ort

                _MODEL_SESSIONS[cache_key] = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
            except Exception as exc:
                raise DocumentScanError(f"Không khởi tạo được DocAligner: {exc}") from exc
        return _MODEL_SESSIONS[cache_key]


