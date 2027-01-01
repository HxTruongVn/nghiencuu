"""Locate separate document-shaped regions, distinct from alternative fits of one page."""
import cv2
import numpy as np

from .geometry import Candidate, _resize_for_detection, _safe_order, quad_issues


def _regions(mask):
    h, w = mask.shape
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    regions = []
    for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:24]:
        area = cv2.contourArea(contour)
        if area < h * w * .018:
            break
        hull = cv2.convexHull(contour)
        perimeter = cv2.arcLength(hull, True)
        poly = cv2.approxPolyDP(hull, .018 * perimeter, True)
        if len(poly) != 4:
            continue
        q = _safe_order(poly.reshape(4, 2))
        if q is None or quad_issues(q, mask.shape, None):
            continue
        if (q < 2).any() or (q > [w - 3, h - 3]).any():
            continue
        sides = np.linalg.norm(np.roll(q, -1, axis=0) - q, axis=1)
        if min(sides) < max(16, .32 * max(sides)):
            continue
        fit = min(area, cv2.contourArea(q)) / max(area, cv2.contourArea(q))
        if fit < .93 or area < .94 * cv2.contourArea(hull):
            continue
        if any(cv2.intersectConvexConvex(q, other)[0] > 0 for other, _ in regions):
            continue
        regions.append((q, fit))
    return regions


def _screen_pair(small):
    """Look inside a screen for two aligned, textured, card-shaped panels."""
    gray = small if small.ndim == 2 else cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blur, 4, 12)
    joined = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(joined, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    boxes = []
    for c in sorted(contours, key=cv2.contourArea, reverse=True)[:24]:
        area = cv2.contourArea(c)
        if area < .045 * h * w:
            break
        x, y, a, b = cv2.boundingRect(c)
        fit = area / (a * b)
        if fit < .88 or not 1.43 <= max(a,b)/min(a,b) <= 1.73:
            continue
        if min(x, y, w-x-a, h-y-b) < 2 or min(a, b) < 48:
            continue
        inner = blur[y+b//10:y+b-b//10, x+a//10:x+a-a//10]
        if np.mean(cv2.Canny(inner, 35, 90) > 0) < .018:
            continue
        q = np.float32([[x,y],[x+a-1,y],[x+a-1,y+b-1],[x,y+b-1]])
        if any(cv2.intersectConvexConvex(q, other)[0] > 0 for other, _ in boxes):
            continue
        boxes.append((q, fit))
    if len(boxes) != 2:
        return []
    a, b = [box[0] for box in boxes]
    size = np.ptp(a, axis=0)
    if np.max(np.abs(np.ptp(b, axis=0)/size - 1)) > .10:
        return []
    offset = np.abs(a.mean(axis=0) - b.mean(axis=0)) / size
    if offset.min() > .10 or not 1 <= offset.max() <= 1.65:
        return []
    return boxes


def separate_documents(image, source, mask=None):
    """Require distinct external contours. Never auto-save a page from a group."""
    small, scale = _resize_for_detection(image, 960)
    h, w = small.shape[:2]
    if mask is not None:
        alpha = cv2.resize(mask, (w, h), interpolation=cv2.INTER_AREA)
        binary = cv2.threshold(alpha, 127, 255, cv2.THRESH_BINARY)[1]
    else:
        # Use colour distance rather than luminance so dark and light cards can coexist.
        blur = cv2.GaussianBlur(small, (5, 5), 0)
        if blur.ndim == 2:
            blur = blur[:, :, None]
        blur = blur[:, :, :3]
        rim = np.concatenate([blur[0], blur[-1], blur[:, 0], blur[:, -1]]).astype(np.int16)
        bg = np.median(rim, axis=0).astype(np.int16)
        noise = np.percentile(np.max(np.abs(rim - bg), axis=1), 85)
        distance = np.max(np.abs(blur.astype(np.int16) - bg), axis=2)
        binary = np.uint8(distance > max(5, noise * 2.5)) * 255
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    regions = _regions(binary)
    if mask is None and not regions:
        # Uneven illumination makes a single rim colour unreliable. Only accept
        # complete, separate outer edges, never the printed boxes inside a sheet.
        gray = small if small.ndim == 2 else cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 35, 90)
        joined = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        regions = _regions(joined)
    if mask is None and len(regions) < 2:
        regions = _screen_pair(small)
    if len(regions) < 2:
        return []
    ordered = reading_order(regions)
    count = len(ordered)
    message = f"Phát hiện {count} vùng tài liệu. Duyệt từng khung trước khi lưu."
    return [
        Candidate(q / scale, fit, f"Tài liệu {i}/{count}", adj=fit,
                  issues=[("multiple", message)], voters=[source], source=source,
                  feats={"document": i, "documents": count, "contour_fit": fit, "inferred": 0.0})
        for i, (q, fit) in enumerate(ordered, 1)
    ]


def document_group(candidates):
    return bool(candidates and len(candidates) > 1 and
                all(c.feats.get("documents") == len(candidates) for c in candidates))


def reading_order(regions):
    # Read horizontally within a row, then move to the next row.
    ordered = []
    while regions:
        first = min(regions, key=lambda item: item[0][:, 1].mean())[0]
        bottom = first[:, 1].mean() + .4 * np.ptp(first[:, 1])
        row = [item for item in regions if item[0][:, 1].mean() <= bottom]
        regions = [item for item in regions if item[0][:, 1].mean() > bottom]
        ordered.extend(sorted(row, key=lambda item: item[0][:, 0].mean()))

    return ordered
