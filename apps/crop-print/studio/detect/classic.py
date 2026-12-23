from __future__ import annotations

from typing import Optional
import cv2
import numpy as np
from studio.detect.geometry import Candidate, _expected_aspect, _odd, _quad_from_contour, _quad_quality_score, _resize_for_detection, _safe_order, order_points
from studio.detect.types import DocumentScanError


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
