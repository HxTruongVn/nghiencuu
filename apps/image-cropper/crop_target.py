"""
Document scanner có giao diện desktop.

Tính năng chính:
- Chọn ảnh đầu vào bằng giao diện Tkinter.
- Tự động chọn contour bốn đỉnh theo tiêu chí bảo thủ.
- Manual mode cho phép người dùng chọn và kéo chính xác bốn điểm.
- Dùng HoughLinesP chỉ làm fallback khi contour tự động không rõ.
- Hiệu chỉnh phối cảnh theo A3/A4/A5/A6/CCCD hoặc tỷ lệ gốc.
- Preview ảnh gốc có viền phát hiện và ảnh kết quả trước khi lưu.
- Manual mode cho phép kéo bốn điểm, kể cả vượt ngoài vùng ảnh hiển thị.
- Validation đầu vào, confidence score, xử lý lỗi và kiểm tra kết quả ghi file.

Cài đặt:
    pip install -r requirements.txt

Chạy:
    python crop_target.py
"""

from __future__ import annotations

import math
import sys
from itertools import combinations
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Optional

import cv2
import numpy as np
from PIL import Image, ImageTk


# Tỷ lệ width / height khi ảnh được đặt ở hướng dọc.
# Các template được biểu diễn theo short-side / long-side.
TEMPLATE_RATIOS: dict[str, float] = {
    "A3": 297.0 / 420.0,
    "A4": 210.0 / 297.0,
    "A5": 148.0 / 210.0,
    "A6": 105.0 / 148.0,
    "CCCD": 53.98 / 85.60,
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


@dataclass
class DetectionResult:
    """Kết quả phát hiện và hiệu chỉnh tài liệu."""

    image: np.ndarray
    points: np.ndarray
    confidence: float
    score: float
    method: str
    template_name: str


class DocumentScanError(RuntimeError):
    """Lỗi có thể hiển thị trực tiếp cho người dùng."""


def _ensure_image(image: np.ndarray) -> None:
    """Kiểm tra ảnh OpenCV hợp lệ."""
    if image is None or not isinstance(image, np.ndarray) or image.size == 0:
        raise DocumentScanError("Ảnh đầu vào rỗng hoặc không hợp lệ.")
    if image.ndim not in (2, 3):
        raise DocumentScanError("Ảnh phải là ảnh grayscale hoặc ảnh màu BGR.")
    if image.shape[0] < 20 or image.shape[1] < 20:
        raise DocumentScanError("Ảnh quá nhỏ để phát hiện tài liệu.")


def _resize_for_detection(image: np.ndarray, max_dim: int = 1600) -> tuple[np.ndarray, float]:
    """Thu nhỏ ảnh để phát hiện nhanh, trả về ảnh và scale so với ảnh gốc."""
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
    """Sắp xếp bốn điểm theo thứ tự top-left, top-right, bottom-right, bottom-left."""
    pts = np.asarray(points, dtype=np.float32).reshape(-1, 2)
    if pts.shape != (4, 2):
        raise DocumentScanError("Cần đúng 4 điểm để tạo phép biến đổi phối cảnh.")
    if not np.isfinite(pts).all():
        raise DocumentScanError("Tọa độ góc chứa giá trị không hợp lệ.")

    # Dùng convex hull để loại bỏ trường hợp điểm tạo tứ giác lõm hoặc bị trùng.
    hull = cv2.convexHull(pts).reshape(-1, 2)
    if hull.shape != (4, 2):
        raise DocumentScanError("Bốn điểm phát hiện không tạo thành tứ giác lồi.")

    center = hull.mean(axis=0)
    angles = np.arctan2(hull[:, 1] - center[1], hull[:, 0] - center[0])
    ordered = hull[np.argsort(angles)]

    # Đưa điểm có x+y nhỏ nhất về vị trí top-left.
    start = int(np.argmin(ordered.sum(axis=1)))
    ordered = np.roll(ordered, -start, axis=0)

    # Với hệ tọa độ ảnh, thứ tự mong muốn TL, TR, BR, BL có tích có hướng dương.
    # Nếu thứ tự hiện tại là TL, BL, BR, TR thì đảo ba điểm cuối.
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


def _angle_score(points: np.ndarray) -> float:
    """Điểm gần vuông; 1 là tốt nhất."""
    pts = order_points(points)
    scores: list[float] = []
    for index in range(4):
        previous_point = pts[(index - 1) % 4] - pts[index]
        next_point = pts[(index + 1) % 4] - pts[index]
        denominator = np.linalg.norm(previous_point) * np.linalg.norm(next_point)
        if denominator <= 1e-6:
            return 0.0
        cosine = float(np.dot(previous_point, next_point) / denominator)
        scores.append(1.0 - min(1.0, abs(cosine)))
    return float(np.mean(scores))


def _candidate_score(
    points: np.ndarray,
    contour_area: float,
    image_shape: tuple[int, ...],
) -> tuple[float, float]:
    """Tính score và confidence cho một tứ giác ứng viên."""
    image_area = float(image_shape[0] * image_shape[1])
    area_ratio = min(1.0, contour_area / max(image_area, 1.0))
    quad_area = _polygon_area(points)
    if quad_area <= 1.0:
        return 0.0, 0.0

    x, y, width, height = cv2.boundingRect(points.astype(np.float32))
    bounding_area = float(max(1, width * height))
    rectangularity = min(1.0, quad_area / bounding_area)
    angle_quality = _angle_score(points)

    # Ưu tiên vùng lớn, gần hình chữ nhật và có góc gần 90 độ.
    score = 0.55 * area_ratio + 0.25 * rectangularity + 0.20 * angle_quality
    confidence = min(
        1.0,
        0.55 * min(1.0, area_ratio / 0.55)
        + 0.25 * rectangularity
        + 0.20 * angle_quality,
    )
    return float(score), float(confidence)


def _build_edge_maps(image: np.ndarray) -> list[tuple[str, np.ndarray]]:
    """Tạo nhiều bản đồ biên để giảm phụ thuộc vào một bộ ngưỡng duy nhất."""
    if image.ndim == 2:
        gray = image
    else:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)

    gray = cv2.normalize(gray, None, 0, 255, cv2.NORM_MINMAX)
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    maps: list[tuple[str, np.ndarray]] = []

    for lower, upper in ((40, 120), (75, 200), (110, 250)):
        edges = cv2.Canny(blurred, lower, upper)
        edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel, iterations=1)
        maps.append((f"Canny {lower}/{upper}", edges))

    # Bổ sung threshold thích nghi cho ảnh có ánh sáng không đều.
    adaptive = cv2.adaptiveThreshold(
        blurred,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY,
        31,
        7,
    )
    adaptive_edges = cv2.Canny(adaptive, 50, 150)
    adaptive_edges = cv2.morphologyEx(
        adaptive_edges, cv2.MORPH_CLOSE, kernel, iterations=1
    )
    maps.append(("Adaptive threshold", adaptive_edges))
    return maps


def _line_intersection(line_a: np.ndarray, line_b: np.ndarray) -> Optional[np.ndarray]:
    """Tính giao điểm của hai đường thẳng qua hai đoạn thẳng."""
    x1, y1, x2, y2 = map(float, line_a)
    x3, y3, x4, y4 = map(float, line_b)
    denominator = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(denominator) < 1e-8:
        return None
    determinant_a = x1 * y2 - y1 * x2
    determinant_b = x3 * y4 - y3 * x4
    x = (determinant_a * (x3 - x4) - (x1 - x2) * determinant_b) / denominator
    y = (determinant_a * (y3 - y4) - (y1 - y2) * determinant_b) / denominator
    point = np.array([x, y], dtype=np.float32)
    return point if np.isfinite(point).all() else None


def _angle_distance(angle_a: float, angle_b: float) -> float:
    """Khoảng cách nhỏ nhất giữa hai hướng đường thẳng, theo modulo pi."""
    difference = abs(angle_a - angle_b) % math.pi
    return min(difference, math.pi - difference)


def _line_from_points(points: np.ndarray, reference_normal: Optional[np.ndarray] = None) -> Optional[np.ndarray]:
    """Hồi quy một đường thẳng từ nhiều điểm, giúp nắn đoạn cạnh bị gãy nhỏ."""
    if len(points) < 2:
        return None
    try:
        data = np.asarray(points, dtype=np.float32).reshape(-1, 1, 2)
        vx, vy, x0, y0 = cv2.fitLine(
            data, cv2.DIST_L1, 0, 0.01, 0.01
        ).reshape(-1)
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


def _line_intersection_coefficients(
    line_a: np.ndarray, line_b: np.ndarray
) -> Optional[np.ndarray]:
    """Giao điểm hai đường ax + by + c = 0."""
    a1, b1, c1 = map(float, line_a)
    a2, b2, c2 = map(float, line_b)
    denominator = a1 * b2 - a2 * b1
    if abs(denominator) < 1e-8:
        return None
    point = np.array(
        [(b1 * c2 - b2 * c1) / denominator,
         (c1 * a2 - c2 * a1) / denominator],
        dtype=np.float32,
    )
    return point if np.isfinite(point).all() else None


def _contour_interior_angles(
    points: np.ndarray,
    window: Optional[int] = None,
) -> np.ndarray:
    """Tính góc gãy theo hướng lân cận; đường thẳng gần 180 độ.

    Dùng điểm cách nhau vài bước contour thay vì hai điểm kề nhau để các bậc
    pixel, răng cưa và đoạn gãy nhẹ không bị hiểu nhầm là đỉnh.
    """
    pts = np.asarray(points, dtype=np.float32).reshape(-1, 2)
    n = len(pts)
    if window is None:
        window = max(2, min(12, int(round(n * 0.015))))
    window = max(1, min(int(window), max(1, n // 4)))
    angles = np.zeros(n, dtype=np.float32)
    for index in range(n):
        previous = pts[(index - window) % n] - pts[index]
        following = pts[(index + window) % n] - pts[index]
        denominator = np.linalg.norm(previous) * np.linalg.norm(following)
        if denominator <= 1e-6:
            angles[index] = 180.0
            continue
        cosine = np.dot(previous, following) / denominator
        angles[index] = np.degrees(np.arccos(np.clip(cosine, -1.0, 1.0)))
    return angles


def _select_large_turn_indices(
    contour_points: np.ndarray,
    min_angle: float = 60.0,
    max_angle: float = 120.0,
) -> Optional[list[int]]:
    """Giữ những điểm tạo góc gãy thật, bỏ các gãy nhỏ dọc theo cạnh."""
    points = np.asarray(contour_points, dtype=np.float32).reshape(-1, 2)
    if len(points) < 8:
        return None
    angles = _contour_interior_angles(points)
    candidates = [
        index
        for index, angle in enumerate(angles)
        if min_angle <= float(angle) <= max_angle
    ]
    if len(candidates) < 4:
        return None

    # Chỉ giữ tối đa 20 ứng viên gần 90 độ để tránh tổ hợp quá lớn.
    candidates = sorted(
        candidates,
        key=lambda index: abs(float(angles[index]) - 90.0),
    )[:20]
    n = len(points)
    min_gap = max(3, int(round(n * 0.025)))
    best: Optional[tuple[float, list[int]]] = None

    for combo in combinations(candidates, 4):
        selected = sorted(combo)
        gaps = [
            selected[(i + 1) % 4] - selected[i]
            if i < 3
            else selected[0] + n - selected[3]
            for i in range(4)
        ]
        if min(gaps) < min_gap:
            continue
        gap_balance = min(gaps) / max(gaps)
        angle_quality = float(
            np.mean([
                max(0.0, 1.0 - abs(float(angles[index]) - 90.0) / 30.0)
                for index in selected
            ])
        )
        # Ưu tiên bốn đỉnh phân bố quanh contour, nhưng không bắt buộc hình chữ nhật.
        score = 0.60 * angle_quality + 0.40 * gap_balance
        if best is None or score > best[0]:
            best = (score, selected)
    return None if best is None else best[1]


def _cyclic_contour_segment(
    points: np.ndarray,
    start: int,
    end: int,
    trim: int = 0,
) -> np.ndarray:
    """Lấy đoạn contour từ start tới end theo chiều tiến, có thể cắt vùng gần góc."""
    n = len(points)
    indices = [(start + offset) % n for offset in range((end - start) % n + 1)]
    if len(indices) > 2 * trim + 2:
        indices = indices[trim:len(indices) - trim]
    return np.asarray(points[indices], dtype=np.float32)


def _refine_contour_corners(
    contour: np.ndarray,
) -> Optional[tuple[np.ndarray, float, float]]:
    """Giữ đỉnh có góc gãy lớn, nắn các cạnh và lấy giao điểm cạnh-kề."""
    points = np.asarray(contour, dtype=np.float32).reshape(-1, 2)
    indices = _select_large_turn_indices(points)
    if indices is None:
        return None

    lines: list[np.ndarray] = []
    supports: list[float] = []
    for position, start in enumerate(indices):
        end = indices[(position + 1) % 4]
        raw_segment = _cyclic_contour_segment(points, start, end)
        trim = min(6, max(1, len(raw_segment) // 10))
        segment = _cyclic_contour_segment(points, start, end, trim=trim)
        line = _line_from_points(segment)
        if line is None:
            return None
        lines.append(line)
        supports.append(float(np.linalg.norm(segment[-1] - segment[0])))

    intersections: list[Optional[np.ndarray]] = []
    for index in range(4):
        intersections.append(
            _line_intersection_coefficients(lines[(index - 1) % 4], lines[index])
        )
    if any(point is None for point in intersections):
        return None

    try:
        refined = order_points(np.asarray(intersections, dtype=np.float32))
        area = _polygon_area(refined)
        support = float(sum(supports))
        score, confidence = _line_quad_score(refined, area, contour.shape, support)
    except (DocumentScanError, cv2.error, ValueError, FloatingPointError):
        # Đây chỉ là một ứng viên lỗi; không được làm dừng toàn bộ pipeline.
        return None
    if score <= 0:
        return None
    return refined, score, confidence


def _line_quad_score(
    points: np.ndarray,
    area: float,
    image_shape: tuple[int, ...],
    support: float,
) -> tuple[float, float]:
    """Đánh giá tứ giác từ cạnh, không ép các góc phải đúng 90 độ."""
    height, width = image_shape[:2]
    image_area = float(height * width)
    area_ratio = min(1.0, area / max(image_area, 1.0))
    ordered = order_points(points)
    edges = [ordered[(i + 1) % 4] - ordered[i] for i in range(4)]
    lengths = [float(np.linalg.norm(edge)) for edge in edges]
    if min(lengths) < 2:
        return 0.0, 0.0

    opposite_quality = []
    for first, second in ((edges[0], edges[2]), (edges[1], edges[3])):
        angle_a = float(np.arctan2(first[1], first[0]) % np.pi)
        angle_b = float(np.arctan2(second[1], second[0]) % np.pi)
        difference = _angle_distance(angle_a, angle_b)
        opposite_quality.append(max(0.0, 1.0 - difference / np.deg2rad(12)))

    adjacent_angles = []
    for i in range(4):
        first = -edges[(i - 1) % 4]
        second = edges[i]
        cosine = float(
            np.dot(first, second)
            / max(np.linalg.norm(first) * np.linalg.norm(second), 1e-8)
        )
        adjacent_angles.append(np.arccos(np.clip(cosine, -1.0, 1.0)))
    # Không yêu cầu 90 độ; chỉ loại các góc quá nhọn do giao sai đường.
    turn_quality = float(
        np.mean([
            1.0 if np.deg2rad(20) <= angle <= np.deg2rad(160) else 0.0
            for angle in adjacent_angles
        ])
    )
    length_quality = min(1.0, min(lengths) / max(max(lengths) * 0.20, 1.0))
    support_quality = min(1.0, support / max(min(width, height) * 1.5, 1.0))
    score = (
        0.40 * area_ratio
        + 0.25 * float(np.mean(opposite_quality))
        + 0.15 * turn_quality
        + 0.20 * max(length_quality, support_quality)
    )
    confidence = min(
        1.0,
        0.50 * min(1.0, area_ratio / 0.55)
        + 0.25 * float(np.mean(opposite_quality))
        + 0.15 * turn_quality
        + 0.10 * support_quality,
    )
    return float(score), float(confidence)


def _fit_boundary_candidates(
    records: list[tuple[np.ndarray, float, float, float, float, float]],
    min_side: float,
) -> list[tuple[np.ndarray, float]]:
    """Tách hai biên song song từ các đoạn cùng phương.

    Các đoạn gần cùng offset được gom lại rồi fitLine; đoạn gãy hoặc đoạn ngắn
    lệch hướng không tham gia mô hình của cạnh.
    """
    if len(records) < 2:
        return []
    records = sorted(records, key=lambda row: row[2], reverse=True)[:40]
    tolerance = max(6.0, min_side * 0.035)
    candidates: list[tuple[float, np.ndarray, float]] = []

    for index, seed_a in enumerate(records):
        for seed_b in records[index + 1:]:
            offset_gap = abs(seed_a[3] - seed_b[3])
            if offset_gap < min_side * 0.10:
                continue
            group_a = [row for row in records if abs(row[3] - seed_a[3]) <= tolerance]
            group_b = [row for row in records if abs(row[3] - seed_b[3]) <= tolerance]
            points_a = np.concatenate(
                [row[0].reshape(2, 2) for row in group_a], axis=0
            )
            points_b = np.concatenate(
                [row[0].reshape(2, 2) for row in group_b], axis=0
            )
            normal = np.array([seed_a[4], seed_a[5]], dtype=np.float64)
            line_a = _line_from_points(points_a, normal)
            line_b = _line_from_points(points_b, normal)
            if line_a is None or line_b is None:
                continue
            support = float(sum(row[2] for row in group_a + group_b))
            quality = offset_gap * (1.0 + math.log1p(support))
            candidates.append((quality, line_a, support))
            candidates.append((quality, line_b, support))

    # Không trả các đường trùng nhau; ưu tiên mô hình có nhiều đoạn hỗ trợ.
    candidates.sort(key=lambda row: row[0], reverse=True)
    unique: list[tuple[np.ndarray, float]] = []
    for _, line, support in candidates:
        if any(abs(float(np.dot(line[:2], other[:2])) - 1.0) < 0.01
               and abs(line[2] - other[2]) < tolerance for other, _ in unique):
            continue
        unique.append((line, support))
        if len(unique) >= 8:
            break
    return unique


def _find_quad_from_lines(image: np.ndarray) -> Optional[tuple[np.ndarray, float, str]]:
    """Ưu tiên mô hình cạnh: gom đoạn, nắn lại bằng hồi quy rồi lấy giao điểm."""
    height, width = image.shape[:2]
    min_side = float(min(height, width))
    min_line_length = max(35, int(min_side * 0.08))
    max_line_gap = max(10, int(min_side * 0.045))
    best: Optional[tuple[float, float, np.ndarray, str]] = None

    for method, edges in _build_edge_maps(image):
        raw_lines = cv2.HoughLinesP(
            edges,
            rho=1,
            theta=np.pi / 180,
            threshold=max(30, int(min_side * 0.07)),
            minLineLength=min_line_length,
            maxLineGap=max_line_gap,
        )
        if raw_lines is None:
            continue

        records: list[tuple[np.ndarray, float, float, float, float, float]] = []
        for item in np.asarray(raw_lines).reshape(-1, 4):
            x1, y1, x2, y2 = map(float, item)
            length = float(np.hypot(x2 - x1, y2 - y1))
            if length < min_line_length:
                continue
            angle = float(np.arctan2(y2 - y1, x2 - x1) % np.pi)
            normal = np.array([-np.sin(angle), np.cos(angle)], dtype=np.float64)
            midpoint = np.array([(x1 + x2) / 2.0, (y1 + y2) / 2.0])
            offset = float(np.dot(midpoint, normal))
            records.append((item.astype(np.float32), angle, length, offset,
                            float(normal[0]), float(normal[1])))
        records.sort(key=lambda row: row[2], reverse=True)
        records = records[:100]
        if len(records) < 4:
            continue

        for base in records[:24]:
            base_angle = base[1]
            group_a = [
                row for row in records
                if _angle_distance(row[1], base_angle) <= np.deg2rad(10)
            ]
            if len(group_a) < 2:
                continue

            companion_refs = sorted(
                records,
                key=lambda row: row[2],
                reverse=True,
            )
            for companion in companion_refs[:24]:
                angle_gap = _angle_distance(base_angle, companion[1])
                if not np.deg2rad(25) <= angle_gap <= np.deg2rad(155):
                    continue
                group_b = [
                    row for row in records
                    if _angle_distance(row[1], companion[1]) <= np.deg2rad(10)
                ]
                if len(group_b) < 2:
                    continue

                boundaries_a = _fit_boundary_candidates(group_a, min_side)
                boundaries_b = _fit_boundary_candidates(group_b, min_side)
                if len(boundaries_a) < 2 or len(boundaries_b) < 2:
                    continue

                for line_a0, support_a in boundaries_a:
                    for line_a1, support_a2 in boundaries_a:
                        if line_a0 is line_a1:
                            continue
                        for line_b0, support_b in boundaries_b:
                            for line_b1, support_b2 in boundaries_b:
                                if line_b0 is line_b1:
                                    continue
                                intersections = [
                                    _line_intersection_coefficients(line_a0, line_b0),
                                    _line_intersection_coefficients(line_a1, line_b0),
                                    _line_intersection_coefficients(line_a1, line_b1),
                                    _line_intersection_coefficients(line_a0, line_b1),
                                ]
                                if any(point is None for point in intersections):
                                    continue
                                points = np.array(intersections, dtype=np.float32)
                                margin_x, margin_y = width * 1.5, height * 1.5
                                if (
                                    np.any(points[:, 0] < -margin_x)
                                    or np.any(points[:, 0] > width + margin_x)
                                    or np.any(points[:, 1] < -margin_y)
                                    or np.any(points[:, 1] > height + margin_y)
                                ):
                                    continue
                                try:
                                    ordered = order_points(points)
                                    area = _polygon_area(ordered)
                                    support = support_a + support_a2 + support_b + support_b2
                                    score, confidence = _line_quad_score(
                                        ordered, area, image.shape, support
                                    )
                                except (DocumentScanError, cv2.error):
                                    continue
                                if area < width * height * 0.025 or score <= 0:
                                    continue
                                candidate = (
                                    score,
                                    confidence,
                                    ordered,
                                    f"{method} + HoughLinesP + line fit",
                                )
                                if best is None or candidate[0] > best[0]:
                                    best = candidate
                # Đã thử hướng companion dài nhất phù hợp.
                break

    if best is None:
        return None
    _, confidence, points, method = best
    return points, confidence, method


def find_document_quad(
    image: np.ndarray,
    min_area_ratio: float = 0.025,
) -> tuple[np.ndarray, float, str]:
    """Tìm tứ giác tài liệu tốt nhất trong ảnh.

    Trả về `(points, confidence, method)`. Ném `DocumentScanError` nếu không tìm thấy.
    """
    _ensure_image(image)
    detection_image, _ = _resize_for_detection(image)

    # Luồng tự động dùng contour bốn đỉnh một cách bảo thủ. Việc chọn điểm
    # chính xác do người dùng thực hiện ở manual mode, không để heuristic mới
    # tự suy diễn một tứ giác lớn sai như trường hợp vật thể nền phức tạp.
    image_area = float(detection_image.shape[0] * detection_image.shape[1])
    best: Optional[tuple[float, float, np.ndarray, str]] = None

    def to_original(points: np.ndarray) -> np.ndarray:
        scale = _resize_for_detection(image)[1]
        if scale != 1.0:
            points = points / scale
        return points.astype(np.float32)

    for method, edges in _build_edge_maps(detection_image):
        contours, _ = cv2.findContours(
            edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE
        )
        contours = sorted(contours, key=cv2.contourArea, reverse=True)[:80]

        for contour in contours:
            contour_area = float(cv2.contourArea(contour))
            if contour_area < image_area * min_area_ratio:
                continue

            perimeter = cv2.arcLength(contour, True)
            if perimeter <= 1.0:
                continue

            for epsilon_ratio in (0.015, 0.02, 0.03, 0.04):
                approx = cv2.approxPolyDP(
                    contour, epsilon_ratio * perimeter, True
                ).reshape(-1, 2)
                if len(approx) != 4 or not cv2.isContourConvex(approx):
                    continue

                try:
                    points = order_points(approx)
                    score, confidence = _candidate_score(
                        points, contour_area, detection_image.shape
                    )
                except (DocumentScanError, cv2.error):
                    continue

                if score <= 0:
                    continue
                candidate = (score, confidence, points, method)
                if best is None or candidate[0] > best[0]:
                    best = candidate
                # Epsilon nhỏ nhất đã cho 4 điểm; không cần thử thêm epsilon.
                break

    # Fast path: tài liệu chữ nhật rõ cạnh được xử lý ngay bằng contour.
    if best is not None and best[1] >= 0.72:
        _, confidence, points, method = best
        return to_original(points), confidence, f"FAST: {method}"

    # Deep path chỉ bật khi contour không có hoặc confidence thấp, phù hợp với
    # góc mất/bo tròn, cạnh cong/gãy hoặc biên ảnh khó tách.
    deep_best: Optional[tuple[float, float, np.ndarray, str]] = None
    for method, edges in _build_edge_maps(detection_image):
        contours, _ = cv2.findContours(
            edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE
        )
        contours = sorted(contours, key=cv2.contourArea, reverse=True)[:80]
        for contour in contours:
            if cv2.contourArea(contour) < image_area * min_area_ratio:
                continue
            try:
                refined = _refine_contour_corners(contour)
            except (DocumentScanError, cv2.error, ValueError, FloatingPointError):
                refined = None
            if refined is None:
                continue
            points, score, confidence = refined
            candidate = (
                score,
                confidence,
                points,
                f"DEEP: {method} + corner turns + edge intersection",
            )
            if deep_best is None or candidate[0] > deep_best[0]:
                deep_best = candidate

    if deep_best is not None and deep_best[1] >= 0.35:
        _, confidence, points, method = deep_best
        return to_original(points), confidence, method

    # Hough line là deep fallback cho góc bo tròn hoặc contour không đủ đỉnh.
    line_result = _find_quad_from_lines(detection_image)
    if line_result is not None and line_result[1] >= 0.35:
        line_points, confidence, method = line_result
        return to_original(line_points), confidence, f"DEEP: {method}"

    # Không suy diễn thêm nếu deep path không đủ tin cậy; trả ứng viên fast yếu
    # để người dùng có thể xem và chuyển sang manual mode.
    if best is not None:
        _, confidence, points, method = best
        return to_original(points), confidence, f"FAST-LOW-CONFIDENCE: {method}"

    raise DocumentScanError(
        "Không tìm thấy tài liệu đủ tin cậy. Hãy dùng chế độ chọn 4 điểm thủ công."
    )


def _safe_output_size(width: float, height: float, max_dimension: int = 4000) -> tuple[int, int]:
    """Tạo kích thước output hợp lệ và giới hạn bộ nhớ."""
    output_width = max(2, int(round(width)))
    output_height = max(2, int(round(height)))
    largest = max(output_width, output_height)
    if largest > max_dimension:
        scale = max_dimension / float(largest)
        output_width = max(2, int(round(output_width * scale)))
        output_height = max(2, int(round(output_height * scale)))
    return output_width, output_height


def expand_quad(points: np.ndarray | list[list[float]], margin_percent: float) -> np.ndarray:
    """Mở rộng tứ giác quanh tâm để lấy thêm vùng lân cận trong auto mode."""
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
    max_output_dimension: int = 4000,
    target_size: Optional[tuple[int, int]] = None,
) -> np.ndarray:
    """Cắt tứ giác và hiệu chỉnh phối cảnh theo template đã chọn."""
    _ensure_image(image)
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
        if template_name not in TEMPLATE_RATIOS:
            raise DocumentScanError(f"Template không được hỗ trợ: {template_name}")

        portrait_ratio = TEMPLATE_RATIOS[template_name]
        landscape = source_width >= source_height
        target_ratio = (1.0 / portrait_ratio) if landscape else portrait_ratio

        if landscape:
            target_width = max(source_width, source_height * target_ratio)
            target_height = target_width / target_ratio
        else:
            target_height = max(source_height, source_width / target_ratio)
            target_width = target_height * target_ratio
        target_width, target_height = _safe_output_size(
            target_width, target_height, max_output_dimension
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
        result = cv2.warpPerspective(
            image,
            matrix,
            (target_width, target_height),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )
    except cv2.error as exc:
        raise DocumentScanError(f"Không thể hiệu chỉnh phối cảnh: {exc}") from exc

    if result is None or result.size == 0:
        raise DocumentScanError("Kết quả crop rỗng.")
    return result


def scan_image(
    image: np.ndarray,
    template_name: str = "A4",
    context_margin_percent: float = 0.0,
    target_size: Optional[tuple[int, int]] = None,
) -> DetectionResult:
    """Phát hiện tài liệu và trả về ảnh kết quả cùng thông tin chẩn đoán."""
    _ensure_image(image)
    points, confidence, method = find_document_quad(image)
    points = expand_quad(points, context_margin_percent)
    result = crop_and_warp(
        image,
        points,
        template_name=template_name,
        target_size=target_size,
    )

    # Score được tính lại trên ảnh gốc để phục vụ hiển thị/logging.
    score, _ = _candidate_score(
        points, _polygon_area(points), image.shape
    )
    return DetectionResult(
        image=result,
        points=points,
        confidence=confidence,
        score=score,
        method=method,
        template_name=template_name,
    )


def draw_detection_overlay(image: np.ndarray, points: np.ndarray) -> np.ndarray:
    """Vẽ tứ giác phát hiện trên bản sao ảnh gốc."""
    _ensure_image(image)
    overlay = image.copy()
    ordered = order_points(points).astype(np.int32)
    cv2.polylines(overlay, [ordered.reshape((-1, 1, 2))], True, (0, 220, 0), 5)
    labels = ("TL", "TR", "BR", "BL")
    for label, (x, y) in zip(labels, ordered):
        cv2.circle(overlay, (int(x), int(y)), 10, (0, 0, 255), -1)
        cv2.putText(
            overlay,
            label,
            (int(x) + 12, int(y) - 12),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.8,
            (0, 0, 255),
            2,
            cv2.LINE_AA,
        )
    return overlay


def read_image(path: str | Path) -> np.ndarray:
    """Đọc ảnh Unicode trên Windows/Linux bằng imdecode."""
    image_path = Path(path)
    if not image_path.is_file():
        raise DocumentScanError(f"Không tìm thấy file ảnh: {image_path}")
    if image_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise DocumentScanError("Định dạng ảnh chưa được hỗ trợ.")

    try:
        data = np.fromfile(str(image_path), dtype=np.uint8)
        image = cv2.imdecode(data, cv2.IMREAD_COLOR)
    except (OSError, cv2.error) as exc:
        raise DocumentScanError(f"Không thể đọc ảnh: {exc}") from exc
    _ensure_image(image)
    return image


def write_image(path: str | Path, image: np.ndarray) -> None:
    """Ghi ảnh và kiểm tra kết quả."""
    _ensure_image(image)
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    extension = output_path.suffix.lower() or ".jpg"
    if extension not in SUPPORTED_EXTENSIONS:
        raise DocumentScanError("Định dạng file đầu ra chưa được hỗ trợ.")

    success, encoded = cv2.imencode(extension, image)
    if not success:
        raise DocumentScanError(f"OpenCV không mã hóa được ảnh {extension}.")
    try:
        encoded.tofile(str(output_path))
    except OSError as exc:
        raise DocumentScanError(f"Không thể lưu ảnh: {exc}") from exc
    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise DocumentScanError("File đầu ra không được tạo hoặc có kích thước bằng 0.")


class DocumentScannerApp(tk.Tk):
    """Giao diện desktop cho document scanner."""

    def __init__(self, initial_input: Optional[str] = None) -> None:
        super().__init__()
        self.title("Document Scanner - Crop Target")
        self.geometry("1280x820")
        self.minsize(980, 650)

        self.input_path = tk.StringVar(value=initial_input or "")
        self.template_var = tk.StringVar(value="A4")
        self.status_var = tk.StringVar(value="Chọn ảnh để bắt đầu.")
        self.info_var = tk.StringVar(value="Chưa có kết quả.")
        self.coordinate_var = tk.StringVar(value="Tọa độ: —")
        self.zoom_var = tk.StringVar(value="Zoom: 100%")
        self.context_margin_var = tk.StringVar(value="0")
        self.target_width_var = tk.StringVar(value="")
        self.target_height_var = tk.StringVar(value="")

        self.original_image: Optional[np.ndarray] = None
        self.preview_original: Optional[np.ndarray] = None
        self.result_image: Optional[np.ndarray] = None
        self.auto_reference_points: Optional[np.ndarray] = None
        self._original_photo: Optional[ImageTk.PhotoImage] = None
        self._result_photo: Optional[ImageTk.PhotoImage] = None

        # Trạng thái manual mode. Tọa độ được lưu theo pixel ảnh gốc, không phải
        # tọa độ canvas; vì vậy điểm có thể nằm ngoài vùng ảnh nhìn thấy.
        self.manual_mode = False
        self.manual_points: Optional[np.ndarray] = None
        self.manual_drag_index: Optional[int] = None
        self._display_scale = 1.0
        self._base_display_scale = 1.0
        self._display_origin = (0.0, 0.0)
        self._display_size = (0, 0)
        self._zoom = 1.0
        self._pan_offset = [0.0, 0.0]
        self._pan_start: Optional[tuple[float, float, float, float]] = None
        self._space_down = False
        self._manual_markers: list[int] = []
        self._manual_lines: list[int] = []
        self._reference_markers: list[int] = []
        self._reference_lines: list[int] = []

        self._build_ui()
        if initial_input:
            self.after(150, self._load_initial_input)

    def _build_ui(self) -> None:
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)

        controls = ttk.Frame(self, padding=14)
        controls.grid(row=0, column=0, sticky="ns")
        controls.columnconfigure(0, weight=1)

        ttk.Label(
            controls,
            text="CROP TARGET",
            font=("TkDefaultFont", 16, "bold"),
        ).grid(row=0, column=0, sticky="w", pady=(0, 18))

        ttk.Label(controls, text="Ảnh đầu vào").grid(row=1, column=0, sticky="w")
        ttk.Button(
            controls, text="Chọn ảnh...", command=self.choose_input
        ).grid(row=2, column=0, sticky="ew", pady=(4, 12))

        path_entry = ttk.Entry(controls, textvariable=self.input_path, width=30)
        path_entry.grid(row=3, column=0, sticky="ew", pady=(0, 18))

        ttk.Label(controls, text="Template đầu ra").grid(row=4, column=0, sticky="w")
        template_combo = ttk.Combobox(
            controls,
            textvariable=self.template_var,
            values=("Original ratio", *TEMPLATE_RATIOS.keys()),
            state="readonly",
            width=27,
        )
        template_combo.grid(row=5, column=0, sticky="ew", pady=(4, 10))

        ttk.Label(controls, text="Vùng lân cận auto (%)").grid(
            row=6, column=0, sticky="w"
        )
        ttk.Entry(controls, textvariable=self.context_margin_var).grid(
            row=7, column=0, sticky="ew", pady=(4, 10)
        )

        ttk.Label(controls, text="Kích thước mục tiêu (px, tùy chọn)").grid(
            row=8, column=0, sticky="w"
        )
        target_frame = ttk.Frame(controls)
        target_frame.grid(row=9, column=0, sticky="ew", pady=(4, 12))
        target_frame.columnconfigure(0, weight=1)
        target_frame.columnconfigure(1, weight=1)
        ttk.Entry(target_frame, textvariable=self.target_width_var).grid(
            row=0, column=0, sticky="ew", padx=(0, 3)
        )
        ttk.Entry(target_frame, textvariable=self.target_height_var).grid(
            row=0, column=1, sticky="ew", padx=(3, 0)
        )

        self.scan_button = ttk.Button(
            controls,
            text="Phát hiện và Preview",
            command=self.scan_current_image,
        )
        self.scan_button.grid(row=10, column=0, sticky="ew", pady=(0, 8))

        self.manual_button = ttk.Button(
            controls,
            text="Chọn 4 điểm thủ công",
            command=self.start_manual_mode,
        )
        self.manual_button.grid(row=11, column=0, sticky="ew", pady=(0, 8))

        self.apply_manual_button = ttk.Button(
            controls,
            text="Áp dụng 4 điểm đã chọn",
            command=self.apply_manual_points,
            state="disabled",
        )
        self.apply_manual_button.grid(row=12, column=0, sticky="ew", pady=(0, 8))

        self.save_button = ttk.Button(
            controls,
            text="Lưu kết quả...",
            command=self.save_result,
            state="disabled",
        )
        self.save_button.grid(row=13, column=0, sticky="ew", pady=(0, 8))

        self.batch_button = ttk.Button(
            controls,
            text="Xử lý hàng loạt...",
            command=self.process_batch,
        )
        self.batch_button.grid(row=14, column=0, sticky="ew", pady=(0, 8))

        ttk.Button(
            controls, text="Xóa / Làm lại", command=self.reset
        ).grid(row=15, column=0, sticky="ew", pady=(0, 18))

        ttk.Separator(controls).grid(row=16, column=0, sticky="ew", pady=8)
        ttk.Label(controls, textvariable=self.status_var, wraplength=250).grid(
            row=17, column=0, sticky="w", pady=(8, 8)
        )
        ttk.Label(
            controls,
            textvariable=self.info_var,
            wraplength=250,
            justify="left",
        ).grid(row=18, column=0, sticky="nw")
        ttk.Label(
            controls,
            textvariable=self.coordinate_var,
            wraplength=250,
            justify="left",
        ).grid(row=19, column=0, sticky="nw", pady=(12, 0))

        zoom_frame = ttk.Frame(controls)
        zoom_frame.grid(row=20, column=0, sticky="ew", pady=(12, 0))
        zoom_frame.columnconfigure(0, weight=1)
        zoom_frame.columnconfigure(1, weight=1)
        zoom_frame.columnconfigure(2, weight=1)
        ttk.Button(zoom_frame, text="−", width=4, command=self.zoom_out).grid(
            row=0, column=0, sticky="ew", padx=(0, 3)
        )
        ttk.Button(zoom_frame, textvariable=self.zoom_var, command=self.reset_zoom).grid(
            row=0, column=1, sticky="ew", padx=3
        )
        ttk.Button(zoom_frame, text="+", width=4, command=self.zoom_in).grid(
            row=0, column=2, sticky="ew", padx=(3, 0)
        )
        ttk.Label(
            controls,
            text="Zoom: lăn con lăn tại tâm cần phóng đại.\n"
                 "Pan: giữ Space + kéo chuột.",
            wraplength=250,
            justify="left",
        ).grid(row=21, column=0, sticky="nw", pady=(5, 0))

        preview = ttk.Frame(self, padding=(0, 14, 14, 14))
        preview.grid(row=0, column=1, sticky="nsew")
        preview.columnconfigure(0, weight=1)
        preview.columnconfigure(1, weight=1)
        preview.rowconfigure(1, weight=1)

        ttk.Label(preview, text="Ảnh gốc / chọn 4 điểm", anchor="center").grid(
            row=0, column=0, sticky="ew", padx=(0, 7), pady=(0, 6)
        )
        ttk.Label(preview, text="Kết quả preview", anchor="center").grid(
            row=0, column=1, sticky="ew", padx=(7, 0), pady=(0, 6)
        )

        self.original_canvas = tk.Canvas(
            preview,
            bg="#202124",
            highlightthickness=0,
            cursor="arrow",
        )
        self.original_canvas.grid(row=1, column=0, sticky="nsew", padx=(0, 7))
        self.original_canvas.bind("<Button-1>", self._on_canvas_press)
        self.original_canvas.bind("<B1-Motion>", self._on_canvas_drag)
        self.original_canvas.bind("<ButtonRelease-1>", self._on_canvas_release)
        self.original_canvas.bind("<Motion>", self._on_canvas_motion)
        self.original_canvas.bind("<MouseWheel>", self._on_mouse_wheel)
        self.original_canvas.bind("<Button-4>", self._on_mouse_wheel)
        self.original_canvas.bind("<Button-5>", self._on_mouse_wheel)
        self.original_canvas.bind("<KeyPress-space>", self._on_space_press)
        self.original_canvas.bind("<KeyRelease-space>", self._on_space_release)
        self.original_canvas.bind("<Button-2>", self._on_pan_start)
        self.original_canvas.bind("<B2-Motion>", self._on_pan_drag)
        self.original_canvas.bind("<ButtonRelease-2>", self._on_pan_release)
        self.original_canvas.bind("<Configure>", self._refresh_previews)

        self.result_panel = tk.Label(
            preview,
            text="Kết quả sẽ hiển thị ở đây",
            bg="#202124",
            fg="white",
            anchor="center",
        )
        self.result_panel.grid(row=1, column=1, sticky="nsew", padx=(7, 0))

        preview.bind("<Configure>", self._refresh_previews)

    def _load_initial_input(self) -> None:
        if self.input_path.get():
            self.load_input(self.input_path.get())

    def choose_input(self) -> None:
        path = filedialog.askopenfilename(
            title="Chọn ảnh tài liệu",
            filetypes=[
                ("Image files", "*.jpg *.jpeg *.png *.bmp *.tif *.tiff *.webp"),
                ("All files", "*.*"),
            ],
        )
        if path:
            self.load_input(path)

    def start_manual_mode(self) -> None:
        """Bật chế độ chọn bốn điểm thủ công trên canvas."""
        if self.original_image is None:
            if self.input_path.get():
                self.load_input(self.input_path.get())
            if self.original_image is None:
                messagebox.showwarning(
                    "Chưa có ảnh", "Hãy chọn ảnh đầu vào trước.", parent=self
                )
                return

        self.manual_mode = True
        self.manual_points = np.empty((0, 2), dtype=np.float32)
        self.manual_drag_index = None
        self._zoom = 1.0
        self._pan_offset = [0.0, 0.0]
        self.zoom_var.set("Zoom: 100%")
        self.preview_original = self.original_image.copy()
        self.result_image = None
        self.save_button.configure(state="disabled")
        self.apply_manual_button.configure(state="disabled")
        self.original_canvas.configure(cursor="crosshair")
        self.status_var.set(
            "Manual mode: click lần lượt TL, TR, BR, BL. "
            "Có thể click/kéo trên vùng nền tối ngoài ảnh."
        )
        self.info_var.set(
            "Chọn 4 điểm theo thứ tự:\n"
            "1. TL (trái-trên)\n"
            "2. TR (phải-trên)\n"
            "3. BR (phải-dưới)\n"
            "4. BL (trái-dưới)\n\n"
            "Điểm ngoài ảnh là ước lượng; nội dung bị thiếu không thể phục hồi.\n\n"
            "Vàng = điểm tự động tham khảo; đỏ = điểm bạn chọn."
        )
        self._refresh_previews()

    def _canvas_to_image_point(self, canvas_x: float, canvas_y: float) -> np.ndarray:
        """Đổi tọa độ canvas sang pixel ảnh gốc; cho phép âm/vượt biên."""
        if self.original_image is None or self._display_scale <= 0:
            raise DocumentScanError("Chưa có ảnh để quy đổi tọa độ.")
        origin_x, origin_y = self._display_origin
        return np.array(
            [
                (canvas_x - origin_x) / self._display_scale,
                (canvas_y - origin_y) / self._display_scale,
            ],
            dtype=np.float32,
        )

    def _image_to_canvas_point(self, point: np.ndarray) -> tuple[float, float]:
        origin_x, origin_y = self._display_origin
        return (
            float(origin_x + point[0] * self._display_scale),
            float(origin_y + point[1] * self._display_scale),
        )

    def _nearest_manual_point(self, canvas_x: float, canvas_y: float) -> Optional[int]:
        if self.manual_points is None or len(self.manual_points) == 0:
            return None
        distances = []
        for point in self.manual_points:
            point_x, point_y = self._image_to_canvas_point(point)
            distances.append((point_x - canvas_x) ** 2 + (point_y - canvas_y) ** 2)
        index = int(np.argmin(distances))
        return index if distances[index] <= 22.0**2 else None

    def _set_zoom_at(self, canvas_x: float, canvas_y: float, factor: float) -> None:
        """Đổi zoom quanh đúng vị trí con trỏ, không làm trôi tâm đang chọn."""
        if self.original_image is None or self._display_scale <= 0:
            return
        image_point = self._canvas_to_image_point(canvas_x, canvas_y)
        self._zoom = float(np.clip(self._zoom * factor, 0.25, 8.0))
        self.zoom_var.set(f"Zoom: {self._zoom * 100:.0f}%")

        canvas_width = max(240, self.original_canvas.winfo_width())
        canvas_height = max(240, self.original_canvas.winfo_height())
        image_height, image_width = self.original_image.shape[:2]
        new_scale = self._base_display_scale * self._zoom
        centered_x = (canvas_width - image_width * new_scale) / 2.0
        centered_y = (canvas_height - image_height * new_scale) / 2.0
        self._pan_offset = [
            float(canvas_x - image_point[0] * new_scale - centered_x),
            float(canvas_y - image_point[1] * new_scale - centered_y),
        ]
        self._refresh_previews()

    def zoom_in(self) -> None:
        self._set_zoom_at(
            self.original_canvas.winfo_width() / 2.0,
            self.original_canvas.winfo_height() / 2.0,
            1.25,
        )

    def zoom_out(self) -> None:
        self._set_zoom_at(
            self.original_canvas.winfo_width() / 2.0,
            self.original_canvas.winfo_height() / 2.0,
            0.8,
        )

    def reset_zoom(self) -> None:
        self._zoom = 1.0
        self._pan_offset = [0.0, 0.0]
        self.zoom_var.set("Zoom: 100%")
        self._refresh_previews()

    def _on_mouse_wheel(self, event: tk.Event) -> str:
        if self.original_image is None:
            return "break"
        if getattr(event, "num", None) == 4 or getattr(event, "delta", 0) > 0:
            factor = 1.20
        else:
            factor = 1.0 / 1.20
        self._set_zoom_at(event.x, event.y, factor)
        return "break"

    def _on_space_press(self, _event: tk.Event) -> str:
        self._space_down = True
        self.original_canvas.configure(cursor="fleur")
        return "break"

    def _on_space_release(self, _event: tk.Event) -> str:
        self._space_down = False
        self._pan_start = None
        self.original_canvas.configure(cursor="crosshair" if self.manual_mode else "arrow")
        return "break"

    def _on_pan_start(self, event: tk.Event) -> str:
        self._pan_start = (
            float(event.x),
            float(event.y),
            self._pan_offset[0],
            self._pan_offset[1],
        )
        self.original_canvas.configure(cursor="fleur")
        return "break"

    def _on_pan_drag(self, event: tk.Event) -> str:
        if self._pan_start is None:
            return "break"
        start_x, start_y, offset_x, offset_y = self._pan_start
        self._pan_offset = [
            offset_x + float(event.x) - start_x,
            offset_y + float(event.y) - start_y,
        ]
        self._refresh_previews()
        return "break"

    def _on_pan_release(self, _event: tk.Event) -> str:
        self._pan_start = None
        self.original_canvas.configure(cursor="crosshair" if self.manual_mode else "arrow")
        return "break"

    def _on_canvas_motion(self, event: tk.Event) -> None:
        if not self.manual_mode or self.original_image is None:
            self.coordinate_var.set("Tọa độ: —")
            return
        try:
            point = self._canvas_to_image_point(event.x, event.y)
            inside = (
                0 <= point[0] < self.original_image.shape[1]
                and 0 <= point[1] < self.original_image.shape[0]
            )
            location = "trong ảnh" if inside else "ngoài ảnh (ước lượng)"
            self.coordinate_var.set(
                f"Tọa độ ảnh: ({point[0]:.1f}, {point[1]:.1f})\n{location}"
            )
        except DocumentScanError:
            self.coordinate_var.set("Tọa độ: —")

    def _on_canvas_press(self, event: tk.Event) -> None:
        if self.original_image is None:
            return
        self.original_canvas.focus_set()
        if self._space_down:
            self._pan_start = (
                float(event.x),
                float(event.y),
                self._pan_offset[0],
                self._pan_offset[1],
            )
            self.original_canvas.configure(cursor="fleur")
            return
        if not self.manual_mode:
            return

        nearest = self._nearest_manual_point(event.x, event.y)
        if nearest is not None:
            self.manual_drag_index = nearest
            return

        if self.manual_points is None:
            self.manual_points = np.empty((0, 2), dtype=np.float32)
        if len(self.manual_points) >= 4:
            self.status_var.set(
                "Đã đủ 4 điểm. Hãy kéo marker để chỉnh hoặc bấm lại nút manual mode."
            )
            return

        point = self._canvas_to_image_point(event.x, event.y)
        self.manual_points = np.vstack([self.manual_points, point])
        self.manual_drag_index = len(self.manual_points) - 1
        if len(self.manual_points) == 4:
            self.apply_manual_button.configure(state="normal")
            self.status_var.set(
                "Đã chọn đủ 4 điểm. Kéo chỉnh nếu cần, sau đó nhấn ‘Áp dụng 4 điểm đã chọn’."
            )
        else:
            self.status_var.set(
                f"Đã chọn {len(self.manual_points)}/4 điểm. "
                "Tiếp tục theo thứ tự TL, TR, BR, BL."
            )
        self._refresh_previews()

    def _on_canvas_drag(self, event: tk.Event) -> None:
        if self._space_down and self._pan_start is not None:
            start_x, start_y, offset_x, offset_y = self._pan_start
            self._pan_offset = [
                offset_x + float(event.x) - start_x,
                offset_y + float(event.y) - start_y,
            ]
            self._refresh_previews()
            return
        if (
            not self.manual_mode
            or self.manual_points is None
            or self.manual_drag_index is None
        ):
            return
        self.manual_points[self.manual_drag_index] = self._canvas_to_image_point(
            event.x, event.y
        )
        self.result_image = None
        self.save_button.configure(state="disabled")
        self._refresh_previews()

    def _on_canvas_release(self, _event: tk.Event) -> None:
        self.manual_drag_index = None
        if self._space_down:
            self._pan_start = None

    def _read_processing_options(self) -> tuple[float, Optional[tuple[int, int]]]:
        """Đọc vùng đệm và kích thước output từ UI."""
        try:
            margin = float(self.context_margin_var.get().strip() or "0")
        except ValueError as exc:
            raise DocumentScanError("Vùng lân cận phải là một số từ 0 đến 50.") from exc
        if margin < 0 or margin > 50:
            raise DocumentScanError("Vùng lân cận phải nằm trong khoảng 0–50%.")

        width_text = self.target_width_var.get().strip()
        height_text = self.target_height_var.get().strip()
        if not width_text and not height_text:
            return margin, None
        if not width_text or not height_text:
            raise DocumentScanError(
                "Kích thước mục tiêu phải nhập đủ cả chiều rộng và chiều cao."
            )
        try:
            width = int(width_text)
            height = int(height_text)
        except ValueError as exc:
            raise DocumentScanError(
                "Kích thước mục tiêu phải là số nguyên theo pixel."
            ) from exc
        if width < 2 or height < 2:
            raise DocumentScanError("Kích thước mục tiêu phải lớn hơn hoặc bằng 2 px.")
        return margin, (width, height)

    def process_batch(self) -> None:
        """Xử lý tất cả ảnh trong một thư mục bằng auto mode."""
        input_dir = filedialog.askdirectory(title="Chọn thư mục ảnh đầu vào")
        if not input_dir:
            return
        output_dir = filedialog.askdirectory(
            title="Chọn thư mục lưu kết quả",
            initialdir=input_dir,
        )
        if not output_dir:
            return

        try:
            margin, target_size = self._read_processing_options()
        except DocumentScanError as exc:
            messagebox.showwarning("Tùy chọn không hợp lệ", str(exc), parent=self)
            return

        input_paths = sorted(
            path for path in Path(input_dir).iterdir()
            if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS
        )
        if not input_paths:
            messagebox.showwarning(
                "Không có ảnh",
                "Thư mục đã chọn không có định dạng ảnh được hỗ trợ.",
                parent=self,
            )
            return

        self.batch_button.configure(state="disabled")
        self.status_var.set(f"Đang xử lý hàng loạt: 0/{len(input_paths)}")
        self.update_idletasks()
        success_count = 0
        failures: list[str] = []
        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)

        try:
            for index, input_path in enumerate(input_paths, start=1):
                try:
                    image = read_image(input_path)
                    detection = scan_image(
                        image,
                        template_name=self.template_var.get(),
                        context_margin_percent=margin,
                        target_size=target_size,
                    )
                    write_image(output_path / f"{input_path.stem}_cropped.jpg", detection.image)
                    success_count += 1
                except (DocumentScanError, cv2.error, OSError, ValueError) as exc:
                    failures.append(f"{input_path.name}: {exc}")
                self.status_var.set(
                    f"Đang xử lý hàng loạt: {index}/{len(input_paths)}"
                )
                self.update_idletasks()
        finally:
            self.batch_button.configure(state="normal")

        summary = (
            f"Hoàn tất. Thành công: {success_count}/{len(input_paths)}.\n"
            f"Thư mục kết quả: {output_path}"
        )
        if failures:
            summary += "\n\nCác file lỗi:\n" + "\n".join(failures[:12])
            if len(failures) > 12:
                summary += f"\n... và {len(failures) - 12} file khác."
        self.status_var.set(
            f"Batch hoàn tất: {success_count}/{len(input_paths)} file thành công."
        )
        messagebox.showinfo("Kết quả xử lý hàng loạt", summary, parent=self)

    def apply_manual_points(self) -> None:
        """Warp theo bốn điểm người dùng chọn và hiển thị preview."""
        if self.original_image is None or self.manual_points is None:
            return
        if len(self.manual_points) != 4:
            messagebox.showwarning(
                "Chưa đủ điểm", "Hãy chọn đủ 4 điểm trước khi áp dụng.", parent=self
            )
            return

        try:
            _, target_size = self._read_processing_options()
            ordered = order_points(self.manual_points)
            self.result_image = crop_and_warp(
                self.original_image,
                ordered,
                template_name=self.template_var.get(),
                target_size=target_size,
            )
            # Giữ ảnh gốc sạch; marker manual được vẽ riêng trên canvas.
            self.preview_original = self.original_image.copy()
            outside = bool(
                np.any(ordered[:, 0] < 0)
                or np.any(ordered[:, 1] < 0)
                or np.any(ordered[:, 0] >= self.original_image.shape[1])
                or np.any(ordered[:, 1] >= self.original_image.shape[0])
            )
            outside_note = (
                "\nCẢNH BÁO: có điểm ngoài ảnh; vùng thiếu chỉ được ước lượng."
                if outside
                else ""
            )
            self.info_var.set(
                f"Chế độ: Manual 4-point\n"
                f"Kích thước kết quả: {self.result_image.shape[1]} × "
                f"{self.result_image.shape[0]} px\n"
                f"Điểm ngoài ảnh: {'Có' if outside else 'Không'}"
                f"{outside_note}"
            )
            self.status_var.set(
                "Preview thủ công đã sẵn sàng. Kiểm tra kỹ trước khi lưu."
            )
            self.save_button.configure(state="normal")
            self._refresh_previews()
        except DocumentScanError as exc:
            messagebox.showwarning("Bốn điểm không hợp lệ", str(exc), parent=self)
        except Exception as exc:
            messagebox.showerror("Lỗi manual warp", str(exc), parent=self)

    def load_input(self, path: str) -> None:
        try:
            image = read_image(path)
        except DocumentScanError as exc:
            messagebox.showerror("Không thể mở ảnh", str(exc), parent=self)
            return

        self.input_path.set(str(Path(path).resolve()))
        self.original_image = image
        self.preview_original = image.copy()
        self.result_image = None
        self.auto_reference_points = None
        self.manual_mode = False
        self.manual_points = None
        self.manual_drag_index = None
        self._zoom = 1.0
        self._pan_offset = [0.0, 0.0]
        self.zoom_var.set("Zoom: 100%")
        self.original_canvas.configure(cursor="arrow")
        self.apply_manual_button.configure(state="disabled")
        self.save_button.configure(state="disabled")
        self.status_var.set("Đã tải ảnh. Nhấn ‘Phát hiện và Preview’.")
        self.info_var.set(
            f"Kích thước ảnh: {image.shape[1]} × {image.shape[0]} px\n"
            f"Template: {self.template_var.get()}"
        )
        self._refresh_previews()

    def scan_current_image(self) -> None:
        self.manual_mode = False
        self.manual_points = None
        self.manual_drag_index = None
        self._zoom = 1.0
        self._pan_offset = [0.0, 0.0]
        self.zoom_var.set("Zoom: 100%")
        self.original_canvas.configure(cursor="arrow")
        self.apply_manual_button.configure(state="disabled")
        if self.original_image is None:
            if self.input_path.get():
                self.load_input(self.input_path.get())
            if self.original_image is None:
                messagebox.showwarning(
                    "Chưa có ảnh", "Hãy chọn ảnh đầu vào trước.", parent=self
                )
                return

        try:
            margin, target_size = self._read_processing_options()
        except DocumentScanError as exc:
            messagebox.showwarning("Tùy chọn không hợp lệ", str(exc), parent=self)
            return

        self.scan_button.configure(state="disabled")
        self.save_button.configure(state="disabled")
        self.status_var.set("Đang phân tích ảnh...")
        self.update_idletasks()

        try:
            detection = scan_image(
                self.original_image,
                template_name=self.template_var.get(),
                context_margin_percent=margin,
                target_size=target_size,
            )
            self.result_image = detection.image
            self.auto_reference_points = detection.points.copy()
            self.preview_original = self.original_image.copy()
            self.info_var.set(
                f"Template: {detection.template_name}\n"
                f"Kích thước kết quả: {detection.image.shape[1]} × "
                f"{detection.image.shape[0]} px\n"
                f"Confidence: {detection.confidence:.0%}\n"
                f"Phương pháp: {detection.method}\n"
                "Điểm xanh/vàng là tham khảo tự động; manual mode có điểm riêng."
            )
            self.status_var.set(
                "Preview đã sẵn sàng. Kiểm tra ảnh trước khi lưu."
            )
            self.save_button.configure(state="normal")
            self._refresh_previews()
        except DocumentScanError as exc:
            self.status_var.set("Không phát hiện được tài liệu.")
            messagebox.showwarning("Không có kết quả", str(exc), parent=self)
        except Exception as exc:  # Bảo vệ UI khỏi lỗi ngoài dự kiến.
            self.status_var.set("Đã xảy ra lỗi khi xử lý ảnh.")
            messagebox.showerror("Lỗi xử lý", str(exc), parent=self)
        finally:
            self.scan_button.configure(state="normal")

    def save_result(self) -> None:
        if self.result_image is None:
            messagebox.showwarning(
                "Chưa có preview", "Hãy chạy phát hiện trước khi lưu.", parent=self
            )
            return

        source_stem = Path(self.input_path.get()).stem or "result"
        default_name = f"{source_stem}_cropped.jpg"
        path = filedialog.asksaveasfilename(
            title="Lưu ảnh kết quả",
            initialfile=default_name,
            defaultextension=".jpg",
            filetypes=[
                ("JPEG", "*.jpg"),
                ("PNG", "*.png"),
                ("TIFF", "*.tif"),
                ("All files", "*.*"),
            ],
        )
        if not path:
            return

        try:
            write_image(path, self.result_image)
        except DocumentScanError as exc:
            messagebox.showerror("Không thể lưu ảnh", str(exc), parent=self)
            return

        self.status_var.set(f"Đã lưu: {Path(path).name}")
        messagebox.showinfo(
            "Lưu thành công",
            f"Ảnh kết quả đã được lưu tại:\n{path}",
            parent=self,
        )

    def reset(self) -> None:
        self.input_path.set("")
        self.original_image = None
        self.preview_original = None
        self.result_image = None
        self.auto_reference_points = None
        self.manual_mode = False
        self.manual_points = None
        self.manual_drag_index = None
        self._zoom = 1.0
        self._pan_offset = [0.0, 0.0]
        self.zoom_var.set("Zoom: 100%")
        self._original_photo = None
        self._result_photo = None
        self.original_canvas.delete("all")
        self.original_canvas.configure(cursor="arrow")
        self.result_panel.configure(image="", text="Kết quả sẽ hiển thị ở đây")
        self.save_button.configure(state="disabled")
        self.status_var.set("Chọn ảnh để bắt đầu.")
        self.info_var.set("Chưa có kết quả.")
        self.coordinate_var.set("Tọa độ: —")

    @staticmethod
    def _to_pil(image: np.ndarray) -> Image.Image:
        if image.ndim == 2:
            return Image.fromarray(image)
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        return Image.fromarray(rgb)

    def _fit_photo(self, image: Optional[np.ndarray], max_width: int, max_height: int):
        if image is None or max_width < 50 or max_height < 50:
            return None
        pil_image = self._to_pil(image)
        pil_image.thumbnail((max_width - 20, max_height - 20), Image.Resampling.LANCZOS)
        return ImageTk.PhotoImage(pil_image)

    def _draw_reference_overlay(self) -> None:
        """Vẽ bốn điểm auto tham khảo bằng màu vàng, tách khỏi điểm manual."""
        for item_id in self._reference_markers + self._reference_lines:
            self.original_canvas.delete(item_id)
        self._reference_markers.clear()
        self._reference_lines.clear()
        if self.auto_reference_points is None:
            return

        try:
            points = order_points(self.auto_reference_points)
        except DocumentScanError:
            return
        canvas_points = [self._image_to_canvas_point(point) for point in points]
        if len(canvas_points) == 4:
            for index in range(4):
                line_id = self.original_canvas.create_line(
                    *canvas_points[index],
                    *canvas_points[(index + 1) % 4],
                    fill="#ffd21f",
                    width=2,
                    dash=(7, 4),
                )
                self._reference_lines.append(line_id)

        labels = ("AUTO-TL", "AUTO-TR", "AUTO-BR", "AUTO-BL")
        for index, (x, y) in enumerate(canvas_points):
            radius = 7
            marker_id = self.original_canvas.create_oval(
                x - radius,
                y - radius,
                x + radius,
                y + radius,
                fill="#ffd21f",
                outline="#222222",
                width=2,
            )
            self._reference_markers.append(marker_id)
            text_id = self.original_canvas.create_text(
                x + 12,
                y + 12,
                text=labels[index],
                fill="#ffd21f",
                anchor="nw",
                font=("TkDefaultFont", 9, "bold"),
            )
            self._reference_markers.append(text_id)

    def _draw_manual_overlay(self) -> None:
        """Vẽ đường nối và marker manual màu đỏ."""
        for item_id in self._manual_markers + self._manual_lines:
            self.original_canvas.delete(item_id)
        self._manual_markers.clear()
        self._manual_lines.clear()

        if self.manual_points is None or len(self.manual_points) == 0:
            return

        canvas_points = [self._image_to_canvas_point(point) for point in self.manual_points]
        if len(canvas_points) >= 2:
            for index in range(len(canvas_points) - 1):
                line_id = self.original_canvas.create_line(
                    *canvas_points[index],
                    *canvas_points[index + 1],
                    fill="#ff3b30",
                    width=3,
                )
                self._manual_lines.append(line_id)
            if len(canvas_points) == 4:
                line_id = self.original_canvas.create_line(
                    *canvas_points[-1],
                    *canvas_points[0],
                    fill="#ff3b30",
                    width=3,
                )
                self._manual_lines.append(line_id)

        labels = ("TL", "TR", "BR", "BL")
        for index, (x, y) in enumerate(canvas_points):
            radius = 9
            marker_id = self.original_canvas.create_oval(
                x - radius,
                y - radius,
                x + radius,
                y + radius,
                fill="#ff3b30",
                outline="white",
                width=2,
            )
            self._manual_markers.append(marker_id)
            text_id = self.original_canvas.create_text(
                x + 15,
                y - 15,
                text=labels[index],
                fill="#ff3b30",
                anchor="sw",
                font=("TkDefaultFont", 10, "bold"),
            )
            self._manual_markers.append(text_id)

    def _refresh_previews(self, _event=None) -> None:
        """Render ảnh theo zoom/pan, với hai lớp marker riêng biệt."""
        canvas_width = max(240, self.original_canvas.winfo_width())
        canvas_height = max(240, self.original_canvas.winfo_height())

        self.original_canvas.delete("all")
        self._manual_markers.clear()
        self._manual_lines.clear()
        self._reference_markers.clear()
        self._reference_lines.clear()

        if self.preview_original is not None and self.original_image is not None:
            image_height, image_width = self.original_image.shape[:2]
            base_scale = min(
                canvas_width * 0.78 / float(image_width),
                canvas_height * 0.78 / float(image_height),
            )
            self._base_display_scale = max(base_scale, 1e-4)
            display_scale = self._base_display_scale * self._zoom
            display_width = max(1, int(round(image_width * display_scale)))
            display_height = max(1, int(round(image_height * display_scale)))
            pil_image = self._to_pil(self.preview_original).resize(
                (display_width, display_height), Image.Resampling.LANCZOS
            )
            photo = ImageTk.PhotoImage(pil_image)
            self._original_photo = photo
            centered_x = (canvas_width - display_width) / 2.0
            centered_y = (canvas_height - display_height) / 2.0
            origin_x = centered_x + self._pan_offset[0]
            origin_y = centered_y + self._pan_offset[1]
            self._display_origin = (origin_x, origin_y)
            self._display_size = (display_width, display_height)
            self._display_scale = display_scale
            self.original_canvas.create_image(
                origin_x,
                origin_y,
                anchor="nw",
                image=photo,
            )
            self._draw_reference_overlay()
            self._draw_manual_overlay()
        elif self.preview_original is None:
            self.original_canvas.create_text(
                canvas_width / 2,
                canvas_height / 2,
                text="Chưa chọn ảnh",
                fill="white",
                font=("TkDefaultFont", 14),
            )

        result_width = max(200, self.winfo_width() // 2 - 40)
        result_height = max(200, self.winfo_height() - 120)
        result_photo = self._fit_photo(self.result_image, result_width, result_height)
        if result_photo is not None:
            self._result_photo = result_photo
            self.result_panel.configure(image=result_photo, text="")
        elif self.result_image is None:
            self.result_panel.configure(image="", text="Kết quả sẽ hiển thị ở đây")


def main() -> None:
    initial_input = None
    if len(sys.argv) > 1:
        initial_input = sys.argv[1]
    app = DocumentScannerApp(initial_input=initial_input)
    app.mainloop()


if __name__ == "__main__":
    main()
