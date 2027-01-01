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
    corner_hint: Optional[np.ndarray] = field(default=None, repr=False, compare=False)
    proposals: dict = field(default_factory=dict, repr=False, compare=False)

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
