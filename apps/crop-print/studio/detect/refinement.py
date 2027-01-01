"""Second pass for uncertain pages. Proposals here always need human review."""
import cv2
import numpy as np

from .documents import document_group, reading_order
from .geometry import (Candidate, _expected_aspect, _estimate_aspect, _safe_order,
                       _resize_for_detection, _line_from_points, _snap_quad_to_edges,
                       _line_intersection_coefficients, quad_iou, quad_issues)
from studio.imaging.files import full_quad


class Suggestions(list):
    def __init__(self, message, previous):
        super().__init__([message, "Có thể trở lại kết quả ban đầu."])
        self.previous = previous


def _reconstruct(contour):
    """Fit straight runs of the hull. Ignore fillets and short fold diagonals."""
    hull = cv2.convexHull(contour)
    perimeter = cv2.arcLength(hull, True)
    poly = cv2.approxPolyDP(hull, .007 * perimeter, True).reshape(-1, 2)
    if not 4 <= len(poly) <= 16:
        return None
    sides = np.roll(poly, -1, axis=0) - poly
    lengths = np.linalg.norm(sides, axis=1)
    pts = contour.reshape(-1, 2)
    lines = []
    for i in sorted(lengths.argsort()[-4:]):
        if lengths[i] < .085 * perimeter:
            return None
        axis = sides[i] / lengths[i]
        along = (pts - poly[i]) @ axis
        dist = np.abs((pts - poly[i]) @ np.array([-axis[1], axis[0]]))
        near = (along >= 0) & (along <= lengths[i]) & (dist <= max(1.6, .003 * perimeter))
        if near.sum() < .52 * lengths[i]:
            return None
        line = _line_from_points(pts[near])
        if line is None:
            return None
        lines.append(line)
    corners = [_line_intersection_coefficients(lines[i-1], lines[i]) for i in range(4)]
    if any(p is None for p in corners):
        return None
    q = _safe_order(corners)
    if q is None or not .86 < cv2.contourArea(contour) / max(1., cv2.contourArea(q)) < 1.04:
        return None
    return q, len(poly) > 4


def _outlines(image, ratio):
    h, w = image.shape[:2]
    blur = cv2.GaussianBlur(image, (5,5), 0)
    edges = cv2.Canny(blur, 16, 46)
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((3,3), np.uint8))
    contours = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)[0]
    result = []
    for c in sorted(contours, key=cv2.contourArea, reverse=True)[:64]:
        if cv2.contourArea(c) < .026*h*w:
            break
        recovered = _reconstruct(c)
        if recovered is None:
            continue
        q, cut = recovered
        if (q < 1).any() or (q > [w-2,h-2]).any() or quad_issues(q, image.shape, ratio):
            continue
        if any(quad_iou(q, a) > .75 for a, _ in result):
            continue
        result.append((q, cut))
    return result


def _stack(image, ratio):
    """Look for two aligned cards on a tall screen, even with broken side edges."""
    h, w = image.shape[:2]
    if h < 1.15*w or w < 100:
        return []
    detector = cv2.createLineSegmentDetector()
    rows, cols = [], []
    for channel in cv2.split(image):
        lines = detector.detect(channel)[0]
        if lines is None:
            continue
        for x,y,u,v in lines[:,0].astype(float):
            if abs(u-x) > .24*w and abs(v-y) < .055*abs(u-x):
                rows.append(((y+v)/2, min(x,u), max(x,u)))
            if abs(v-y) > .16*w and abs(u-x) < .055*abs(v-y):
                cols.append(((x+u)/2, min(y,v), max(y,v)))
    if not cols:
        return []
    # Longest detected line per horizontal band.
    bands = []
    for y,l,r in sorted(rows, key=lambda t: t[1]-t[2]):
        if not any(abs(y-a) < .014*w for a,_,_ in bands):
            bands.append((y,l,r))
        if len(bands) == 48:
            break
    bands.sort()
    cols = sorted(cols, key=lambda c:c[1]-c[2])[:48]
    options = []
    for i,(y,l,r) in enumerate(bands):
        for v,a,b in bands[i+1:]:
            width = (v-y)*ratio
            if not .42*w <= width <= .96*w:
                continue
            if max(r-l,b-a) > width*1.08 or min(r-l,b-a) < .32*width:
                continue
            cx = (min(l,a)+max(r,b))/2
            # Anchor the predicted span to an observed vertical boundary.
            for x,t,d in cols:
                if min(v,d)-max(t,y) < .4*(v-y):
                    continue
                left = x if x < cx else x-width
                right = left+width
                if left < 1 or right >= w-1 or abs(cx-(left+right)/2) > .15*width:
                    continue
                if min(l,a) < left-.04*width or max(r,b) > right+.04*width:
                    continue
                q = np.float32([[left,y],[right,y],[right,v],[left,v]])
                score = (r-l+b-a)/width - abs(cx-(left+right)/2)/width
                options.append((score,q))
    best, pair = 0, []
    options.sort(key=lambda t:-t[0])
    limited = []
    for score,q in options:
        if all(quad_iou(q,p) < .92 for _,p in limited):
            limited.append((score,q))
        if len(limited) == 32:
            break
    for s,p in limited:
        for t,q in limited:
            height = p[2,1]-p[0,1]
            if not .04*height < q[0,1]-p[2,1] < .65*height:
                continue
            delta = abs((q[2,1]-q[0,1])/height-1)
            shift = abs(p[:,0].mean()-q[:,0].mean())/height
            value = s+t-4*delta-2*shift
            if delta < .10 and shift < .10 and value > max(1.6,best):
                best, pair = value, [p,q]
    return pair


def _precut(image, ratio):
    h,w = image.shape[:2]
    if abs(max(h,w)/min(h,w)/ratio-1) > .022 or min(h,w) < 90:
        return False
    gray = image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 40, 115)
    density = np.count_nonzero(edges)/edges.size
    if not .008 < density < .32:
        return False
    # A long inner border suggests there is still a margin to remove.
    for a in (edges, edges.T):
        n = max(3,round(len(a)*.10))
        if any(np.count_nonzero(strip,axis=1).max() > .5*a.shape[1]
               for strip in (a[:n],a[-n:])):
            return False
    return sum(np.count_nonzero(part) > .002*part.size
               for part in (edges[:h//3],edges[-h//3:],edges[:,:w//3],edges[:,-w//3:])) >= 3


def _page(image, previous, first, force, use_ai):
    from .page_edges import page_proposal
    from . import models
    net = None
    if use_ai:
        corners = models.document_models().get("corners")
        if corners:
            try:
                net = models.session(corners.path)
            except Exception as exc:
                previous[1].append(f"DocAligner không khả dụng. {exc}")
    try:
        result = page_proposal(image,first.quad if first else None,net,force)
    except Exception as exc:
        previous[1].append(f"Giữ khung cũ do lỗi kiểm tra mép trang. {exc}")
        return previous
    if result is None:
        return previous
    q, ai = result
    message = "Trang sát mép ảnh · kiểm tra phần có thể bị thiếu trước khi lưu."
    method = "Mép trang · DocAligner + OpenCV" if ai else "Mép trang · OpenCV"
    proposal = Candidate(q, 0., method, source="page", issues=[("rim",message)])
    return [proposal], Suggestions(message,previous)


def refine(image, template, previous, custom=None, force=False, use_ai=False):
    original, _ = previous
    ratio = max(custom)/min(custom) if custom and min(custom)>0 else _expected_aspect(template)
    if document_group(original):
        return previous
    first = original[0] if original else None
    if first and not force and not first.issues and first.adj >= .90:
        return previous
    if first and (first.issues or first.adj < .80) and (ratio or template == "Original ratio"):
        from .paper import inspect_paper
        checked = inspect_paper(image, first, ratio)
        if checked:
            points, method, before, after = checked
            message = f"Nền trong khung {before:.0%} → {after:.0%}. Kiểm tra mép trước khi lưu."
            issues = [("review", message)]
            if (points < 2).any() or (points > [image.shape[1]-3, image.shape[0]-3]).any():
                issues.append(("rim", "Trang sát mép ảnh, có thể thiếu một phần tài liệu."))
            proposal = Candidate(points, 0., method + " · kiểm tra nền", source="page",
                                 issues=issues, feats=dict(paper_before=float(before),
                                                           paper_after=float(after)))
            return [proposal], Suggestions("Đã đối chiếu nền hai phía của từng cạnh.", previous)
    if not ratio:
        if template != "Original ratio" or (not force and first and first.adj >= .80):
            return previous
        return _page(image, previous, first, force, use_ai)
    small, scale = _resize_for_detection(image, 1280)
    if small.ndim == 3:
        small = small[:,:,:3]
    h,w = small.shape[:2]
    mismatch = first is None or abs(_estimate_aspect(first.quad)/ratio-1) > .12
    if not force and not mismatch and first.adj >= .90 and not any(
            k in ("weak", "location", "box", "inferred", "rim") for k,_ in first.issues):
        return previous
    outlines = _outlines(small, ratio)
    inferred = False
    precut = False
    message = "Suy góc từ các đoạn cạnh thẳng · kiểm tra góc bo hoặc gấp."
    selected = []
    if template == "CCCD" and (mismatch or force or first.adj < .5):
        siblings = []
        for q,_ in outlines:
            if not any(cv2.intersectConvexConvex(q,p)[0] > 0 for p in siblings):
                siblings.append(q)
        if siblings:
            area = cv2.contourArea(siblings[0])
            siblings = [q for q in siblings if cv2.contourArea(q) >= .60*area]
        if len(siblings) >= 2:
            selected = [q for q,_ in reading_order([(q,None) for q in siblings])]
        elif len(siblings) == 1 and (force or mismatch) and cv2.contourArea(siblings[0]) > .07*h*w:
            selected = siblings
        if len(selected) < 2 and (mismatch or force):
            if w > h:
                pair = [_safe_order(q[:,::-1].copy()) for q in _stack(cv2.transpose(small), ratio)]
            else:
                pair = _stack(small, ratio)
            if pair and all(q is not None for q in pair):
                selected = pair
                inferred = True
        message = "Tìm thấy khung thẻ bên trong · kiểm tra từng cạnh trước khi lưu."
    if not selected:
        selected = [q for q,cut in outlines if cut and cv2.contourArea(q) > .10*w*h][:1]
    if len(selected)==1 and first and quad_iou(selected[0]/scale,first.quad) > .985:
        return previous
    if not selected and not outlines and (not first or mismatch or first.adj < .5) and _precut(small,ratio):
        precut = True
        selected = [full_quad(image.shape)*scale]
        message = "Ảnh có thể đã cắt sẵn · kiểm tra trước khi giữ toàn ảnh."
    if not selected:
        return previous
    count = len(selected)
    candidates = []
    detail, factor = _resize_for_detection(image, 2200)
    for i,q in enumerate(selected,1):
        method = f"Tìm sâu {i}/{count}" if count > 1 else "Kiểm tra lại khung"
        if precut:
            method = "Có thể đã cắt sẵn"
        fit = float(max(0.,1.-abs(_estimate_aspect(q)/ratio-1)))
        points = q / scale
        support = [0.] * 4
        if not precut:
            refined, support = _snap_quad_to_edges(detail, points * factor)
            if (min(support) >= .65 and quad_iou(points, refined/factor) > .96
                    and (refined >= 0).all() and (refined <= [detail.shape[1]-1, detail.shape[0]-1]).all()):
                points = refined/factor
        score = .30*fit + .35*float(np.mean(support)) + .20*min(support)
        if inferred:
            message = "Ước lượng hai thẻ từ cạnh và tỷ lệ · kiểm tra phần bị che."
        features = dict(document=i, documents=count, aspect_fit=fit,
                        inferred=float(inferred), precut=float(precut))
        features.update({f"edge_{j}": value for j,value in enumerate(support)})
        candidates.append(Candidate(points, score, method, adj=score, source="refinement",
                                    issues=[("review",message)],
                                    feats=features))
    return candidates, Suggestions(message, previous)
