"""Document regions -> independent corner estimates -> original-resolution edge checks."""
import cv2
import numpy as np

from . import models
from .ai import _docaligner_corners, _extract_quad_from_ai_mask
from .documents import reading_order
from .geometry import (Candidate, _expected_aspect, _resize_for_detection, _safe_order,
                       _snap_quad_to_edges, quad_iou, quad_issues)


def validate(session, adapter):
    side = 960 if adapter == "boxes" else 256
    x = np.zeros((1, 3, side, side), np.float32)
    y = session.run(None, {session.get_inputs()[0].name: x})[0]
    good = (y.ndim == 3 and y.shape[:2] == (1, 5) if adapter == "boxes"
            else y.ndim == 4 and y.shape[0] == 1 and y.shape[1] >= 4)
    if not good or not y.size or not np.isfinite(y).all():
        raise ValueError("Đầu ra mô hình tài liệu không hợp lệ")


def detect_boxes(session, image):
    h, w = image.shape[:2]
    size = 960
    ratio = size / max(h, w)
    nw, nh = max(1, round(w * ratio)), max(1, round(h * ratio))
    dx, dy = (size - nw) // 2, (size - nh) // 2
    canvas = np.full((size, size, 3), 114, np.uint8)
    canvas[dy:dy+nh, dx:dx+nw] = cv2.resize(image, (nw, nh))
    x = cv2.dnn.blobFromImage(canvas, 1/255., swapRB=True)
    raw = session.run(None, {session.get_inputs()[0].name: x})[0]
    if raw.ndim != 3 or raw.shape[:2] != (1, 5):
        raise ValueError("Cần đầu ra YOLO11 một lớp [1,5,N]")
    rows = raw[0].T
    rows = rows[np.isfinite(rows).all(axis=1) & (rows[:, 4] >= .30)]
    boxes, scores = [], []
    for cx, cy, width, height, score in rows[rows[:, 4].argsort()[::-1][:500]]:
        x1, x2 = np.clip((np.array([cx-width/2, cx+width/2])-dx)*w/nw, 0, w)
        y1, y2 = np.clip((np.array([cy-height/2, cy+height/2])-dy)*h/nh, 0, h)
        if min(x2-x1, y2-y1) < 24 or score > 1:
            continue
        boxes.append([float(x1), float(y1), float(x2-x1), float(y2-y1)])
        scores.append(float(score))
    indices = np.asarray(cv2.dnn.NMSBoxes(boxes, scores, .29, .55)).reshape(-1)
    return [(boxes[i], scores[i]) for i in indices]


def _region(image, box, confidence, corner_net, mask_model, template):
    h, w = image.shape[:2]
    x, y, bw, bh = box
    pad = max(8, round(.12 * max(bw, bh)))
    left, top = max(0, int(x)-pad), max(0, int(y)-pad)
    roi = image[top:round(y+bh)+pad, left:round(x+bw)+pad]
    small, scale = _resize_for_detection(roi, 960)
    estimates = {}
    issues = []
    if corner_net is not None:
        try:
            pts = _docaligner_corners(corner_net, small)
        except Exception as exc:
            issues.append(("corners", f"DocAligner: {exc}"))
            pts = None
        if pts is not None:
            q = _safe_order(pts)
            if q is not None:
                estimates["DocAligner"] = q / scale
    if mask_model is not None:
        try:
            alpha = models.segment(cv2.cvtColor(small, cv2.COLOR_BGR2RGB), mask_model)
            fit = _extract_quad_from_ai_mask(alpha, small, .06, None, snap=False)
            if fit:
                estimates[mask_model.key] = fit[0] / scale
        except Exception as exc:
            issues.append(("mask", f"{mask_model.key}: {exc}"))
    # Recover a contour separately in each box (cards may touch elsewhere in the photo).
    # Multi-channel Canny also sees boundaries between colours of equal luminance.
    edges = cv2.Canny(cv2.GaussianBlur(small, (5, 5), 0), 30, 90)
    closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    contours, _ = cv2.findContours(closed, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    for cnt in sorted(contours, key=cv2.contourArea, reverse=True)[:15]:
        if cv2.contourArea(cnt) < .28 * bw * bh * scale**2:
            break
        hull = cv2.convexHull(cnt)
        poly = cv2.approxPolyDP(hull, .02 * cv2.arcLength(hull, True), True)
        if len(poly) == 4 and cv2.contourArea(cnt) > .85 * cv2.contourArea(hull):
            q = _safe_order(poly.reshape(4, 2))
            if q is not None:
                estimates["OpenCV"] = q / scale
                break
    offset = np.float32([left, top])
    # A prediction for a neighbouring page must not replace this page.
    for key, q in list(estimates.items()):
        extent = np.ptp(q, axis=0)
        center = (q.min(axis=0) + q.max(axis=0)) / 2 + offset
        if (np.any(np.abs(center - [x+bw/2, y+bh/2]) > np.array([bw, bh]) * .24)
                or np.any(extent < np.array([bw,bh]) * .5)
                or np.any(extent > np.array([bw,bh]) * 1.35)):
            del estimates[key]
            issues.append(("location", f"{key} lệch vùng dự đoán"))
    if not estimates:
        if confidence is None:
            return None
        estimates["Hộp tạm"] = np.float32([[x,y],[x+bw-1,y],[x+bw-1,y+bh-1],[x,y+bh-1]]) - offset
        issues.append(("box", "Chưa tìm đủ góc, hãy chỉnh khung tạm"))
    # Use the estimate most consistent with the other sources, not their bounding union.
    quads = list(estimates.values())
    seed = max(quads, key=lambda q: sum(quad_iou(q, r) for r in quads))
    agreement = min((quad_iou(seed, q) for q in quads if q is not seed), default=0.)
    if len(quads) < 2 or agreement < .88:
        issues.append(("agreement", "Chưa đủ hai nguồn khớp bốn góc"))
    # Avoid allocating full-size float images for very large originals.
    detail, factor = _resize_for_detection(roi, 2400)
    snapped, support = _snap_quad_to_edges(detail, seed * factor, band_ratio=.016, max_shift_ratio=.03)
    refined = snapped / factor
    if min(support) < .65 or quad_iou(seed, refined) < .90:
        issues.append(("weak", "Cạnh ảnh chưa đủ rõ, giữ khung đề xuất"))
        refined = seed
    quad = refined + offset
    issues.extend(quad_issues(quad, image.shape, _expected_aspect(template), template))
    if (quad < 2).any() or (quad > [w-3, h-3]).any():
        issues.append(("rim", "Tài liệu sát mép ảnh"))
    if confidence is None or confidence < .7 or "DocAligner" not in estimates:
        issues.append(("review", "Chưa xác nhận đủ vùng và góc bằng AI"))
    score = .25 * (confidence or 0.) + .40 * agreement + .35 * min(support)
    return Candidate(quad, score, " + ".join(estimates), adj=score, issues=issues,
                     voters=list(estimates), source="document",
                     corner_hint=estimates["DocAligner"] + offset if "DocAligner" in estimates else None,
                     feats={"box_score": confidence or 0., "agreement": agreement,
                            "min_support": min(support)})


def recognize(image, template, available):
    if image.ndim == 2:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    elif image.shape[2] == 4:
        image = cv2.cvtColor(image, cv2.COLOR_BGRA2BGR)
    h, w = image.shape[:2]
    notes = []
    boxes = []
    if "boxes" in available:
        boxes = detect_boxes(models.session(available["boxes"].path), image)
    corners = models.session(available["corners"].path) if "corners" in available else None
    if not boxes:
        if corners is None:
            return [], ["YOLO11 không tìm thấy vùng tài liệu"]
        boxes = [([0, 0, w, h], None)]
    mask = next((m for m in models.active() if not m.review_only), None)
    found = []
    for box, confidence in boxes[:24]:
        candidate = _region(image, box, confidence, corners, mask, template)
        if candidate is not None and not any(quad_iou(candidate.quad, c.quad) > .8 for c in found):
            found.append(candidate)
    if len(boxes) > 24:
        notes.append("Chỉ xét 24 vùng có điểm cao nhất")
    if len(boxes) > 1:
        message = f"Phát hiện {len(found)} vùng · duyệt riêng từng tài liệu"
        notes.insert(0, message)
        found = [c for _, c in reading_order([(c.quad, c) for c in found])]
        for i, c in enumerate(found, 1):
            c.issues.insert(0, ("multiple", message))
            c.feats.update(document=i, documents=len(found))
            c.method = f"Tài liệu {i}/{len(found)} · {c.method}"
    return found, notes
