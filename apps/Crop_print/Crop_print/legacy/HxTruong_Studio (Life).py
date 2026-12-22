"""
HxTruong Studio Lite (PyQt6) - Bản gọn nhẹ không AI mặc định:
  - Quota load ảnh mặc định 6/6, hết thì mỗi 4 tiếng hồi +1 ảnh, sang ngày mới hồi đầy trần.
  - Bộ đếm giây riêng (1s) theo mốc thời gian thực.
  - Nâng trần quota (10/10, 100/100...) qua ảnh QR (chọn file / Ctrl+V) hoặc mã.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
from typing import Optional
import uuid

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
    QPen,
    QPixmap,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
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
)

# ==========================================================================
# HỆ THỐNG QUOTA + BỘ ĐẾM GIÂY + NÂNG TRẦN BẰNG QR / MÃ
# ==========================================================================
DEFAULT_MAX_QUOTA = 6
REGEN_SECONDS = 4 * 3600  # 4 tiếng hồi +1 ảnh
APP_SECRET = b"hxt-lite-secret-change-me-2026"

# Demo mã / QR nâng trần (bạn có thể thay bằng bộ key ký HMAC hoặc xác thực riêng)
DEMO_PACK_KEYS: dict[str, tuple[int, bool, str]] = {
    "HXT-PACK10": (10, False, "Gói nâng trần 10/10 ảnh"),
    "HXT-PACK100": (100, False, "Gói nâng trần 100/100 ảnh"),
    "HXT-UNLIM": (100000, True, "Gói không giới hạn"),
}


def _sign_payload(payload: dict) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hmac.new(APP_SECRET, raw, hashlib.sha256).hexdigest()


def _lite_data_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    p = Path(base) / "HxTruongStudioLite"
    p.mkdir(parents=True, exist_ok=True)
    return p


def decode_qr_from_pil(pil_img: Optional[Image.Image]) -> str:
    if pil_img is None:
        return ""
    rgb = np.asarray(pil_img.convert("RGB"), dtype=np.uint8)
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    detector = cv2.QRCodeDetector()
    data, _, _ = detector.detectAndDecode(bgr)
    return (data or "").strip()


class QuotaManager(QObject):
    changed = pyqtSignal()

    def __init__(self, state_path: Optional[Path] = None, parent=None):
        super().__init__(parent)
        self.state_path = state_path or (_lite_data_dir() / "quota_state.json")
        self.state = self._load_or_init()
        self.sync(emit=False)

    def _default_state(self, now_ts: float) -> dict:
        return {
            "day": datetime.fromtimestamp(now_ts, tz=timezone.utc).strftime("%Y-%m-%d"),
            "remaining": DEFAULT_MAX_QUOTA,
            "max_quota": DEFAULT_MAX_QUOTA,
            "last_regen_ts": now_ts,
            "max_seen_ts": now_ts,
            "clock_tampered": False,
            "unlimited": False,
            "pack_label": "Mặc định (6/6)",
        }

    def _load_or_init(self) -> dict:
        now_ts = time.time()
        if not self.state_path.exists():
            st = self._default_state(now_ts)
            self._save(st)
            return st
        try:
            obj = json.loads(self.state_path.read_text(encoding="utf-8"))
            sig = obj.pop("sig", "")
            if not hmac.compare_digest(sig, _sign_payload(obj)):
                st = self._default_state(now_ts)
                st["remaining"] = 0
                st["clock_tampered"] = True
                self._save(st)
                return st
            return obj
        except Exception:
            st = self._default_state(now_ts)
            st["remaining"] = 0
            st["clock_tampered"] = True
            self._save(st)
            return st

    def _save(self, st: dict) -> None:
        clean = {k: v for k, v in st.items() if k != "sig"}
        clean["sig"] = _sign_payload(clean)
        try:
            self.state_path.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass

    def sync(self, now_ts: Optional[float] = None, emit: bool = True) -> int:
        now_ts = time.time() if now_ts is None else float(now_ts)
        st = self.state
        if st.get("unlimited"):
            return 0

        changed = False
        added = 0

        max_seen = float(st.get("max_seen_ts", now_ts))
        if now_ts < max_seen - 60:
            if not st.get("clock_tampered"):
                st["clock_tampered"] = True
                changed = True
        else:
            if now_ts > max_seen:
                st["max_seen_ts"] = now_ts
                changed = True

        if st.get("clock_tampered"):
            if changed:
                self._save(st)
            return 0

        max_q = max(1, int(st.get("max_quota", DEFAULT_MAX_QUOTA)))
        day_str = datetime.fromtimestamp(now_ts, tz=timezone.utc).strftime("%Y-%m-%d")

        if st.get("day") != day_str:
            st["day"] = day_str
            st["remaining"] = max_q
            st["last_regen_ts"] = now_ts
            changed = True
        else:
            rem = min(max_q, int(st.get("remaining", max_q)))
            last_regen = float(st.get("last_regen_ts", now_ts))
            if rem < max_q and now_ts > last_regen:
                recovered = int((now_ts - last_regen) // REGEN_SECONDS)
                if recovered > 0:
                    new_rem = min(max_q, rem + recovered)
                    added = new_rem - rem
                    rem = new_rem
                    last_regen = last_regen + recovered * REGEN_SECONDS
                    changed = True
            if rem != st.get("remaining") or last_regen != st.get("last_regen_ts"):
                st["remaining"] = rem
                st["last_regen_ts"] = last_regen
                changed = True

        if changed:
            self._save(st)
            if emit:
                self.changed.emit()
        return added

    def next_regen_ts(self) -> Optional[float]:
        st = self.state
        if st.get("unlimited") or st.get("clock_tampered"):
            return None
        rem = int(st.get("remaining", 0))
        max_q = int(st.get("max_quota", DEFAULT_MAX_QUOTA))
        if rem >= max_q:
            return None
        last_regen = float(st.get("last_regen_ts", time.time()))
        return last_regen + REGEN_SECONDS

    def status_tuple(self) -> tuple[int, int, Optional[float], bool, bool]:
        st = self.state
        return (
            int(st.get("remaining", 0)),
            int(st.get("max_quota", DEFAULT_MAX_QUOTA)),
            self.next_regen_ts(),
            bool(st.get("clock_tampered", False)),
            bool(st.get("unlimited", False)),
        )

    def consume_images(self, count: int) -> tuple[bool, str]:
        self.sync(emit=True)
        if self.state.get("unlimited"):
            return True, "Không giới hạn"
        if self.state.get("clock_tampered"):
            return False, "Phát hiện đồng hồ hệ thống bị chỉnh lùi — quota tạm khóa."
        if count <= 0:
            return True, ""

        rem = int(self.state.get("remaining", 0))
        max_q = int(self.state.get("max_quota", DEFAULT_MAX_QUOTA))
        if count > rem:
            nxt = self.next_regen_ts()
            wait_txt = ""
            if nxt:
                left = max(0, int(nxt - time.time()))
                wait_txt = f" Hồi +1 ảnh sau {RegenCountdownTimer.format_hms(left)}."
            return (
                False,
                f"Quota chỉ còn {rem}/{max_q} ảnh (cần {count} ảnh).{wait_txt} Hãy quét QR / nhập mã để nâng trần.",
            )

        self.state["remaining"] = rem - count
        if not self.state.get("last_regen_ts"):
            self.state["last_regen_ts"] = time.time()
        self._save(self.state)
        self.changed.emit()
        return True, f"Còn {self.state['remaining']}/{max_q} ảnh trong quota."

    def apply_code_or_qr(self, raw_text: str) -> tuple[bool, str]:
        code = (raw_text or "").strip().upper()
        if not code:
            return False, "Không đọc được nội dung mã/QR."

        # Hỗ trợ cả dạng mã trực tiếp (HXT-PACK10) hoặc dạng có tiền tố (HXTQ:HXT-PACK10)
        normalized = code.split(":")[-1].strip()
        if normalized not in DEMO_PACK_KEYS:
            return False, f"Mã/QR '{code}' không hợp lệ."

        new_max, unlim, label = DEMO_PACK_KEYS[normalized]
        self.sync(emit=False)

        if unlim:
            self.state["unlimited"] = True
            self.state["pack_label"] = label
            self._save(self.state)
            self.changed.emit()
            return True, f"Đã kích hoạt {label}!"

        old_max = int(self.state.get("max_quota", DEFAULT_MAX_QUOTA))
        old_rem = int(self.state.get("remaining", 0))
        target_max = max(old_max, int(new_max))
        bonus = max(0, target_max - old_max)
        self.state["max_quota"] = target_max
        self.state["remaining"] = min(target_max, old_rem + bonus)
        if not self.state.get("last_regen_ts"):
            self.state["last_regen_ts"] = time.time()
        self.state["pack_label"] = label
        self._save(self.state)
        self.changed.emit()
        return True, f"{label}: quota hiện tại {self.state['remaining']}/{target_max}."


class RegenCountdownTimer(QObject):
    """Bộ đếm giây riêng (1000ms) cập nhật đồng hồ hồi quota và tự hồi khi hết chu kỳ."""

    tick = pyqtSignal(int, str)

    def __init__(self, quota: QuotaManager, parent=None):
        super().__init__(parent)
        self.quota = quota
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._on_tick)
        self.quota.changed.connect(lambda: self.refresh_now(time.time()))

    @staticmethod
    def format_hms(total_sec: int) -> str:
        total_sec = max(0, int(total_sec))
        h = total_sec // 3600
        m = (total_sec % 3600) // 60
        s = total_sec % 60
        return f"{h:02d}:{m:02d}:{s:02d}"

    def refresh_now(self, now_ts: Optional[float] = None):
        now_ts = time.time() if now_ts is None else float(now_ts)
        rem, max_q, next_ts, tampered, unlim = self.quota.status_tuple()

        if unlim:
            self._timer.stop()
            self.tick.emit(0, "Quota: Không giới hạn")
            return

        if tampered:
            self._timer.stop()
            self.tick.emit(0, f"Quota: {rem}/{max_q} · Lỗi thời gian")
            return

        if rem >= max_q or not next_ts:
            self._timer.stop()
            self.tick.emit(0, f"Quota: {rem}/{max_q} (Đầy)")
            return

        left = int(next_ts - now_ts)
        if left <= 0:
            self.quota.sync(now_ts=now_ts, emit=True)
            rem, max_q, next_ts, tampered, unlim = self.quota.status_tuple()
            if rem >= max_q or not next_ts or tampered:
                self._timer.stop()
                self.tick.emit(0, f"Quota: {rem}/{max_q}")
                return
            left = max(0, int(next_ts - now_ts))

        if not self._timer.isActive():
            self._timer.start()
        self.tick.emit(left, f"Quota: {rem}/{max_q} · Hồi +1 sau {self.format_hms(left)}")

    def _on_tick(self):
        self.refresh_now(time.time())


class QrUpgradeDialog(QDialog):
    """Hộp thoại nâng trần quota qua file ảnh QR, dán ảnh QR (Ctrl+V) hoặc nhập mã."""

    def __init__(self, quota: QuotaManager, parent=None):
        super().__init__(parent)
        self.quota = quota
        self.setWindowTitle("Nâng trần Quota bằng QR / Mã")
        self.setMinimumWidth(420)
        self._build_ui()

    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        rem, max_q, _, _, unlim = self.quota.status_tuple()
        info = QLabel(
            f"Trạng thái hiện tại: {'Không giới hạn' if unlim else f'{rem}/{max_q} ảnh'}\n"
            "liên hệ tác giả"
        )
        info.setWordWrap(True)
        lay.addWidget(info)

        btn_row = QHBoxLayout()
        btn_file = QPushButton("Chọn ảnh QR...")
        btn_file.clicked.connect(self._pick_qr_file)
        btn_paste = QPushButton("Dán ảnh QR (Ctrl+V)")
        btn_paste.clicked.connect(self._paste_qr_image)
        btn_row.addWidget(btn_file)
        btn_row.addWidget(btn_paste)
        lay.addLayout(btn_row)

        self.ed_code = QLineEdit()
        self.ed_code.setPlaceholderText("Hoặc dán/nhập mã ...")
        lay.addWidget(self.ed_code)

        self.lbl_msg = QLabel("")
        self.lbl_msg.setWordWrap(True)
        lay.addWidget(self.lbl_msg)

        act_row = QHBoxLayout()
        btn_apply = QPushButton("Áp dụng")
        btn_apply.setDefault(True)
        btn_apply.clicked.connect(lambda: self._try_apply(self.ed_code.text()))
        btn_close = QPushButton("Đóng")
        btn_close.clicked.connect(self.reject)
        act_row.addStretch(1)
        act_row.addWidget(btn_apply)
        act_row.addWidget(btn_close)
        lay.addLayout(act_row)

        QShortcut(QKeySequence("Ctrl+V"), self, activated=self._paste_qr_image)

    def _pil_from_qimage(self, qimg: QImage) -> Optional[Image.Image]:
        if qimg.isNull():
            return None
        rgba = qimg.convertToFormat(QImage.Format.Format_RGBA8888)
        w, h = rgba.width(), rgba.height()
        ptr = rgba.bits()
        ptr.setsize(h * rgba.bytesPerLine())
        arr = np.frombuffer(ptr, dtype=np.uint8).reshape((h, rgba.bytesPerLine()))[:, : w * 4]
        arr = arr.reshape((h, w, 4)).copy()
        return Image.fromarray(arr, mode="RGBA").convert("RGB")

    def _pick_qr_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Chọn ảnh chứa mã QR", "", "Ảnh (*.png *.jpg *.jpeg *.bmp *.webp)"
        )
        if not path:
            return
        try:
            with Image.open(path) as im:
                decoded = decode_qr_from_pil(im)
        except Exception as exc:
            self.lbl_msg.setText(f"Không mở được ảnh: {exc}")
            return
        if not decoded:
            self.lbl_msg.setText("Không tìm thấy mã QR rõ ràng trong ảnh.")
            return
        self.ed_code.setText(decoded)
        self._try_apply(decoded)

    def _paste_qr_image(self):
        cb = QApplication.clipboard()
        qimg = cb.image()
        pil_img = self._pil_from_qimage(qimg)
        if pil_img is None:
            txt = (cb.text() or "").strip()
            if txt:
                self.ed_code.setText(txt)
                self._try_apply(txt)
            else:
                self.lbl_msg.setText("Clipboard không có ảnh QR hoặc mã.")
            return
        decoded = decode_qr_from_pil(pil_img)
        if not decoded:
            self.lbl_msg.setText("Ảnh trong clipboard không đọc được mã QR.")
            return
        self.ed_code.setText(decoded)
        self._try_apply(decoded)

    def _try_apply(self, text: str):
        ok, msg = self.quota.apply_code_or_qr(text)
        self.lbl_msg.setText(msg)
        if ok:
            QMessageBox.information(self, "Thành công", msg)
            self.accept()


# ==========================================================================
# PHẦN LÕI 1: CẮT ẢNH (LITE - KHÔNG AI MẶC ĐỊNH)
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
    "OpenCV (hình học, không AI)": "opencv",
}

MAX_OUTPUT_DIMENSION = 16000
MAX_OUTPUT_PIXELS = 160_000_000
MAX_SOURCE_PIXELS = 120_000_000
Image.MAX_IMAGE_PIXELS = MAX_SOURCE_PIXELS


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


def get_model_availability(model_key: str) -> tuple[bool, str]:
    return True, "Sẵn sàng (OpenCV hình học - bản Lite)"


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


def _build_support_edges(small: np.ndarray, dilate: bool = True) -> np.ndarray:
    if small.ndim == 2:
        small = cv2.cvtColor(small, cv2.COLOR_GRAY2BGR)
    elif small.ndim == 3 and small.shape[2] == 4:
        small = cv2.cvtColor(small, cv2.COLOR_BGRA2BGR)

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


@dataclass
class Candidate:
    quad: np.ndarray
    score: float
    method: str
    adj: float = 0.0
    agree: int = 0
    issues: list = field(default_factory=list)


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


def gather_candidates(image: np.ndarray, template_name: str, model_key: str = "opencv"):
    notes: list[str] = []
    raw: list[Candidate] = []
    expected = _expected_aspect(template_name)
    shape = image.shape

    try:
        r = _detect_with_opencv(image, 0.025, template_name)
        if r is not None:
            q = _safe_order(r[0])
            if q is not None:
                raw.append(Candidate(q, float(r[1]), "OpenCV"))
    except Exception as exc:
        notes.append(f"OpenCV: {exc}")

    try:
        raw.extend(_contour_candidates(image, template_name))
    except Exception as exc:
        notes.append(f"Đường biên: {exc}")

    for c in raw:
        c.issues = quad_issues(c.quad, shape, expected, template_name)
        f = 1.0
        for code, _ in c.issues:
            if code == "invalid":
                f = 0.0
            elif code == "outside":
                f *= 0.35
            elif code == "degenerate":
                f *= 0.15
            elif code == "skew":
                f *= 0.6
        if expected and f > 0:
            dev = abs(_estimate_aspect(c.quad) / expected - 1.0)
            f *= max(0.3, math.exp(-(dev ** 2) / (2 * 0.15 ** 2)))
        c.adj = float(min(1.0, c.score * f))

    raw.sort(key=lambda c: c.adj, reverse=True)
    kept: list[Candidate] = []
    for c in raw:
        if c.adj <= 0.0:
            continue
        if any(quad_iou(c.quad, k.quad) > 0.92 for k in kept):
            continue
        kept.append(c)
    return kept[:6], notes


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
# PHẦN LÕI 2: XẾP PHÔI (SLOT GRID)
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
TILE_CACHE_MAX_BYTES = 128 * 1024 * 1024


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
        num_sheets = 1 if overflow == OV_SINGLE else (max(1, math.ceil(len(imgs) / c_step)) + max(0, extra_sheets))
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
                    row_list.append(imgs[img_idx] if img_idx < len(imgs) else None)
            sheets.append(row_list)
        return sheets

    if effective_mode == MODE_ROW_ASSIGN:
        c_step = max(1, int(cols))
        rows_per_sheet = max(1, math.ceil(count / c_step))
        num_sheets = 1 if overflow == OV_SINGLE else (max(1, math.ceil(len(imgs) / rows_per_sheet)) + max(0, extra_sheets))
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
                    row_list.append(imgs[img_idx] if img_idx < len(imgs) else None)
            sheets.append(row_list)
        return sheets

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
            raise RuntimeError(f"Ảnh cần vùng in {w}×{h}px, vượt vùng {printable_w}×{printable_h}px.")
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
    return _lite_data_dir()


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
        (data_dir() / "session.json").write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


# ==========================================================================
# CHUYỂN ĐỔI ẢNH SANG QPIXMAP & WIDGET TƯƠNG TÁC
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


class NumberSpin(QObject):
    def __init__(self, widget, step=1, lo=0, hi=1e9):
        super().__init__(widget)
        self.widget, self.step, self.lo, self.hi = widget, step, lo, hi
        widget.installEventFilter(self)

    def eventFilter(self, obj, ev):
        kind = ev.type()
        if kind in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride):
            if kind == QEvent.Type.ShortcutOverride and ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                ev.accept()
                return True
            direction = {Qt.Key.Key_Up: 1, Qt.Key.Key_Down: -1}.get(ev.key())
            if direction is None:
                return False
            if kind == QEvent.Type.KeyPress:
                self.bump(direction, ev.modifiers())
        elif kind == QEvent.Type.Wheel:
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
        self.quad[self.active_pt] += np.array([dx_screen / self.scale, dy_screen / self.scale], dtype=np.float32)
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
            self.quad[k] = (min(max(x, -0.2 * W), 1.2 * W), min(max(y, -0.2 * H), 1.2 * H))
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
                "Kéo thả thư mục hoặc ảnh vào đây, hoặc dùng nút '+ Thư mục / + Ảnh'",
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
            painter.drawPixmap(QRectF(dx, dy, dw, dh), self.cur_pixmap, QRectF(x0, y0, x1 - x0, y1 - y0))

        if self.quad is None:
            return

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

        pts = [QPointF(*self.i2c(p)) for p in self.quad]
        painter.setPen(QPen(QColor("#facc15"), 2.4, Qt.PenStyle.SolidLine))
        for a in range(4):
            painter.drawLine(pts[a], pts[(a + 1) % 4])

        r = self.HANDLE_R
        for idx_pt, pt in enumerate(pts):
            fill_col = QColor("#ef4444") if idx_pt == self.active_pt else QColor("#facc15")
            painter.setPen(QPen(QColor("#111827"), 2))
            painter.setBrush(QBrush(fill_col))
            painter.drawEllipse(pt, r, r)

        if self.active_pt is not None and (self._nudged or (self._drag and self._drag[0] == "pt")):
            ix, iy = float(self.quad[self.active_pt][0]), float(self.quad[self.active_pt][1])
            half = 24
            sx, sy = max(0, int(ix - half)), max(0, int(iy - half))
            sw, sh = min(W - sx, half * 2), min(H - sy, half * 2)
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
# TAB 1: CẮT ẢNH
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


class CropTabWidget(QWidget):
    def __init__(self, quota: QuotaManager, initial_path: Optional[str] = None, on_saved=None, on_send_to_grid=None, parent=None):
        super().__init__(parent)
        self.quota = quota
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
        self._table_sync = False

        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(90)
        self._preview_timer.timeout.connect(self.update_preview)

        self._sig = _CropSignals()
        self._sig.detected.connect(self.on_detected)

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
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(8, 8, 8, 8)
        root_layout.setSpacing(8)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        root_layout.addWidget(splitter, 1)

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
        btn_dir.clicked.connect(self.open_folder)
        btn_files = QPushButton("+ Ảnh")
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

        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setMinimumWidth(300)
        right_scroll.setMaximumWidth(430)
        right = QWidget()
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(6, 4, 8, 4)
        right_lay.setSpacing(7)

        grp_main = QGroupBox("ĐẦU RA && NHẬN DIỆN (LITE)")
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
        for label, key in DETECTION_MODELS.items():
            self.cb_model.addItem(label, key)
        self.cb_model.setCurrentIndex(0)
        g1.addWidget(QLabel("Nhận diện"), 3, 0)
        g1.addWidget(self.cb_model, 3, 1, 1, 2)

        self.lbl_model = QLabel("")
        self.lbl_model.setWordWrap(True)
        self.lbl_model.setStyleSheet("color: #475569;")
        g1.addWidget(self.lbl_model, 4, 0, 1, 3)

        self.chk_full = QCheckBox("Ảnh đã cắt sẵn (chỉ co về đúng kích thước)")
        self.chk_full.toggled.connect(lambda _on: self.on_options_changed())
        g1.addWidget(self.chk_full, 5, 0, 1, 3)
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

        for sig in (self.ed_margin.textChanged, self.ed_tw.textChanged, self.ed_th.textChanged, self.ed_thr.textChanged):
            sig.connect(lambda _t: self._preview_timer.start())

        advanced_widgets = (
            lbl_margin, self.ed_margin, lbl_custom_size, self.ed_tw, self.ed_th,
            lbl_threshold, self.ed_thr, self.lbl_bright, self.sl_bright,
            self.lbl_contrast, self.sl_contrast, self.chk_auto_adj, btn_reset_adj,
        )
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

        self.btn_crop_save = QPushButton("CẮT && LƯU  ·  Enter")
        self.btn_crop_save.setMinimumHeight(42)
        self.btn_crop_save.setStyleSheet("font-weight: bold; background-color: #2563eb; color: white;")
        self.btn_crop_save.clicked.connect(self.crop_save)
        right_lay.addWidget(self.btn_crop_save)

        nav = QHBoxLayout()
        btn_prev = QPushButton("◀ Trước")
        btn_prev.clicked.connect(lambda: self.goto(self.idx - 1))
        btn_skip = QPushButton("Bỏ qua")
        btn_skip.clicked.connect(self.skip)
        btn_next = QPushButton("Sau ▶")
        btn_next.clicked.connect(lambda: self.goto(self.idx + 1))
        for w in (btn_prev, btn_skip, btn_next):
            nav.addWidget(w)
        right_lay.addLayout(nav)

        edits = QHBoxLayout()
        btn_reuse = QPushButton("Khung trước")
        btn_reuse.clicked.connect(self.reuse_last)
        btn_def = QPushButton("Mặc định")
        btn_def.clicked.connect(self.reset_default)
        btn_undo = QPushButton("Hoàn tác")
        btn_undo.clicked.connect(self.undo)
        for w in (btn_reuse, btn_def, btn_undo):
            edits.addWidget(w)
        right_lay.addLayout(edits)

        btn_full = QPushButton("Lấy cả ảnh (R)")
        btn_full.clicked.connect(self.use_full_image)
        right_lay.addWidget(btn_full)

        auto_row = QHBoxLayout()
        self.btn_auto = QPushButton("Tự động xử lý loạt…")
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

        right_lay.addStretch(1)
        right_scroll.setWidget(right)
        splitter.addWidget(right_scroll)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes([285, 820, 365])

    def refresh_model_state(self):
        self.lbl_model.setText(get_model_availability("opencv")[1])

    def _restore_session(self):
        sess = load_session()
        if sess.get("crop_out_dir"):
            self.ed_out.setText(str(sess["crop_out_dir"]))
        if sess.get("crop_template"):
            self.cb_tmpl.setCurrentText(str(sess["crop_template"]))
        if sess.get("crop_dpi"):
            self.cb_dpi.setCurrentText(str(sess["crop_dpi"]))
        if "crop_margin" in sess:
            self.ed_margin.setText(str(sess["crop_margin"]))
        if "crop_thr" in sess:
            self.ed_thr.setText(str(sess["crop_thr"]))

    def save_crop_session(self):
        save_session({
            "crop_out_dir": self.ed_out.text().strip(),
            "crop_template": self.cb_tmpl.currentText(),
            "crop_dpi": self.cb_dpi.currentText().strip(),
            "crop_margin": self.ed_margin.text().strip(),
            "crop_thr": self.ed_thr.text().strip(),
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
        ok, msg = self.quota.consume_images(len(files))
        if not ok:
            QMessageBox.warning(self, "Hết quota load ảnh", msg)
            self._emit_status(msg)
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
        self._emit_status(f"Đã nạp {len(self.items)} ảnh · {msg}")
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
        return "opencv"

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
            raise DocumentScanError("Kích thước phải là số, đơn vị cm.") from exc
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

        if self.auto_running:
            self.auto_step(i)
            self.check_auto_done()

    def goto(self, i: int):
        if not 0 <= i < len(self.items):
            return
        self.idx = i
        it = self.items[i]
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
        self.goto(self.idx)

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
        if it.cands:
            for k, cd in enumerate(it.cands[:6]):
                mark = "►" if k == it.sel else "  "
                lines.append(f"{mark}{k + 1}. {cd.method} {cd.adj * 100:.0f}%")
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
                    self.cur_img, quad, tmpl, 100,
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
        self.last_quad = it.quad.copy()
        self.last_shape = self.cur_img.shape[:2]
        self.refresh_row(self.idx)
        self._emit_status(f"Đã lưu {out.name}")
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
        self._emit_status(f"Tự động xong: lưu {c['auto']} ảnh, còn {c['review']} ảnh cần duyệt.")

    def shutdown(self):
        self.save_crop_session()
        self.pool.shutdown(wait=False, cancel_futures=True)


# ==========================================================================
# TAB 2: XẾP PHÔI & IN
# ==========================================================================
class _GridSignals(QObject):
    progress = pyqtSignal(int, str)
    finished = pyqtSignal(list, bool, str)


class SlotPreviewWidget(QWidget):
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
        px, py = pos.x() - ox, pos.y() - oy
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
    def __init__(self, quota: QuotaManager, get_cropped=None, parent=None):
        super().__init__(parent)
        self.quota = quota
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
        b1.clicked.connect(self.pick_folder)
        b1_add = QPushButton("+ Nạp thư mục")
        b1_add.clicked.connect(lambda: self.pick_folder(append=True))
        b2 = QPushButton("Chọn file ảnh")
        b2.clicked.connect(self.pick_files)
        b2_add = QPushButton("+ Thêm file")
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
        btn_reset_rot.clicked.connect(self.reset_slot_rotations)
        btn_clear_custom = QPushButton("Xóa gán tay")
        btn_clear_custom.clicked.connect(self.clear_custom_slots)
        source_actions.addWidget(btn_reset_rot)
        source_actions.addWidget(btn_clear_custom)
        ll.addLayout(source_actions)

        self.list_widget = QListWidget()
        self.list_widget.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list_widget.itemSelectionChanged.connect(self.list_to_pages)
        ll.addWidget(self.list_widget, 1)
        splitter.addWidget(left)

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
        self.btn_del_sheet.setEnabled(False)
        self.btn_del_sheet.clicked.connect(self.remove_blank_sheet)
        btn_add_sheet = QPushButton("+ Thêm tờ")
        btn_add_sheet.clicked.connect(self.add_blank_sheet)
        nav_bar.addWidget(btn_add_sheet)
        nav_bar.addWidget(self.btn_del_sheet)
        center_lay.addLayout(nav_bar)

        self.lbl_grid_info = QLabel("")
        self.lbl_grid_info.setWordWrap(True)
        self.lbl_grid_info.setStyleSheet("color: #475569;")
        center_lay.addWidget(self.lbl_grid_info)
        splitter.addWidget(center)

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
        self.btn_export.setMinimumHeight(40)
        self.btn_export.setStyleSheet("font-weight: bold; background-color: #2563eb; color: white;")
        self.btn_export.clicked.connect(lambda: self.start_export(False))
        self.btn_export_print = QPushButton("XUẤT && IN")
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
        return w.currentText() if isinstance(w, QComboBox) else w.text()

    def _set_val(self, key: str, val: str):
        w = self.inputs[key]
        w.blockSignals(True)
        if isinstance(w, QComboBox):
            w.setCurrentText(val)
        else:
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
        total_bytes = sum(img.width * img.height * len(img.getbands()) for img in self._thumbs.values() if img is not None)
        while self._thumbs and total_bytes > TILE_CACHE_MAX_BYTES // 2:
            oldest_k = next(iter(self._thumbs))
            old_im = self._thumbs.pop(oldest_k)
            if old_im is not None:
                total_bytes -= old_im.width * old_im.height * len(old_im.getbands())
        return result

    def on_slot_clicked(self, slot_idx: int, delta_deg: int):
        key = (self.pv_idx, slot_idx)
        new_deg = (self.slot_rotations.get(key, 0) + delta_deg) % 360
        if new_deg == 0:
            self.slot_rotations.pop(key, None)
        else:
            self.slot_rotations[key] = new_deg
        self.redraw()

    def on_empty_canvas_clicked(self, ctrl_held: bool, delta_deg: int):
        try:
            total_slots = max(1, int(make_grid(self.settings()).count))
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
        self.redraw()

    def _pick_image_for_slot(self) -> Optional[Path]:
        sel_rows = self.list_widget.selectedIndexes()
        if sel_rows:
            r = sel_rows[0].row()
            if 0 <= r < len(self.images):
                return self.images[r]
        return self.images[0] if self.images else None

    def on_empty_slot_clicked(self, slot_idx: int):
        chosen = self._pick_image_for_slot()
        if chosen is None:
            self._emit_status("Chưa có ảnh để gán vào ô phôi.")
            return
        self.custom_slots[(self.pv_idx, slot_idx)] = chosen
        self.redraw()

    def clear_custom_slots(self):
        self.custom_slots.clear()
        self.redraw()

    def on_slot_hovered(self, slot_idx: int):
        if slot_idx != self._hovered_slot:
            self._hovered_slot = slot_idx
            self.redraw()

    def reset_slot_rotations(self):
        self.slot_rotations.clear()
        self.sheet_rotations.clear()
        self.redraw()

    def _sync_rb_from_arrange(self):
        mode = self._get_val("arrange_mode")
        self.rb_one.blockSignals(True)
        self.rb_many.blockSignals(True)
        self.rb_one.setChecked(mode == MODE_ONE_FOR_ALL)
        self.rb_many.setChecked(mode != MODE_ONE_FOR_ALL)
        self.rb_one.blockSignals(False)
        self.rb_many.blockSignals(False)

    def _on_rb_toggled(self, _checked: bool):
        if self._get_val("arrange_mode") in (MODE_SEQUENCE, MODE_ONE_FOR_ALL):
            self._set_val("arrange_mode", MODE_ONE_FOR_ALL if self.rb_one.isChecked() else MODE_SEQUENCE)
        self._redraw_timer.start()

    def add_blank_sheet(self):
        self.extra_blank_sheets += 1
        self.btn_del_sheet.setEnabled(True)
        self.redraw()

    def remove_blank_sheet(self):
        if self.extra_blank_sheets <= 0:
            return
        self.extra_blank_sheets -= 1
        self.btn_del_sheet.setEnabled(self.extra_blank_sheets > 0)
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
        prev, slot_boxes = compose_preview(
            paths, g, cw, ch, sc, s.fit, s.bg, page_of, self.thumb,
            rot_fn=lambda slot_i, _p: self.slot_rotations.get((sheet_idx, slot_i), 0),
            auto_rotate=s.auto_rotate,
            hovered_slot=self._hovered_slot,
            layout_rot_deg=self.sheet_rotations.get(sheet_idx, 0),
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
        self._redraw_timer.start()

    def load_images(self, paths, append: bool = False):
        incoming = list(paths)
        if not incoming:
            return

        if append:
            seen = {str(p.resolve()) if p.exists() else str(p) for p in self.images}
            new_items = []
            for p in incoming:
                key = str(p.resolve()) if p.exists() else str(p)
                if key not in seen:
                    new_items.append(p)
                    seen.add(key)
            if not new_items:
                self._emit_status("Không có ảnh mới nào được thêm.")
                return
            ok, msg = self.quota.consume_images(len(new_items))
            if not ok:
                QMessageBox.warning(self, "Hết quota load ảnh", msg)
                self._emit_status(msg)
                return
            self.images.extend(new_items)
        else:
            ok, msg = self.quota.consume_images(len(incoming))
            if not ok:
                QMessageBox.warning(self, "Hết quota load ảnh", msg)
                self._emit_status(msg)
                return
            self.images = incoming
            self.slot_rotations.clear()
            self.custom_slots.clear()
            self.pv_idx = 0

        self._refresh_list_widget()
        if not append:
            self.ed_pages.setText("")
            self.pages_to_list()
        self._emit_status(f"Danh sách tập kết: {len(self.images)} ảnh · {msg}")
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
        self.images = sorted((Path(p) for p in paths), key=lambda p: natural_key(p.name))
        self.slot_rotations.clear()
        self.custom_slots.clear()
        self.pv_idx = 0
        self._refresh_list_widget()
        self.ed_pages.setText("")
        self.pages_to_list()
        self._emit_status(f"Đã chuyển {len(paths)} ảnh đã cắt từ Tab 1 sang Xếp phôi.")
        self._redraw_timer.start()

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

    def apply_preset(self):
        name = self.cb_preset.currentText()
        data = self.presets.get(name)
        if not isinstance(data, dict) or not data:
            return
        for k, v in data.items():
            if k in self.inputs:
                self._set_val(k, str(v))
        if "auto_rotate" in data:
            self.chk_auto_rotate.setChecked(bool(data["auto_rotate"]))
        self.ed_preset_name.setText(name)
        self.redraw()

    def delete_preset(self):
        name = self.cb_preset.currentText()
        if name in self.presets:
            del self.presets[name]
            save_presets(self.presets)
            self.cb_preset.blockSignals(True)
            self.cb_preset.clear()
            self.cb_preset.addItems(sorted(self.presets.keys()))
            self.cb_preset.blockSignals(False)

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
            raise ValueError(f"Lưới cần {gw}x{gh}px nhưng canvas chỉ {cw}x{ch}px.")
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
                raise ValueError("Chưa nạp ảnh.")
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
        self._emit_status(("Đã hủy. " if cancelled else "Xong. ") + f"{len(saved)} file.")
        if self._print_after and saved and not cancelled:
            self._print_after = False
            self.print_paths(saved)

    def print_last(self):
        if self.last_saved:
            self.print_paths(self.last_saved)

    def print_paths(self, paths):
        try:
            copies = int(num(self.ed_copies.text()))
            if self.cb_print_mode.currentText() == PR_EXACT:
                printer = self.cb_printer.currentText().strip() or default_printer()
                dpi = max(1, int(num(self._get_val("dpi"))))
                for p in paths:
                    print_exact(p, printer, copies, dpi)
            else:
                for p in paths:
                    for _ in range(copies):
                        print_dialog(p)
        except Exception as e:
            self._emit_status(f"Lỗi in: {e}")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._redraw_timer.start()

    def _setup_grid_shortcuts(self):
        for seq, fn in [("Ctrl+P", self.print_last), ("PgUp", lambda: self.nav(-1)), ("PgDown", lambda: self.nav(1))]:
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
# CỬA SỔ CHÍNH LITE
# ==========================================================================
class HxTruongMainWindow(QMainWindow):
    def __init__(self, initial_path: Optional[str] = None):
        super().__init__()
        self.setWindowTitle("HxTruong Studio Lite")
        self.resize(1420, 860)
        self.setMinimumSize(1020, 640)
        self.setAcceptDrops(True)

        self.quota = QuotaManager(parent=self)
        self.countdown = RegenCountdownTimer(self.quota, parent=self)
        self.cropped_list: list[Path] = []

        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)

        self.crop_tab = CropTabWidget(
            quota=self.quota,
            initial_path=initial_path,
            on_saved=self._on_item_cropped,
            on_send_to_grid=self._send_cropped_to_grid,
        )
        self.grid_tab = SlotGridTabWidget(
            quota=self.quota,
            get_cropped=lambda: list(self.cropped_list),
        )

        self.tabs.addTab(self.crop_tab, "1. Cắt ảnh")
        self.tabs.addTab(self.grid_tab, "2. Xếp phôi")

        sb = QStatusBar()
        self.setStatusBar(sb)
        self.lbl_quota = QLabel("")
        self.btn_qr = QPushButton("Nâng quota / QR")
        self.btn_qr.clicked.connect(self._open_qr_dialog)
        sb.addPermanentWidget(self.lbl_quota)
        sb.addPermanentWidget(self.btn_qr)
        sb.showMessage("Sẵn sàng (Bản Lite).")

        self.countdown.tick.connect(self._on_countdown_tick)
        self.countdown.refresh_now(time.time())

        self._setup_menubar()
        QShortcut(QKeySequence("Ctrl+Tab"), self, activated=self._shortcut_next_tab)

    def _on_countdown_tick(self, _sec_left: int, text: str):
        self.lbl_quota.setText(text)

    def _open_qr_dialog(self):
        dlg = QrUpgradeDialog(self.quota, self)
        dlg.exec()
        self.countdown.refresh_now(time.time())

    def _setup_menubar(self):
        mb = self.menuBar()
        m_file = mb.addMenu("&Tệp")
        act_files = QAction("Mở ảnh lẻ...", self, shortcut=QKeySequence("Ctrl+O"))
        act_files.triggered.connect(self._shortcut_open_files)
        act_folder = QAction("Mở thư mục...", self, shortcut=QKeySequence("Ctrl+Shift+O"))
        act_folder.triggered.connect(self._shortcut_open_folder)
        act_qr = QAction("Nâng quota / Quét QR...", self)
        act_qr.triggered.connect(self._open_qr_dialog)
        act_quit = QAction("Thoát", self, shortcut=QKeySequence("Alt+F4"))
        act_quit.triggered.connect(self.close)
        for a in (act_files, act_folder, act_qr, act_quit):
            m_file.addAction(a)

        m_nav = mb.addMenu("Điều &hướng")
        act_t1 = QAction("Tab 1: Cắt ảnh", self, shortcut=QKeySequence("Alt+1"))
        act_t1.triggered.connect(lambda: self.tabs.setCurrentIndex(0))
        act_t2 = QAction("Tab 2: Xếp phôi", self, shortcut=QKeySequence("Alt+2"))
        act_t2.triggered.connect(lambda: self.tabs.setCurrentIndex(1))
        m_nav.addAction(act_t1)
        m_nav.addAction(act_t2)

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
                imgs = sorted(
                    (p for p in paths if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS),
                    key=lambda p: natural_key(p.name),
                )
                if imgs:
                    self.crop_tab.ed_out.setText("")
                    self.crop_tab.set_items(imgs, imgs[0].parent)
        else:
            if len(paths) == 1 and paths[0].is_dir():
                self.grid_tab.load_images(list_images(str(paths[0])))
            else:
                imgs = sorted(
                    (p for p in paths if p.is_file() and p.suffix.lower() in IMAGE_EXTS),
                    key=lambda p: natural_key(p.name),
                )
                if imgs:
                    self.grid_tab.load_images(imgs)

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