from __future__ import annotations

from typing import Optional
import cv2
import numpy as np
from PIL import Image
from studio.config import DOCALIGNER_INPUT
from studio.detect.geometry import _expected_aspect, _odd, _polygon_area, _quad_from_contour, _quad_quality_score, _resize_for_detection, _snap_quad_to_edges, order_points
from studio.detect.models import _get_docaligner_session, _get_rembg_session
from studio.detect.types import DocumentScanError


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
