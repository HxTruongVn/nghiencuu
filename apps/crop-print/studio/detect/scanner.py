"""Contour refinement and Hough fallback extracted from image-cropper."""
from __future__ import annotations
import math
from itertools import combinations
from typing import Optional
import cv2
import numpy as np
from .types import DocumentScanError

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

    # Thin text or glare may dominate min/max while paper and desk are almost equal.
    low, high = np.percentile(gray[::3, ::3], (5, 95))
    if 5 <= high - low < 40:
        gray = cv2.GaussianBlur(gray, (5, 5), 0)
        gray = np.clip((gray.astype(np.float32) - low) * (255 / (high - low)), 0, 255).astype(np.uint8)
    else:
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


def _find_quad_from_lines(image: np.ndarray, edge_maps=None) -> Optional[tuple[np.ndarray, float, str]]:
    """Ưu tiên mô hình cạnh: gom đoạn, nắn lại bằng hồi quy rồi lấy giao điểm."""
    height, width = image.shape[:2]
    min_side = float(min(height, width))
    min_line_length = max(35, int(min_side * 0.08))
    max_line_gap = max(10, int(min_side * 0.045))
    best: Optional[tuple[float, float, np.ndarray, str]] = None

    for method, edges in edge_maps or _build_edge_maps(image):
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

        seen_pairs = set()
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

                # Multiple nearly parallel Hough lines often select identical groups.
                pair = frozenset((tuple(map(id, group_a)), tuple(map(id, group_b))))
                if pair in seen_pairs:
                    break
                boundaries_a = _fit_boundary_candidates(group_a, min_side)
                boundaries_b = _fit_boundary_candidates(group_b, min_side)
                if len(boundaries_a) < 2 or len(boundaries_b) < 2:
                    continue

                seen_pairs.add(pair)
                # Reversing either pair produces the same four ordered intersections.
                for (line_a0, support_a), (line_a1, support_a2) in combinations(boundaries_a, 2):
                    for (line_b0, support_b), (line_b1, support_b2) in combinations(boundaries_b, 2):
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
    detection_image, scale = _resize_for_detection(image)

    # Luồng tự động dùng contour bốn đỉnh một cách bảo thủ. Việc chọn điểm
    # chính xác do người dùng thực hiện ở manual mode, không để heuristic mới
    # tự suy diễn một tứ giác lớn sai như trường hợp vật thể nền phức tạp.
    image_area = float(detection_image.shape[0] * detection_image.shape[1])
    best: Optional[tuple[float, float, np.ndarray, str]] = None

    def to_original(points: np.ndarray) -> np.ndarray:
        if scale != 1.0:
            points = points / scale
        return points.astype(np.float32)

    edge_maps = _build_edge_maps(detection_image)
    for method, edges in edge_maps:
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
    for method, edges in edge_maps:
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
    line_result = _find_quad_from_lines(detection_image, edge_maps)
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
