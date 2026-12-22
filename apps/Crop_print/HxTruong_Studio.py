"""
HxTruong Studio (PyQt6) - Giao diện hiện đại cho 2 quy trình:
  Tab 1  Cắt ảnh   : tìm khung giấy tờ/CCCD/A4..., kéo góc/cạnh + kính lúp, duyệt nhanh, nắn phẳng và lưu.
  Tab 2  Xếp phôi  : xếp ảnh vào lưới phôi trên khổ giấy, xem trước từng tờ, xuất JPG/PNG/TIFF và in.

Cài đặt:
  pip install PyQt6 opencv-python numpy pillow
  (Tuỳ chọn: pip install rembg onnxruntime  |  pip install gdown  |  pip install pywin32)
"""
from __future__ import annotations

import os

# Giới hạn số luồng AI trước khi nạp rembg/onnxruntime để tránh đơ máy
os.environ.setdefault("OMP_NUM_THREADS", str(max(1, (os.cpu_count() or 4) // 2)))

import hashlib
import importlib.util
import json
import math
import re
import subprocess
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageOps
from PyQt6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QImage,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSplitter,
    QStatusBar,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
    QHeaderView,
    QAbstractItemView,
)


# ==========================================================================
# PHẦN LÕI 1: CẮT ẢNH (HxTruong_Crop)
# ==========================================================================
TEMPLATE_DIMENSIONS_MM: dict[str, tuple[float, float]] = {
    "A3": (297.0, 420.0),
    "A4": (210.0, 297.0),
    "A5": (148.0, 210.0),
    "A6": (105.0, 148.0),
    "CCCD": (53.98, 85.60),
}

TEMPLATE_RATIOS: dict[str, float] = {
    name: dims[0] / dims[1] for name, dims in TEMPLATE_DIMENSIONS_MM.items()
}

SUPPORTED_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".bmp",
    ".tif",
    ".tiff",
    ".webp",
}

DETECTION_MODELS: dict[str, str] = {
    "Tổng hợp mọi mô hình (Khuyên dùng)": "ensemble",
    "AI: u2net (đa dụng)": "u2net",
    "AI: isnet (viền sắc hơn)": "isnet-general-use",
    "AI: BiRefNet-lite (chính xác, chậm)": "birefnet-general-lite",
    "AI: DocAligner (4 góc, thử nghiệm)": "docaligner",
    "Auto (u2net + OpenCV)": "auto",
    "OpenCV (hình học, không AI)": "opencv",
}

# BẢNG ĐĂNG KÝ MÔ HÌNH AI - nơi DUY NHẤT khai báo một mô hình (nhãn, loại, nhóm, trọng số phiếu).
#   kind  : "mask" = mô hình tô vùng giấy tờ (rembg) | "corners" = mô hình trả thẳng 4 góc
#   tier  : 0 = nhanh, luôn chạy trong chế độ "Tổng hợp"
#           1 = chậm hoặc còn thử nghiệm: chỉ chạy khi nhóm 0 chưa đủ đồng thuận (và chỉ khi đã cài)
#   weight: trọng số phiếu. ĐÂY LÀ GIÁ TRỊ KHỞI ĐẦU, chưa hiệu chỉnh bằng dữ liệu thật của bạn.
# Thêm mô hình mới = thêm một dòng ở đây (và một dòng trong DETECTION_MODELS nếu muốn chọn riêng trong giao diện).
MODEL_SPECS: dict[str, dict] = {
    "u2net": {"label": "u2net", "kind": "mask", "tier": 0, "weight": 1.0},
    "isnet-general-use": {"label": "isnet", "kind": "mask", "tier": 0, "weight": 1.0},
    "birefnet-general-lite": {"label": "BiRefNet", "kind": "mask", "tier": 1, "weight": 1.2},
    "docaligner": {"label": "DocAligner", "kind": "corners", "tier": 1, "weight": 0.7},
}
AI_LABELS: dict[str, str] = {k: v["label"] for k, v in MODEL_SPECS.items()}
ENSEMBLE_KEYS = tuple(k for k, v in MODEL_SPECS.items() if v["tier"] == 0)

# DocAligner (heatmap 4 góc tài liệu): chạy trực tiếp file ONNX bằng onnxruntime, không cần gói docaligner/capybara.
DOCALIGNER_FILE = "fastvit_sa24_h_e_bifpn_256_fp32.onnx"
DOCALIGNER_GDRIVE_ID = "14vUH77v6yGg7zFctUgcT6BzV5Iisg4Dl"
DOCALIGNER_INPUT = 256

# Dữ liệu huấn luyện ghi lại từ các lần bạn xác nhận khung (Cắt & lưu)
DATASET_DIR = Path.home() / "HxTruong_Dataset"
DATASET_MAX_SIDE = 1280

MAX_OUTPUT_DIMENSION = 16000
MAX_OUTPUT_PIXELS = 160_000_000
MAX_SOURCE_PIXELS = 120_000_000
Image.MAX_IMAGE_PIXELS = MAX_SOURCE_PIXELS

_MODEL_SESSIONS: dict[str, object] = {}
_MODEL_LOCK = threading.Lock()


@dataclass
class DetectionResult:
    image: np.ndarray
    points: np.ndarray
    confidence: float
    score: float
    method: str
    template_name: str
    dpi: int = 300


class DocumentScanError(RuntimeError):
    pass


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

def missing_models(model_key: str) -> list:
    if model_key == "opencv":
        return []
    if model_key == "auto":
        keys = ["u2net"]
    elif model_key == "ensemble":
        keys = list(ENSEMBLE_KEYS)
    else:
        keys = [model_key] if model_key in AI_LABELS else []
    return [k for k in keys if not _ai_ready(k)[0]]


def get_model_availability(model_key: str) -> tuple[bool, str]:
    if model_key == "opencv":
        return True, "Sẵn sàng (OpenCV nội bộ)"
    if model_key == "auto":
        ok, why = _ai_ready("u2net")
        return True, "Sẵn sàng (u2net + OpenCV)" if ok else f"Sẵn sàng (OpenCV); u2net {why}"
    if model_key == "ensemble":
        have = [AI_LABELS[k] for k in ENSEMBLE_KEYS if _ai_ready(k)[0]]
        if have:
            return True, "Sẵn sàng: " + ", ".join(have) + " + OpenCV"
        return True, "Chưa có mô hình AI - đang chỉ dùng OpenCV"
    ok, why = _ai_ready(model_key)
    label = AI_LABELS.get(model_key, model_key)
    return (True, f"Sẵn sàng ({label})") if ok else (False, f"{label}: {why}")


def _ensure_image(image: np.ndarray) -> None:
    if image is None or not isinstance(image, np.ndarray) or image.size == 0:
        raise DocumentScanError("Ảnh đầu vào rỗng hoặc không hợp lệ.")
    if image.ndim not in (2, 3):
        raise DocumentScanError("Ảnh phải là ảnh grayscale hoặc ảnh màu BGR.")
    if image.shape[0] < 20 or image.shape[1] < 20:
        raise DocumentScanError("Ảnh quá nhỏ để phát hiện tài liệu.")


def _resize_for_detection(image: np.ndarray, max_dim: int = 900) -> tuple[np.ndarray, float]:
    _ensure_image(image)
    height, width = image.shape[:2]
    current_max = max(height, width)
    if current_max <= max_dim:
        return image.copy(), 1.0
    scale = max_dim / float(current_max)
    resized = cv2.resize(
        image,
        (max(1, int(round(width * scale))), max(1, int(round(height * scale)))),
        interpolation=cv2.INTER_AREA,
    )
    return resized, scale


def order_points(points: np.ndarray | list[list[float]]) -> np.ndarray:
    pts = np.asarray(points, dtype=np.float32).reshape(-1, 2)
    if pts.shape != (4, 2):
        raise DocumentScanError("Cần đúng 4 điểm để tạo phép biến đổi phối cảnh.")
    if not np.isfinite(pts).all():
        raise DocumentScanError("Tọa độ góc chứa giá trị không hợp lệ.")

    hull = cv2.convexHull(pts).reshape(-1, 2)
    if hull.shape != (4, 2):
        raise DocumentScanError("Bốn điểm phát hiện không tạo thành tứ giác lồi.")

    center = hull.mean(axis=0)
    angles = np.arctan2(hull[:, 1] - center[1], hull[:, 0] - center[0])
    ordered = hull[np.argsort(angles)]

    start = int(np.argmin(ordered.sum(axis=1)))
    ordered = np.roll(ordered, -start, axis=0)

    first_edge = ordered[1] - ordered[0]
    second_edge = ordered[2] - ordered[1]
    cross = float(first_edge[0] * second_edge[1] - first_edge[1] * second_edge[0])
    if cross < 0:
        ordered = np.array(
            [ordered[0], ordered[3], ordered[2], ordered[1]], dtype=np.float32
        )
    return ordered.astype(np.float32)


def _polygon_area(points: np.ndarray) -> float:
    return float(abs(cv2.contourArea(points.astype(np.float32))))


def _line_from_points(points: np.ndarray, reference_normal: Optional[np.ndarray] = None) -> Optional[np.ndarray]:
    if len(points) < 2:
        return None
    try:
        data = np.asarray(points, dtype=np.float32).reshape(-1, 1, 2)
        vx, vy, x0, y0 = cv2.fitLine(data, cv2.DIST_L1, 0, 0.01, 0.01).reshape(-1)
        direction = np.array([float(vx), float(vy)], dtype=np.float64)
        direction /= max(np.linalg.norm(direction), 1e-12)
        normal = np.array([-direction[1], direction[0]], dtype=np.float64)
        normal /= max(np.linalg.norm(normal), 1e-12)
        if reference_normal is not None and np.dot(normal, reference_normal) < 0:
            normal = -normal
        offset = -float(normal[0] * x0 + normal[1] * y0)
        return np.array([normal[0], normal[1], offset], dtype=np.float64)
    except (cv2.error, ValueError, FloatingPointError):
        return None


def _line_intersection_coefficients(line_a: np.ndarray, line_b: np.ndarray) -> Optional[np.ndarray]:
    a1, b1, c1 = map(float, line_a)
    a2, b2, c2 = map(float, line_b)
    denominator = a1 * b2 - a2 * b1
    if abs(denominator) < 1e-8:
        return None
    point = np.array(
        [(b1 * c2 - b2 * c1) / denominator, (c1 * a2 - c2 * a1) / denominator],
        dtype=np.float32,
    )
    return point if np.isfinite(point).all() else None


def _expected_aspect(template_name: Optional[str]) -> Optional[float]:
    ratio = TEMPLATE_RATIOS.get(template_name or "")
    return None if ratio is None else 1.0 / ratio


def _odd(value: float) -> int:
    v = int(max(3, round(value)))
    return v if v % 2 == 1 else v + 1


def _estimate_aspect(quad: np.ndarray) -> float:
    q = order_points(quad)
    w = 0.5 * (np.linalg.norm(q[1] - q[0]) + np.linalg.norm(q[2] - q[3]))
    h = 0.5 * (np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1]))
    return max(w, h) / max(min(w, h), 1e-6)


def _quad_quality_score(
    quad: np.ndarray,
    image_shape: tuple[int, int],
    min_area_ratio: float,
    expected_aspect: Optional[float],
    mask_area: Optional[float] = None,
) -> float:
    height, width = image_shape[:2]
    area = _polygon_area(quad)
    area_ratio = area / max(1.0, float(height * width))
    if area < 20 or area_ratio < min_area_ratio or area_ratio > 0.96:
        return 0.0

    angles = []
    for i in range(4):
        u = quad[(i - 1) % 4] - quad[i]
        v = quad[(i + 1) % 4] - quad[i]
        denom = max(np.linalg.norm(u) * np.linalg.norm(v), 1e-8)
        cosv = float(np.dot(u, v) / denom)
        angles.append(math.degrees(math.acos(max(-1.0, min(1.0, cosv)))))

    min_angle = min(angles)
    max_angle = max(angles)
    if min_angle < 12.0 or max_angle > 168.0:
        return 0.0

    geom_q = min(1.0, min_angle / 35.0, (180.0 - max_angle) / 35.0)
    aspect = _estimate_aspect(quad)
    if expected_aspect is None:
        aspect_q = 0.85 if 1.05 <= aspect <= 2.4 else 0.55
    else:
        aspect_q = math.exp(-(math.log(aspect / expected_aspect) ** 2) / (2 * 0.25 ** 2))

    size_q = min(1.0, area_ratio / 0.12)
    if mask_area is not None and area > 0:
        fill_q = min(1.0, mask_area / area)
        if fill_q < 0.65:
            return 0.0
        return 0.35 * geom_q + 0.25 * aspect_q + 0.25 * fill_q + 0.15 * size_q

    return 0.45 * geom_q + 0.35 * aspect_q + 0.20 * size_q


def _snap_quad_to_edges(
    image: np.ndarray,
    quad: np.ndarray,
    band_ratio: float = 0.012,
    samples: int = 64,
    max_shift_ratio: float = 0.025,
) -> tuple[np.ndarray, list[float]]:
    height, width = image.shape[:2]
    band = max(4, int(round(band_ratio * min(height, width))))
    max_shift = max(6.0, max_shift_ratio * min(height, width))
    smooth = cv2.GaussianBlur(image, (0, 0), 1.0).astype(np.float32)
    if smooth.ndim == 2:
        smooth = smooth[:, :, None]

    q = order_points(quad).astype(np.float64)
    tol = max(1.5, 0.003 * min(height, width))
    lines, supports = [], []
    offsets = np.arange(-band, band + 1, dtype=np.float32)
    ts = np.linspace(0.08, 0.92, samples)

    for i in range(4):
        a, b = q[i], q[(i + 1) % 4]
        direction = (b - a) / max(np.linalg.norm(b - a), 1e-9)
        normal = np.array([-direction[1], direction[0]])
        base = a[None, :] + ts[:, None] * (b - a)[None, :]
        px = (base[:, 0:1] + offsets[None, :] * normal[0]).astype(np.float32)
        py = (base[:, 1:2] + offsets[None, :] * normal[1]).astype(np.float32)

        grad = np.zeros_like(px)
        for c in range(smooth.shape[2]):
            prof = cv2.remap(
                smooth[:, :, c], px, py, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
            )
            grad += np.diff(prof, axis=1, prepend=prof[:, :1]) ** 2
        grad = np.sqrt(grad)

        weight = grad * (1.0 - 0.55 * np.abs(offsets)[None, :] / band)
        best = np.argmax(weight, axis=1)
        rows = np.arange(samples)
        strength = grad[rows, best]
        strong = strength > max(2.5, float(np.median(grad)) * 2.2)
        pts = np.stack([px[rows, best], py[rows, best]], axis=1)

        line = _line_from_points(pts[strong]) if strong.sum() >= 10 else None
        if line is None:
            ln = _line_from_points(np.array([a, b]))
            lines.append(ln)
            supports.append(0.0)
            continue

        resid = np.abs(pts @ line[:2] + line[2])
        inl = strong & (resid <= tol)
        if inl.sum() >= 10:
            refit = _line_from_points(pts[inl])
            if refit is not None:
                line = refit
                resid = np.abs(pts @ line[:2] + line[2])
                inl = strong & (resid <= tol)
        lines.append(line)
        supports.append(float(inl.mean()))

    corners = []
    for i in range(4):
        pt = _line_intersection_coefficients(lines[i - 1], lines[i])
        if pt is None or np.linalg.norm(pt - q[i]) > max_shift:
            return q.astype(np.float32), supports
        corners.append(pt)
    return np.asarray(corners, np.float32), supports


def _get_rembg_session(model_name: str = "u2net"):
    try:
        from rembg import new_session
    except ImportError as exc:
        raise DocumentScanError(
            "Chưa cài thư viện AI (rembg). Hãy bấm nút 'Tải u2net'."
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


def _quad_from_contour(contour: np.ndarray) -> Optional[np.ndarray]:
    hull = cv2.convexHull(contour)
    perimeter = cv2.arcLength(hull, True)
    if perimeter < 30:
        return None

    polygon = None
    for eps in (0.01, 0.015, 0.022, 0.03, 0.045):
        approx = cv2.approxPolyDP(hull, eps * perimeter, True).reshape(-1, 2)
        if len(approx) < 4:
            break
        polygon = approx.astype(np.float64)
        if len(approx) <= 8:
            break

    if polygon is None or len(polygon) < 4:
        rect = cv2.minAreaRect(hull)
        return cv2.boxPoints(rect).astype(np.float32)

    if len(polygon) == 4:
        return polygon.astype(np.float32)

    count = len(polygon)
    lengths = [np.linalg.norm(polygon[(i + 1) % count] - polygon[i]) for i in range(count)]
    chosen = sorted(np.argsort(lengths)[-4:])
    lines = []
    for i in chosen:
        p, q = polygon[i], polygon[(i + 1) % count]
        a, b = p[1] - q[1], q[0] - p[0]
        norm = math.hypot(a, b)
        if norm < 1e-9:
            return None
        lines.append((a / norm, b / norm, -(a * p[0] + b * p[1]) / norm))

    corners = []
    for i in range(4):
        pt = _line_intersection_coefficients(np.array(lines[i - 1]), np.array(lines[i]))
        if pt is None:
            rect = cv2.minAreaRect(hull)
            return cv2.boxPoints(rect).astype(np.float32)
        corners.append(pt)

    quad = np.array(corners, np.float32)
    if np.abs(quad - hull.reshape(-1, 2).mean(axis=0)).max() > 2.5 * max(cv2.boundingRect(hull)[2:]):
        rect = cv2.minAreaRect(hull)
        return cv2.boxPoints(rect).astype(np.float32)
    return quad


def _extract_quad_from_ai_mask(
    mask: np.ndarray,
    small_bgr: np.ndarray,
    min_area_ratio: float,
    expected_aspect: Optional[float],
    snap: bool = True,
) -> Optional[tuple[np.ndarray, float]]:
    height, width = mask.shape[:2]
    short = min(height, width)

    k_clean = _odd(short * 0.012)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k_clean, k_clean))
    best: Optional[tuple[float, np.ndarray]] = None

    for thresh in (95, 135):
        _, binary = cv2.threshold(mask, thresh, 255, cv2.THRESH_BINARY)
        binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)
        binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel)

        contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            continue

        for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:5]:
            area = float(cv2.contourArea(contour))
            quad = _quad_from_contour(contour)
            if quad is None:
                continue
            try:
                q = order_points(quad)
            except DocumentScanError:
                continue
            score = _quad_quality_score(
                q, (height, width), min_area_ratio, expected_aspect, mask_area=area
            )
            if score > 0.0 and (best is None or score > best[0]):
                best = (score, q)

    if best is None:
        return None

    score, best_quad = best
    if not snap:
        return best_quad, float(min(0.99, score))
    try:
        snapped, supports = _snap_quad_to_edges(
            small_bgr, best_quad, band_ratio=0.010, max_shift_ratio=0.02
        )
        if (
            np.mean(supports) >= 0.45
            and 0.85 <= (_polygon_area(snapped) / max(_polygon_area(best_quad), 1.0)) <= 1.15
        ):
            best_quad = snapped
    except (DocumentScanError, cv2.error, ValueError):
        pass

    return best_quad, float(min(0.99, score))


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


def _docaligner_corners(session, bgr: np.ndarray, threshold: float = 0.3) -> Optional[np.ndarray]:
    """Chạy mô hình heatmap 4 góc của DocAligner. Trả về 4 điểm (px của `bgr`) hoặc None nếu không thấy đủ 4 góc."""
    h, w = bgr.shape[:2]
    x = cv2.resize(bgr, (DOCALIGNER_INPUT, DOCALIGNER_INPUT), interpolation=cv2.INTER_LINEAR)
    x = np.transpose(x, (2, 0, 1)).astype(np.float32)[None] / 255.0
    heat = np.asarray(session.run(None, {session.get_inputs()[0].name: x})[0])[0]
    if heat.ndim != 3 or heat.shape[0] < 4:
        return None
    pts = []
    for ch in range(4):
        hm = cv2.resize(heat[ch].astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
        peak = float(hm.max())
        if peak < threshold:
            return None
        binary = (hm >= max(threshold, 0.5 * peak)).astype(np.uint8)
        cnts, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not cnts:
            return None
        c = max(cnts, key=cv2.contourArea)
        m = cv2.moments(c)
        if m["m00"] > 1e-6:
            pts.append((m["m10"] / m["m00"], m["m01"] / m["m00"]))
        else:
            pts.append((float(c[:, 0, 0].mean()), float(c[:, 0, 1].mean())))
    return np.asarray(pts, np.float32)


def _detect_with_docaligner(
    image: np.ndarray,
    min_area_ratio: float,
    template_name: Optional[str],
    snap: bool = True,
) -> Optional[tuple[np.ndarray, float, str]]:
    session = _get_docaligner_session()
    small, scale = _resize_for_detection(image, max_dim=1024)
    pts = _docaligner_corners(session, small)
    if pts is None:
        return None
    try:
        q = order_points(pts)
    except DocumentScanError:
        return None
    score = _quad_quality_score(q, small.shape[:2], min_area_ratio, _expected_aspect(template_name))
    if score <= 0.0:
        return None
    quad_full = (q / scale).astype(np.float32)
    if not snap:
        return quad_full, float(min(0.99, score)), "AI (DocAligner)"
    try:
        snapped, supports = _snap_quad_to_edges(image, quad_full, band_ratio=0.008, max_shift_ratio=0.015)
        if (
            np.mean(supports) >= 0.50
            and 0.90 <= (_polygon_area(snapped) / max(_polygon_area(quad_full), 1.0)) <= 1.10
        ):
            quad_full = snapped
    except (DocumentScanError, cv2.error, ValueError):
        pass
    return quad_full, float(min(0.99, score)), "AI (DocAligner)"


def download_docaligner() -> Path:
    path = _docaligner_path()
    if path.is_file():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    if not _is_module_available("gdown"):
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "gdown"])
        importlib.invalidate_caches()
    import gdown

    tmp = path.with_suffix(".part")
    try:
        gdown.download(id=DOCALIGNER_GDRIVE_ID, output=str(tmp), quiet=True)
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        raise DocumentScanError(f"không tải được từ Google Drive ({exc}). Có thể tải tay file {DOCALIGNER_FILE} vào {path.parent}") from exc
    if not tmp.is_file() or tmp.stat().st_size < 1_000_000:
        tmp.unlink(missing_ok=True)
        raise DocumentScanError(f"không tải được từ Google Drive. Có thể tải tay file {DOCALIGNER_FILE} vào {path.parent}")
    tmp.replace(path)
    return path


def install_ai_model(key: str) -> None:
    """Cài thư viện (nếu thiếu) và tải file mô hình AI `key`. Chạy trong luồng nền."""
    if key == "docaligner":
        if not _is_module_available("onnxruntime"):
            subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "onnxruntime"])
            importlib.invalidate_caches()
        download_docaligner()
        _get_docaligner_session()
        return
    if not _is_module_available("rembg") or not _is_module_available("onnxruntime"):
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "rembg", "onnxruntime"])
        importlib.invalidate_caches()
    _get_rembg_session(key)


def _detect_with_rembg(
    image: np.ndarray,
    min_area_ratio: float,
    template_name: Optional[str],
    model_name: str = "u2net",
) -> Optional[tuple[np.ndarray, float, str]]:
    from rembg import remove

    session = _get_rembg_session(model_name)
    small, scale = _resize_for_detection(image, max_dim=800)
    rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
    pil_in = Image.fromarray(rgb)

    mask_pil = remove(pil_in, session=session, only_mask=True)
    mask = np.array(mask_pil)
    if mask.ndim == 3:
        mask = mask[:, :, 0]

    expected = _expected_aspect(template_name)
    extracted = _extract_quad_from_ai_mask(mask, small, min_area_ratio, expected)
    if extracted is None:
        return None

    quad_small, confidence = extracted
    quad_full = (quad_small / scale).astype(np.float32)

    try:
        snapped, supports = _snap_quad_to_edges(
            image, quad_full, band_ratio=0.008, max_shift_ratio=0.015
        )
        if (
            np.mean(supports) >= 0.50
            and 0.90 <= (_polygon_area(snapped) / max(_polygon_area(quad_full), 1.0)) <= 1.10
        ):
            quad_full = snapped
    except (DocumentScanError, cv2.error, ValueError):
        pass

    return quad_full, confidence, f"AI ({model_name})"


def _detect_with_u2net(
    image: np.ndarray,
    min_area_ratio: float,
    template_name: Optional[str],
) -> Optional[tuple[np.ndarray, float, str]]:
    return _detect_with_rembg(image, min_area_ratio, template_name, "u2net")


def _build_support_edges(small: np.ndarray, dilate: bool = True) -> np.ndarray:
    if small.ndim == 2:
        small = cv2.cvtColor(small, cv2.COLOR_GRAY2BGR)
    elif small.ndim == 3 and small.shape[2] == 4:
        small = cv2.cvtColor(small, cv2.COLOR_BGRA2BGR)

    if small.ndim != 3 or small.shape[2] != 3:
        raise DocumentScanError("Detector chỉ nhận ảnh grayscale, BGR hoặc BGRA.")

    denoised = cv2.bilateralFilter(small, d=7, sigmaColor=45, sigmaSpace=45)
    lab = cv2.cvtColor(denoised, cv2.COLOR_BGR2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    l_eq = clahe.apply(l_ch)

    edges = np.zeros(l_ch.shape, np.uint8)
    for channel, (lo, hi) in (
        (l_eq, (35, 100)),
        (l_eq, (70, 170)),
        (a_ch, (15, 45)),
        (b_ch, (15, 45)),
    ):
        edges |= cv2.Canny(channel, lo, hi)

    if dilate:
        return cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=1)
    return edges


def _side_support(quad: np.ndarray, edge_map: np.ndarray, samples: int = 60) -> list[float]:
    height, width = edge_map.shape[:2]
    result: list[float] = []
    ts = np.linspace(0.06, 0.94, samples)
    for i in range(4):
        a, b = quad[i], quad[(i + 1) % 4]
        pts = a[None, :] * (1 - ts[:, None]) + b[None, :] * ts[:, None]
        xs = np.round(pts[:, 0]).astype(int)
        ys = np.round(pts[:, 1]).astype(int)
        inside = (xs >= 0) & (xs < width) & (ys >= 0) & (ys < height)
        hits = np.full(samples, 0.4, np.float32)
        hits[inside] = (edge_map[ys[inside], xs[inside]] > 0).astype(np.float32)
        result.append(float(hits.mean()))
    return result


def _detect_with_opencv(
    image: np.ndarray,
    min_area_ratio: float,
    template_name: Optional[str],
) -> Optional[tuple[np.ndarray, float, str]]:
    small, scale = _resize_for_detection(image, 900)
    height, width = small.shape[:2]
    short = min(height, width)
    expected = _expected_aspect(template_name)

    denoised = cv2.bilateralFilter(small, d=7, sigmaColor=45, sigmaSpace=45)
    lab = cv2.cvtColor(denoised, cv2.COLOR_BGR2LAB)
    edges = _build_support_edges(small, dilate=False)
    dilated = cv2.dilate(edges, np.ones((5, 5), np.uint8))

    masks: list[tuple[str, np.ndarray]] = []
    k_close = _odd(short * 0.015)
    closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((k_close, k_close), np.uint8))
    cnts, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    filled = np.zeros((height, width), np.uint8)
    for c in cnts:
        if cv2.contourArea(c) > height * width * 0.02:
            cv2.drawContours(filled, [c], -1, 255, -1)
    masks.append(("Biên khép kín", filled))

    for name, ch in (("Kênh L", lab[:, :, 0]), ("Kênh a", lab[:, :, 1]), ("Kênh b", lab[:, :, 2])):
        if int(ch.max()) - int(ch.min()) >= 15:
            _, m = cv2.threshold(ch, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            masks.append((name, m))
            masks.append((name + " đảo", 255 - m))

    best: Optional[tuple[float, np.ndarray, str]] = None
    for name, mask in masks:
        k = _odd(short * 0.02)
        m = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
        contours, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:5]:
            area = float(cv2.contourArea(contour))
            quad = _quad_from_contour(contour)
            if quad is None:
                continue
            try:
                q = order_points(quad)
            except DocumentScanError:
                continue
            geom_q = _quad_quality_score(
                q, (height, width), min_area_ratio, expected, mask_area=area
            )
            if geom_q <= 0.0:
                continue
            supports = _side_support(q, dilated)
            edge_q = 0.6 * float(np.mean(supports)) + 0.4 * float(np.min(supports))
            if edge_q < 0.35:
                continue
            score = 0.55 * edge_q + 0.45 * geom_q
            if best is None or score > best[0]:
                best = (score, q, f"OpenCV ({name})")

    if best is None:
        return None
    score, quad, method = best
    return (quad / scale).astype(np.float32), float(min(1.0, score)), method


def _safe_output_size(
    width: float,
    height: float,
    max_dimension: int = MAX_OUTPUT_DIMENSION,
) -> tuple[int, int]:
    if not math.isfinite(float(width)) or not math.isfinite(float(height)):
        raise DocumentScanError("Kích thước đầu ra không hợp lệ.")
    output_width = int(round(width))
    output_height = int(round(height))
    if output_width < 2 or output_height < 2:
        raise DocumentScanError("Kích thước đầu ra phải lớn hơn hoặc bằng 2 px.")
    if max(output_width, output_height) > max_dimension:
        raise DocumentScanError(
            f"Kích thước xuất {output_width}×{output_height}px vượt giới hạn {max_dimension}px/cạnh."
        )
    total_pixels = output_width * output_height
    if total_pixels > MAX_OUTPUT_PIXELS:
        raise DocumentScanError(
            f"Ảnh đầu ra có {total_pixels / 1_000_000:.1f} MP, vượt giới hạn {MAX_OUTPUT_PIXELS / 1_000_000:.0f} MP."
        )
    return output_width, output_height


def expand_quad(points: np.ndarray | list[list[float]], margin_percent: float) -> np.ndarray:
    if not np.isfinite(margin_percent) or margin_percent < 0 or margin_percent > 50:
        raise DocumentScanError("Vùng lân cận phải nằm trong khoảng 0–50%.")
    rect = order_points(points)
    if margin_percent == 0:
        return rect
    center = rect.mean(axis=0)
    factor = 1.0 + float(margin_percent) / 100.0
    return (center + (rect - center) * factor).astype(np.float32)


def crop_and_warp(
    image: np.ndarray,
    points: np.ndarray | list[list[float]],
    template_name: str = "A4",
    dpi: int = 300,
    max_output_dimension: int = MAX_OUTPUT_DIMENSION,
    target_size: Optional[tuple[int, int]] = None,
) -> np.ndarray:
    _ensure_image(image)
    if dpi < 10 or dpi > 2400:
        raise DocumentScanError("DPI phải nằm trong khoảng 10 đến 2400.")

    rect = order_points(points)
    top_width = float(np.linalg.norm(rect[1] - rect[0]))
    bottom_width = float(np.linalg.norm(rect[2] - rect[3]))
    left_height = float(np.linalg.norm(rect[3] - rect[0]))
    right_height = float(np.linalg.norm(rect[2] - rect[1]))

    source_width = max(top_width, bottom_width)
    source_height = max(left_height, right_height)
    if source_width < 2 or source_height < 2:
        raise DocumentScanError("Tứ giác tài liệu quá nhỏ hoặc bị suy biến.")

    if target_size is not None:
        if len(target_size) != 2 or target_size[0] <= 0 or target_size[1] <= 0:
            raise DocumentScanError("Kích thước mục tiêu phải là hai số nguyên dương.")
        target_width, target_height = _safe_output_size(
            target_size[0], target_size[1], max_output_dimension
        )
    elif template_name == "Original ratio":
        target_width, target_height = _safe_output_size(
            source_width, source_height, max_output_dimension
        )
    else:
        if template_name not in TEMPLATE_DIMENSIONS_MM:
            raise DocumentScanError(f"Template không được hỗ trợ: {template_name}")
        short_mm, long_mm = TEMPLATE_DIMENSIONS_MM[template_name]
        landscape = source_width >= source_height
        width_mm = long_mm if landscape else short_mm
        height_mm = short_mm if landscape else long_mm
        px_width = (width_mm / 25.4) * float(dpi)
        px_height = (height_mm / 25.4) * float(dpi)
        target_width, target_height = _safe_output_size(
            px_width, px_height, max_output_dimension
        )

    destination = np.array(
        [
            [0, 0],
            [target_width - 1, 0],
            [target_width - 1, target_height - 1],
            [0, target_height - 1],
        ],
        dtype=np.float32,
    )

    try:
        matrix = cv2.getPerspectiveTransform(rect, destination)
        interp = cv2.INTER_CUBIC if target_width >= source_width else cv2.INTER_AREA
        result = cv2.warpPerspective(
            image,
            matrix,
            (target_width, target_height),
            flags=interp,
            borderMode=cv2.BORDER_REPLICATE,
        )
    except cv2.error as exc:
        raise DocumentScanError(f"Không thể hiệu chỉnh phối cảnh: {exc}") from exc

    if result is None or result.size == 0:
        raise DocumentScanError("Kết quả crop rỗng.")
    return result


def read_image(path: str | Path) -> np.ndarray:
    image_path = Path(path)
    if not image_path.is_file():
        raise DocumentScanError(f"Không tìm thấy file ảnh: {image_path}")
    if image_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise DocumentScanError("Định dạng ảnh chưa được hỗ trợ.")

    try:
        with Image.open(image_path) as pil:
            width, height = pil.size
            if width < 20 or height < 20:
                raise DocumentScanError("Ảnh quá nhỏ để xử lý.")
            if width * height > MAX_SOURCE_PIXELS:
                raise DocumentScanError(
                    f"Ảnh nguồn {width}×{height}px vượt giới hạn {MAX_SOURCE_PIXELS / 1_000_000:.0f} MP."
                )
            pil = ImageOps.exif_transpose(pil)
            rgb = np.asarray(pil.convert("RGB"), dtype=np.uint8)
        image = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    except DocumentScanError:
        raise
    except Exception as exc:
        raise DocumentScanError(f"Không thể đọc ảnh: {exc}") from exc

    _ensure_image(image)
    return image


def unique_output_path(path: Path) -> Path:
    path = Path(path)
    if not path.exists():
        return path
    for index in range(2, 10000):
        candidate = path.with_name(f"{path.stem}_{index:02d}{path.suffix}")
        if not candidate.exists():
            return candidate
    raise FileExistsError(f"Không tìm được tên file trống cho: {path}")


def atomic_pil_save(image: Image.Image, path: Path, image_format=None, **save_kwargs):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f".{path.stem}.{uuid.uuid4().hex}{path.suffix}")
    try:
        if image_format:
            image.save(temp_path, format=image_format, **save_kwargs)
        else:
            image.save(temp_path, **save_kwargs)
        os.replace(temp_path, path)
    finally:
        if temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass


def write_image(path: str | Path, image: np.ndarray, dpi: int = 300) -> None:
    _ensure_image(image)
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    extension = output_path.suffix.lower() or ".jpg"
    if extension not in SUPPORTED_EXTENSIONS:
        raise DocumentScanError("Định dạng file đầu ra chưa được hỗ trợ.")

    try:
        if image.ndim == 2:
            pil_img = Image.fromarray(image)
        else:
            rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
            pil_img = Image.fromarray(rgb)

        save_kwargs: dict = {"dpi": (int(dpi), int(dpi))}
        if extension in (".jpg", ".jpeg"):
            save_kwargs["quality"] = 95
            save_kwargs["subsampling"] = 0

        atomic_pil_save(pil_img, output_path, **save_kwargs)
    except (OSError, ValueError) as exc:
        raise DocumentScanError(f"Không thể lưu ảnh: {exc}") from exc

    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise DocumentScanError("File đầu ra không được tạo hoặc có kích thước bằng 0.")


@dataclass
class Candidate:
    quad: np.ndarray
    score: float
    method: str
    adj: float = 0.0
    agree: int = 0
    issues: list = field(default_factory=list)
    votes: float = 0.0                              # tỉ lệ phiếu (theo trọng số) ủng hộ khung này, 0..1
    voters: list = field(default_factory=list)      # tên các nguồn đã bỏ phiếu cho khung này
    feats: dict = field(default_factory=dict)       # các đặc trưng đã chấm (biên, tương phản, mặt nạ...)


def _safe_order(quad) -> Optional[np.ndarray]:
    try:
        return order_points(quad)
    except (DocumentScanError, cv2.error, ValueError):
        return None


def quad_iou(a: np.ndarray, b: np.ndarray) -> float:
    a = np.asarray(a, np.float32)
    b = np.asarray(b, np.float32)
    try:
        inter, _ = cv2.intersectConvexConvex(a, b)
    except cv2.error:
        return 0.0
    union = _polygon_area(a) + _polygon_area(b) - float(inter)
    return float(inter) / union if union > 1e-6 else 0.0


def quad_issues(quad, shape, expected_aspect: Optional[float], template_name: str = "") -> list:
    q = _safe_order(quad)
    if q is None:
        return [("invalid", "tứ giác không hợp lệ")]
    h, w = shape[:2]
    issues = []
    tx, ty = 0.01 * w, 0.01 * h
    if (q[:, 0] < -tx).any() or (q[:, 0] > w - 1 + tx).any() or (q[:, 1] < -ty).any() or (q[:, 1] > h - 1 + ty).any():
        issues.append(("outside", "có góc nằm ngoài ảnh"))
    if expected_aspect:
        dev = abs(_estimate_aspect(q) / expected_aspect - 1.0)
        if dev > 0.12:
            issues.append(("aspect", f"tỉ lệ khung lệch {dev * 100:.0f}% so với {template_name or 'mẫu'}"))
    angles = []
    for i in range(4):
        u, v = q[(i - 1) % 4] - q[i], q[(i + 1) % 4] - q[i]
        denom = max(float(np.linalg.norm(u) * np.linalg.norm(v)), 1e-8)
        angles.append(math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(u, v)) / denom)))))
    if any(a < 12.0 or a > 168.0 for a in angles):
        issues.append(("degenerate", "khung gần suy biến (góc quá nhọn hoặc quá bẹt)"))
    elif any(a < 65.0 or a > 115.0 for a in angles):
        issues.append(("skew", "khung bị méo (góc quá lệch 90°)"))
    return issues


def default_quad(shape, expected_aspect: Optional[float]) -> np.ndarray:
    h, w = shape[:2]
    asp = expected_aspect or 1.4
    if w >= h:
        qw = 0.7 * w
        qh = qw / asp
        if qh > 0.8 * h:
            qh = 0.8 * h
            qw = qh * asp
    else:
        qh = 0.7 * h
        qw = qh / asp
        if qw > 0.8 * w:
            qw = 0.8 * w
            qh = qw * asp
    cx, cy = w / 2.0, h / 2.0
    return np.array(
        [[cx - qw / 2, cy - qh / 2], [cx + qw / 2, cy - qh / 2], [cx + qw / 2, cy + qh / 2], [cx - qw / 2, cy + qh / 2]],
        np.float32,
    )


def _contour_candidates(image: np.ndarray, template_name: str) -> list:
    small, scale = _resize_for_detection(image, 700)
    h, w = small.shape[:2]
    edges = _build_support_edges(small, dilate=False)
    expected = _expected_aspect(template_name)
    out = []
    for k in (9, 15):
        closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
        cnts, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for c in sorted(cnts, key=cv2.contourArea, reverse=True)[:6]:
            quad = _quad_from_contour(c)
            q = _safe_order(quad) if quad is not None else None
            if q is None:
                continue
            score = _quad_quality_score(q, (h, w), 0.02, expected)
            if score > 0.0:
                out.append(Candidate((q / scale).astype(np.float32), float(score), "Đường biên"))
    return out


def _family(method: str) -> str:
    return method.split()[0]


# ==========================================================================
# BỘ KẾT HỢP NHIỀU NGUỒN: mỗi nguồn là MỘT PHIẾU, mọi khung chấm bằng CÙNG MỘT thước
#   0) Nguồn "Nền": học màu nền từ viền ảnh, chủ thể là phần không giống nền (cũng là một phiếu và một mặt nạ).
#   1) Mỗi mô hình/phương pháp chỉ đưa ra bằng chứng thô (khung chưa snap, không tự chấm lại).
#   2) Các mặt nạ AI được trộn thành một mặt nạ đồng thuận; các khung đồng ý nhau (IoU) được trộn
#      thành một khung (trung vị từng góc).
#   3) Mọi khung (kể cả khung trộn) được chấm bằng các đặc trưng đo trực tiếp trên ảnh + tỉ lệ phiếu.
#   4) Mọi nguồn được snap vào cạnh theo CÙNG một quy tắc trước khi bỏ phiếu. Mô hình chậm chỉ chạy khi các mô hình nhanh chưa đồng thuận.
# Các trọng số dưới đây là giá trị khởi đầu, chưa được hiệu chỉnh bằng dữ liệu thật.
# ==========================================================================
VOTE_IOU = 0.85            # hai khung coi là "cùng một giấy tờ" khi IoU >= ngưỡng này
GEO_WEIGHTS = {"OpenCV": 0.8, "Đường biên": 0.6}   # trọng số phiếu của hai nguồn hình học
CONFIDENT_VOTE = 0.55      # tỉ lệ phiếu tối thiểu để khỏi chạy các mô hình chậm (tier 1)
CONFIDENT_ADJ = 0.80       # và điểm tối thiểu của khung tốt nhất
FEATURE_WEIGHTS = {"vote": 0.25, "mask": 0.20, "edge": 0.15, "contrast": 0.15, "bgfit": 0.15, "self": 0.10}
USE_BACKGROUND = True      # bật mô hình nền: suy ra chủ thể bằng cách loại trừ phần nền
BG_WEIGHT = 0.8            # trọng số phiếu của nguồn "Nền"
BG_MIN_PURITY = 0.65       # ít nhất ngần này dải viền ảnh phải thống nhất là "nền", nếu không thì bỏ qua mô hình nền
# Điểm thô (trung bình có trọng số các đặc trưng) chia cho hằng số này để ngưỡng tự lưu mặc định 0.90 của giao diện
# vẫn dùng được. Đây là quy đổi TẠM THỜI, chưa hiệu chỉnh bằng dữ liệu thật: xem "auto_feats" trong nhật ký huấn luyện.
SCORE_SCALE = 0.90


def _estimate_background(small_bgr: np.ndarray) -> tuple:
    """Học màu nền từ DẢI VIỀN ảnh (tối đa 3 cụm màu, ví dụ mặt bàn có vân hoặc 2 vùng sáng-tối).
    Trả về (d, độ_thuần): d = khoảng cách chuẩn hoá tới màu nền gần nhất (< 1 nghĩa là giống nền);
    độ_thuần = tỉ lệ dải viền nằm trong mô hình nền. Độ lệch sáng (L) được giảm trọng số để bóng đổ không bị tính là chủ thể."""
    h, w = small_bgr.shape[:2]
    lab = cv2.cvtColor(cv2.GaussianBlur(small_bgr, (0, 0), 2.0).astype(np.float32) / 255.0, cv2.COLOR_BGR2Lab)
    b = max(6, int(round(0.03 * min(h, w))))
    strip = np.zeros((h, w), bool)
    strip[:b], strip[-b:], strip[:, :b], strip[:, -b:] = True, True, True, True
    data = lab[strip].astype(np.float32)
    if len(data) > 4000:
        data = data[np.random.default_rng(0).choice(len(data), 4000, replace=False)]
    k = 3 if len(data) >= 60 else 1
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 0.5)
    _, labels, centers = cv2.kmeans(data, k, None, crit, 3, cv2.KMEANS_PP_CENTERS)
    labels = labels.ravel()
    wts = np.array([0.5, 1.0, 1.0], np.float32)
    d = np.full((h, w), np.inf, np.float32)
    for i in range(k):
        sel = data[labels == i]
        if len(sel) < 0.10 * len(data):
            continue                                    # cụm quá nhỏ: có thể là một góc của giấy tờ chạm mép
        sigma = max(float(np.sqrt(sel.var(axis=0).sum())), 2.0)
        diff = (lab - centers[i][None, None, :]) * wts[None, None, :]
        d = np.minimum(d, np.sqrt((diff ** 2).sum(axis=2)) / max(2.5 * sigma, 5.0))
    if not np.isfinite(d).all():
        raise DocumentScanError("không học được màu nền")
    return d, float((d[strip] < 1.0).mean())


def _background_mask(small_bgr: np.ndarray, d: np.ndarray) -> np.ndarray:
    """Chủ thể = phần KHÔNG giống nền. Xác suất ban đầu từ khoảng cách màu, rồi GrabCut tinh chỉnh
    (dải viền giống nền được ghim là nền chắc chắn). Trả về mặt nạ uint8 0..255."""
    h, w = d.shape
    prob = (1.0 / (1.0 + np.exp(-3.0 * (d - 1.6)))).astype(np.float32)
    prob = cv2.morphologyEx(prob, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    try:
        sc = min(1.0, 400.0 / max(h, w))
        sw, sh = max(8, int(round(w * sc))), max(8, int(round(h * sc)))
        sm = cv2.resize(small_bgr, (sw, sh), interpolation=cv2.INTER_AREA)
        ps = cv2.resize(prob, (sw, sh), interpolation=cv2.INTER_AREA)
        ds = cv2.resize(d, (sw, sh), interpolation=cv2.INTER_AREA)
        gc = np.full((sh, sw), cv2.GC_PR_BGD, np.uint8)
        gc[ps > 0.5] = cv2.GC_PR_FGD
        b = max(3, int(round(0.03 * min(sh, sw))))
        strip = np.zeros((sh, sw), bool)
        strip[:b], strip[-b:], strip[:, :b], strip[:, -b:] = True, True, True, True
        gc[strip & (ds < 1.0)] = cv2.GC_BGD
        if (gc == cv2.GC_PR_FGD).sum() > 50 and (gc == cv2.GC_BGD).sum() > 50:
            cv2.grabCut(sm, gc, None, np.zeros((1, 65)), np.zeros((1, 65)), 3, cv2.GC_INIT_WITH_MASK)
            fg = ((gc == cv2.GC_FGD) | (gc == cv2.GC_PR_FGD)).astype(np.float32)
            prob = cv2.GaussianBlur(cv2.resize(fg, (w, h), interpolation=cv2.INTER_LINEAR), (0, 0), 1.2)
    except cv2.error:
        pass
    return np.clip(prob * 255.0, 0, 255).astype(np.uint8)


@dataclass
class _Source:
    family: str                 # khóa họ phiếu: khóa mô hình, "OpenCV", "Đường biên"
    label: str                  # tên ngắn hiển thị
    weight: float
    kind: str                   # "ai" | "geo"
    quads: list = field(default_factory=list)   # [(khung toạ độ ảnh gốc đã sắp xếp, điểm tự chấm)]


def _to_bgr(img: np.ndarray) -> np.ndarray:
    if img.ndim == 2:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    if img.shape[2] == 4:
        return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    return img


def _geometry_factor(quad, issues: list, expected: Optional[float]) -> float:
    f = 1.0
    for code, _ in issues:
        if code == "invalid":
            f = 0.0
        elif code == "outside":
            f *= 0.35
        elif code == "degenerate":
            f *= 0.15
        elif code == "skew":
            f *= 0.6
    if expected and f > 0:
        dev = abs(_estimate_aspect(quad) / expected - 1.0)
        f *= max(0.3, math.exp(-(dev ** 2) / (2 * 0.15 ** 2)))
    return f


class _Scene:
    """Dữ liệu dùng chung để chấm điểm mọi khung bằng cùng một thước (ở độ phân giải thu nhỏ)."""

    def __init__(self, image: np.ndarray, template_name: str):
        self.image = image
        self.template_name = template_name
        self.expected = _expected_aspect(template_name)
        small, self.scale = _resize_for_detection(image, 800)
        self.small = _to_bgr(small)
        self.h, self.w = self.small.shape[:2]
        self.edges = _build_support_edges(self.small, dilate=True)
        blur = cv2.GaussianBlur(self.small, (0, 0), 1.5)
        self.lab = cv2.cvtColor(blur.astype(np.float32) / 255.0, cv2.COLOR_BGR2Lab)
        self.prob: Optional[np.ndarray] = None      # mặt nạ đồng thuận (0..1) từ các mô hình mask
        self.bgd: Optional[np.ndarray] = None       # khoảng cách tới màu nền (None = không có mô hình nền)
        self._refined: dict = {}

    def _bgfit(self, qs: np.ndarray) -> Optional[float]:
        """Dải ngay NGOÀI khung phải là nền, dải ngay TRONG khung phải KHÔNG phải nền.
        Khung nhỏ hơn giấy tờ (ngoài vẫn là giấy tờ) hoặc lớn hơn (trong vẫn là nền) đều bị trừ điểm."""
        poly = np.zeros((self.h, self.w), np.uint8)
        cv2.fillConvexPoly(poly, np.round(qs).astype(np.int32), 1)
        k = _odd(0.025 * min(self.h, self.w))
        ker = np.ones((k, k), np.uint8)
        outer = (cv2.dilate(poly, ker) - poly) > 0
        inner = (poly - cv2.erode(poly, ker)) > 0
        if outer.sum() < 20 or inner.sum() < 20:
            return None                                   # khung sát mép ảnh: không đủ dữ kiện
        return 0.5 * float((self.bgd[outer] < 1.2).mean()) + 0.5 * float((self.bgd[inner] > 1.5).mean())

    def refine(self, q: np.ndarray) -> np.ndarray:
        """Snap vào cạnh theo CÙNG MỘT quy tắc cho mọi nguồn (trước đây chỉ vài nguồn được snap)."""
        key = np.round(np.asarray(q, np.float32), 1).tobytes()
        if key not in self._refined:
            self._refined[key] = _snap_final(self.image, np.asarray(q, np.float32)).astype(np.float32)
        return self._refined[key]

    def set_masks(self, masks: list) -> None:
        """masks: [(mặt nạ uint8 0..255, trọng số)] -> trung bình có trọng số."""
        if not masks:
            self.prob = None
            return
        w = np.array([m[1] for m in masks], np.float32)
        w /= float(w.sum())
        stack = np.stack([m[0].astype(np.float32) / 255.0 for m in masks])
        self.prob = np.tensordot(w, stack, axes=1).astype(np.float32)

    def fused_mask_u8(self) -> np.ndarray:
        return np.clip(self.prob * 255.0, 0, 255).astype(np.uint8)

    def _lab_at(self, pts: np.ndarray) -> np.ndarray:
        mx = pts[:, 0].reshape(1, -1).astype(np.float32)
        my = pts[:, 1].reshape(1, -1).astype(np.float32)
        return cv2.remap(self.lab, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)[0]

    def _contrast(self, q: np.ndarray) -> float:
        """Tỉ lệ điểm dọc 4 cạnh mà màu phía trong và phía ngoài cạnh thật sự khác nhau."""
        band = max(3.0, 0.012 * min(self.h, self.w))
        ts = np.linspace(0.08, 0.92, 40)
        cen = q.mean(axis=0)
        fr = []
        for i in range(4):
            a, b = q[i], q[(i + 1) % 4]
            d = b - a
            n = np.array([-d[1], d[0]], np.float32) / max(float(np.linalg.norm(d)), 1e-6)
            if float(np.dot(cen - (a + b) / 2.0, n)) < 0:
                n = -n                                  # n hướng vào trong
            base = a[None, :] + ts[:, None] * d[None, :]
            pin, pout = base + n[None, :] * band, base - n[None, :] * band
            de = np.linalg.norm(self._lab_at(pin) - self._lab_at(pout), axis=1)
            hit = (de > 7.0).astype(np.float32)
            outside = ~((pout[:, 0] >= 0) & (pout[:, 0] <= self.w - 1) & (pout[:, 1] >= 0) & (pout[:, 1] <= self.h - 1))
            hit[outside] = 0.5                          # cạnh sát mép ảnh: không đủ dữ kiện, trung lập
            fr.append(float(hit.mean()))
        return 0.6 * float(np.mean(fr)) + 0.4 * float(np.min(fr))

    def features(self, q_full: np.ndarray) -> dict:
        qs = np.asarray(q_full, np.float32) * self.scale
        sup = _side_support(qs, self.edges)
        feats = {"edge": 0.6 * float(np.mean(sup)) + 0.4 * float(np.min(sup)), "contrast": self._contrast(qs)}
        if self.prob is not None:
            poly = np.zeros((self.h, self.w), np.float32)
            cv2.fillConvexPoly(poly, np.round(qs).astype(np.int32), 1.0)
            inter = float((self.prob * poly).sum())
            union = float(self.prob.sum() + poly.sum() - inter)
            feats["mask"] = inter / max(union, 1.0)
        if self.bgd is not None:
            bf = self._bgfit(qs)
            if bf is not None:
                feats["bgfit"] = bf
        return feats

    def score(self, q_full: np.ndarray, self_score: float, vote_share: float):
        issues = quad_issues(q_full, self.image.shape, self.expected, self.template_name)
        f = _geometry_factor(q_full, issues, self.expected)
        if f <= 0.0:
            return 0.0, {}, issues
        feats = self.features(q_full)
        feats["vote"] = float(vote_share)
        feats["self"] = float(self_score)
        num = sum(FEATURE_WEIGHTS[k] * v for k, v in feats.items())
        den = sum(FEATURE_WEIGHTS[k] for k in feats)
        return float(min(1.0, max(0.0, num / den * f / SCORE_SCALE))), feats, issues


def _vote_share(q: np.ndarray, sources: list) -> tuple:
    """Tỉ lệ phiếu theo trọng số: mỗi nguồn (kể cả nguồn không tìm được gì) chỉ có MỘT phiếu."""
    total = sum(s.weight for s in sources)
    if total <= 0:
        return 0.0, []
    voters = [s for s in sources if any(quad_iou(q, sq) >= VOTE_IOU for sq, _ in s.quads)]
    return sum(s.weight for s in voters) / total, [s.label for s in voters]


def _weighted_quad(quads: list, weights: list) -> np.ndarray:
    stack = np.stack([np.asarray(q, np.float64) for q in quads])
    w = np.asarray(weights, np.float64)
    if len(quads) <= 2:
        return ((stack * w[:, None, None]).sum(axis=0) / w.sum()).astype(np.float32)
    out = np.zeros((4, 2), np.float64)
    for i in range(4):
        for j in range(2):
            v = stack[:, i, j]
            order = np.argsort(v)
            cw = np.cumsum(w[order])
            out[i, j] = v[order[min(int(np.searchsorted(cw, 0.5 * cw[-1])), len(v) - 1)]]
    return out.astype(np.float32)


def _make_fused(sources: list) -> list:
    """Gom các khung của các nguồn KHÁC NHAU đồng ý nhau (IoU >= VOTE_IOU) rồi trộn thành một khung."""
    items = [(s, q, sc) for s in sources for q, sc in s.quads]
    items.sort(key=lambda t: -(t[2] * t[0].weight))
    seen, out = set(), []
    for _s0, q0, _ in items:
        members: dict = {}
        for s, q, sc in items:
            if quad_iou(q0, q) >= VOTE_IOU:
                cur = members.get(s.family)
                if cur is None or sc > cur[1]:
                    members[s.family] = (q, sc, s.weight)
        if len(members) < 2:
            continue
        key = frozenset(members)
        if key in seen:
            continue
        seen.add(key)
        ms = list(members.values())
        quad = _safe_order(_weighted_quad([m[0] for m in ms], [m[2] * max(m[1], 0.05) for m in ms]))
        if quad is None:
            continue
        self_score = sum(m[1] * m[2] for m in ms) / sum(m[2] for m in ms)
        out.append((quad, float(self_score), f"Tổng hợp {len(ms)}/{len(sources)}"))
    return out


def _snap_final(image: np.ndarray, q: np.ndarray) -> np.ndarray:
    try:
        snapped, supports = _snap_quad_to_edges(image, q, band_ratio=0.008, max_shift_ratio=0.015)
        if np.mean(supports) >= 0.50 and 0.90 <= (_polygon_area(snapped) / max(_polygon_area(q), 1.0)) <= 1.10:
            return snapped
    except (DocumentScanError, cv2.error, ValueError):
        pass
    return q


def _build_candidates(scene: _Scene, sources_raw: list, masks: dict) -> list:
    scene.set_masks(list(masks.values()))
    sources = [_Source(s.family, s.label, s.weight, s.kind, [(scene.refine(q), sc) for q, sc in s.quads]) for s in sources_raw]
    hyps = []
    for s in sources:
        tag = " (AI)" if s.kind == "ai" else ""
        for q, sc in s.quads:
            hyps.append((q, sc, f"{s.label}{tag}"))
    hyps += _make_fused(sources)
    if len(masks) >= 2 and scene.prob is not None:
        try:
            r = _extract_quad_from_ai_mask(scene.fused_mask_u8(), scene.small, 0.025, scene.expected, snap=False)
        except (DocumentScanError, cv2.error, ValueError):
            r = None
        if r is not None:
            hyps.append((scene.refine((r[0] / scene.scale).astype(np.float32)), float(r[1]), f"Mặt nạ tổng hợp ({len(masks)})"))

    def make(q, sc, method, vs, voters):
        adj, feats, issues = scene.score(q, sc, vs)
        return Candidate(np.asarray(q, np.float32), float(sc), method, adj, max(0, len(voters) - 1), issues, float(vs), voters, feats)

    cands = []
    for q, sc, method in hyps:
        vs, voters = _vote_share(q, sources)
        cands.append(make(q, sc, method, vs, voters))
    cands = [c for c in cands if c.adj > 0.0]
    cands.sort(key=lambda c: c.adj, reverse=True)
    kept: list = []
    for c in cands:
        if any(quad_iou(c.quad, k.quad) > 0.92 for k in kept):
            continue
        kept.append(c)
    kept = kept[:6]

    if sum(1 for s in sources if s.quads) > 1:
        for c in kept:
            if c.agree == 0:
                c.issues.append(("consensus", "chưa có nguồn nào khác xác nhận khung này"))
    return kept


def _ai_mask(small_bgr: np.ndarray, key: str) -> np.ndarray:
    from rembg import remove

    session = _get_rembg_session(key)
    pil_in = Image.fromarray(cv2.cvtColor(small_bgr, cv2.COLOR_BGR2RGB))
    mask = np.array(remove(pil_in, session=session, only_mask=True))
    if mask.ndim == 3:
        mask = mask[:, :, 0]
    return mask.astype(np.uint8)


def _run_geometric(scene: _Scene, sources: list, notes: list) -> None:
    s = _Source("OpenCV", "OpenCV", GEO_WEIGHTS["OpenCV"], "geo")
    try:
        r = _detect_with_opencv(scene.image, 0.025, scene.template_name)
        if r is not None:
            q = _safe_order(r[0])
            if q is not None:
                s.quads.append((q, float(r[1])))
        sources.append(s)
    except Exception as exc:
        notes.append(f"OpenCV: {exc}")
    s = _Source("Đường biên", "Đường biên", GEO_WEIGHTS["Đường biên"], "geo")
    try:
        for c in sorted(_contour_candidates(scene.image, scene.template_name), key=lambda c: -c.score)[:6]:
            s.quads.append((c.quad, float(c.score)))
        sources.append(s)
    except Exception as exc:
        notes.append(f"Đường biên: {exc}")


def _run_background(scene: _Scene, sources: list, masks: dict, notes: list) -> None:
    """Nguồn "Nền": học màu nền từ viền ảnh, chủ thể là phần còn lại. Không cần mô hình AI."""
    try:
        d, purity = _estimate_background(scene.small)
        if purity < BG_MIN_PURITY:
            notes.append("Nền: viền ảnh không đồng nhất (giấy tờ chạm mép hoặc nền lộn xộn), bỏ qua mô hình nền.")
            return
        scene.bgd = d
        mask = _background_mask(scene.small, d)
        masks["__nen__"] = (mask, BG_WEIGHT)
        src = _Source("Nền", "Nền", BG_WEIGHT, "geo")
        r = _extract_quad_from_ai_mask(mask, scene.small, 0.025, scene.expected, snap=False)
        if r is not None:
            q = _safe_order(r[0] / scene.scale)
            if q is not None:
                src.quads.append((q, float(r[1])))
        else:
            notes.append("Nền: không tách được chủ thể khỏi nền.")
        sources.append(src)
    except Exception as exc:
        notes.append(f"Nền: {exc}")


def _run_ai(scene: _Scene, key: str, sources: list, masks: dict, notes: list) -> None:
    spec = MODEL_SPECS.get(key, {"label": key, "kind": "mask", "weight": 1.0})
    src = _Source(key, spec["label"], float(spec["weight"]), "ai")
    try:
        quad, score = None, 0.0
        if spec["kind"] == "corners":
            r = _detect_with_docaligner(scene.image, 0.025, scene.template_name, snap=False)
            if r is not None:
                quad, score = _safe_order(r[0]), float(r[1])
        else:
            mask = _ai_mask(scene.small, key)
            if mask.shape[:2] != (scene.h, scene.w):
                mask = cv2.resize(mask, (scene.w, scene.h), interpolation=cv2.INTER_LINEAR)
            masks[key] = (mask, float(spec["weight"]))
            r = _extract_quad_from_ai_mask(mask, scene.small, 0.025, scene.expected, snap=False)
            if r is not None:
                quad, score = _safe_order(r[0] / scene.scale), float(r[1])
        if quad is None:
            notes.append(f"{spec['label']} không tìm được khung.")
        else:
            src.quads.append((quad, score))
        sources.append(src)          # không tìm được gì vẫn tính là một phiếu "không"
    except Exception as exc:         # thiếu rembg, lỗi mô hình...
        notes.append(f"{spec['label']}: {exc}")


def _is_confident(cands: list) -> bool:
    return bool(cands) and cands[0].adj >= CONFIDENT_ADJ and cands[0].votes >= CONFIDENT_VOTE and not cands[0].issues


def gather_candidates(image: np.ndarray, template_name: str, model_key: str):
    """Chạy các nguồn, bỏ phiếu, trộn khung, chấm bằng một thước chung. Trả về (danh sách Candidate, ghi chú)."""
    notes: list[str] = []
    try:
        scene = _Scene(image, template_name)
    except DocumentScanError as exc:
        return [], [str(exc)]
    sources: list = []
    masks: dict = {}

    _run_geometric(scene, sources, notes)                       # rẻ, luôn chạy
    if USE_BACKGROUND:
        _run_background(scene, sources, masks, notes)           # suy ra chủ thể từ nền, không cần AI
    keys = _ai_keys_for(model_key)
    if model_key == "ensemble" and not keys:
        notes.append("Chưa có mô hình AI nào được cài - bấm 'Tải' ở cột trái để tăng độ chính xác.")
    for key in keys:
        _run_ai(scene, key, sources, masks, notes)
    cands = _build_candidates(scene, sources, masks)

    if model_key == "ensemble":                                 # mô hình chậm: chỉ chạy khi cần thêm phiếu
        extra = [k for k, v in MODEL_SPECS.items() if v["tier"] > 0 and k not in keys and _ai_ready(k)[0]]
        if extra and not _is_confident(cands):
            for key in extra:
                _run_ai(scene, key, sources, masks, notes)
            cands = _build_candidates(scene, sources, masks)
    return cands, notes


def log_training_sample(dataset_dir: Path, src_path: Path, img: np.ndarray, quad: np.ndarray, *,
                        template: str, touched: bool, cands: list, model_key: str) -> Path:
    """Ghi ảnh (thu nhỏ) + 4 góc bạn đã xác nhận ra `dataset_dir` để sau này huấn luyện mô hình riêng.
    images/<tên>.jpg + labels/<tên>.json (toạ độ theo ảnh đã thu nhỏ). Lưu lại cùng tên sẽ ghi đè (không trùng lặp)."""
    h, w = img.shape[:2]
    s = min(1.0, DATASET_MAX_SIDE / float(max(h, w)))
    small = img if s >= 1.0 else cv2.resize(img, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
    q = order_points(quad)
    key = hashlib.sha1(f"{Path(src_path).resolve()}|{w}x{h}".encode("utf-8", "ignore")).hexdigest()[:8]
    stem = f"{re.sub(r'[^0-9A-Za-z_-]+', '_', Path(src_path).stem)[:40]}_{key}"
    img_dir, lab_dir = dataset_dir / "images", dataset_dir / "labels"
    img_dir.mkdir(parents=True, exist_ok=True)
    lab_dir.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 92])
    if not ok:
        raise ValueError("không mã hoá được ảnh")
    buf.tofile(str(img_dir / f"{stem}.jpg"))
    best = cands[0] if cands else None
    label = {
        "image": f"images/{stem}.jpg",
        "source": Path(src_path).name,
        "width": int(small.shape[1]), "height": int(small.shape[0]),
        "orig_width": int(w), "orig_height": int(h), "scale": round(float(s), 6),
        "quad": [[round(float(x), 2), round(float(y), 2)] for x, y in (q * s)],
        "quad_order": "TL,TR,BR,BL",
        "template": template,
        "touched": bool(touched),
        "model": model_key,
        "auto_method": best.method if best else None,
        "auto_score": round(float(best.adj), 4) if best else None,
        "auto_iou": round(float(quad_iou(best.quad, q)), 4) if best else None,
        "auto_votes": round(float(best.votes), 4) if best else None,
        "auto_feats": {k: round(float(v), 4) for k, v in best.feats.items()} if best else None,
    }
    (lab_dir / f"{stem}.json").write_text(json.dumps(label, ensure_ascii=False, indent=1), encoding="utf-8")
    return lab_dir / f"{stem}.json"


def adjust_image(img: np.ndarray, brightness: int = 0, contrast: int = 0, auto: bool = False) -> np.ndarray:
    if img is None or (brightness == 0 and contrast == 0 and not auto):
        return img
    x = np.arange(256, dtype=np.float32)
    if auto:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
        lo, hi = np.percentile(gray, (1, 99))
        if hi - lo > 10:
            x = (x - lo) * (255.0 / (hi - lo))
    c = max(-100, min(100, contrast)) * 1.2
    factor = (259.0 * (c + 255.0)) / (255.0 * (259.0 - c))
    x = factor * (x - 128.0) + 128.0 + max(-100, min(100, brightness)) * 1.0
    lut = np.clip(x, 0, 255).astype(np.uint8)
    return cv2.LUT(img, lut)


def read_rotated(path, rot: int = 0) -> np.ndarray:
    """Đọc ảnh rồi xoay theo chiều kim đồng hồ `rot` độ (bội số của 90)."""
    img = read_image(path)
    return np.ascontiguousarray(np.rot90(img, -(rot // 90) % 4)) if rot % 360 else img


def full_quad(shape) -> np.ndarray:
    h, w = shape[:2]
    return np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], dtype=np.float32)


def full_candidate(shape, score: float, method: str) -> Candidate:
    cand = Candidate(full_quad(shape), score, method)
    cand.adj = score
    return cand


def looks_precropped(shape, cands: list, expected_aspect: Optional[float]) -> bool:
    """Tỉ lệ ảnh khớp mẫu (±4%) và không có khung lớn, đáng tin nào bên trong."""
    if not expected_aspect:
        return False
    h, w = shape[:2]
    target = max(expected_aspect, 1.0 / expected_aspect)
    if abs(max(w, h) / min(w, h) / target - 1.0) > 0.04:
        return False
    return not any(
        c.adj >= 0.75 and not c.issues and _polygon_area(c.quad) >= 0.35 * w * h for c in cands
    )


def _detect_job(path, template_name: str, model_key: str, rot: int = 0, full: bool = False):
    img = read_rotated(path, rot)
    if full:
        return [full_candidate(img.shape, 1.0, "Cả ảnh")], []
    cands, notes = gather_candidates(img, template_name, model_key)
    if looks_precropped(img.shape, cands, _expected_aspect(template_name)):
        # điểm 0.89 < ngưỡng tự lưu mặc định: để người dùng liếc qua rồi Enter
        cands = [full_candidate(img.shape, 0.89, "Cả ảnh (có vẻ đã cắt)")] + cands[:5]
    return cands, notes


def natural_key(name: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def seg_dist(p, a, b) -> float:
    p, a, b = np.asarray(p, float), np.asarray(a, float), np.asarray(b, float)
    ab = b - a
    t = 0.0 if float(ab @ ab) < 1e-9 else max(0.0, min(1.0, float((p - a) @ ab) / float(ab @ ab)))
    return float(np.linalg.norm(p - (a + t * ab)))


# ==========================================================================
# PHẦN LÕI 2: XẾP PHÔI (Slot Grid)
# ==========================================================================
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"}

PAPERS = {
    "A0": (841, 1189), "A1": (594, 841), "A2": (420, 594), "A3": (297, 420),
    "A4": (210, 297), "A5": (148, 210), "A6": (105, 148),
    "B4": (250, 353), "B5": (176, 250),
    "Letter": (215.9, 279.4), "Legal": (215.9, 355.6), "Tabloid": (279.4, 431.8),
    "Ảnh 10x15": (100, 150), "Ảnh 13x18": (130, 180),
    "Ảnh 15x21": (150, 210), "Ảnh 20x30": (200, 300),
}
CUSTOM = "Tùy chọn"

FIT_COVER, FIT_CONTAIN = "Lấp đầy", "Vừa khung"
OV_PAGINATE, OV_SINGLE, OV_CYCLE, OV_LOOP_SHEETS = (
    "Chia nhiều tờ",
    "Chỉ 1 tờ (bỏ ảnh thừa)",
    "Lặp ảnh cho đủ phôi",
    "Lặp nối tiếp qua các tờ",
)

MODE_SEQUENCE = "Tuần tự mỗi ô 1 ảnh"
MODE_ONE_PER_SHEET = "Mỗi ảnh 1 sheet (n ảnh = n sheet)"
MODE_ONE_FOR_ALL = "1 ảnh cho tất cả ô"
MODE_COL_ASSIGN = "Ấn định theo cột (cột 1 = ảnh A, cột 2 = ảnh B...)"
MODE_ROW_ASSIGN = "Ấn định theo hàng (hàng 1 = ảnh A, hàng 2 = ảnh B...)"
PORTRAIT, LANDSCAPE = "Dọc", "Ngang"
BG_WHITE, BG_TRANSPARENT = "Trắng", "Trong suốt"
PR_DIALOG = "Hộp thoại in ảnh Windows"
PR_EXACT = "In thẳng đúng 100% (cần pywin32)"
TILE_CACHE_MAX_BYTES = 256 * 1024 * 1024


@dataclass
class Settings:
    slot_w: float = 8.6
    slot_h: float = 5.4
    slot_unit: str = "cm"
    count: int = 8
    cols: int = 2
    margin: float = 1.0
    gap_x: float = 0.5
    gap_y: float = 0.5
    fit: str = FIT_COVER
    auto_rotate: bool = False
    paper: str = "A4"
    orient: str = PORTRAIT
    cv_w: float = 210.0
    cv_h: float = 297.0
    cv_unit: str = "mm"
    dpi: int = 300
    bg: str = BG_WHITE
    overflow: str = OV_PAGINATE
    arrange_mode: str = MODE_SEQUENCE
    fmt: str = "PNG"
    quality: int = 95


def validate_settings(s: Settings) -> None:
    numeric_values = (s.slot_w, s.slot_h, s.margin, s.gap_x, s.gap_y, s.cv_w, s.cv_h)
    if not all(math.isfinite(float(value)) for value in numeric_values):
        raise ValueError("Các kích thước phải là số hữu hạn.")
    if min(s.slot_w, s.slot_h, s.cv_w, s.cv_h) <= 0:
        raise ValueError("Kích thước phôi và canvas phải lớn hơn 0.")
    if min(s.margin, s.gap_x, s.gap_y) < 0:
        raise ValueError("Lề và khoảng cách không được âm.")
    if not 1 <= int(s.count) <= 10000:
        raise ValueError("Số lượng phôi phải nằm trong khoảng 1–10000.")
    if not 1 <= int(s.cols) <= 1000:
        raise ValueError("Số cột phải nằm trong khoảng 1–1000.")
    if not 10 <= int(s.dpi) <= 2400:
        raise ValueError("DPI phải nằm trong khoảng 10–2400.")
    if not 1 <= int(s.quality) <= 100:
        raise ValueError("Chất lượng JPG phải nằm trong khoảng 1–100.")
    if s.slot_unit not in ("mm", "cm", "px") or s.cv_unit not in ("mm", "cm", "px"):
        raise ValueError("Đơn vị kích thước không hợp lệ.")
    if s.fit not in (FIT_COVER, FIT_CONTAIN):
        raise ValueError("Chế độ khớp ảnh không hợp lệ.")
    if s.bg not in (BG_WHITE, BG_TRANSPARENT):
        raise ValueError("Kiểu nền không hợp lệ.")
    if s.overflow not in (OV_PAGINATE, OV_SINGLE, OV_CYCLE, OV_LOOP_SHEETS):
        raise ValueError("Chế độ xử lý ảnh thừa/thiếu không hợp lệ.")
    if s.arrange_mode not in (MODE_SEQUENCE, MODE_ONE_PER_SHEET, MODE_ONE_FOR_ALL, MODE_COL_ASSIGN, MODE_ROW_ASSIGN):
        raise ValueError("Chế độ sắp xếp ảnh theo sheet/cột không hợp lệ.")
    if s.fmt.upper() not in ("JPG", "PNG", "TIFF"):
        raise ValueError("Chỉ hỗ trợ JPG, PNG và TIFF.")
    if s.paper != CUSTOM and s.paper not in PAPERS:
        raise ValueError("Khổ giấy không hợp lệ.")
    if s.orient not in (PORTRAIT, LANDSCAPE):
        raise ValueError("Hướng giấy không hợp lệ.")


def to_px(value: float, unit: str, dpi: int) -> int:
    if not math.isfinite(float(value)) or dpi < 1:
        raise ValueError("Kích thước và DPI phải là số hữu hạn, DPI phải dương.")
    unit = str(unit).lower()
    if unit == "px":
        return round(value)
    if unit == "mm":
        return round(value / 25.4 * dpi)
    if unit == "cm":
        return round(value / 2.54 * dpi)
    raise ValueError(f"Đơn vị không được hỗ trợ: {unit}")


@dataclass
class Grid:
    slot_w: int
    slot_h: int
    cols: int
    count: int
    margin: int
    gap_x: int
    gap_y: int

    @property
    def rows(self) -> int:
        return -(-self.count // self.cols)

    def rect(self, i: int):
        col, row = i % self.cols, i // self.cols
        left = self.margin + col * (self.slot_w + self.gap_x)
        top = self.margin + row * (self.slot_h + self.gap_y)
        return left, top, left + self.slot_w, top + self.slot_h

    def extent(self):
        cols = min(self.cols, self.count)
        w = self.margin * 2 + cols * self.slot_w + (cols - 1) * self.gap_x
        h = self.margin * 2 + self.rows * self.slot_h + (self.rows - 1) * self.gap_y
        return w, h


def make_grid(s: Settings) -> Grid:
    validate_settings(s)
    d, u = s.dpi, s.slot_unit
    return Grid(
        to_px(s.slot_w, u, d),
        to_px(s.slot_h, u, d),
        s.cols,
        s.count,
        to_px(s.margin, u, d),
        to_px(s.gap_x, u, d),
        to_px(s.gap_y, u, d),
    )


def canvas_px(s: Settings):
    w = to_px(s.cv_w, s.cv_unit, s.dpi)
    h = to_px(s.cv_h, s.cv_unit, s.dpi)
    if w <= 0 or h <= 0:
        raise ValueError("Kích thước canvas phải lớn hơn 0.")
    if w * h > MAX_OUTPUT_PIXELS:
        raise ValueError(f"Canvas {w}×{h}px vượt giới hạn {MAX_OUTPUT_PIXELS / 1_000_000:.0f} MP.")
    return w, h


def max_slots(cw: int, ch: int, g: Grid):
    cols = (cw - 2 * g.margin + g.gap_x) // (g.slot_w + g.gap_x)
    rows = (ch - 2 * g.margin + g.gap_y) // (g.slot_h + g.gap_y)
    return int(cols), int(rows)


def list_images(folder: str):
    files = [p for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS]
    return sorted(files, key=lambda p: natural_key(p.name))


def parse_pages(text: str, total: int):
    text = (text or "").strip().lower()
    if total < 1:
        raise ValueError("Chưa có ảnh nào.")
    if text in ("", "all", "tat ca", "tất cả"):
        return list(range(1, total + 1))
    pages = []
    for tok in re.split(r"[,;\s]+", text):
        if not tok:
            continue
        m = re.fullmatch(r"(\d*)\s*-\s*(\d*)", tok)
        if m and (m.group(1) or m.group(2)):
            a = int(m.group(1)) if m.group(1) else 1
            b = int(m.group(2)) if m.group(2) else total
            if a > b:
                raise ValueError(f"Khoảng trang '{tok}' bị ngược (đầu > cuối).")
            rng = list(range(a, b + 1))
        elif tok.isdigit():
            rng = [int(tok)]
        else:
            raise ValueError(f"Không hiểu '{tok}'. Ví dụ đúng: 2-8 hoặc 1,3,5-7")
        bad = [n for n in rng if n < 1 or n > total]
        if bad:
            raise ValueError(f"Trang {bad[0]} ngoài phạm vi 1-{total}.")
        pages.extend(rng)
    if not pages:
        raise ValueError("Chưa chọn trang nào.")
    return pages


def compress_pages(nums):
    nums = sorted(set(nums))
    out, i = [], 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        out.append(str(nums[i]) if i == j else f"{nums[i]}-{nums[j]}")
        i = j + 1
    return ",".join(out)


def _build_cycle_stream(images: list, total_slots: int, overflow: str) -> list:
    if overflow == OV_CYCLE:
        return [images[i % len(images)] for i in range(total_slots)]
    if overflow == OV_LOOP_SHEETS:
        return [images[i % len(images)] for i in range(total_slots)]
    if overflow == OV_SINGLE:
        return list(images[:total_slots])
    return list(images)


def plan_sheets(
    images,
    count: int,
    one_for_all: bool,
    overflow: str,
    arrange_mode: str = MODE_SEQUENCE,
    cols: int = 1,
    extra_sheets: int = 0,
):
    if not images and extra_sheets <= 0:
        raise ValueError("Chưa có ảnh để xếp.")
    if not images:
        return [[] for _ in range(max(1, extra_sheets))]

    effective_mode = MODE_ONE_FOR_ALL if (one_for_all and arrange_mode == MODE_SEQUENCE) else arrange_mode
    imgs = list(images)

    if effective_mode == MODE_ONE_PER_SHEET:
        # Mỗi ảnh 1 sheet (n ảnh -> n sheet), nối thêm extra_sheets tờ lặp vòng hoặc trống
        sheets = [[img] * count for img in imgs]
        for k in range(max(0, extra_sheets)):
            sheets.append([imgs[(len(imgs) + k) % len(imgs)]] * count)
        return sheets

    if effective_mode == MODE_ONE_FOR_ALL:
        if overflow == OV_LOOP_SHEETS:
            total_s = max(len(imgs), len(imgs) + max(0, extra_sheets))
            return [[imgs[s_i % len(imgs)]] * count for s_i in range(total_s)]
        base_s = 1 if overflow == OV_SINGLE else max(1, len(imgs))
        sheets = [[imgs[0]] * count for _ in range(base_s)]
        for k in range(max(0, extra_sheets)):
            sheets.append([imgs[(1 + k) % len(imgs)]] * count)
        return sheets

    if effective_mode == MODE_COL_ASSIGN:
        c_step = max(1, int(cols))
        rows_cnt = max(1, math.ceil(count / c_step))
        if overflow == OV_SINGLE:
            num_sheets = 1
        elif overflow == OV_LOOP_SHEETS:
            num_sheets = max(1, math.ceil(len(imgs) / c_step)) + max(0, extra_sheets)
        elif overflow == OV_CYCLE:
            num_sheets = 1 + max(0, extra_sheets)
        else:
            num_sheets = max(1, math.ceil(len(imgs) / c_step)) + max(0, extra_sheets)

        sheets = []
        for s_i in range(num_sheets):
            col_offset = s_i * c_step
            row_list = []
            for slot_i in range(count):
                col_i = slot_i % c_step
                img_idx = col_offset + col_i
                if overflow in (OV_CYCLE, OV_LOOP_SHEETS):
                    row_list.append(imgs[img_idx % len(imgs)])
                else:
                    if img_idx < len(imgs):
                        row_list.append(imgs[img_idx])
                    else:
                        row_list.append(None)
            sheets.append(row_list)
        return sheets

    if effective_mode == MODE_ROW_ASSIGN:
        c_step = max(1, int(cols))
        rows_per_sheet = max(1, math.ceil(count / c_step))
        if overflow == OV_SINGLE:
            num_sheets = 1
        elif overflow in (OV_CYCLE, OV_LOOP_SHEETS):
            num_sheets = max(1, math.ceil(len(imgs) / rows_per_sheet)) + max(0, extra_sheets)
        else:
            num_sheets = max(1, math.ceil(len(imgs) / rows_per_sheet)) + max(0, extra_sheets)

        sheets = []
        for s_i in range(num_sheets):
            row_offset = s_i * rows_per_sheet
            row_list = []
            for slot_i in range(count):
                row_i = slot_i // c_step
                img_idx = row_offset + row_i
                if overflow in (OV_CYCLE, OV_LOOP_SHEETS):
                    row_list.append(imgs[img_idx % len(imgs)])
                else:
                    if img_idx < len(imgs):
                        row_list.append(imgs[img_idx])
                    else:
                        row_list.append(None)
            sheets.append(row_list)
        return sheets

    # MODE_SEQUENCE: chạy mỗi slot 1 ảnh và sinh ra nhiều sheet
    if overflow == OV_CYCLE:
        total_slots = count * (1 + max(0, extra_sheets))
        stream = [imgs[i % len(imgs)] for i in range(total_slots)]
        return [stream[i:i + count] for i in range(0, total_slots, count)]
    if overflow == OV_LOOP_SHEETS:
        base_sheets = max(1, math.ceil(len(imgs) / count)) + max(0, extra_sheets)
        total_slots = base_sheets * count
        stream = [imgs[i % len(imgs)] for i in range(total_slots)]
        return [stream[i:i + count] for i in range(0, total_slots, count)]
    if overflow == OV_SINGLE:
        sheets = [list(imgs[:count])]
        for _ in range(max(0, extra_sheets)):
            sheets.append([])
        return sheets

    sheets = [list(imgs[i:i + count]) for i in range(0, len(imgs), count)]
    for _ in range(max(0, extra_sheets)):
        sheets.append([])
    return sheets


def _apply_slot_orientation(im: Image.Image, target_w: int, target_h: int, rot_deg: int = 0, auto_rotate: bool = False) -> Image.Image:
    deg = int(rot_deg) % 360
    if deg == 90:
        im = im.transpose(Image.Transpose.ROTATE_270)
    elif deg == 180:
        im = im.transpose(Image.Transpose.ROTATE_180)
    elif deg == 270:
        im = im.transpose(Image.Transpose.ROTATE_90)
    if auto_rotate and target_w != target_h and im.width != im.height:
        if (target_w > target_h) != (im.width > im.height):
            im = im.transpose(Image.Transpose.ROTATE_270)
    return im


def prepare_tile(path, w: int, h: int, fit: str, rot_deg: int = 0, auto_rotate: bool = False):
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        im = im.convert("RGBA") if im.mode in ("RGBA", "LA", "P") else im.convert("RGB")
        im = _apply_slot_orientation(im, w, h, rot_deg=rot_deg, auto_rotate=auto_rotate)
        if fit == FIT_COVER:
            return ImageOps.fit(im, (w, h), method=Image.LANCZOS, centering=(0.5, 0.5)), (0, 0)
        ratio = min(w / im.width, h / im.height)
        nw, nh = max(1, round(im.width * ratio)), max(1, round(im.height * ratio))
        im = im.resize((nw, nh), Image.LANCZOS)
        return im, ((w - nw) // 2, (h - nh) // 2)


def new_sheet(cw: int, ch: int, bg: str):
    if bg == BG_TRANSPARENT:
        return Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    return Image.new("RGB", (cw, ch), (255, 255, 255))


def _tile_memory_bytes(tile: Image.Image) -> int:
    return tile.width * tile.height * len(tile.getbands())


def render_sheet(paths, g: Grid, cw: int, ch: int, bg: str, fit: str, cache=None, rot_fn=None, auto_rotate: bool = False, layout_rot_deg: int = 0):
    if cache is None:
        cache = {}
    sheet = new_sheet(cw, ch, bg)
    cache_bytes = sum(_tile_memory_bytes(tile) for tile, _ in cache.values())

    for i, p in enumerate(paths):
        if p is None:
            continue
        left, top, _, _ = g.rect(i)
        path = Path(p)
        rot_deg = int(rot_fn(i, path)) % 360 if rot_fn else 0
        try:
            stat = path.stat()
            key = (str(path.resolve()), stat.st_mtime_ns, stat.st_size, g.slot_w, g.slot_h, fit, rot_deg, bool(auto_rotate))
        except OSError:
            key = (str(path), None, None, g.slot_w, g.slot_h, fit, rot_deg, bool(auto_rotate))

        if key in cache:
            tile, offset = cache.pop(key)
            cache[key] = (tile, offset)
        else:
            tile, offset = prepare_tile(path, g.slot_w, g.slot_h, fit, rot_deg=rot_deg, auto_rotate=auto_rotate)
            tile_bytes = _tile_memory_bytes(tile)
            while cache and (cache_bytes + tile_bytes) > TILE_CACHE_MAX_BYTES:
                oldest_key = next(iter(cache))
                old_tile, _ = cache.pop(oldest_key)
                cache_bytes -= _tile_memory_bytes(old_tile)
            if tile_bytes <= TILE_CACHE_MAX_BYTES:
                cache[key] = (tile, offset)
                cache_bytes += tile_bytes

        dx, dy = offset
        position = (left + dx, top + dy)
        if sheet.mode == "RGBA":
            if tile.mode != "RGBA":
                tile = tile.convert("RGBA")
            sheet.alpha_composite(tile, dest=position)
        else:
            if tile.mode == "RGBA":
                sheet.paste(tile.convert("RGB"), position, tile.getchannel("A"))
            else:
                sheet.paste(tile, position)

    l_deg = int(layout_rot_deg) % 360
    if l_deg == 90:
        sheet = sheet.transpose(Image.Transpose.ROTATE_270)
    elif l_deg == 180:
        sheet = sheet.transpose(Image.Transpose.ROTATE_180)
    elif l_deg == 270:
        sheet = sheet.transpose(Image.Transpose.ROTATE_90)
    return sheet


def preview_tile(im, w: int, h: int, fit: str, rot_deg: int = 0, auto_rotate: bool = False):
    im = _apply_slot_orientation(im, w, h, rot_deg=rot_deg, auto_rotate=auto_rotate)
    if fit == FIT_COVER:
        return ImageOps.fit(im, (w, h), method=Image.BILINEAR, centering=(0.5, 0.5)), (0, 0)
    ratio = min(w / im.width, h / im.height)
    nw, nh = max(1, round(im.width * ratio)), max(1, round(im.height * ratio))
    return im.resize((nw, nh), Image.BILINEAR), ((w - nw) // 2, (h - nh) // 2)


def compose_preview(
    paths, g: Grid, cw: int, ch: int, sc: float, fit: str, bg: str, page_of: dict, thumb_fn,
    rot_fn=None, auto_rotate: bool = False, hovered_slot: int = -1, layout_rot_deg: int = 0
):
    pw, ph = max(1, round(cw * sc)), max(1, round(ch * sc))
    prev = Image.new("RGB", (pw, ph), (255, 255, 255) if bg == BG_WHITE else (203, 213, 225))
    d = ImageDraw.Draw(prev)
    slot_boxes = []
    for i in range(g.count):
        l, t, r, b = g.rect(i)
        x0, y0, x1, y1 = (round(v * sc) for v in (l, t, r, b))
        slot_boxes.append((x0, y0, x1, y1))
        w, h = max(1, x1 - x0), max(1, y1 - y0)
        label = str(i + 1)
        rot_deg = int(rot_fn(i, paths[i])) % 360 if (rot_fn and i < len(paths)) else 0
        p_item = paths[i] if i < len(paths) else None
        if p_item is not None:
            th = thumb_fn(p_item)
            if th is not None:
                tile, (dx, dy) = preview_tile(th, w, h, fit, rot_deg=rot_deg, auto_rotate=auto_rotate)
                position = (x0 + dx, y0 + dy)
                if tile.mode == "RGBA":
                    prev.paste(tile.convert("RGB"), position, tile.getchannel("A"))
                else:
                    prev.paste(tile, position)
            else:
                d.rectangle([x0, y0, x1 - 1, y1 - 1], fill=(120, 120, 120))
            rot_tag = f" ↻{rot_deg}°" if rot_deg else ""
            label = f"{i + 1}:T{page_of.get(p_item, '?')}{rot_tag}"
        elif paths:
            d.rectangle([x0, y0, x1 - 1, y1 - 1], fill=(226, 232, 240))
            label = ""
        else:
            d.rectangle([x0, y0, x1 - 1, y1 - 1], fill=(220, 38, 38))
        outline_col = (250, 204, 21) if (i == hovered_slot and p_item is not None) else ((56, 189, 248) if i == hovered_slot else (220, 38, 38))
        d.rectangle([x0, y0, x1 - 1, y1 - 1], outline=outline_col, width=2 if i == hovered_slot else 1)
        if label and w > 16 and h > 11:
            d.rectangle([x0, y0, x0 + len(label) * 6 + 3, y0 + 10], fill=(15, 23, 42))
            d.text((x0 + 2, y0 - 1), label, fill=(255, 255, 255))

    l_deg = int(layout_rot_deg) % 360
    if l_deg == 90:
        prev = prev.transpose(Image.Transpose.ROTATE_270)
        slot_boxes = [(pw - 1 - y1, x0, pw - 1 - y0, x1) for (x0, y0, x1, y1) in slot_boxes]
    elif l_deg == 180:
        prev = prev.transpose(Image.Transpose.ROTATE_180)
        slot_boxes = [(pw - 1 - x1, ph - 1 - y1, pw - 1 - x0, ph - 1 - y0) for (x0, y0, x1, y1) in slot_boxes]
    elif l_deg == 270:
        prev = prev.transpose(Image.Transpose.ROTATE_90)
        slot_boxes = [(y0, ph - 1 - x1, y1, ph - 1 - x0) for (x0, y0, x1, y1) in slot_boxes]
    return prev, slot_boxes


def render_template(g: Grid, cw: int, ch: int):
    sheet = new_sheet(cw, ch, BG_WHITE)
    d = ImageDraw.Draw(sheet)
    for i in range(g.count):
        l, t, r, b = g.rect(i)
        d.rectangle([l, t, r - 1, b - 1], fill=(220, 38, 38))
    return sheet


def save_sheet(sheet, path: Path, fmt: str, dpi: int, quality: int):
    fmt = fmt.upper()
    if fmt == "JPG":
        if sheet.mode != "RGB":
            flat = Image.new("RGB", sheet.size, (255, 255, 255))
            if sheet.mode == "RGBA":
                flat.paste(sheet.convert("RGB"), (0, 0), sheet.getchannel("A"))
            else:
                flat.paste(sheet.convert("RGB"))
            sheet = flat
        if max(sheet.size) > 65500:
            raise ValueError("JPG giới hạn 65500 px mỗi cạnh. Hãy dùng PNG/TIFF hoặc giảm kích thước.")
        atomic_pil_save(sheet, path, "JPEG", quality=quality, dpi=(dpi, dpi), subsampling=0)
    elif fmt == "TIFF":
        atomic_pil_save(sheet, path, "TIFF", dpi=(dpi, dpi), compression="tiff_lzw")
    elif fmt == "PNG":
        atomic_pil_save(sheet, path, "PNG", dpi=(dpi, dpi), compress_level=3)
    else:
        raise ValueError(f"Định dạng xuất không hợp lệ: {fmt}")


def out_name(base: str, idx: int, total: int, fmt: str) -> str:
    ext = {"JPG": ".jpg", "PNG": ".png", "TIFF": ".tif"}[fmt.upper()]
    return f"{base}{ext}" if total == 1 else f"{base}_{idx:03d}{ext}"


def num(text) -> float:
    try:
        return float(str(text).replace(",", ".").strip())
    except ValueError:
        raise ValueError(f"'{text}' không phải số hợp lệ.")


def list_printers():
    try:
        import win32print
        flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
        return [p[2] for p in win32print.EnumPrinters(flags)]
    except Exception:
        return []


def default_printer() -> str:
    try:
        import win32print
        return win32print.GetDefaultPrinter()
    except Exception:
        return ""


def print_dialog(path):
    if sys.platform.startswith("win"):
        os.startfile(str(path), "print")
    else:
        subprocess.run(["lp", str(path)], check=False)


def print_exact(path, printer: str, copies: int, dpi: int):
    if not 1 <= int(copies) <= 999:
        raise ValueError("Số bản in phải nằm trong khoảng 1–999.")
    if not 10 <= int(dpi) <= 2400:
        raise ValueError("DPI in phải nằm trong khoảng 10–2400.")

    import win32ui
    from PIL import ImageWin

    with Image.open(path) as im:
        img = im.convert("RGB")

    hdc = win32ui.CreateDC()
    try:
        hdc.CreatePrinterDC(printer)
        lx = hdc.GetDeviceCaps(88)
        ly = hdc.GetDeviceCaps(90)
        printable_w = hdc.GetDeviceCaps(8)
        printable_h = hdc.GetDeviceCaps(10)
        if min(lx, ly, printable_w, printable_h) <= 0:
            raise RuntimeError("Driver máy in trả về thông số vùng in không hợp lệ.")
        w = round(img.width / dpi * lx)
        h = round(img.height / dpi * ly)
        if w > printable_w or h > printable_h:
            raise RuntimeError(
                f"Ảnh cần vùng in {w}×{h}px, nhưng máy in chỉ hỗ trợ {printable_w}×{printable_h}px."
            )
        dib = ImageWin.Dib(img)
        doc_started = False
        try:
            hdc.StartDoc(Path(path).name)
            doc_started = True
            for _ in range(copies):
                hdc.StartPage()
                dib.draw(hdc.GetHandleOutput(), (0, 0, w, h))
                hdc.EndPage()
            hdc.EndDoc()
            doc_started = False
        finally:
            if doc_started:
                try:
                    hdc.AbortDoc()
                except Exception:
                    pass
    finally:
        hdc.DeleteDC()


def data_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    p = Path(base) / "SlotGrid"
    p.mkdir(parents=True, exist_ok=True)
    return p


def load_presets():
    try:
        return json.loads((data_dir() / "presets.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_presets(presets: dict):
    (data_dir() / "presets.json").write_text(json.dumps(presets, ensure_ascii=False, indent=2), encoding="utf-8")


def load_session() -> dict:
    try:
        data = json.loads((data_dir() / "session.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_session(data: dict) -> None:
    try:
        cur = load_session()
        cur.update(data)
        (data_dir() / "session.json").write_text(
            json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception:
        pass


# ==========================================================================
# TIỆN ÍCH CHUYỂN ĐỔI ẢNH SANG QPIXMAP
# ==========================================================================
def bgr_to_qpixmap(img: Optional[np.ndarray]) -> Optional[QPixmap]:
    if img is None or not isinstance(img, np.ndarray) or img.size == 0:
        return None
    if img.ndim == 2:
        h, w = img.shape
        qimg = QImage(img.data, w, h, w, QImage.Format.Format_Grayscale8).copy()
    else:
        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        qimg = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888).copy()
    return QPixmap.fromImage(qimg)


def pil_to_qpixmap(im: Optional[Image.Image]) -> Optional[QPixmap]:
    if im is None:
        return None
    if im.mode == "RGBA":
        data = im.tobytes("raw", "RGBA")
        qimg = QImage(data, im.width, im.height, im.width * 4, QImage.Format.Format_RGBA8888).copy()
    else:
        rgb = im.convert("RGB")
        data = rgb.tobytes("raw", "RGB")
        qimg = QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888).copy()
    return QPixmap.fromImage(qimg)


# ==========================================================================
# TAB 1: CANVAS TƯƠNG TÁC + KÍNH LÚP (PyQt6)
# ==========================================================================
class NumberSpin(QObject):
    """Lăn chuột hoặc ↑ ↓ để đổi giá trị ô số. Shift: bước ×10, Ctrl: bước ×0.1.
    step có thể là hàm (khi bước phụ thuộc đơn vị đang chọn)."""

    def __init__(self, widget, step=1, lo=0, hi=1e9):
        super().__init__(widget)
        self.widget, self.step, self.lo, self.hi = widget, step, lo, hi
        widget.installEventFilter(self)

    def eventFilter(self, obj, ev):
        kind = ev.type()
        if kind in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride):
            if kind == QEvent.Type.ShortcutOverride and ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                # Enter trong ô số chỉ để chốt giá trị: giữ lại, không cho phím tắt "Cắt & lưu" của cửa sổ lấy mất.
                ev.accept()
                return True
            direction = {Qt.Key.Key_Up: 1, Qt.Key.Key_Down: -1}.get(ev.key())
            if direction is None:
                return False
            if kind == QEvent.Type.KeyPress:
                self.bump(direction, ev.modifiers())
        elif kind == QEvent.Type.Wheel:
            # Ô trống nghĩa là "không đặt" (vd. kích thước ép buộc): lăn lướt qua không được tự điền số -> nhường cho thanh cuộn.
            if not isinstance(self.widget, QComboBox) and not self.widget.text().strip():
                return False
            delta = ev.angleDelta().y() or ev.angleDelta().x()
            if delta:
                self.bump(1 if delta > 0 else -1, ev.modifiers())
        else:
            return False
        ev.accept()
        return True

    def bump(self, direction, mods):
        step = self.step() if callable(self.step) else self.step
        if mods & Qt.KeyboardModifier.ShiftModifier:
            step *= 10
        elif mods & Qt.KeyboardModifier.ControlModifier:
            step /= 10
        is_combo = isinstance(self.widget, QComboBox)
        text = self.widget.currentText() if is_combo else self.widget.text()
        try:
            value = float(text.replace(",", ".")) + direction * step
        except ValueError:
            value = self.lo
        value = round(min(self.hi, max(self.lo, value)), 3)
        new = str(int(value)) if value == int(value) else str(value)
        if is_combo:
            self.widget.setCurrentText(new)
        else:
            self.widget.setText(new)
            self.widget.textEdited.emit(new)


class ComboWheelGuard(QObject):
    """Chặn lăn chuột vô tình làm đổi lựa chọn trong danh sách thả xuống."""

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.Wheel and isinstance(obj, QComboBox) and not obj.isEditable():
            ev.ignore()
            return True
        return False


class CropCanvasWidget(QWidget):
    quadChanged = pyqtSignal()
    statusRequested = pyqtSignal(str)

    HANDLE_R = 7.0
    PICK_R = 16.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(320, 260)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self.cur_img: Optional[np.ndarray] = None
        self.cur_pixmap: Optional[QPixmap] = None
        self.quad: Optional[np.ndarray] = None
        self.cands: list[Candidate] = []
        self.sel: int = -1
        self.active_pt: Optional[int] = None

        self.scale = 1.0
        self.ox = 0.0
        self.oy = 0.0
        self._need_fit = True
        self._drag = None
        self.history: list[np.ndarray] = []
        self._touched_cb = None
        self._nudged = False

    def set_touched_callback(self, cb):
        self._touched_cb = cb

    def set_image_data(self, img: Optional[np.ndarray], quad: Optional[np.ndarray], cands: list[Candidate], sel: int):
        self.cur_img = img
        self.cur_pixmap = bgr_to_qpixmap(img)
        self.quad = quad
        self.cands = cands or []
        self.sel = sel
        self.active_pt = None
        self._nudged = False
        self.history.clear()
        self._need_fit = True
        self.refit()
        self.update()

    def set_quad_state(self, quad: Optional[np.ndarray], sel: int, push_hist: bool = False):
        if push_hist and self.quad is not None:
            self.history.append(self.quad.copy())
            del self.history[:-50]
        self.quad = quad
        self.sel = sel
        self.update()
        self.quadChanged.emit()

    def push_history(self):
        if self.quad is not None:
            self.history.append(self.quad.copy())
            del self.history[:-50]

    def undo(self) -> bool:
        if not self.history:
            return False
        self.quad = self.history.pop()
        self.update()
        self.quadChanged.emit()
        return True

    def i2c(self, p) -> tuple[float, float]:
        return ((float(p[0]) - self.ox) * self.scale, (float(p[1]) - self.oy) * self.scale)

    def c2i(self, x: float, y: float) -> np.ndarray:
        return np.array([x / self.scale + self.ox, y / self.scale + self.oy], dtype=np.float32)

    def refit(self):
        if self.cur_img is None:
            self.update()
            return
        cw, ch = self.width(), self.height()
        if cw < 30 or ch < 30:
            self._need_fit = True
            return
        h, w = self.cur_img.shape[:2]
        self.scale = min(cw / w, ch / h) * 0.96
        self.ox = w / 2.0 - cw / (2.0 * self.scale)
        self.oy = h / 2.0 - ch / (2.0 * self.scale)
        self._need_fit = False
        self.update()

    def zoom_at(self, cx: float, cy: float, factor: float):
        if self.cur_img is None:
            return
        ix, iy = self.c2i(cx, cy)
        self.scale = min(max(self.scale * factor, 0.02), 40.0)
        self.ox = float(ix) - cx / self.scale
        self.oy = float(iy) - cy / self.scale
        self.update()
        self.quadChanged.emit()

    def zoom_center(self, factor: float):
        self.zoom_at(self.width() / 2.0, self.height() / 2.0, factor)

    def nudge(self, dx_screen: float, dy_screen: float):
        if self.quad is None:
            return
        if self.active_pt is None:
            self.statusRequested.emit("Bấm vào 1 góc trước, rồi dùng phím mũi tên để nhích.")
            return
        self.push_history()
        step_x = dx_screen / self.scale
        step_y = dy_screen / self.scale
        self.quad[self.active_pt] += np.array([step_x, step_y], dtype=np.float32)
        self._nudged = True
        if self._touched_cb:
            self._touched_cb()
        self.update()
        self.quadChanged.emit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._need_fit:
            self.refit()
        else:
            self.update()

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta != 0:
            pos = event.position()
            self.zoom_at(pos.x(), pos.y(), 1.2 if delta > 0 else 1.0 / 1.2)

    def mousePressEvent(self, event):
        self.setFocus()
        if self.quad is None or self.cur_img is None:
            return
        ex, ey = event.position().x(), event.position().y()

        if event.button() == Qt.MouseButton.RightButton:
            self._drag = ("pan", ex, ey, self.ox, self.oy)
            return

        if event.button() == Qt.MouseButton.LeftButton:
            pts = [self.i2c(p) for p in self.quad]
            dists = [math.hypot(ex - x, ey - y) for x, y in pts]
            k = int(np.argmin(dists))
            if dists[k] <= self.PICK_R:
                self.push_history()
                self.active_pt = k
                self._drag = ("pt", k)
                self._apply_drag(ex, ey)
                return

            best_edge = None
            for a in range(4):
                d_edge = seg_dist((ex, ey), pts[a], pts[(a + 1) % 4])
                if d_edge <= 9.0 and (best_edge is None or d_edge < best_edge[0]):
                    best_edge = (d_edge, a)

            if best_edge is not None:
                a = best_edge[1]
                b = (a + 1) % 4
                p0 = self.quad.copy()
                edge = p0[b] - p0[a]
                n = np.array([-edge[1], edge[0]], dtype=np.float32)
                n /= max(float(np.linalg.norm(n)), 1e-9)
                self.push_history()
                self._drag = ("edge", a, p0, n, self.c2i(ex, ey))
                return

            self._drag = ("pan", ex, ey, self.ox, self.oy)

    def _apply_drag(self, ex: float, ey: float):
        if not self._drag or self.quad is None or self.cur_img is None:
            return
        kind = self._drag[0]
        H, W = self.cur_img.shape[:2]
        if kind == "pt":
            k = self._drag[1]
            x, y = self.c2i(ex, ey)
            self.quad[k] = (
                min(max(x, -0.2 * W), 1.2 * W),
                min(max(y, -0.2 * H), 1.2 * H),
            )
            if self._touched_cb:
                self._touched_cb()
            self.update()
            self.quadChanged.emit()
        elif kind == "edge":
            _, a, p0, n, start = self._drag
            delta = n * float(np.dot(self.c2i(ex, ey) - start, n))
            b = (a + 1) % 4
            self.quad[a], self.quad[b] = p0[a] + delta, p0[b] + delta
            if self._touched_cb:
                self._touched_cb()
            self.update()
            self.quadChanged.emit()
        elif kind == "pan":
            self.ox = self._drag[3] - (ex - self._drag[1]) / self.scale
            self.oy = self._drag[4] - (ey - self._drag[2]) / self.scale
            self.update()

    def mouseMoveEvent(self, event):
        if self._drag:
            self._apply_drag(event.position().x(), event.position().y())

    def mouseReleaseEvent(self, event):
        self._drag = None
        self.update()
        self.quadChanged.emit()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#181b22"))

        if self.cur_pixmap is None or self.cur_img is None:
            painter.setPen(QColor("#94a3b8"))
            painter.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                "Kéo thả thư mục hoặc ảnh vào đây, hoặc dùng nút 'Mở thư mục ảnh...'",
            )
            return

        W, H = self.cur_img.shape[:2][1], self.cur_img.shape[:2][0]
        cw, ch = float(self.width()), float(self.height())
        x0 = max(0.0, self.ox)
        y0 = max(0.0, self.oy)
        x1 = min(float(W), self.ox + cw / self.scale)
        y1 = min(float(H), self.oy + ch / self.scale)

        if x1 > x0 and y1 > y0:
            dx = (x0 - self.ox) * self.scale
            dy = (y0 - self.oy) * self.scale
            dw = max(1, round((x1 - x0) * self.scale))
            dh = max(1, round((y1 - y0) * self.scale))
            src_rect = QRectF(x0, y0, x1 - x0, y1 - y0)
            dst_rect = QRectF(dx, dy, dw, dh)
            painter.drawPixmap(dst_rect, self.cur_pixmap, src_rect)

        if self.quad is None:
            return

        # Vẽ các ứng viên phụ nét đứt cyan
        pen_cand = QPen(QColor("#22d3ee"), 1.4, Qt.PenStyle.DashLine)
        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        for k, cd in enumerate(self.cands):
            if k == self.sel:
                continue
            pts = [QPointF(*self.i2c(p)) for p in cd.quad]
            painter.setPen(pen_cand)
            for a in range(4):
                painter.drawLine(pts[a], pts[(a + 1) % 4])
            painter.drawText(pts[0] + QPointF(6, -6), str(k + 1))

        # Vẽ khung chính màu vàng
        pts = [QPointF(*self.i2c(p)) for p in self.quad]
        pen_main = QPen(QColor("#facc15"), 2.4, Qt.PenStyle.SolidLine)
        painter.setPen(pen_main)
        for a in range(4):
            painter.drawLine(pts[a], pts[(a + 1) % 4])

        # Vẽ 4 nút kéo góc
        r = self.HANDLE_R
        for idx_pt, pt in enumerate(pts):
            fill_col = QColor("#ef4444") if idx_pt == self.active_pt else QColor("#facc15")
            painter.setPen(QPen(QColor("#111827"), 2))
            painter.setBrush(QBrush(fill_col))
            painter.drawEllipse(pt, r, r)

        if self.sel >= 0 and self.sel < len(self.cands):
            cd = self.cands[self.sel]
            painter.setPen(QColor("#facc15"))
            painter.drawText(
                pts[0] + QPointF(0, -12),
                f"{self.sel + 1}: {cd.method} {cd.adj * 100:.0f}%",
            )

        # Kính lúp khi đang kéo hoặc nhích góc
        if self.active_pt is not None and (self._nudged or (self._drag and self._drag[0] == "pt")):
            ix, iy = float(self.quad[self.active_pt][0]), float(self.quad[self.active_pt][1])
            half = 24
            sx = max(0, int(ix - half))
            sy = max(0, int(iy - half))
            sw = min(W - sx, half * 2)
            sh = min(H - sy, half * 2)
            if sw > 0 and sh > 0:
                crop_pm = self.cur_pixmap.copy(sx, sy, sw, sh).scaled(
                    180, 180, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation
                )
                cx_pt, _ = self.i2c((ix, iy))
                lx = self.width() - 190 if cx_pt < self.width() / 2.0 else 10
                ly = 10
                painter.drawPixmap(lx, ly, crop_pm)
                painter.setPen(QPen(QColor("#facc15"), 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(lx, ly, 180, 180)
                painter.setPen(QPen(QColor("#ef4444"), 1))
                painter.drawLine(lx + 90, ly, lx + 90, ly + 180)
                painter.drawLine(lx, ly + 90, lx + 180, ly + 90)


# ==========================================================================
# TAB 1: DUYỆT & CẮT ẢNH (PyQt6)
# ==========================================================================
STATE_TEXT = {
    "new": "chưa xem",
    "review": "⚠ cần duyệt",
    "done": "✓ đã cắt",
    "auto": "✓ tự động",
    "skip": "bỏ qua",
    "error": "lỗi",
}

STATE_COLORS = {
    "review": QColor("#b45309"),
    "done": QColor("#15803d"),
    "auto": QColor("#15803d"),
    "skip": QColor("#6b7280"),
    "error": QColor("#b91c1c"),
    "new": QColor("#1e293b"),
}


@dataclass
class CropItem:
    path: Path
    state: str = "new"
    quad: Optional[np.ndarray] = None
    cands: Optional[list] = None
    notes: list = field(default_factory=list)
    sel: int = -1
    touched: bool = False
    detecting: bool = False
    out: Optional[Path] = None
    rot: int = 0


class _CropSignals(QObject):
    detected = pyqtSignal(int, int, int, str, str, object)
    model_done = pyqtSignal(bool, str)


class CropTabWidget(QWidget):
    def __init__(self, initial_path: Optional[str] = None, on_saved=None, on_send_to_grid=None, parent=None):
        super().__init__(parent)
        self.on_saved = on_saved
        self.on_send_to_grid = on_send_to_grid

        self.items: list[CropItem] = []
        self.idx = -1
        self.sid = 0
        self._config_generation = 0
        self.cur_img: Optional[np.ndarray] = None
        self.last_quad: Optional[np.ndarray] = None
        self.last_shape = None
        self.auto_running = False
        self.installing = False
        self._table_sync = False

        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(90)
        self._preview_timer.timeout.connect(self.update_preview)

        self._sig = _CropSignals()
        self._sig.detected.connect(self.on_detected)
        self._sig.model_done.connect(self.on_model_done)

        self.pool = ThreadPoolExecutor(max_workers=1)
        self._build_ui()
        self._restore_session()
        self._setup_shortcuts()
        self.refresh_model_state()

        if initial_path:
            QTimer.singleShot(180, lambda: self.load_path(initial_path))

    @property
    def cur(self) -> Optional[CropItem]:
        return self.items[self.idx] if 0 <= self.idx < len(self.items) else None

    def _build_ui(self):
        """Three-pane crop workspace: queue | image workspace | output/settings."""
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(8, 8, 8, 8)
        root_layout.setSpacing(8)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        root_layout.addWidget(splitter, 1)

        # LEFT: source queue and progress
        left = QWidget()
        left.setMinimumWidth(220)
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(4, 4, 6, 4)
        left_lay.setSpacing(7)
        title = QLabel("ẢNH ĐANG XỬ LÝ")
        title.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        left_lay.addWidget(title)
        open_row = QHBoxLayout()
        btn_dir = QPushButton("+ Thư mục")
        btn_dir.setToolTip("Thêm ảnh từ thư mục (Ctrl+Shift+O)")
        btn_dir.clicked.connect(self.open_folder)
        btn_files = QPushButton("+ Ảnh")
        btn_files.setToolTip("Thêm một hoặc nhiều ảnh (Ctrl+O)")
        btn_files.clicked.connect(self.open_files)
        open_row.addWidget(btn_dir)
        open_row.addWidget(btn_files)
        left_lay.addLayout(open_row)
        self.lbl_progress = QLabel("Đã cắt 0/0 · cần duyệt 0 · bỏ qua 0 · lỗi 0")
        self.lbl_progress.setWordWrap(True)
        self.lbl_progress.setStyleSheet("color: #475569; padding: 4px;")
        left_lay.addWidget(self.lbl_progress)
        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel("Hiển thị"))
        self.cb_filter = QComboBox()
        self.cb_filter.addItems(["Tất cả", "Cần duyệt", "Đã cắt", "Chưa xem", "Lỗi"])
        self.cb_filter.currentIndexChanged.connect(self.rebuild_table)
        filter_row.addWidget(self.cb_filter, 1)
        left_lay.addLayout(filter_row)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["#", "Tên ảnh", "Trạng thái"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self.on_table_select)
        left_lay.addWidget(self.table, 1)
        splitter.addWidget(left)

        # CENTER: canvas and direct manipulation tools
        center = QWidget()
        center_lay = QVBoxLayout(center)
        center_lay.setContentsMargins(4, 2, 4, 2)
        center_lay.setSpacing(6)
        toolbar = QHBoxLayout()
        btn_z_out = QPushButton("−")
        btn_z_out.setFixedWidth(34)
        self.lbl_zoom = QLabel("100%")
        self.lbl_zoom.setMinimumWidth(52)
        self.lbl_zoom.setAlignment(Qt.AlignmentFlag.AlignCenter)
        btn_z_in = QPushButton("+")
        btn_z_in.setFixedWidth(34)
        btn_fit = QPushButton("Vừa khung (G)")
        btn_rot_l = QPushButton("Xoay −90° (X)")
        btn_rot_l.clicked.connect(lambda: self.rotate_image(-90))
        btn_rot_r = QPushButton("Xoay +90° (C)")
        btn_rot_r.clicked.connect(lambda: self.rotate_image(90))
        for w in (btn_z_out, self.lbl_zoom, btn_z_in, btn_fit, btn_rot_l, btn_rot_r):
            toolbar.addWidget(w)
        toolbar.addStretch(1)
        center_lay.addLayout(toolbar)
        self.canvas = CropCanvasWidget()
        self.canvas.set_touched_callback(self._mark_touched)
        self.canvas.quadChanged.connect(self._on_canvas_changed)
        self.canvas.statusRequested.connect(self._emit_status)
        center_lay.addWidget(self.canvas, 1)
        btn_z_out.clicked.connect(lambda: self.canvas.zoom_center(0.8))
        btn_z_in.clicked.connect(lambda: self.canvas.zoom_center(1.25))
        btn_fit.clicked.connect(self.canvas.refit)
        hint = QLabel("Kéo góc/cạnh để chỉnh · Kéo nền để di chuyển · Lăn chuột để zoom")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #64748b; font-size: 11px;")
        center_lay.addWidget(hint)
        self.lbl_info = QLabel("")
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_info.setStyleSheet("color: #334155;")
        center_lay.addWidget(self.lbl_info)
        splitter.addWidget(center)

        # RIGHT: output settings, recognition, preview, advanced controls and actions.
        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setMinimumWidth(300)
        right_scroll.setMaximumWidth(430)
        right = QWidget()
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(6, 4, 8, 4)
        right_lay.setSpacing(7)
        grp_main = QGroupBox("ĐẦU RA && NHẬN DIỆN")
        g1 = QGridLayout(grp_main)
        g1.setContentsMargins(9, 12, 9, 9)
        g1.setVerticalSpacing(7)
        self.ed_out = QLineEdit()
        self.ed_out.setPlaceholderText("Thư mục lưu ảnh đã cắt")
        btn_out = QPushButton("…")
        btn_out.setFixedWidth(34)
        btn_out.clicked.connect(self.pick_out)
        g1.addWidget(QLabel("Lưu tại"), 0, 0)
        g1.addWidget(self.ed_out, 0, 1)
        g1.addWidget(btn_out, 0, 2)
        self.cb_tmpl = QComboBox()
        self.cb_tmpl.addItems([*TEMPLATE_DIMENSIONS_MM.keys(), "Original ratio"])
        self.cb_tmpl.setCurrentText("CCCD")
        self.cb_tmpl.currentIndexChanged.connect(self.on_options_changed)
        g1.addWidget(QLabel("Khổ giấy"), 1, 0)
        g1.addWidget(self.cb_tmpl, 1, 1, 1, 2)
        self.cb_dpi = QComboBox()
        self.cb_dpi.addItems(["150", "200", "300", "600"])
        self.cb_dpi.setCurrentText("300")
        self.cb_dpi.setEditable(True)
        self.cb_dpi.currentTextChanged.connect(lambda _t: self._preview_timer.start())
        g1.addWidget(QLabel("DPI"), 2, 0)
        g1.addWidget(self.cb_dpi, 2, 1, 1, 2)
        self.cb_model = QComboBox()
        self.cb_model.addItem("Khuyên dùng · AI + dự phòng OpenCV", "ensemble")
        self.cb_model.addItem("Không dùng AI · OpenCV", "opencv")
        self.cb_model.addItem("AI: u2net", "u2net")
        self.cb_model.addItem("AI: isnet", "isnet-general-use")
        self.cb_model.addItem("AI: BiRefNet-lite", "birefnet-general-lite")
        self.cb_model.addItem("AI: DocAligner (thử nghiệm)", "docaligner")
        self.cb_model.setCurrentIndex(0)
        self.cb_model.currentIndexChanged.connect(self.on_options_changed)
        g1.addWidget(QLabel("Nhận diện"), 3, 0)
        g1.addWidget(self.cb_model, 3, 1, 1, 2)
        self.lbl_model = QLabel("")
        self.lbl_model.setWordWrap(True)
        self.lbl_model.setStyleSheet("color: #475569;")
        g1.addWidget(self.lbl_model, 4, 0, 1, 3)
        self.btn_dl = QPushButton("Cài model AI")
        self.btn_dl.clicked.connect(self.install_model)
        self.btn_dl.hide()
        g1.addWidget(self.btn_dl, 5, 0, 1, 3)
        self.chk_full = QCheckBox("Ảnh đã cắt sẵn (chỉ co về đúng kích thước)")
        self.chk_full.toggled.connect(lambda _on: self.on_options_changed())
        g1.addWidget(self.chk_full, 6, 0, 1, 3)
        right_lay.addWidget(grp_main)

        grp_adv = QGroupBox("Tùy chọn nâng cao · chỉnh ảnh")
        grp_adv.setCheckable(True)
        grp_adv.setChecked(False)
        g2 = QGridLayout(grp_adv)
        g2.setContentsMargins(9, 12, 9, 9)
        g2.setVerticalSpacing(6)
        self.ed_margin = QLineEdit("0")
        lbl_margin = QLabel("Lân cận (%)")
        g2.addWidget(lbl_margin, 0, 0)
        g2.addWidget(self.ed_margin, 0, 1, 1, 2)
        self.ed_tw = QLineEdit()
        self.ed_tw.setPlaceholderText("Rộng cm")
        self.ed_th = QLineEdit()
        self.ed_th.setPlaceholderText("Cao cm")
        lbl_custom_size = QLabel("Kích thước ép buộc (cm)")
        g2.addWidget(lbl_custom_size, 1, 0, 1, 3)
        g2.addWidget(self.ed_tw, 2, 0)
        g2.addWidget(self.ed_th, 2, 1, 1, 2)
        self.ed_thr = QLineEdit("0.90")
        lbl_threshold = QLabel("Ngưỡng tự lưu (0–1)")
        g2.addWidget(lbl_threshold, 3, 0, 1, 2)
        g2.addWidget(self.ed_thr, 3, 2)
        self.lbl_bright = QLabel("Độ sáng: 0")
        self.sl_bright = QSlider(Qt.Orientation.Horizontal)
        self.sl_bright.setRange(-100, 100)
        self.sl_bright.setValue(0)
        self.sl_bright.valueChanged.connect(self.on_adjust_changed)
        g2.addWidget(self.lbl_bright, 4, 0, 1, 3)
        g2.addWidget(self.sl_bright, 5, 0, 1, 3)
        self.lbl_contrast = QLabel("Tương phản: 0")
        self.sl_contrast = QSlider(Qt.Orientation.Horizontal)
        self.sl_contrast.setRange(-100, 100)
        self.sl_contrast.setValue(0)
        self.sl_contrast.valueChanged.connect(self.on_adjust_changed)
        g2.addWidget(self.lbl_contrast, 6, 0, 1, 3)
        g2.addWidget(self.sl_contrast, 7, 0, 1, 3)
        self.chk_auto_adj = QCheckBox("Tự cân sáng")
        self.chk_auto_adj.toggled.connect(self.on_adjust_changed)
        btn_reset_adj = QPushButton("Đặt lại")
        btn_reset_adj.clicked.connect(self.reset_adjust)
        g2.addWidget(self.chk_auto_adj, 8, 0, 1, 2)
        g2.addWidget(btn_reset_adj, 8, 2)
        self.ed_margin.textChanged.connect(lambda _t: self._preview_timer.start())
        self.ed_tw.textChanged.connect(lambda _t: self._preview_timer.start())
        self.ed_th.textChanged.connect(lambda _t: self._preview_timer.start())
        self.ed_thr.textChanged.connect(lambda _t: self._preview_timer.start())
        advanced_widgets = (lbl_margin, self.ed_margin, lbl_custom_size, self.ed_tw, self.ed_th, lbl_threshold, self.ed_thr, self.lbl_bright, self.sl_bright, self.lbl_contrast, self.sl_contrast, self.chk_auto_adj, btn_reset_adj)
        grp_adv.toggled.connect(lambda on: [w.setVisible(on) for w in advanced_widgets])
        for w in advanced_widgets:
            w.setVisible(False)
        NumberSpin(self.cb_dpi, 50, 10, 2400)
        NumberSpin(self.ed_margin, 1, 0, 50)
        NumberSpin(self.ed_tw, 0.1, 0.5, 200)
        NumberSpin(self.ed_th, 0.1, 0.5, 200)
        NumberSpin(self.ed_thr, 0.01, 0.5, 1.0)
        right_lay.addWidget(grp_adv)

        preview_group = QGroupBox("Xem trước kết quả")
        pv_lay = QVBoxLayout(preview_group)
        self.lbl_res_preview = QLabel()
        self.lbl_res_preview.setMinimumHeight(150)
        self.lbl_res_preview.setMaximumHeight(220)
        self.lbl_res_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_res_preview.setStyleSheet("background-color: #181b22; border: 1px solid #334155;")
        pv_lay.addWidget(self.lbl_res_preview)
        right_lay.addWidget(preview_group)

        # All existing actions stay available; primary actions are visually prominent.
        self.btn_crop_save = QPushButton("CẮT && LƯU  ·  Enter")
        self.btn_crop_save.setToolTip("Cắt khung hiện tại và lưu file")
        self.btn_crop_save.setMinimumHeight(42)
        self.btn_crop_save.setStyleSheet("font-weight: bold; background-color: #2563eb; color: white;")
        self.btn_crop_save.clicked.connect(self.crop_save)
        right_lay.addWidget(self.btn_crop_save)
        nav = QHBoxLayout()
        btn_prev = QPushButton("◀ Trước")
        btn_prev.setToolTip("Ảnh trước (A)")
        btn_prev.clicked.connect(lambda: self.goto(self.idx - 1))
        btn_skip = QPushButton("Bỏ qua")
        btn_skip.setToolTip("Bỏ qua ảnh này (W)")
        btn_skip.clicked.connect(self.skip)
        btn_next = QPushButton("Sau ▶")
        btn_next.setToolTip("Ảnh tiếp theo (D)")
        btn_next.clicked.connect(lambda: self.goto(self.idx + 1))
        for w in (btn_prev, btn_skip, btn_next): nav.addWidget(w)
        right_lay.addLayout(nav)
        edits = QHBoxLayout()
        btn_reuse = QPushButton("Khung trước")
        btn_reuse.setToolTip("Dùng lại khung của ảnh vừa cắt (Q)")
        btn_reuse.clicked.connect(self.reuse_last)
        btn_def = QPushButton("Mặc định")
        btn_def.setToolTip("Khôi phục khung mặc định (E)")
        btn_def.clicked.connect(self.reset_default)
        btn_undo = QPushButton("Hoàn tác")
        btn_undo.setToolTip("Hoàn tác chỉnh khung (Z / Ctrl+Z)")
        btn_undo.clicked.connect(self.undo)
        for w in (btn_reuse, btn_def, btn_undo): edits.addWidget(w)
        right_lay.addLayout(edits)
        btn_full = QPushButton("Lấy cả ảnh (R)")
        btn_full.clicked.connect(self.use_full_image)
        right_lay.addWidget(btn_full)
        auto_row = QHBoxLayout()
        self.btn_auto = QPushButton("Tự động xử lý loạt…")
        self.btn_auto.setToolTip("Tự nhận diện và lưu hàng loạt (Ctrl+B)")
        self.btn_auto.clicked.connect(self.start_auto)
        self.btn_stop_auto = QPushButton("Dừng")
        self.btn_stop_auto.setEnabled(False)
        self.btn_stop_auto.clicked.connect(self.stop_auto)
        auto_row.addWidget(self.btn_auto, 1)
        auto_row.addWidget(self.btn_stop_auto)
        right_lay.addLayout(auto_row)
        btn_jump = QPushButton("Tới ảnh cần duyệt (F)")
        btn_jump.clicked.connect(self.jump_review)
        right_lay.addWidget(btn_jump)
        if self.on_send_to_grid:
            btn_send = QPushButton("Chuyển ảnh đã cắt sang Xếp phôi")
            btn_send.clicked.connect(self.on_send_to_grid)
            right_lay.addWidget(btn_send)
        self.chk_log = QCheckBox("Ghi dữ liệu huấn luyện")
        self.chk_log.setToolTip(f"Lưu ảnh thu nhỏ và 4 góc đã xác nhận vào {DATASET_DIR}")
        right_lay.addWidget(self.chk_log)
        right_lay.addStretch(1)
        right_scroll.setWidget(right)
        splitter.addWidget(right_scroll)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes([285, 820, 365])

        key_help = QLabel("Phím tắt: Enter/Space cắt+lưu · A/D trước/sau · W bỏ qua · F cần duyệt · Q dùng khung trước · E mặc định · R lấy cả ảnh · Z hoàn tác · G vừa khung · X/C xoay · 1–6 chọn khung · Mũi tên nhích góc")
        key_help.setWordWrap(True)
        key_help.setStyleSheet("color: #64748b; font-size: 10px; padding: 3px;")
        root_layout.addWidget(key_help)

    def _restore_session(self):
        sess = load_session()
        if sess.get("crop_out_dir"):
            self.ed_out.setText(str(sess["crop_out_dir"]))
        if sess.get("crop_model"):
            saved_key = DETECTION_MODELS.get(str(sess["crop_model"]), str(sess["crop_model"]))
            # Old Auto was u2net + OpenCV; map it to the new recommended ensemble.
            if saved_key == "auto":
                saved_key = "ensemble"
            i = self.cb_model.findData(saved_key)
            if i >= 0:
                self.cb_model.setCurrentIndex(i)
        if sess.get("crop_template"):
            self.cb_tmpl.setCurrentText(str(sess["crop_template"]))
        if sess.get("crop_dpi"):
            self.cb_dpi.setCurrentText(str(sess["crop_dpi"]))
        if "crop_margin" in sess:
            self.ed_margin.setText(str(sess["crop_margin"]))
        if "crop_thr" in sess:
            self.ed_thr.setText(str(sess["crop_thr"]))
        if "crop_log" in sess:
            self.chk_log.setChecked(bool(sess["crop_log"]))

    def save_crop_session(self):
        save_session({
            "crop_out_dir": self.ed_out.text().strip(),
            "crop_model": self.cb_model.currentText(),
            "crop_template": self.cb_tmpl.currentText(),
            "crop_dpi": self.cb_dpi.currentText().strip(),
            "crop_margin": self.ed_margin.text().strip(),
            "crop_thr": self.ed_thr.text().strip(),
            "crop_log": self.chk_log.isChecked(),
        })

    def _setup_shortcuts(self):
        shortcuts = [
            ("Space", self.crop_save),
            ("Ctrl+Z", self.undo),
            ("Tab", lambda: self.cycle_candidate(1)),
            ("Left", lambda: self.canvas.nudge(-1.0, 0.0)),
            ("Right", lambda: self.canvas.nudge(1.0, 0.0)),
            ("Up", lambda: self.canvas.nudge(0.0, -1.0)),
            ("Down", lambda: self.canvas.nudge(0.0, 1.0)),
            ("Shift+Left", lambda: self.canvas.nudge(-10.0, 0.0)),
            ("Shift+Right", lambda: self.canvas.nudge(10.0, 0.0)),
            ("Shift+Up", lambda: self.canvas.nudge(0.0, -10.0)),
            ("Shift+Down", lambda: self.canvas.nudge(0.0, 10.0)),
        ]
        for seq, fn in shortcuts:
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)

        for digit in "123456":
            sc = QShortcut(QKeySequence(digit), self)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(lambda d=int(digit): self.pick_candidate(d - 1))

    def _emit_status(self, msg: str):
        win = self.window()
        if isinstance(win, QMainWindow):
            win.statusBar().showMessage(msg)

    def _mark_touched(self):
        if self.cur is not None:
            self.cur.touched = True
            self.cur.sel = -1
            self.canvas.sel = -1

    def _on_canvas_changed(self):
        self.lbl_zoom.setText(f"{self.canvas.scale * 100:.0f}%")
        self.update_info()
        self._preview_timer.start()

    def load_path(self, path_str: str):
        p = Path(path_str)
        if p.is_dir():
            files = sorted(
                (f for f in p.iterdir() if f.is_file() and f.suffix.lower() in SUPPORTED_EXTENSIONS),
                key=lambda f: natural_key(f.name),
            )
            base = p
        elif p.is_file():
            files, base = [p], p.parent
        else:
            self._emit_status(f"Không tìm thấy: {p}")
            return
        self.set_items(files, base)

    def set_items(self, files, base: Path):
        if not files:
            QMessageBox.warning(self, "Không có ảnh", "Không tìm thấy ảnh hỗ trợ.")
            return
        self.sid += 1
        self.auto_running = False
        self.btn_auto.setEnabled(True)
        self.btn_stop_auto.setEnabled(False)
        self.items = [CropItem(Path(f)) for f in files]
        self.idx = -1
        if not self.ed_out.text().strip():
            self.ed_out.setText(str(base / "cropped"))
        self.rebuild_table()
        self.refresh_progress()
        self._emit_status(f"Đã nạp {len(self.items)} ảnh. Lưu kết quả tại: {self.ed_out.text()}")
        self.goto(0)

    def open_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Chọn thư mục ảnh")
        if d:
            self.ed_out.setText("")
            self.load_path(d)

    def open_files(self):
        fs, _ = QFileDialog.getOpenFileNames(
            self, "Chọn ảnh", "", "Ảnh (*.jpg *.jpeg *.png *.bmp *.tif *.tiff *.webp)"
        )
        if fs:
            ordered = sorted((Path(f) for f in fs), key=lambda p: natural_key(p.name))
            self.ed_out.setText("")
            self.set_items(ordered, ordered[0].parent)

    def pick_out(self):
        d = QFileDialog.getExistingDirectory(self, "Thư mục lưu kết quả")
        if d:
            self.ed_out.setText(d)

    def _model_key(self) -> str:
        return str(self.cb_model.currentData() or DETECTION_MODELS.get(self.cb_model.currentText(), "u2net"))

    def read_options(self):
        try:
            dpi = int(self.cb_dpi.currentText().strip() or "300")
        except ValueError as exc:
            raise DocumentScanError("DPI phải là số nguyên.") from exc
        if not 10 <= dpi <= 2400:
            raise DocumentScanError("DPI phải trong khoảng 10–2400.")
        try:
            margin = float(self.ed_margin.text().replace(",", ".").strip() or "0")
        except ValueError as exc:
            raise DocumentScanError("Vùng lân cận phải là số 0–50.") from exc
        if not 0 <= margin <= 50:
            raise DocumentScanError("Vùng lân cận phải trong khoảng 0–50%.")
        tw, th = self.ed_tw.text().strip(), self.ed_th.text().strip()
        if not tw and not th:
            return dpi, margin, None
        if not tw or not th:
            raise DocumentScanError("Kích thước ép buộc phải nhập đủ rộng và cao.")
        try:
            w_cm, h_cm = float(tw.replace(",", ".")), float(th.replace(",", "."))
            w, h = to_px(w_cm, "cm", dpi), to_px(h_cm, "cm", dpi)
        except ValueError as exc:
            raise DocumentScanError("Kích thước phải là số, đơn vị cm (vd: 8,56 và 5,4).") from exc
        if w < 2 or h < 2:
            raise DocumentScanError("Kích thước quá nhỏ.")
        return dpi, margin, (w, h)

    def adjust_params(self):
        return int(self.sl_bright.value()), int(self.sl_contrast.value()), bool(self.chk_auto_adj.isChecked())

    def on_adjust_changed(self):
        b, c, _ = self.adjust_params()
        self.lbl_bright.setText(f"Độ sáng: {b:+d}" if b else "Độ sáng: 0")
        self.lbl_contrast.setText(f"Tương phản: {c:+d}" if c else "Tương phản: 0")
        self._preview_timer.start()

    def reset_adjust(self):
        self.sl_bright.setValue(0)
        self.sl_contrast.setValue(0)
        self.chk_auto_adj.setChecked(False)
        self.on_adjust_changed()

    def threshold(self) -> float:
        try:
            return min(1.0, max(0.5, float(self.ed_thr.text().replace(",", "."))))
        except ValueError:
            return 0.90

    def on_options_changed(self):
        self._config_generation += 1
        for it in self.items:
            if it.state in ("new", "review", "error", "skip"):
                it.cands = None
                it.notes = []
                if not it.touched:
                    it.quad = None
                    it.sel = -1
        self.refresh_model_state()
        self.save_crop_session()
        if self.cur is not None:
            self.goto(self.idx)

    def refresh_model_state(self):
        if self.installing:
            return
        key = self._model_key()
        self.lbl_model.setText(get_model_availability(key)[1])
        missing = missing_models(key)
        self.btn_dl.setVisible(bool(missing))
        self.btn_dl.setEnabled(True)
        self.btn_dl.setText("Tải " + ", ".join(AI_LABELS[k] for k in missing))


    def install_model(self):
        if self.installing:
            return
        keys = missing_models(self._model_key())
        if not keys:
            return
        self.installing = True
        self.btn_dl.setEnabled(False)
        self.btn_dl.setText("Đang tải...")
        self._emit_status("Đang tải/cài mô hình AI (có thể mất vài phút)...")

        def work():
            errors = []
            for key in keys:
                try:
                    install_ai_model(key)
                except Exception as exc:
                    errors.append(f"{AI_LABELS[key]}: {exc}")
            self._sig.model_done.emit(not errors, "; ".join(errors))

        threading.Thread(target=work, daemon=True).start()


    def on_model_done(self, ok: bool, msg: str):
        self.installing = False
        self.refresh_model_state()
        self.on_options_changed()  # mô hình nào tải được thì dùng luôn
        self._emit_status("Đã sẵn sàng mô hình AI." if ok else f"Tải mô hình chưa xong: {msg}")


    def request_detect(self, i: int):
        if not 0 <= i < len(self.items):
            return
        it = self.items[i]
        if it.cands is not None or it.detecting:
            return
        it.detecting = True
        tmpl = self.cb_tmpl.currentText()
        model = self._model_key()
        sid = self.sid
        gen = self._config_generation

        fut = self.pool.submit(_detect_job, it.path, tmpl, model, it.rot, self.chk_full.isChecked())
        fut.rot = it.rot
        fut.add_done_callback(
            lambda f, idx=i, t=tmpl, m=model, s=sid, g=gen: self._sig.detected.emit(s, g, idx, t, m, f)
        )

    def on_detected(self, sid: int, generation: int, i: int, tmpl: str, model: str, fut):
        if sid != self.sid or i >= len(self.items):
            return
        it = self.items[i]
        it.detecting = False

        stale = (
            generation != self._config_generation
            or tmpl != self.cb_tmpl.currentText()
            or model != self._model_key()
            or fut.rot != it.rot
        )
        if stale:
            it.cands = None
            if not it.touched:
                it.quad = None
                it.sel = -1
            if i == self.idx or self.auto_running:
                self.request_detect(i)
            return

        try:
            cands, notes = fut.result()
        except Exception as exc:
            cands, notes = [], [f"Lỗi: {exc}"]

        it.cands = cands
        it.notes = notes
        if cands and not it.touched:
            it.quad = cands[0].quad.copy()
            it.sel = 0

        if i == self.idx:
            self.canvas.quad = it.quad
            self.canvas.cands = it.cands or []
            self.canvas.sel = it.sel
            self.canvas.update()
            self.update_info()
            self.update_preview()
            if cands:
                bad = ("  ⚠ " + cands[0].issues[0][1]) if cands[0].issues else ""
                self._emit_status(f"Khung tự động: {cands[0].method} điểm {cands[0].adj:.2f}{bad}")
            else:
                self._emit_status("Không tìm được khung tự động - kéo 4 góc bằng tay.")

        if self.auto_running:
            self.auto_step(i)
            self.check_auto_done()

    def goto(self, i: int):
        if not 0 <= i < len(self.items):
            return
        self.idx = i
        it = self.items[i]
        self._emit_status(f"Đang mở {it.path.name}...")
        try:
            self.cur_img = read_rotated(it.path, it.rot)
        except DocumentScanError as exc:
            it.state = "error"
            self.cur_img = None
            self.canvas.set_image_data(None, None, [], -1)
            self.refresh_row(i)
            self._emit_status(f"Không mở được {it.path.name}: {exc}")
            return

        if it.quad is None:
            if it.cands:
                it.quad, it.sel = it.cands[0].quad.copy(), 0
            else:
                it.quad, it.sel = default_quad(self.cur_img.shape, _expected_aspect(self.cb_tmpl.currentText())), -1

        for k in (i, i + 1):
            self.request_detect(k)

        self.canvas.set_image_data(self.cur_img, it.quad, it.cands or [], it.sel)
        self.update_info()
        self.update_preview()
        self._select_table_row_for_item(i)
        self.canvas.setFocus()

    def rotate_image(self, deg: int):
        it = self.cur
        if it is None or self.cur_img is None:
            return
        it.rot = (it.rot + deg) % 360
        it.quad, it.cands, it.notes = None, None, []
        it.sel, it.touched, it.state = -1, False, "new"
        self.refresh_row(self.idx)
        self.goto(self.idx)  # đọc lại ảnh đã xoay và tìm khung mới


    def rebuild_table(self):
        mode = self.cb_filter.currentText()
        allowed = {
            "Tất cả": None,
            "Cần duyệt": {"review"},
            "Đã cắt": {"done", "auto"},
            "Chưa xem": {"new"},
            "Lỗi": {"error"},
        }[mode]

        self._table_sync = True
        try:
            self.table.setRowCount(0)
            for i, it in enumerate(self.items):
                if allowed is not None and it.state not in allowed:
                    continue
                r = self.table.rowCount()
                self.table.insertRow(r)
                n_item = QTableWidgetItem(str(i + 1))
                n_item.setData(Qt.ItemDataRole.UserRole, i)
                name_item = QTableWidgetItem(it.path.name)
                name_item.setData(Qt.ItemDataRole.UserRole, i)
                st_item = QTableWidgetItem(STATE_TEXT[it.state])
                st_item.setData(Qt.ItemDataRole.UserRole, i)
                st_item.setForeground(STATE_COLORS.get(it.state, QColor("#1e293b")))
                self.table.setItem(r, 0, n_item)
                self.table.setItem(r, 1, name_item)
                self.table.setItem(r, 2, st_item)
        finally:
            self._table_sync = False
        self._select_table_row_for_item(self.idx)

    def _select_table_row_for_item(self, item_idx: int):
        if item_idx < 0:
            return
        self._table_sync = True
        try:
            for r in range(self.table.rowCount()):
                it_cell = self.table.item(r, 0)
                if it_cell and it_cell.data(Qt.ItemDataRole.UserRole) == item_idx:
                    self.table.selectRow(r)
                    self.table.scrollToItem(it_cell)
                    break
        finally:
            self._table_sync = False

    def on_table_select(self):
        if self._table_sync:
            return
        rows = self.table.selectionModel().selectedRows()
        if rows:
            item_idx = self.table.item(rows[0].row(), 0).data(Qt.ItemDataRole.UserRole)
            if isinstance(item_idx, int) and item_idx != self.idx:
                self.goto(item_idx)

    def advance(self):
        n = len(self.items)
        for off in range(1, n + 1):
            j = (self.idx + off) % n
            if self.items[j].state in ("new", "review", "error"):
                self.goto(j)
                return
        self._emit_status("Đã xử lý hết tất cả ảnh.")

    def skip(self):
        if self.cur is None:
            return
        self.cur.state = "skip"
        self.refresh_row(self.idx)
        self.advance()

    def jump_review(self):
        n = len(self.items)
        for off in range(1, n + 1):
            j = (self.idx + off) % n
            if self.items[j].state == "review":
                self.goto(j)
                return
        self._emit_status("Không còn ảnh nào cần duyệt.")

    def refresh_row(self, i: int):
        it = self.items[i]
        for r in range(self.table.rowCount()):
            cell = self.table.item(r, 0)
            if cell and cell.data(Qt.ItemDataRole.UserRole) == i:
                st_item = self.table.item(r, 2)
                if st_item:
                    st_item.setText(STATE_TEXT[it.state])
                    st_item.setForeground(STATE_COLORS.get(it.state, QColor("#1e293b")))
                break
        self.refresh_progress()

    def refresh_progress(self):
        c = {k: 0 for k in STATE_TEXT}
        for it in self.items:
            c[it.state] += 1
        self.lbl_progress.setText(
            f"Đã cắt {c['done'] + c['auto']}/{len(self.items)} · cần duyệt {c['review']} · bỏ qua {c['skip']} · lỗi {c['error']}"
        )

    def update_info(self):
        it = self.cur
        if it is None or self.cur_img is None:
            self.lbl_info.setText("")
            return
        H, W = self.cur_img.shape[:2]
        fm = self.lbl_info.fontMetrics()
        short_name = fm.elidedText(it.path.name, Qt.TextElideMode.ElideMiddle, 220)
        lines = [f"{self.idx + 1}/{len(self.items)}  {short_name}  ({W}x{H}px)"]
        if it.cands is None:
            lines.append("Đang tìm khung tự động..." if it.detecting else "Chưa tìm khung.")
        elif not it.cands:
            lines.append("Không tìm được khung tự động.")
            lines += it.notes[:2]
        else:
            for k, cd in enumerate(it.cands[:6]):
                mark = "►" if k == it.sel else "  "
                warn = " ⚠" if cd.issues else ""
                lines.append(f"{mark}{k + 1}. {cd.method} {cd.adj * 100:.0f}%{warn}")
        if it.touched and it.sel == -1:
            lines.append("Khung: bạn tự chỉnh")
        if it.quad is not None:
            tmpl = self.cb_tmpl.currentText()
            iss = quad_issues(it.quad, self.cur_img.shape, _expected_aspect(tmpl), tmpl)
            lines += [f"⚠ {t}" for _, t in iss] or ["✓ khung hợp lệ"]
        self.lbl_info.setText("\n".join(lines))

    def update_preview(self):
        it = self.cur
        if it is None or it.quad is None or self.cur_img is None:
            self.lbl_res_preview.clear()
            return
        try:
            _, margin, target = self.read_options()
            quad = expand_quad(it.quad, margin)
            tmpl = self.cb_tmpl.currentText()
            if target:
                s = 420.0 / max(target)
                res = crop_and_warp(
                    self.cur_img,
                    quad,
                    tmpl,
                    100,
                    target_size=(max(2, int(target[0] * s)), max(2, int(target[1] * s))),
                )
            else:
                res = crop_and_warp(self.cur_img, quad, tmpl, 100)
            res = adjust_image(res, *self.adjust_params())
        except (DocumentScanError, cv2.error, ValueError) as exc:
            self.lbl_res_preview.setText(str(exc))
            return

        pm = bgr_to_qpixmap(res)
        if pm:
            scaled = pm.scaled(
                max(60, self.lbl_res_preview.width() - 8),
                max(60, self.lbl_res_preview.height() - 8),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.lbl_res_preview.setPixmap(scaled)

    def undo(self):
        if self.cur is None or not self.canvas.undo():
            self._emit_status("Không còn bước nào để hoàn tác.")
            return
        self.cur.quad = self.canvas.quad
        self.update_info()
        self.update_preview()

    def pick_candidate(self, k: int):
        it = self.cur
        if it is None or not it.cands or not 0 <= k < len(it.cands):
            return
        self.canvas.push_history()
        it.quad = it.cands[k].quad.copy()
        it.sel = k
        it.touched = True
        self.canvas.active_pt = None
        self.canvas.set_quad_state(it.quad, k, push_hist=False)

    def cycle_candidate(self, d: int):
        it = self.cur
        if it is None or not it.cands:
            return
        k = (it.sel + d) % len(it.cands) if it.sel >= 0 else (0 if d > 0 else len(it.cands) - 1)
        self.pick_candidate(k)

    def reuse_last(self):
        it = self.cur
        if it is None or self.cur_img is None or self.last_quad is None or self.last_shape is None:
            self._emit_status("Chưa có khung ảnh trước để dùng lại.")
            return
        lh, lw = self.last_shape
        if lh <= 0 or lw <= 0:
            return
        h, w = self.cur_img.shape[:2]
        self.canvas.push_history()
        it.quad = (self.last_quad * np.array([w / lw, h / lh], dtype=np.float32)).astype(np.float32)
        it.touched = True
        it.sel = -1
        self.canvas.set_quad_state(it.quad, -1, push_hist=False)

    def use_full_image(self):
        it = self.cur
        if it is None or self.cur_img is None:
            return
        self.canvas.push_history()
        it.quad = full_quad(self.cur_img.shape)
        it.touched = True
        it.sel = -1
        self.canvas.set_quad_state(it.quad, -1)

    def reset_default(self):
        it = self.cur
        if it is None or self.cur_img is None:
            return
        self.canvas.push_history()
        it.quad = default_quad(self.cur_img.shape, _expected_aspect(self.cb_tmpl.currentText()))
        it.touched = True
        it.sel = -1
        self.canvas.set_quad_state(it.quad, -1, push_hist=False)

    def _save_item(self, it: CropItem, img: np.ndarray, quad: np.ndarray) -> Path:
        dpi, margin, target = self.read_options()
        res = crop_and_warp(
            img,
            expand_quad(quad, 0 if np.allclose(quad, full_quad(img.shape), atol=2) else margin),
            template_name=self.cb_tmpl.currentText(),
            dpi=dpi,
            target_size=target,
        )
        res = adjust_image(res, *self.adjust_params())
        txt = self.ed_out.text().strip()
        out_dir = Path(txt) if txt else it.path.parent / "cropped"
        out_dir.mkdir(parents=True, exist_ok=True)
        out = unique_output_path(out_dir / f"{it.path.stem}_cropped.jpg")
        write_image(out, res, dpi=dpi)
        it.out = out
        if self.on_saved:
            self.on_saved(out)
        return out

    def crop_save(self):
        it = self.cur
        if it is None or self.cur_img is None or it.quad is None:
            self._emit_status("Chưa có ảnh.")
            return
        try:
            out = self._save_item(it, self.cur_img, it.quad)
        except (DocumentScanError, cv2.error, OSError, ValueError) as exc:
            self._emit_status(f"Lỗi lưu: {exc}")
            return
        it.state = "done"
        log_note = ""
        if self.chk_log.isChecked():
            try:
                log_training_sample(DATASET_DIR, it.path, self.cur_img, it.quad,
                                    template=self.cb_tmpl.currentText(), touched=it.touched,
                                    cands=it.cands or [], model_key=self._model_key())
            except Exception as exc:  # lỗi ghi dữ liệu không được chặn việc cắt ảnh
                log_note = f" (không ghi được dữ liệu huấn luyện: {exc})"
        self.last_quad = it.quad.copy()
        self.last_shape = self.cur_img.shape[:2]
        self.refresh_row(self.idx)
        self._emit_status(f"Đã lưu {out.name}{log_note}")
        self.advance()

    def start_auto(self):
        if not self.items:
            self._emit_status("Chưa nạp ảnh.")
            return
        try:
            self.read_options()
        except DocumentScanError as exc:
            self._emit_status(str(exc))
            return
        self.auto_running = True
        self.btn_auto.setEnabled(False)
        self.btn_stop_auto.setEnabled(True)
        self._emit_status(f"Đang tự động: chỉ lưu ảnh có khung không lỗi và điểm ≥ {self.threshold():.2f} (nhấn Esc để dừng).")
        for i, it in enumerate(self.items):
            if not self.auto_running:
                break
            if it.state == "new":
                self.request_detect(i)
        for i, it in enumerate(self.items):
            if not self.auto_running:
                break
            if it.state == "new" and it.cands is not None:
                self.auto_step(i, check=False)
        self.check_auto_done()

    def stop_auto(self):
        if not self.auto_running:
            return
        self.auto_running = False
        self.btn_auto.setEnabled(True)
        self.btn_stop_auto.setEnabled(False)
        self._emit_status("Đã dừng chạy tự động hàng loạt.")

    def auto_step(self, i: int, check: bool = True):
        if not self.auto_running:
            return
        it = self.items[i]
        if i != self.idx and it.state == "new" and not it.touched:
            best = it.cands[0] if it.cands else None
            if best is not None and best.adj >= self.threshold() and not best.issues:
                try:
                    self._save_item(it, read_rotated(it.path, it.rot), best.quad)
                    it.state = "auto"
                except (DocumentScanError, cv2.error, OSError, ValueError):
                    it.state = "review"
            else:
                it.state = "review"
            self.refresh_row(i)
        if check:
            self.check_auto_done()

    def check_auto_done(self):
        if not self.auto_running:
            return
        if any(it.state == "new" and it.cands is None for it in self.items):
            return
        self.auto_running = False
        self.btn_auto.setEnabled(True)
        self.btn_stop_auto.setEnabled(False)
        c = {k: sum(1 for it in self.items if it.state == k) for k in STATE_TEXT}
        self._emit_status(f"Tự động xong: lưu {c['auto']} ảnh, còn {c['review']} ảnh cần duyệt (bấm F để tới).")

    def shutdown(self):
        self.save_crop_session()
        self.pool.shutdown(wait=False, cancel_futures=True)

# ==========================================================================
# TAB 2: XẾP PHÔI & IN (PyQt6)
# ==========================================================================
class _GridSignals(QObject):
    progress = pyqtSignal(int, str)
    finished = pyqtSignal(list, bool, str)


class SlotPreviewWidget(QWidget):
    """Khung xem trước tờ phôi:
    - Click ô phôi có ảnh: xoay nội dung ô đó (+90° trái, -90° phải)
    - Click ô phôi trống: gán ảnh
    - Click vùng trống canvas: xoay nội dung toàn bộ phôi
    - Ctrl+click vùng trống canvas: cả phôi và layout xoay theo
    """
    slotClicked = pyqtSignal(int, int)
    emptySlotClicked = pyqtSignal(int)
    emptyCanvasClicked = pyqtSignal(bool, int)
    slotHovered = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(220)
        self.setMouseTracking(True)
        self.setStyleSheet("background-color: #111622; border: 1px solid #475569;")
        self._pixmap: Optional[QPixmap] = None
        self._error_text: str = ""
        self._slot_boxes: list[tuple[int, int, int, int]] = []
        self._has_image_flags: list[bool] = []
        self._img_offset = (0, 0)
        self._hovered_slot = -1

    def set_preview(self, pm: Optional[QPixmap], slot_boxes: list, has_image_flags: list):
        self._pixmap = pm
        self._error_text = ""
        self._slot_boxes = slot_boxes or []
        self._has_image_flags = has_image_flags or []
        self.update()

    def set_error(self, text: str):
        self._pixmap = None
        self._error_text = text
        self._slot_boxes = []
        self._has_image_flags = []
        self.update()

    def _hit_slot(self, pos) -> int:
        if not self._pixmap or not self._slot_boxes:
            return -1
        ox, oy = self._img_offset
        px = pos.x() - ox
        py = pos.y() - oy
        for idx, (x0, y0, x1, y1) in enumerate(self._slot_boxes):
            if x0 <= px <= x1 and y0 <= py <= y1:
                return idx
        return -1

    def mouseMoveEvent(self, event):
        hit = self._hit_slot(event.position())
        self.setCursor(Qt.CursorShape.PointingHandCursor if hit >= 0 else Qt.CursorShape.ArrowCursor)
        if hit != self._hovered_slot:
            self._hovered_slot = hit
            self.slotHovered.emit(hit)

    def leaveEvent(self, event):
        if self._hovered_slot != -1:
            self._hovered_slot = -1
            self.slotHovered.emit(-1)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        hit = self._hit_slot(event.position())
        if hit >= 0 and hit < len(self._has_image_flags):
            if self._has_image_flags[hit]:
                if event.button() == Qt.MouseButton.LeftButton:
                    self.slotClicked.emit(hit, 90)
                    return
                if event.button() == Qt.MouseButton.RightButton:
                    self.slotClicked.emit(hit, -90)
                    return
            elif event.button() == Qt.MouseButton.LeftButton:
                self.emptySlotClicked.emit(hit)
                return
        else:
            if event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton) and self._pixmap is not None:
                delta = 90 if event.button() == Qt.MouseButton.LeftButton else -90
                ctrl_held = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
                self.emptyCanvasClicked.emit(ctrl_held, delta)
                return
        super().mousePressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#111622"))
        painter.setPen(QPen(QColor("#475569"), 1))
        painter.drawRect(0, 0, self.width() - 1, self.height() - 1)
        if self._error_text:
            painter.setPen(QColor("#f87171"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._error_text)
            return
        if self._pixmap is None:
            return
        ox = (self.width() - self._pixmap.width()) // 2
        oy = (self.height() - self._pixmap.height()) // 2
        self._img_offset = (ox, oy)
        painter.drawPixmap(ox, oy, self._pixmap)


class SlotGridTabWidget(QWidget):
    def __init__(self, get_cropped=None, parent=None):
        super().__init__(parent)
        self.get_cropped = get_cropped
        self.images: list[Path] = []
        self._thumbs: dict[tuple, Optional[Image.Image]] = {}
        self.slot_rotations: dict[tuple[int, int], int] = {}
        self.sheet_rotations: dict[int, int] = {}
        self.custom_slots: dict[tuple[int, int], Path] = {}
        self.extra_blank_sheets: int = 0
        self._hovered_slot: int = -1
        self.pv_idx = 0
        self.last_saved: list[Path] = []
        self._print_after = False
        self._sync = False
        self.working = False
        self.cancel_event = threading.Event()
        self.presets = load_presets()

        self._redraw_timer = QTimer(self)
        self._redraw_timer.setSingleShot(True)
        self._redraw_timer.setInterval(120)
        self._redraw_timer.timeout.connect(self.redraw)

        self._sig = _GridSignals()
        self._sig.progress.connect(self.on_worker_progress)
        self._sig.finished.connect(self.on_worker_finished)

        self._build_ui()
        self._restore_grid_session()
        self._setup_grid_shortcuts()
        self.redraw()

    def _build_ui(self):
        root_lay = QVBoxLayout(self)
        root_lay.setContentsMargins(8, 8, 8, 8)
        root_lay.setSpacing(7)

        # Preset bar remains common to the whole sheet workflow.
        preset_bar = QHBoxLayout()
        preset_bar.addWidget(QLabel("Preset:"))
        self.cb_preset = QComboBox()
        self.cb_preset.addItems(sorted(self.presets.keys()))
        self.cb_preset.currentTextChanged.connect(self.apply_preset)
        preset_bar.addWidget(self.cb_preset)
        self.ed_preset_name = QLineEdit()
        self.ed_preset_name.setPlaceholderText("Tên preset mới...")
        self.ed_preset_name.setMaximumWidth(180)
        preset_bar.addWidget(self.ed_preset_name)
        btn_save_p = QPushButton("Lưu preset")
        btn_save_p.clicked.connect(self.save_preset)
        btn_del_p = QPushButton("Xóa preset")
        btn_del_p.clicked.connect(self.delete_preset)
        preset_bar.addWidget(btn_save_p)
        preset_bar.addWidget(btn_del_p)
        preset_bar.addStretch(1)
        root_lay.addLayout(preset_bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        root_lay.addWidget(splitter, 1)

        # LEFT: source image list and page assignment.
        left = QWidget()
        left.setMinimumWidth(245)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(5, 4, 6, 4)
        ll.setSpacing(7)
        lbl_sources = QLabel("NGUỒN ẢNH")
        lbl_sources.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        ll.addWidget(lbl_sources)
        source_buttons = QGridLayout()
        b1 = QPushButton("Chọn thư mục")
        b1.setToolTip("Chọn thư mục chứa ảnh (Ctrl+Shift+O)")
        b1.clicked.connect(self.pick_folder)
        b1_add = QPushButton("+ Nạp thư mục")
        b1_add.setToolTip("Gộp thêm ảnh từ một thư mục khác")
        b1_add.clicked.connect(lambda: self.pick_folder(append=True))
        b2 = QPushButton("Chọn file ảnh")
        b2.setToolTip("Chọn một hoặc nhiều file ảnh (Ctrl+O)")
        b2.clicked.connect(self.pick_files)
        b2_add = QPushButton("+ Thêm file")
        b2_add.setToolTip("Nối thêm file vào danh sách hiện tại")
        b2_add.clicked.connect(lambda: self.pick_files(append=True))
        b3 = QPushButton("Lấy ảnh đã cắt")
        b3.clicked.connect(self.pick_cropped)
        btn_clear_list = QPushButton("Xóa danh sách")
        btn_clear_list.clicked.connect(self.clear_images)
        for i, button in enumerate((b1, b1_add, b2, b2_add, b3, btn_clear_list)):
            source_buttons.addWidget(button, i // 2, i % 2)
        ll.addLayout(source_buttons)
        ll.addWidget(QLabel("Trang cần xếp"))
        self.ed_pages = QLineEdit()
        self.ed_pages.setPlaceholderText("Ví dụ: 2-8 hoặc 1,3,5-7")
        self.ed_pages.textEdited.connect(self.pages_to_list)
        ll.addWidget(self.ed_pages)
        assign_row = QHBoxLayout()
        self.cb_arrange = QComboBox()
        self.cb_arrange.addItems([MODE_SEQUENCE, MODE_ONE_PER_SHEET, MODE_ONE_FOR_ALL, MODE_COL_ASSIGN, MODE_ROW_ASSIGN])
        self.cb_arrange.currentTextChanged.connect(lambda _t: self._sync_rb_from_arrange() or self._redraw_timer.start())
        self.inputs = {"arrange_mode": self.cb_arrange}
        assign_row.addWidget(QLabel("Kiểu xếp"))
        assign_row.addWidget(self.cb_arrange, 1)
        ll.addLayout(assign_row)
        self.rb_many = QRadioButton("Nhiều ảnh")
        self.rb_one = QRadioButton("1 ảnh/tờ")
        self.rb_many.setChecked(True)
        self.rb_many.toggled.connect(self._on_rb_toggled)
        mode_row = QHBoxLayout()
        mode_row.addWidget(self.rb_many)
        mode_row.addWidget(self.rb_one)
        ll.addLayout(mode_row)
        overflow_row = QHBoxLayout()
        overflow_row.addWidget(QLabel("Ảnh thừa"))
        self.cb_overflow = QComboBox()
        self.cb_overflow.addItems([OV_PAGINATE, OV_SINGLE, OV_CYCLE, OV_LOOP_SHEETS])
        self.cb_overflow.currentTextChanged.connect(lambda _t: self._redraw_timer.start())
        self.inputs["overflow"] = self.cb_overflow
        overflow_row.addWidget(self.cb_overflow, 1)
        ll.addLayout(overflow_row)
        source_actions = QHBoxLayout()
        btn_reset_rot = QPushButton("Đặt lại xoay")
        btn_reset_rot.setToolTip("Đưa góc xoay mọi ô về 0°")
        btn_reset_rot.clicked.connect(self.reset_slot_rotations)
        btn_clear_custom = QPushButton("Xóa gán tay")
        btn_clear_custom.setToolTip("Xóa ảnh gán thủ công vào ô phôi")
        btn_clear_custom.clicked.connect(self.clear_custom_slots)
        source_actions.addWidget(btn_reset_rot)
        source_actions.addWidget(btn_clear_custom)
        ll.addLayout(source_actions)
        self.list_widget = QListWidget()
        self.list_widget.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list_widget.itemSelectionChanged.connect(self.list_to_pages)
        ll.addWidget(self.list_widget, 1)
        splitter.addWidget(left)

        # CENTER: sheet preview with page navigation.
        center = QWidget()
        center_lay = QVBoxLayout(center)
        center_lay.setContentsMargins(4, 3, 4, 3)
        center_lay.setSpacing(6)
        preview_title = QLabel("XEM TRƯỚC PHÔI")
        preview_title.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        center_lay.addWidget(preview_title)
        self.pv_widget = SlotPreviewWidget()
        self.pv_widget.slotClicked.connect(self.on_slot_clicked)
        self.pv_widget.emptySlotClicked.connect(self.on_empty_slot_clicked)
        self.pv_widget.emptyCanvasClicked.connect(self.on_empty_canvas_clicked)
        self.pv_widget.slotHovered.connect(self.on_slot_hovered)
        center_lay.addWidget(self.pv_widget, 1)
        nav_bar = QHBoxLayout()
        btn_prev_s = QPushButton("◀ Tờ trước")
        btn_prev_s.clicked.connect(lambda: self.nav(-1))
        self.lbl_sheet_num = QLabel("")
        self.lbl_sheet_num.setMinimumWidth(88)
        self.lbl_sheet_num.setAlignment(Qt.AlignmentFlag.AlignCenter)
        btn_next_s = QPushButton("Tờ sau ▶")
        btn_next_s.clicked.connect(lambda: self.nav(1))
        nav_bar.addWidget(btn_prev_s)
        nav_bar.addWidget(self.lbl_sheet_num)
        nav_bar.addWidget(btn_next_s)
        nav_bar.addStretch(1)
        self.btn_del_sheet = QPushButton("− Bớt tờ")
        self.btn_del_sheet.setToolTip("Xóa bớt một tờ đã thêm thủ công")
        self.btn_del_sheet.setEnabled(False)
        self.btn_del_sheet.clicked.connect(self.remove_blank_sheet)
        btn_add_sheet = QPushButton("+ Thêm tờ")
        btn_add_sheet.setToolTip("Thêm tờ mới hoặc kéo dài vòng lặp thêm một tờ")
        btn_add_sheet.clicked.connect(self.add_blank_sheet)
        nav_bar.addWidget(btn_add_sheet)
        nav_bar.addWidget(self.btn_del_sheet)
        center_lay.addLayout(nav_bar)
        self.lbl_grid_info = QLabel("")
        self.lbl_grid_info.setWordWrap(True)
        self.lbl_grid_info.setStyleSheet("color: #475569;")
        center_lay.addWidget(self.lbl_grid_info)
        center_hint = QLabel("Nhấp ô trống để gán ảnh · Nhấp ô có ảnh để xoay ±90°")
        center_hint.setWordWrap(True)
        center_hint.setStyleSheet("color: #64748b; font-size: 11px;")
        center_lay.addWidget(center_hint)
        splitter.addWidget(center)

        # RIGHT: paper/grid/output/print settings and primary actions.
        settings_scroll = QScrollArea()
        settings_scroll.setWidgetResizable(True)
        settings_scroll.setMinimumWidth(300)
        settings_scroll.setMaximumWidth(430)
        settings_root = QWidget()
        settings_lay = QVBoxLayout(settings_root)
        settings_lay.setContentsMargins(5, 3, 7, 4)
        settings_lay.setSpacing(7)
        s_def = Settings()

        def add_line(layout, r, c, label, key, default_val, w=68):
            layout.addWidget(QLabel(label), r, c)
            ed = QLineEdit(str(default_val))
            ed.setMaximumWidth(w)
            ed.textChanged.connect(lambda _t: self._redraw_timer.start())
            layout.addWidget(ed, r, c + 1)
            self.inputs[key] = ed
            return ed

        def add_combo(layout, r, c, label, key, items, default_val, w=92):
            layout.addWidget(QLabel(label), r, c)
            cb = QComboBox()
            cb.addItems(items)
            cb.setCurrentText(str(default_val))
            cb.setMaximumWidth(w)
            cb.currentTextChanged.connect(lambda _t: self._redraw_timer.start())
            layout.addWidget(cb, r, c + 1)
            self.inputs[key] = cb
            return cb

        grp_cv = QGroupBox("KHỔ GIẤY")
        gc = QGridLayout(grp_cv)
        cb_paper = add_combo(gc, 0, 0, "Khổ", "paper", [*PAPERS.keys(), CUSTOM], s_def.paper, 110)
        cb_paper.currentTextChanged.connect(lambda _t: self.fill_paper())
        cb_orient = add_combo(gc, 0, 2, "Hướng", "orient", [PORTRAIT, LANDSCAPE], s_def.orient, 84)
        cb_orient.currentTextChanged.connect(lambda _t: self.change_orient())
        ed_cw = add_line(gc, 1, 0, "Rộng", "cv_w", s_def.cv_w, 72)
        ed_ch = add_line(gc, 1, 2, "Cao", "cv_h", s_def.cv_h, 72)
        ed_cw.textEdited.connect(lambda _t: self._set_val("paper", CUSTOM))
        ed_ch.textEdited.connect(lambda _t: self._set_val("paper", CUSTOM))
        add_combo(gc, 2, 0, "Đơn vị", "cv_unit", ["mm", "cm", "px"], s_def.cv_unit, 72)
        add_line(gc, 2, 2, "DPI", "dpi", s_def.dpi, 72)
        add_combo(gc, 3, 0, "Nền", "bg", [BG_WHITE, BG_TRANSPARENT], s_def.bg, 110)
        settings_lay.addWidget(grp_cv)

        grp_grid = QGroupBox("KÍCH THƯỚC && BỐ TRÍ PHÔI")
        gs = QGridLayout(grp_grid)
        add_line(gs, 0, 0, "Rộng phôi", "slot_w", s_def.slot_w, 68)
        add_line(gs, 0, 2, "Cao phôi", "slot_h", s_def.slot_h, 68)
        add_combo(gs, 1, 0, "Đơn vị", "slot_unit", ["cm", "mm", "px"], s_def.slot_unit, 68)
        add_line(gs, 1, 2, "Lề mép", "margin", s_def.margin, 68)
        add_line(gs, 2, 0, "Số phôi", "count", s_def.count, 68)
        add_line(gs, 2, 2, "Số cột", "cols", s_def.cols, 68)
        add_line(gs, 3, 0, "Khe ngang", "gap_x", s_def.gap_x, 68)
        add_line(gs, 3, 2, "Khe dọc", "gap_y", s_def.gap_y, 68)
        add_combo(gs, 4, 0, "Cách đặt", "fit", [FIT_COVER, FIT_CONTAIN], s_def.fit, 110)
        self.chk_auto_rotate = QCheckBox("Tự xoay ảnh khớp chiều ô")
        self.chk_auto_rotate.setToolTip("Tự xoay 90° khi chiều ảnh ngược với khung phôi")
        self.chk_auto_rotate.toggled.connect(lambda _c: self._redraw_timer.start())
        gs.addWidget(self.chk_auto_rotate, 4, 2, 1, 2)
        btn_max = QPushButton("Xếp tối đa theo khổ giấy")
        btn_max.clicked.connect(self.fill_max)
        gs.addWidget(btn_max, 5, 0, 1, 4)
        settings_lay.addWidget(grp_grid)

        def unit_step(unit_key, cm, mm=1):
            return lambda: {"cm": cm, "mm": mm}.get(self._get_val(unit_key), 1)
        for key in ("cv_w", "cv_h"):
            NumberSpin(self.inputs[key], unit_step("cv_unit", 0.5), 0)
        for key in ("slot_w", "slot_h", "margin", "gap_x", "gap_y"):
            NumberSpin(self.inputs[key], unit_step("slot_unit", 0.1), 0)
        NumberSpin(self.inputs["dpi"], 50, 10, 2400)
        NumberSpin(self.inputs["count"], 1, 1, 999)
        NumberSpin(self.inputs["cols"], 1, 1, 99)

        grp_out = QGroupBox("XUẤT FILE")
        go = QGridLayout(grp_out)
        add_combo(go, 0, 0, "Định dạng", "fmt", ["PNG", "JPG", "TIFF"], s_def.fmt, 80)
        add_line(go, 0, 2, "Chất lượng", "quality", s_def.quality, 60)
        self.ed_out_dir = QLineEdit(str(Path.home() / "SlotGrid_Output"))
        btn_pick_out = QPushButton("…")
        btn_pick_out.setFixedWidth(32)
        btn_pick_out.clicked.connect(self.pick_out)
        go.addWidget(QLabel("Thư mục"), 1, 0)
        go.addWidget(self.ed_out_dir, 1, 1, 1, 2)
        go.addWidget(btn_pick_out, 1, 3)
        self.ed_base = QLineEdit("to_in")
        go.addWidget(QLabel("Tên file"), 2, 0)
        go.addWidget(self.ed_base, 2, 1, 1, 3)
        NumberSpin(self.inputs["quality"], 1, 1, 100)
        settings_lay.addWidget(grp_out)

        grp_print = QGroupBox("IN ẤN")
        gp = QGridLayout(grp_print)
        self.cb_print_mode = QComboBox()
        self.cb_print_mode.addItems([PR_DIALOG, PR_EXACT])
        gp.addWidget(QLabel("Kiểu in"), 0, 0)
        gp.addWidget(self.cb_print_mode, 0, 1, 1, 3)
        self.cb_printer = QComboBox()
        self.cb_printer.setEditable(True)
        self.cb_printer.addItems(list_printers())
        dp = default_printer()
        if dp:
            self.cb_printer.setCurrentText(dp)
        gp.addWidget(QLabel("Máy in"), 1, 0)
        gp.addWidget(self.cb_printer, 1, 1, 1, 3)
        self.ed_copies = QLineEdit("1")
        self.ed_copies.setMaximumWidth(60)
        NumberSpin(self.ed_copies, 1, 1, 999)
        btn_print_last = QPushButton("In các tờ vừa xuất")
        btn_print_last.clicked.connect(self.print_last)
        gp.addWidget(QLabel("Số bản"), 2, 0)
        gp.addWidget(self.ed_copies, 2, 1)
        gp.addWidget(btn_print_last, 2, 2, 1, 2)
        settings_lay.addWidget(grp_print)

        self.btn_export = QPushButton("XUẤT ẢNH")
        self.btn_export.setToolTip("Xuất các tờ phôi ra file (Ctrl+S)")
        self.btn_export.setMinimumHeight(40)
        self.btn_export.setStyleSheet("font-weight: bold; background-color: #2563eb; color: white;")
        self.btn_export.clicked.connect(lambda: self.start_export(False))
        self.btn_export_print = QPushButton("XUẤT && IN")
        self.btn_export_print.setToolTip("Xuất tờ phôi và mở lệnh in (Ctrl+Shift+P)")
        self.btn_export_print.setMinimumHeight(40)
        self.btn_export_print.clicked.connect(lambda: self.start_export(True))
        action_row = QHBoxLayout()
        action_row.addWidget(self.btn_export)
        action_row.addWidget(self.btn_export_print)
        settings_lay.addLayout(action_row)
        misc_row = QHBoxLayout()
        btn_tpl = QPushButton("Xuất lưới mẫu")
        btn_tpl.clicked.connect(self.export_template)
        self.btn_cancel = QPushButton("Hủy")
        self.btn_cancel.setToolTip("Hủy tác vụ xuất/in hiện tại (Esc)")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.cancel_event.set)
        misc_row.addWidget(btn_tpl)
        misc_row.addWidget(self.btn_cancel)
        settings_lay.addLayout(misc_row)
        self.prog_bar = QProgressBar()
        self.prog_bar.setValue(0)
        settings_lay.addWidget(self.prog_bar)
        settings_lay.addStretch(1)
        settings_scroll.setWidget(settings_root)
        splitter.addWidget(settings_scroll)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes([300, 800, 380])

    def _get_val(self, key: str) -> str:
        w = self.inputs[key]
        if isinstance(w, QComboBox):
            return w.currentText()
        return w.text()

    def _set_val(self, key: str, val: str):
        w = self.inputs[key]
        if isinstance(w, QComboBox):
            w.blockSignals(True)
            w.setCurrentText(val)
            w.blockSignals(False)
        else:
            w.blockSignals(True)
            w.setText(val)
            w.blockSignals(False)

    def _emit_status(self, msg: str):
        win = self.window()
        if isinstance(win, QMainWindow):
            win.statusBar().showMessage(msg)

    def settings(self) -> Settings:
        s = Settings(
            slot_w=num(self._get_val("slot_w")),
            slot_h=num(self._get_val("slot_h")),
            slot_unit=self._get_val("slot_unit"),
            count=int(num(self._get_val("count"))),
            cols=int(num(self._get_val("cols"))),
            margin=num(self._get_val("margin")),
            gap_x=num(self._get_val("gap_x")),
            gap_y=num(self._get_val("gap_y")),
            fit=self._get_val("fit"),
            auto_rotate=bool(self.chk_auto_rotate.isChecked()),
            paper=self._get_val("paper"),
            orient=self._get_val("orient"),
            cv_w=num(self._get_val("cv_w")),
            cv_h=num(self._get_val("cv_h")),
            cv_unit=self._get_val("cv_unit"),
            dpi=int(num(self._get_val("dpi"))),
            bg=self._get_val("bg"),
            overflow=self._get_val("overflow"),
            arrange_mode=self._get_val("arrange_mode"),
            fmt=self._get_val("fmt"),
            quality=int(num(self._get_val("quality"))),
        )
        validate_settings(s)
        return s

    def fill_paper(self):
        key = self._get_val("paper")
        if key == CUSTOM or key not in PAPERS:
            return
        a, b = PAPERS[key]
        land = self._get_val("orient") == LANDSCAPE
        self._set_val("cv_w", str(max(a, b) if land else min(a, b)))
        self._set_val("cv_h", str(min(a, b) if land else max(a, b)))
        self._set_val("cv_unit", "mm")
        self._redraw_timer.start()

    def change_orient(self):
        if self._get_val("paper") == CUSTOM:
            w, h = self._get_val("cv_w"), self._get_val("cv_h")
            self._set_val("cv_w", h)
            self._set_val("cv_h", w)
            self._redraw_timer.start()
        else:
            self.fill_paper()

    def fill_max(self):
        try:
            s = self.settings()
            g = make_grid(s)
            cw, ch = canvas_px(s)
            cols, rows = max_slots(cw, ch, g)
            if cols < 1 or rows < 1:
                self._emit_status(f"Phôi ({g.slot_w}x{g.slot_h}px) lớn hơn vùng canvas ({cw}x{ch}px).")
                return
            self._set_val("cols", str(cols))
            self._set_val("count", str(cols * rows))
            self._emit_status(f"Canvas {cw}x{ch}px xếp tối đa {cols} cột x {rows} hàng = {cols * rows} phôi.")
            self.redraw()
        except ValueError as e:
            self._emit_status(f"Lỗi: {e}")

    def thumb(self, path):
        path = Path(path)
        try:
            stat = path.stat()
            key = (str(path.resolve()), stat.st_mtime_ns, stat.st_size)
        except OSError:
            key = (str(path), None, None)

        if key in self._thumbs:
            cached = self._thumbs.pop(key)
            self._thumbs[key] = cached
            return cached

        try:
            with Image.open(path) as im:
                im.draft("RGB", (640, 640))
                im = ImageOps.exif_transpose(im)
                im = im.convert("RGBA") if im.mode in ("RGBA", "LA", "P") else im.convert("RGB")
                im.thumbnail((640, 640))
                result = im.copy()
        except Exception:
            result = None

        self._thumbs[key] = result
        total_bytes = sum(
            img.width * img.height * len(img.getbands())
            for img in self._thumbs.values()
            if img is not None
        )
        while self._thumbs and total_bytes > TILE_CACHE_MAX_BYTES // 2:
            oldest_k = next(iter(self._thumbs))
            old_im = self._thumbs.pop(oldest_k)
            if old_im is not None:
                total_bytes -= old_im.width * old_im.height * len(old_im.getbands())
        return result

    def on_slot_clicked(self, slot_idx: int, delta_deg: int):
        key = (self.pv_idx, slot_idx)
        cur_deg = self.slot_rotations.get(key, 0)
        new_deg = (cur_deg + delta_deg) % 360
        if new_deg == 0:
            self.slot_rotations.pop(key, None)
        else:
            self.slot_rotations[key] = new_deg
        self._emit_status(f"Tờ {self.pv_idx + 1} · Ô phôi #{slot_idx + 1}: xoay {new_deg}°")
        self.redraw()

    def on_empty_canvas_clicked(self, ctrl_held: bool, delta_deg: int):
        try:
            s = self.settings()
            g = make_grid(s)
            total_slots = max(1, int(g.count))
        except Exception:
            total_slots = 8

        for slot_i in range(total_slots):
            key = (self.pv_idx, slot_i)
            new_deg = (self.slot_rotations.get(key, 0) + delta_deg) % 360
            if new_deg == 0:
                self.slot_rotations.pop(key, None)
            else:
                self.slot_rotations[key] = new_deg

        if ctrl_held:
            new_layout_deg = (self.sheet_rotations.get(self.pv_idx, 0) + delta_deg) % 360
            if new_layout_deg == 0:
                self.sheet_rotations.pop(self.pv_idx, None)
            else:
                self.sheet_rotations[self.pv_idx] = new_layout_deg
            self._emit_status(
                f"Tờ {self.pv_idx + 1}: Ctrl+click -> cả phôi và layout xoay {delta_deg:+d}° (layout {new_layout_deg}°)"
            )
        else:
            self._emit_status(
                f"Tờ {self.pv_idx + 1}: click vùng trống -> xoay nội dung toàn bộ phôi {delta_deg:+d}°"
            )
        self.redraw()

    def _pick_image_for_slot(self) -> Optional[Path]:
        sel_rows = self.list_widget.selectedIndexes()
        if sel_rows:
            r = sel_rows[0].row()
            if 0 <= r < len(self.images):
                return self.images[r]
        if self.images:
            return self.images[0]
        fs, _ = QFileDialog.getOpenFileNames(
            self, "Chọn ảnh đặt vào ô phôi", "", "Ảnh (*.jpg *.jpeg *.png *.tif *.tiff *.bmp *.webp)"
        )
        if fs:
            ordered = sorted((Path(f) for f in fs), key=lambda p: natural_key(p.name))
            self.images = ordered
            self.list_widget.blockSignals(True)
            self.list_widget.clear()
            for i, p in enumerate(self.images, 1):
                self.list_widget.addItem(f"Trang {i:>3}:  {p.name}")
            self.list_widget.blockSignals(False)
            return ordered[0]
        return None

    def on_empty_slot_clicked(self, slot_idx: int):
        chosen = self._pick_image_for_slot()
        if chosen is None:
            self._emit_status("Chưa có ảnh để gán vào ô phôi.")
            return
        self.custom_slots[(self.pv_idx, slot_idx)] = chosen
        self._emit_status(f"Tờ {self.pv_idx + 1} · Ô phôi #{slot_idx + 1}: đã gán '{chosen.name}'")
        self.redraw()

    def clear_custom_slots(self):
        self.custom_slots.clear()
        self._emit_status("Đã xóa toàn bộ ảnh gán tay vào ô phôi.")
        self.redraw()

    def on_slot_hovered(self, slot_idx: int):
        if slot_idx != self._hovered_slot:
            self._hovered_slot = slot_idx
            self.redraw()

    def reset_slot_rotations(self):
        self.slot_rotations.clear()
        self.sheet_rotations.clear()
        self._emit_status("Đã đặt lại góc xoay tất cả ô phôi và layout về 0°.")
        self.redraw()

    def _sync_rb_from_arrange(self):
        mode = self._get_val("arrange_mode")
        self.rb_one.blockSignals(True)
        self.rb_many.blockSignals(True)
        if mode == MODE_ONE_FOR_ALL:
            self.rb_one.setChecked(True)
        else:
            self.rb_many.setChecked(True)
        self.rb_one.blockSignals(False)
        self.rb_many.blockSignals(False)

    def _on_rb_toggled(self, _checked: bool):
        if self._get_val("arrange_mode") in (MODE_SEQUENCE, MODE_ONE_FOR_ALL):
            self._set_val("arrange_mode", MODE_ONE_FOR_ALL if self.rb_one.isChecked() else MODE_SEQUENCE)
        self._redraw_timer.start()

    def add_blank_sheet(self):
        self.extra_blank_sheets += 1
        self.btn_del_sheet.setEnabled(True)
        try:
            s = self.settings()
            g = make_grid(s)
            base_sheets = plan_sheets(
                self.selected_images(), g.count, self.rb_one.isChecked(), s.overflow,
                arrange_mode=s.arrange_mode, cols=g.cols, extra_sheets=0,
            ) if self.images else []
            self.pv_idx = len(base_sheets) + self.extra_blank_sheets - 1
        except Exception:
            pass
        self._emit_status(f"Đã thêm 1 tờ (tổng tờ thêm tay: {self.extra_blank_sheets}) — click ô trống để gán ảnh hoặc kéo dài vòng lặp.")
        self.redraw()

    def remove_blank_sheet(self):
        if self.extra_blank_sheets <= 0:
            return
        self.extra_blank_sheets -= 1
        self.btn_del_sheet.setEnabled(self.extra_blank_sheets > 0)
        self._emit_status("Đã xóa bớt 1 tờ thêm tay.")
        self.redraw()

    def _build_all_sheets(self, g: Grid, s: Settings) -> list[list[Optional[Path]]]:
        sheets: list[list[Optional[Path]]] = []
        if self.images:
            planned = plan_sheets(
                self.selected_images(), g.count, self.rb_one.isChecked(), s.overflow,
                arrange_mode=s.arrange_mode, cols=g.cols, extra_sheets=self.extra_blank_sheets,
            )
            sheets = [[Path(p) if p is not None else None for p in row] for row in planned]
        else:
            for _ in range(max(0, self.extra_blank_sheets)):
                sheets.append([])

        max_custom_sheet = max((sh for sh, _ in self.custom_slots.keys()), default=-1)
        while len(sheets) <= max_custom_sheet:
            sheets.append([])

        for sheet_i, row in enumerate(sheets):
            max_custom_slot = max((sl for sh, sl in self.custom_slots.keys() if sh == sheet_i), default=-1)
            target_len = max(len(row), max_custom_slot + 1)
            padded: list[Optional[Path]] = list(row) + [None] * max(0, target_len - len(row))
            for slot_i in range(target_len):
                if (sheet_i, slot_i) in self.custom_slots:
                    padded[slot_i] = self.custom_slots[(sheet_i, slot_i)]
            sheets[sheet_i] = padded
        return sheets

    def nav(self, delta: int):
        self.pv_idx += delta
        self.redraw()

    def redraw(self):
        try:
            s = self.settings()
            g = make_grid(s)
            cw, ch = canvas_px(s)
        except ValueError as e:
            self.pv_widget.set_error(str(e))
            self.lbl_sheet_num.setText("")
            return

        sheets, err = [], ""
        try:
            sheets = self._build_all_sheets(g, s)
        except ValueError as e:
            err = f" | {e}"

        self.pv_idx = max(0, min(self.pv_idx, len(sheets) - 1)) if sheets else 0
        paths = sheets[self.pv_idx] if sheets else []

        W = max(80, self.pv_widget.width() - 16)
        H = max(80, self.pv_widget.height() - 16)
        sc = min(W / cw, H / ch)
        page_of = {p: i + 1 for i, p in enumerate(self.images)}
        sheet_idx = self.pv_idx
        layout_deg = self.sheet_rotations.get(sheet_idx, 0)
        prev, slot_boxes = compose_preview(
            paths, g, cw, ch, sc, s.fit, s.bg, page_of, self.thumb,
            rot_fn=lambda slot_i, _p: self.slot_rotations.get((sheet_idx, slot_i), 0),
            auto_rotate=s.auto_rotate,
            hovered_slot=self._hovered_slot,
            layout_rot_deg=layout_deg,
        )
        pm = pil_to_qpixmap(prev)
        has_flags = [i < len(paths) and paths[i] is not None for i in range(g.count)]
        self.pv_widget.set_preview(pm, slot_boxes, has_flags)

        self.lbl_sheet_num.setText(f"Tờ {self.pv_idx + 1}/{len(sheets)}" if sheets else "Chưa có ảnh")
        gw, gh = g.extent()
        warn = "  ⚠ LƯỚI VƯỢT KHỔ GIẤY" if gw > cw or gh > ch else ""
        note = f" | {len(self.selected_images())} ảnh -> {len(sheets)} tờ" if (self.images and sheets) else ""
        self.lbl_grid_info.setText(f"{cw}x{ch}px @{s.dpi}dpi, lưới {g.cols}x{g.rows} cần {gw}x{gh}px{warn}{note}{err}")

    def _refresh_list_widget(self):
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        for i, p in enumerate(self.images, 1):
            self.list_widget.addItem(f"Trang {i:>3}:  {p.name}")
        self.list_widget.blockSignals(False)

    def clear_images(self):
        self.images = []
        self.slot_rotations.clear()
        self.sheet_rotations.clear()
        self.custom_slots.clear()
        self.extra_blank_sheets = 0
        self.btn_del_sheet.setEnabled(False)
        self.pv_idx = 0
        self._refresh_list_widget()
        self.ed_pages.setText("")
        self._emit_status("Đã xóa danh sách ảnh tập kết.")
        self._redraw_timer.start()

    def load_images(self, paths, append: bool = False):
        incoming = list(paths)
        if append:
            seen = {str(p.resolve()) if p.exists() else str(p) for p in self.images}
            for p in incoming:
                key = str(p.resolve()) if p.exists() else str(p)
                if key not in seen:
                    self.images.append(p)
                    seen.add(key)
        else:
            self.images = incoming
            self.slot_rotations.clear()
            self.custom_slots.clear()
            self.pv_idx = 0
        self._refresh_list_widget()
        if not append:
            self.ed_pages.setText("")
            self.pages_to_list()
        self._emit_status(f"Danh sách tập kết: {len(self.images)} ảnh.")
        self._redraw_timer.start()

    def pick_folder(self, append: bool = False):
        d = QFileDialog.getExistingDirectory(self, "Chọn thư mục ảnh")
        if not d:
            return
        imgs = list_images(d)
        if not imgs:
            QMessageBox.warning(self, "Không có ảnh", "Thư mục không có ảnh hỗ trợ.")
            return
        self.load_images(imgs, append=append)

    def pick_files(self, append: bool = False):
        fs, _ = QFileDialog.getOpenFileNames(
            self, "Chọn ảnh", "", "Ảnh (*.jpg *.jpeg *.png *.tif *.tiff *.bmp *.webp)"
        )
        if fs:
            self.load_images(sorted((Path(f) for f in fs), key=lambda p: natural_key(p.name)), append=append)

    def pick_cropped(self):
        paths = [p for p in (self.get_cropped() if self.get_cropped else []) if Path(p).exists()]
        if not paths:
            self._emit_status("Tab 1 chưa lưu ảnh nào trong phiên này.")
            return
        self.load_images(sorted((Path(p) for p in paths), key=lambda p: natural_key(p.name)))
        self._emit_status(f"Đã lấy {len(paths)} ảnh đã cắt từ Tab 1.")

    def selected_images(self):
        pages = parse_pages(self.ed_pages.text(), len(self.images)) if self.images else []
        return [self.images[n - 1] for n in pages]

    def pages_to_list(self):
        if self._sync:
            return
        self._sync = True
        try:
            self.list_widget.clearSelection()
            try:
                pages = parse_pages(self.ed_pages.text(), len(self.images)) if self.images else []
                for n in pages:
                    item = self.list_widget.item(n - 1)
                    if item:
                        item.setSelected(True)
                self.ed_pages.setStyleSheet("")
            except ValueError:
                self.ed_pages.setStyleSheet("color: #dc2626;")
        finally:
            self._sync = False
        self._redraw_timer.start()

    def list_to_pages(self):
        if self._sync:
            return
        self._sync = True
        try:
            idx = sorted(self.list_widget.row(it) + 1 for it in self.list_widget.selectedItems())
            txt = compress_pages(idx) if idx and len(idx) < len(self.images) else ""
            self.ed_pages.setText(txt)
            self.ed_pages.setStyleSheet("")
        finally:
            self._sync = False
        self._redraw_timer.start()

    def save_preset(self):
        name = self.ed_preset_name.text().strip()
        if not name:
            self._emit_status("Hãy nhập tên preset trước khi lưu.")
            return
        try:
            self.presets[name] = asdict(self.settings())
        except ValueError as e:
            self._emit_status(f"Lỗi: {e}")
            return
        save_presets(self.presets)
        self.cb_preset.blockSignals(True)
        self.cb_preset.clear()
        self.cb_preset.addItems(sorted(self.presets.keys()))
        self.cb_preset.setCurrentText(name)
        self.cb_preset.blockSignals(False)
        self._emit_status(f'Đã lưu preset "{name}".')

    def apply_preset(self):
        name = self.cb_preset.currentText()
        data = self.presets.get(name)
        if not isinstance(data, dict) or not data:
            return
        old = {k: self._get_val(k) for k in self.inputs}
        try:
            for k, v in data.items():
                if k in self.inputs:
                    self._set_val(k, str(v))
            if "auto_rotate" in data:
                self.chk_auto_rotate.setChecked(bool(data["auto_rotate"]))
            self.settings()
        except Exception as exc:
            for k, v in old.items():
                self._set_val(k, v)
            self._emit_status(f"Preset không hợp lệ: {exc}")
            return
        self.ed_preset_name.setText(name)
        self._emit_status(f'Đã áp dụng preset "{name}".')
        self.redraw()

    def delete_preset(self):
        name = self.cb_preset.currentText()
        if name in self.presets:
            ans = QMessageBox.question(self, "Xóa preset", f'Xóa preset "{name}"?')
            if ans == QMessageBox.StandardButton.Yes:
                del self.presets[name]
                save_presets(self.presets)
                self.cb_preset.blockSignals(True)
                self.cb_preset.clear()
                self.cb_preset.addItems(sorted(self.presets.keys()))
                self.cb_preset.blockSignals(False)
                self._emit_status(f'Đã xóa preset "{name}".')

    def pick_out(self):
        d = QFileDialog.getExistingDirectory(self, "Thư mục lưu kết quả")
        if d:
            self.ed_out_dir.setText(d)

    def prepare_job(self):
        s = self.settings()
        g = make_grid(s)
        cw, ch = canvas_px(s)
        gw, gh = g.extent()
        if gw > cw or gh > ch:
            raise ValueError(
                f"Lưới cần {gw}x{gh}px nhưng canvas chỉ {cw}x{ch}px. Hãy đổi khổ giấy hoặc bấm 'Xếp tối đa'."
            )
        if cw * ch > 100_000_000:
            ans = QMessageBox.question(
                self,
                "Canvas lớn",
                f"Canvas có {cw * ch / 1_000_000:.1f} MP, có thể tốn nhiều RAM. Tiếp tục?",
            )
            if ans != QMessageBox.StandardButton.Yes:
                raise ValueError("Đã hủy.")
        out = Path(self.ed_out_dir.text().strip() or ".")
        out.mkdir(parents=True, exist_ok=True)
        return s, g, cw, ch, out

    def export_template(self):
        try:
            s, g, cw, ch, out = self.prepare_job()
            path = unique_output_path(out / out_name("luoi_phoi_mau", 1, 1, s.fmt))
            save_sheet(render_template(g, cw, ch), path, s.fmt, s.dpi, s.quality)
            self._emit_status(f"Đã xuất lưới mẫu: {path}")
        except Exception as e:
            self._emit_status(f"Lỗi: {e}")

    def start_export(self, print_after: bool = False):
        if self.working:
            return
        try:
            s, g, cw, ch, out = self.prepare_job()
            if not self.images and self.extra_blank_sheets <= 0:
                raise ValueError("Chưa nạp ảnh. Bấm 'Chọn thư mục...' hoặc 'Chọn file ảnh...'.")
            sheets = self._build_all_sheets(g, s)
            base = re.sub(r'[\\/:*?"<>|]+', "_", self.ed_base.text().strip() or "to_in")
        except Exception as e:
            self._emit_status(f"Lỗi: {e}")
            return

        self.working = True
        self.last_saved = []
        self._print_after = print_after
        self.cancel_event.clear()
        self.btn_export.setEnabled(False)
        self.btn_export_print.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self.prog_bar.setRange(0, len(sheets))
        self.prog_bar.setValue(0)
        rot_snapshot = dict(self.slot_rotations)
        for sh_i, deg in self.sheet_rotations.items():
            rot_snapshot[("layout", sh_i)] = deg

        threading.Thread(
            target=self._worker,
            args=(s, g, cw, ch, out, sheets, base, rot_snapshot),
            daemon=True,
        ).start()

    def _worker(self, s: Settings, g: Grid, cw: int, ch: int, out: Path, sheets: list, base: str, rot_map: dict):
        saved = []
        try:
            cache = {}
            for n, paths in enumerate(sheets, 1):
                if self.cancel_event.is_set():
                    self._sig.finished.emit(saved, True, "")
                    return
                self._sig.progress.emit(n - 1, f"Đang dựng tờ {n}/{len(sheets)}...")
                sheet_idx = n - 1
                sheet = render_sheet(
                    paths, g, cw, ch, s.bg, s.fit, cache,
                    rot_fn=lambda slot_i, _p, si=sheet_idx: rot_map.get((si, slot_i), 0),
                    auto_rotate=s.auto_rotate,
                    layout_rot_deg=rot_map.get(("layout", sheet_idx), 0),
                )
                path = unique_output_path(out / out_name(base, n, len(sheets), s.fmt))
                save_sheet(sheet, path, s.fmt, s.dpi, s.quality)
                saved.append(path)
                del sheet
            self._sig.finished.emit(saved, False, "")
        except Exception as exc:
            self._sig.finished.emit(saved, False, str(exc))

    def on_worker_progress(self, val: int, msg: str):
        self.prog_bar.setValue(val)
        self._emit_status(msg)

    def on_worker_finished(self, saved: list, cancelled: bool, err: str):
        self.working = False
        self.btn_export.setEnabled(True)
        self.btn_export_print.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        self.last_saved = saved

        if err:
            self._print_after = False
            self._emit_status(f"Lỗi xuất: {err} (đã lưu {len(saved)} file).")
            return

        if not cancelled:
            self.prog_bar.setValue(self.prog_bar.maximum())
        tail = f" Thư mục: {saved[0].parent}" if saved else ""
        self._emit_status(("Đã hủy. " if cancelled else "Xong. ") + f"{len(saved)} file." + tail)

        if self._print_after and saved and not cancelled:
            self._print_after = False
            self.print_paths(saved)

    def print_last(self):
        if not self.last_saved:
            self._emit_status("Chưa có tờ nào vừa xuất. Hãy bấm XUẤT ẢNH trước.")
            return
        self.print_paths(self.last_saved)

    def print_paths(self, paths):
        try:
            copies = int(num(self.ed_copies.text()))
            if not 1 <= copies <= 999:
                raise ValueError("Số bản in phải nằm trong khoảng 1–999.")
            if self.cb_print_mode.currentText() == PR_EXACT:
                printer = self.cb_printer.currentText().strip() or default_printer()
                if not printer:
                    raise RuntimeError("Không tìm thấy máy in.")
                dpi = max(1, int(num(self._get_val("dpi"))))
                for p in paths:
                    print_exact(p, printer, copies, dpi)
                self._emit_status(f"Đã gửi {len(paths)} tờ x {copies} bản tới '{printer}'.")
            else:
                for p in paths:
                    for _ in range(copies):
                        print_dialog(p)
                self._emit_status(f"Đã mở lệnh in Windows cho {len(paths)} file.")
        except Exception as e:
            self._emit_status(f"Lỗi in: {e}")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._redraw_timer.start()

    def _setup_grid_shortcuts(self):
        shortcuts = [
            ("Ctrl+P", self.print_last),
            ("PgUp", lambda: self.nav(-1)),
            ("PgDown", lambda: self.nav(1)),
        ]
        for seq, fn in shortcuts:
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)

    def _restore_grid_session(self):
        sess = load_session()
        if sess.get("grid_out_dir"):
            self.ed_out_dir.setText(str(sess["grid_out_dir"]))
        if sess.get("grid_base"):
            self.ed_base.setText(str(sess["grid_base"]))
        if sess.get("grid_print_mode") in (PR_DIALOG, PR_EXACT):
            self.cb_print_mode.setCurrentText(sess["grid_print_mode"])
        if sess.get("grid_printer"):
            self.cb_printer.setCurrentText(str(sess["grid_printer"]))
        if sess.get("grid_copies"):
            self.ed_copies.setText(str(sess["grid_copies"]))

    def save_grid_session(self):
        save_session({
            "grid_out_dir": self.ed_out_dir.text().strip(),
            "grid_base": self.ed_base.text().strip(),
            "grid_print_mode": self.cb_print_mode.currentText(),
            "grid_printer": self.cb_printer.currentText().strip(),
            "grid_copies": self.ed_copies.text().strip(),
        })


# ==========================================================================
# CỬA SỔ CHÍNH (PyQt6 + KÉO THẢ FILE/THƯ MỤC)
# ==========================================================================
class HxTruongMainWindow(QMainWindow):
    def __init__(self, initial_path: Optional[str] = None):
        super().__init__()
        self.setWindowTitle("HxTruong Studio - Cắt ảnh & Xếp phôi")
        self.resize(1460, 880)
        self.setMinimumSize(1040, 660)
        self.setAcceptDrops(True)

        self.cropped_list: list[Path] = []

        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)

        self.crop_tab = CropTabWidget(
            initial_path=initial_path,
            on_saved=self._on_item_cropped,
            on_send_to_grid=self._send_cropped_to_grid,
        )
        self.grid_tab = SlotGridTabWidget(get_cropped=lambda: list(self.cropped_list))

        self.tabs.addTab(self.crop_tab, "1. Cắt ảnh")
        self.tabs.addTab(self.grid_tab, "2. Xếp phôi")

        sb = QStatusBar()
        self.setStatusBar(sb)
        sb.showMessage("Sẵn sàng. Ctrl+O mở ảnh · Ctrl+Shift+O mở thư mục · Alt+1/2 chuyển Tab · Kéo thả thư mục/ảnh vào cửa sổ.")

        self._setup_menubar()
        QShortcut(QKeySequence("Ctrl+Tab"), self, activated=self._shortcut_next_tab)

    def _setup_menubar(self):
        """Menu theo ngữ cảnh: mục/menu của tab nào chỉ hiện khi đang ở tab đó (mục ẩn cũng tắt luôn phím tắt).
        Phím gạch chân (Alt+...) dùng chữ Latin có trên bàn phím; không dùng Đ/Ê/Ư... vì không gõ trực tiếp được."""
        mb = self.menuBar()
        self._tab_actions: dict[int, list] = {0: [], 1: []}
        self._tab_menus: dict[int, list] = {0: [], 1: []}

        def add(menu, label, fn, seq=None, tab=None):
            act = QAction(label, self)
            if seq:
                act.setShortcut(QKeySequence(seq))
            act.triggered.connect(fn)
            menu.addAction(act)
            if tab is not None:
                self._tab_actions[tab].append(act)
            return act

        # Tệp (Alt+T)
        m_file = mb.addMenu("&Tệp")
        add(m_file, "Mở ảnh lẻ...", self._shortcut_open_files, "Ctrl+O")
        add(m_file, "Mở thư mục...", self._shortcut_open_folder, "Ctrl+Shift+O")
        add(m_file, "Chọn thư mục lưu...",
            lambda: self.crop_tab.pick_out() if self.tabs.currentIndex() == 0 else self.grid_tab.pick_out())
        m_file.addSeparator()
        add(m_file, "Chuyển ảnh đã cắt sang Xếp phôi", self._send_cropped_to_grid, tab=0)
        add(m_file, "Xuất phôi in", lambda: self.grid_tab.start_export(False), "Ctrl+S", tab=1)
        add(m_file, "Xuất && In phôi", lambda: self.grid_tab.start_export(True), "Ctrl+Shift+P", tab=1)
        add(m_file, "Hủy xuất/in đang chạy", lambda: self.grid_tab.cancel_event.set(), "Escape", tab=1)
        m_file.addSeparator()
        add(m_file, "Thoát", self.close, "Alt+F4")

        # Điều hướng (Alt+H)
        m_nav = mb.addMenu("Điều &hướng")
        add(m_nav, "Ảnh trước", lambda: self.crop_tab.goto(self.crop_tab.idx - 1), "A", tab=0)
        add(m_nav, "Ảnh sau", lambda: self.crop_tab.goto(self.crop_tab.idx + 1), "D", tab=0)
        add(m_nav, "Bỏ qua ảnh hiện tại", self.crop_tab.skip, "W", tab=0)
        add(m_nav, "Tới ảnh cần duyệt", self.crop_tab.jump_review, "F", tab=0)
        add(m_nav, "Tờ trước", lambda: self.grid_tab.nav(-1), "A", tab=1)
        add(m_nav, "Tờ sau", lambda: self.grid_tab.nav(1), "D", tab=1)
        m_nav.addSeparator()
        add(m_nav, "Tab 1: Cắt ảnh", lambda: self.tabs.setCurrentIndex(0), "Alt+1")
        add(m_nav, "Tab 2: Xếp phôi", lambda: self.tabs.setCurrentIndex(1), "Alt+2")

        # Khung && Xử lý (Alt+K) - chỉ Tab 1
        m_crop = mb.addMenu("&Khung && Xử lý")
        self._tab_menus[0].append(m_crop)
        add(m_crop, "Cắt && Lưu ảnh", self.crop_tab.crop_save, "Return")
        add(m_crop, "Dùng lại khung trước", self.crop_tab.reuse_last, "Q")
        add(m_crop, "Khung mặc định", self.crop_tab.reset_default, "E")
        add(m_crop, "Lấy cả ảnh", self.crop_tab.use_full_image, "R")
        add(m_crop, "Hoàn tác chỉnh khung", self.crop_tab.undo, "Z")
        m_crop.addSeparator()
        add(m_crop, "Xoay trái 90°", lambda: self.crop_tab.rotate_image(-90), "X")
        add(m_crop, "Xoay phải 90°", lambda: self.crop_tab.rotate_image(90), "C")
        add(m_crop, "Chạy tự động hàng loạt", self.crop_tab.start_auto, "Ctrl+B")
        add(m_crop, "Dừng tự động", lambda: self.crop_tab.stop_auto(), "Escape")

        # Hiển thị (Alt+I) - chỉ Tab 1 (thu phóng vùng cắt)
        m_view = mb.addMenu("H&iển thị")
        self._tab_menus[0].append(m_view)
        add(m_view, "Vừa khung nhìn", self.crop_tab.canvas.refit, "G")
        add(m_view, "Phóng to", lambda: self.crop_tab.canvas.zoom_center(1.25), "+")
        add(m_view, "Thu nhỏ", lambda: self.crop_tab.canvas.zoom_center(0.8), "-")

        # About (Alt+A)
        m_about = mb.addMenu("&About")
        add(m_about, "Giới thiệu HxTruong Studio...", self.show_about_dialog, "F1")

        self.tabs.currentChanged.connect(self._update_menu_for_tab)
        self._update_menu_for_tab(self.tabs.currentIndex())

    def _update_menu_for_tab(self, index: int):
        """Chỉ hiện mục/menu của tab đang dùng; mục bị ẩn cũng không còn nhận phím tắt."""
        for tab, acts in self._tab_actions.items():
            for act in acts:
                act.setVisible(tab == index)
        for tab, menus in self._tab_menus.items():
            for menu in menus:
                menu.menuAction().setVisible(tab == index)
        self.menuBar().update()

    def show_about_dialog(self):
        # Thay nội dung HTML dưới đây khi bạn cần cập nhật phần giới thiệu
        about_html = """
        <h3>HxTruong Studio</h3>
        <p><b>Phiên bản:</b> 3.3.3</p>
        <p>Công cụ hỗ trợ cắt ảnh theo khung chuẩn và xếp phôi in ấn.</p>
        <hr>
        <p style="color:#64748b;">liên hệ xuantruong286@gmail.com .</p>
        """
        QMessageBox.about(self, "About - HxTruong Studio", about_html)

    def _shortcut_next_tab(self):
        self.tabs.setCurrentIndex((self.tabs.currentIndex() + 1) % self.tabs.count())

    def _shortcut_open_files(self):
        if self.tabs.currentIndex() == 0:
            self.crop_tab.open_files()
        else:
            self.grid_tab.pick_files()

    def _shortcut_open_folder(self):
        if self.tabs.currentIndex() == 0:
            self.crop_tab.open_folder()
        else:
            self.grid_tab.pick_folder()

    def _on_item_cropped(self, out_path: Path):
        p = Path(out_path)
        if p not in self.cropped_list:
            self.cropped_list.append(p)
        self.tabs.setTabText(0, f"1. Cắt ảnh ({len(self.cropped_list)})")

    def _send_cropped_to_grid(self):
        if not self.cropped_list:
            self.statusBar().showMessage("Chưa có ảnh nào được cắt trong phiên này.")
            return
        self.grid_tab.pick_cropped()
        self.tabs.setCurrentIndex(1)

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent):
        urls = event.mimeData().urls()
        if not urls:
            return
        paths = [Path(u.toLocalFile()) for u in urls if u.isLocalFile()]
        if not paths:
            return

        if self.tabs.currentIndex() == 0:
            if len(paths) == 1 and paths[0].is_dir():
                self.crop_tab.ed_out.setText("")
                self.crop_tab.load_path(str(paths[0]))
            else:
                imgs = [p for p in paths if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS]
                if imgs:
                    imgs = sorted(imgs, key=lambda p: natural_key(p.name))
                    self.crop_tab.ed_out.setText("")
                    self.crop_tab.set_items(imgs, imgs[0].parent)
        else:
            if len(paths) == 1 and paths[0].is_dir():
                self.grid_tab.load_images(list_images(str(paths[0])))
            else:
                imgs = [p for p in paths if p.is_file() and p.suffix.lower() in IMAGE_EXTS]
                if imgs:
                    self.grid_tab.load_images(sorted(imgs, key=lambda p: natural_key(p.name)))

    def closeEvent(self, event):
        self.crop_tab.shutdown()
        self.grid_tab.save_grid_session()
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    guard = ComboWheelGuard(app)
    app.installEventFilter(guard)
    initial = sys.argv[1] if len(sys.argv) > 1 else None
    win = HxTruongMainWindow(initial_path=initial)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
