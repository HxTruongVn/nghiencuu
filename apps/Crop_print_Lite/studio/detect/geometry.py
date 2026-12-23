from __future__ import annotations

import math
from dataclasses import dataclass
from dataclasses import field
from typing import Optional
import cv2
import numpy as np
from studio.config import TEMPLATE_RATIOS
from studio.detect.types import DocumentScanError


def _ensure_image(image: np.ndarray) -> None:
    if image is None or not isinstance(image, np.ndarray) or image.size == 0:
        raise DocumentScanError("Ảnh đầu vào rỗng hoặc không hợp lệ.")
    if image.ndim not in (2, 3):
        raise DocumentScanError("Ảnh phải là ảnh grayscale hoặc ảnh màu BGR.")
    if image.shape[0] < 20 or image.shape[1] < 20:
        raise DocumentScanError("Ảnh quá nhỏ để phát hiện tài liệu.")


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


def _expected_aspect(template_name: Optional[str]) -> Optional[float]:
    ratio = TEMPLATE_RATIOS.get(template_name or "")
    return None if ratio is None else 1.0 / ratio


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


    source: str = ""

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
    angles = []
    for i in range(4):
        u, v = q[(i - 1) % 4] - q[i], q[(i + 1) % 4] - q[i]
        denom = max(float(np.linalg.norm(u) * np.linalg.norm(v)), 1e-8)
        angles.append(math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(u, v)) / denom)))))
    if any(a < 12.0 or a > 168.0 for a in angles):
        issues.append(("degenerate", "khung gần suy biến (góc quá nhọn hoặc quá bẹt)"))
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
