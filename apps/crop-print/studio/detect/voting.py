from __future__ import annotations

import math
from dataclasses import dataclass
from dataclasses import field
from typing import Optional
import cv2
import numpy as np
from PIL import Image
from studio.config import MODEL_SPECS
from studio.detect.ai import _detect_with_docaligner, _extract_quad_from_ai_mask
from studio.detect.classic import _build_support_edges, _contour_candidates, _detect_with_opencv, _side_support
from studio.detect.geometry import Candidate, _estimate_aspect, _expected_aspect, _odd, _polygon_area, _resize_for_detection, _safe_order, _snap_quad_to_edges, quad_iou, quad_issues
from .optional_models import _ai_keys_for, _ai_ready, _get_rembg_session
from studio.detect.types import DocumentScanError
from .scanner import find_document_quad
from . import models


# ==========================================================================
# BỘ KẾT HỢP NHIỀU NGUỒN: mỗi nguồn là MỘT PHIẾU, mọi khung chấm bằng CÙNG MỘT thước
#   0) Nguồn "Nền": học màu nền từ viền ảnh, chủ thể là phần không giống nền (cũng là một phiếu và một mặt nạ).
#   1) Mỗi mô hình/phương pháp chỉ đưa ra bằng chứng thô (khung chưa snap, không tự chấm lại).
#   2) Các mặt nạ AI được trộn thành một mặt nạ đồng thuận; các khung đồng ý nhau (IoU) được trộn
#      thành một khung (trung vị từng góc).
#   3) Mọi khung (kể cả khung trộn) được chấm bằng các đặc trưng đo trực tiếp trên ảnh + tỉ lệ phiếu.
#   4) Mọi nguồn được snap vào cạnh theo CÙNG một quy tắc trước khi bỏ phiếu. Mô hình chậm chỉ chạy khi các mô hình nhanh chưa đồng thuận.
# Các trọng số dưới đây là giá trị khởi đầu, chưa được hiệu chỉnh bằng dữ liệu thật.
# ==========================================================================
VOTE_IOU = 0.85            # hai khung coi là "cùng một giấy tờ" khi IoU >= ngưỡng này
GEO_WEIGHTS = {"OpenCV": 0.8, "Đường biên": 0.6}   # trọng số phiếu của hai nguồn hình học
CONFIDENT_VOTE = 0.55      # tỉ lệ phiếu tối thiểu để khỏi chạy các mô hình chậm (tier 1)
CONFIDENT_ADJ = 0.80       # và điểm tối thiểu của khung tốt nhất
FEATURE_WEIGHTS = {"vote": 0.25, "mask": 0.20, "edge": 0.15, "contrast": 0.15, "bgfit": 0.15, "self": 0.10}
USE_BACKGROUND = True      # bật mô hình nền: suy ra chủ thể bằng cách loại trừ phần nền
BG_WEIGHT = 0.8            # trọng số phiếu của nguồn "Nền"
BG_MIN_PURITY = 0.65       # ít nhất ngần này dải viền ảnh phải thống nhất là "nền", nếu không thì bỏ qua mô hình nền
# Điểm thô (trung bình có trọng số các đặc trưng) chia cho hằng số này để ngưỡng tự lưu mặc định 0.90 của giao diện
# vẫn dùng được. Đây là quy đổi TẠM THỜI, chưa hiệu chỉnh bằng dữ liệu thật: xem "auto_feats" trong nhật ký huấn luyện.
SCORE_SCALE = 0.90


def _estimate_background(small_bgr: np.ndarray) -> tuple:
    """Học màu nền từ DẢI VIỀN ảnh (tối đa 3 cụm màu, ví dụ mặt bàn có vân hoặc 2 vùng sáng-tối).
    Trả về (d, độ_thuần): d = khoảng cách chuẩn hoá tới màu nền gần nhất (< 1 nghĩa là giống nền);
    độ_thuần = tỉ lệ dải viền nằm trong mô hình nền. Độ lệch sáng (L) được giảm trọng số để bóng đổ không bị tính là chủ thể."""
    h, w = small_bgr.shape[:2]
    lab = cv2.cvtColor(cv2.GaussianBlur(small_bgr, (0, 0), 2.0).astype(np.float32) / 255.0, cv2.COLOR_BGR2Lab)
    b = max(6, int(round(0.03 * min(h, w))))
    strip = np.zeros((h, w), bool)
    strip[:b], strip[-b:], strip[:, :b], strip[:, -b:] = True, True, True, True
    data = lab[strip].astype(np.float32)
    if len(data) > 4000:
        data = data[np.random.default_rng(0).choice(len(data), 4000, replace=False)]
    k = 3 if len(data) >= 60 else 1
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 0.5)
    _, labels, centers = cv2.kmeans(data, k, None, crit, 3, cv2.KMEANS_PP_CENTERS)
    labels = labels.ravel()
    wts = np.array([0.5, 1.0, 1.0], np.float32)
    d = np.full((h, w), np.inf, np.float32)
    for i in range(k):
        sel = data[labels == i]
        if len(sel) < 0.10 * len(data):
            continue                                    # cụm quá nhỏ: có thể là một góc của giấy tờ chạm mép
        sigma = max(float(np.sqrt(sel.var(axis=0).sum())), 2.0)
        diff = (lab - centers[i][None, None, :]) * wts[None, None, :]
        d = np.minimum(d, np.sqrt((diff ** 2).sum(axis=2)) / max(2.5 * sigma, 5.0))
    if not np.isfinite(d).all():
        raise DocumentScanError("không học được màu nền")
    return d, float((d[strip] < 1.0).mean())


def _background_mask(small_bgr: np.ndarray, d: np.ndarray) -> np.ndarray:
    """Chủ thể = phần KHÔNG giống nền. Xác suất ban đầu từ khoảng cách màu, rồi GrabCut tinh chỉnh
    (dải viền giống nền được ghim là nền chắc chắn). Trả về mặt nạ uint8 0..255."""
    h, w = d.shape
    prob = (1.0 / (1.0 + np.exp(-3.0 * (d - 1.6)))).astype(np.float32)
    prob = cv2.morphologyEx(prob, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    try:
        sc = min(1.0, 400.0 / max(h, w))
        sw, sh = max(8, int(round(w * sc))), max(8, int(round(h * sc)))
        sm = cv2.resize(small_bgr, (sw, sh), interpolation=cv2.INTER_AREA)
        ps = cv2.resize(prob, (sw, sh), interpolation=cv2.INTER_AREA)
        ds = cv2.resize(d, (sw, sh), interpolation=cv2.INTER_AREA)
        gc = np.full((sh, sw), cv2.GC_PR_BGD, np.uint8)
        gc[ps > 0.5] = cv2.GC_PR_FGD
        b = max(3, int(round(0.03 * min(sh, sw))))
        strip = np.zeros((sh, sw), bool)
        strip[:b], strip[-b:], strip[:, :b], strip[:, -b:] = True, True, True, True
        gc[strip & (ds < 1.0)] = cv2.GC_BGD
        if (gc == cv2.GC_PR_FGD).sum() > 50 and (gc == cv2.GC_BGD).sum() > 50:
            cv2.grabCut(sm, gc, None, np.zeros((1, 65)), np.zeros((1, 65)), 3, cv2.GC_INIT_WITH_MASK)
            fg = ((gc == cv2.GC_FGD) | (gc == cv2.GC_PR_FGD)).astype(np.float32)
            prob = cv2.GaussianBlur(cv2.resize(fg, (w, h), interpolation=cv2.INTER_LINEAR), (0, 0), 1.2)
    except cv2.error:
        pass
    return np.clip(prob * 255.0, 0, 255).astype(np.uint8)


@dataclass
class _Source:
    family: str                 # khóa họ phiếu: khóa mô hình, "OpenCV", "Đường biên"
    label: str                  # tên ngắn hiển thị
    weight: float
    kind: str                   # "ai" | "geo"
    quads: list = field(default_factory=list)   # [(khung toạ độ ảnh gốc đã sắp xếp, điểm tự chấm)]


def _to_bgr(img: np.ndarray) -> np.ndarray:
    if img.ndim == 2:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    if img.shape[2] == 4:
        return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    return img


def _geometry_factor(quad, issues: list, expected: Optional[float]) -> float:
    f = 1.0
    for code, _ in issues:
        if code == "invalid":
            f = 0.0
        elif code == "outside":
            f *= 0.35
        elif code == "degenerate":
            f *= 0.15
        elif code == "skew":
            f *= 0.6
    if expected and f > 0:
        dev = abs(_estimate_aspect(quad) / expected - 1.0)
        f *= max(0.3, math.exp(-(dev ** 2) / (2 * 0.15 ** 2)))
    return f


class _Scene:
    """Dữ liệu dùng chung để chấm điểm mọi khung bằng cùng một thước (ở độ phân giải thu nhỏ)."""

    def __init__(self, image: np.ndarray, template_name: str):
        self.image = image
        self.template_name = template_name
        self.expected = _expected_aspect(template_name)
        small, self.scale = _resize_for_detection(image, 800)
        self.small = _to_bgr(small)
        self.h, self.w = self.small.shape[:2]
        self.edges = _build_support_edges(self.small, dilate=True)
        blur = cv2.GaussianBlur(self.small, (0, 0), 1.5)
        self.lab = cv2.cvtColor(blur.astype(np.float32) / 255.0, cv2.COLOR_BGR2Lab)
        self.prob: Optional[np.ndarray] = None      # mặt nạ đồng thuận (0..1) từ các mô hình mask
        self.bgd: Optional[np.ndarray] = None       # khoảng cách tới màu nền (None = không có mô hình nền)
        self._refined: dict = {}

    def _bgfit(self, qs: np.ndarray) -> Optional[float]:
        """Dải ngay NGOÀI khung phải là nền, dải ngay TRONG khung phải KHÔNG phải nền.
        Khung nhỏ hơn giấy tờ (ngoài vẫn là giấy tờ) hoặc lớn hơn (trong vẫn là nền) đều bị trừ điểm."""
        poly = np.zeros((self.h, self.w), np.uint8)
        cv2.fillConvexPoly(poly, np.round(qs).astype(np.int32), 1)
        k = _odd(0.025 * min(self.h, self.w))
        ker = np.ones((k, k), np.uint8)
        outer = (cv2.dilate(poly, ker) - poly) > 0
        inner = (poly - cv2.erode(poly, ker)) > 0
        if outer.sum() < 20 or inner.sum() < 20:
            return None                                   # khung sát mép ảnh: không đủ dữ kiện
        return 0.5 * float((self.bgd[outer] < 1.2).mean()) + 0.5 * float((self.bgd[inner] > 1.5).mean())

    def refine(self, q: np.ndarray) -> np.ndarray:
        """Snap vào cạnh theo CÙNG MỘT quy tắc cho mọi nguồn (trước đây chỉ vài nguồn được snap)."""
        key = np.round(np.asarray(q, np.float32), 1).tobytes()
        if key not in self._refined:
            self._refined[key] = _snap_final(self.image, np.asarray(q, np.float32)).astype(np.float32)
        return self._refined[key]

    def set_masks(self, masks: list) -> None:
        """masks: [(mặt nạ uint8 0..255, trọng số)] -> trung bình có trọng số."""
        if not masks:
            self.prob = None
            return
        w = np.array([m[1] for m in masks], np.float32)
        w /= float(w.sum())
        stack = np.stack([m[0].astype(np.float32) / 255.0 for m in masks])
        self.prob = np.tensordot(w, stack, axes=1).astype(np.float32)

    def fused_mask_u8(self) -> np.ndarray:
        return np.clip(self.prob * 255.0, 0, 255).astype(np.uint8)

    def _lab_at(self, pts: np.ndarray) -> np.ndarray:
        mx = pts[:, 0].reshape(1, -1).astype(np.float32)
        my = pts[:, 1].reshape(1, -1).astype(np.float32)
        return cv2.remap(self.lab, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)[0]

    def _contrast(self, q: np.ndarray) -> float:
        """Tỉ lệ điểm dọc 4 cạnh mà màu phía trong và phía ngoài cạnh thật sự khác nhau."""
        band = max(3.0, 0.012 * min(self.h, self.w))
        ts = np.linspace(0.08, 0.92, 40)
        cen = q.mean(axis=0)
        fr = []
        for i in range(4):
            a, b = q[i], q[(i + 1) % 4]
            d = b - a
            n = np.array([-d[1], d[0]], np.float32) / max(float(np.linalg.norm(d)), 1e-6)
            if float(np.dot(cen - (a + b) / 2.0, n)) < 0:
                n = -n                                  # n hướng vào trong
            base = a[None, :] + ts[:, None] * d[None, :]
            pin, pout = base + n[None, :] * band, base - n[None, :] * band
            de = np.linalg.norm(self._lab_at(pin) - self._lab_at(pout), axis=1)
            hit = (de > 7.0).astype(np.float32)
            outside = ~((pout[:, 0] >= 0) & (pout[:, 0] <= self.w - 1) & (pout[:, 1] >= 0) & (pout[:, 1] <= self.h - 1))
            hit[outside] = 0.5                          # cạnh sát mép ảnh: không đủ dữ kiện, trung lập
            fr.append(float(hit.mean()))
        return 0.6 * float(np.mean(fr)) + 0.4 * float(np.min(fr))

    def features(self, q_full: np.ndarray) -> dict:
        qs = np.asarray(q_full, np.float32) * self.scale
        sup = _side_support(qs, self.edges)
        feats = {"edge": 0.6 * float(np.mean(sup)) + 0.4 * float(np.min(sup)), "contrast": self._contrast(qs)}
        if self.prob is not None:
            poly = np.zeros((self.h, self.w), np.float32)
            cv2.fillConvexPoly(poly, np.round(qs).astype(np.int32), 1.0)
            inter = float((self.prob * poly).sum())
            union = float(self.prob.sum() + poly.sum() - inter)
            feats["mask"] = inter / max(union, 1.0)
        if self.bgd is not None:
            bf = self._bgfit(qs)
            if bf is not None:
                feats["bgfit"] = bf
        return feats

    def score(self, q_full: np.ndarray, self_score: float, vote_share: float):
        issues = quad_issues(q_full, self.image.shape, self.expected, self.template_name)
        f = _geometry_factor(q_full, issues, self.expected)
        if f <= 0.0:
            return 0.0, {}, issues
        feats = self.features(q_full)
        h, w = self.image.shape[:2]
        x, y = q_full.T
        near_border = (x <= 1) | (x >= w - 2) | (y <= 1) | (y >= h - 2)
        if near_border.any():
            issues.append(("rim", "Khung chạm mép ảnh · kiểm tra phần bị cắt thiếu"))
        if near_border.sum() >= 3 and feats["edge"] < .1:
            return 0.0, {}, issues
        feats["vote"] = float(vote_share)
        feats["self"] = float(self_score)
        num = sum(FEATURE_WEIGHTS[k] * v for k, v in feats.items())
        den = sum(FEATURE_WEIGHTS[k] for k in feats)
        return float(min(1.0, max(0.0, num / den * f / SCORE_SCALE))), feats, issues


def _vote_share(q: np.ndarray, sources: list) -> tuple:
    """Tỉ lệ phiếu theo trọng số: mỗi nguồn (kể cả nguồn không tìm được gì) chỉ có MỘT phiếu."""
    total = sum(s.weight for s in sources)
    if total <= 0:
        return 0.0, []
    voters = [s for s in sources if any(quad_iou(q, sq) >= VOTE_IOU for sq, _ in s.quads)]
    return sum(s.weight for s in voters) / total, [s.label for s in voters]


def _weighted_quad(quads: list, weights: list) -> np.ndarray:
    stack = np.stack([np.asarray(q, np.float64) for q in quads])
    w = np.asarray(weights, np.float64)
    if len(quads) <= 2:
        return ((stack * w[:, None, None]).sum(axis=0) / w.sum()).astype(np.float32)
    out = np.zeros((4, 2), np.float64)
    for i in range(4):
        for j in range(2):
            v = stack[:, i, j]
            order = np.argsort(v)
            cw = np.cumsum(w[order])
            out[i, j] = v[order[min(int(np.searchsorted(cw, 0.5 * cw[-1])), len(v) - 1)]]
    return out.astype(np.float32)


def _make_fused(sources: list) -> list:
    """Gom các khung của các nguồn KHÁC NHAU đồng ý nhau (IoU >= VOTE_IOU) rồi trộn thành một khung."""
    items = [(s, q, sc) for s in sources for q, sc in s.quads]
    items.sort(key=lambda t: -(t[2] * t[0].weight))
    seen, out = set(), []
    for _s0, q0, _ in items:
        members: dict = {}
        for s, q, sc in items:
            if quad_iou(q0, q) >= VOTE_IOU:
                cur = members.get(s.family)
                if cur is None or sc > cur[1]:
                    members[s.family] = (q, sc, s.weight)
        if len(members) < 2:
            continue
        key = frozenset(members)
        if key in seen:
            continue
        seen.add(key)
        ms = list(members.values())
        quad = _safe_order(_weighted_quad([m[0] for m in ms], [m[2] * max(m[1], 0.05) for m in ms]))
        if quad is None:
            continue
        self_score = sum(m[1] * m[2] for m in ms) / sum(m[2] for m in ms)
        out.append((quad, float(self_score), f"Tổng hợp {len(ms)}/{len(sources)}"))
    return out


def _snap_final(image: np.ndarray, q: np.ndarray) -> np.ndarray:
    try:
        snapped, supports = _snap_quad_to_edges(image, q, band_ratio=0.008, max_shift_ratio=0.015)
        if np.mean(supports) >= 0.50 and 0.90 <= (_polygon_area(snapped) / max(_polygon_area(q), 1.0)) <= 1.10:
            return snapped
    except (DocumentScanError, cv2.error, ValueError):
        pass
    return q


def _build_candidates(scene: _Scene, sources_raw: list, masks: dict, history=None) -> list:
    scene.set_masks(list(masks.values()))
    sources = [_Source(s.family, s.label, s.weight, s.kind, [(scene.refine(q), sc) for q, sc in s.quads]) for s in sources_raw]
    hyps = []
    for s in sources:
        tag = " (AI)" if s.kind == "ai" else ""
        for q, sc in s.quads:
            hyps.append((q, sc, f"{s.label}{tag}"))
    hyps += _make_fused(sources)
    if len(masks) >= 2 and scene.prob is not None:
        try:
            r = _extract_quad_from_ai_mask(scene.fused_mask_u8(), scene.small, 0.025, scene.expected, snap=False)
        except (DocumentScanError, cv2.error, ValueError):
            r = None
        if r is not None:
            hyps.append((scene.refine((r[0] / scene.scale).astype(np.float32)), float(r[1]), f"Mặt nạ tổng hợp ({len(masks)})"))

    def make(q, sc, method, vs, voters):
        adj, feats, issues = scene.score(q, sc, vs)
        return Candidate(np.asarray(q, np.float32), float(sc), method, adj, max(0, len(voters) - 1), issues, float(vs), voters, feats)

    cands = []
    for q, sc, method in hyps:
        vs, voters = _vote_share(q, sources)
        cands.append(make(q, sc, method, vs, voters))
    cands = [c for c in cands if c.adj > 0.0]
    cands.sort(key=lambda c: c.adj, reverse=True)
    if history and cands:
        # The displayed score can saturate at 1. Only break close contests
        # between overlapping frames. Never change the auto-save score.
        leader = cands[0]
        def rank(c):
            if leader.adj-c.adj > .08 or quad_iou(c.quad, leader.quad) < .76:
                return c.adj
            support = [history.get(s.family, 1.) for s in sources if s.quads
                       and quad_iou(c.quad, max(s.quads, key=lambda item: item[1])[0]) >= .97]
            reliability = sum(support) / len(support) if support else 1.
            return c.adj + min(.08, .20*max(0., reliability-1.))
        cands.sort(key=rank, reverse=True)
    kept: list = []
    for c in cands:
        if any(quad_iou(c.quad, k.quad) > 0.92 for k in kept):
            continue
        kept.append(c)
    kept = kept[:6]

    if sum(1 for s in sources if s.quads) > 1:
        for c in kept:
            if c.agree == 0:
                c.issues.append(("consensus", "chưa có nguồn nào khác xác nhận khung này"))
    return kept


def _ai_mask(small_bgr: np.ndarray, key: str) -> np.ndarray:
    from rembg import remove

    session = _get_rembg_session(key)
    pil_in = Image.fromarray(cv2.cvtColor(small_bgr, cv2.COLOR_BGR2RGB))
    mask = np.array(remove(pil_in, session=session, only_mask=True))
    if mask.ndim == 3:
        mask = mask[:, :, 0]
    return mask.astype(np.uint8)


def _run_geometric(scene: _Scene, sources: list, notes: list) -> None:
    s = _Source("OpenCV", "OpenCV", GEO_WEIGHTS["OpenCV"], "geo")
    try:
        r = _detect_with_opencv(scene.image, 0.025, scene.template_name)
        if r is not None:
            q = _safe_order(r[0])
            if q is not None:
                s.quads.append((q, float(r[1])))
        sources.append(s)
    except Exception as exc:
        notes.append(f"OpenCV: {exc}")
    s = _Source("Đường biên", "Đường biên", GEO_WEIGHTS["Đường biên"], "geo")
    try:
        for c in sorted(_contour_candidates(scene.image, scene.template_name), key=lambda c: -c.score)[:6]:
            s.quads.append((c.quad, float(c.score)))
        sources.append(s)
    except Exception as exc:
        notes.append(f"Đường biên: {exc}")


def _run_background(scene: _Scene, sources: list, masks: dict, notes: list) -> None:
    """Nguồn "Nền": học màu nền từ viền ảnh, chủ thể là phần còn lại. Không cần mô hình AI."""
    try:
        d, purity = _estimate_background(scene.small)
        if purity < BG_MIN_PURITY:
            notes.append("Nền: viền ảnh không đồng nhất (giấy tờ chạm mép hoặc nền lộn xộn), bỏ qua mô hình nền.")
            return
        scene.bgd = d
        mask = _background_mask(scene.small, d)
        masks["__nen__"] = (mask, BG_WEIGHT)
        src = _Source("Nền", "Nền", BG_WEIGHT, "geo")
        r = _extract_quad_from_ai_mask(mask, scene.small, 0.025, scene.expected, snap=False)
        if r is not None:
            q = _safe_order(r[0] / scene.scale)
            if q is not None:
                src.quads.append((q, float(r[1])))
        else:
            notes.append("Nền: không tách được chủ thể khỏi nền.")
        sources.append(src)
    except Exception as exc:
        notes.append(f"Nền: {exc}")


def _run_ai(scene: _Scene, key: str, sources: list, masks: dict, notes: list) -> None:
    spec = MODEL_SPECS.get(key, {"label": key, "kind": "mask", "weight": 1.0})
    src = _Source(key, spec["label"], float(spec["weight"]), "ai")
    try:
        quad, score = None, 0.0
        if spec["kind"] == "corners":
            r = _detect_with_docaligner(scene.image, 0.025, scene.template_name, snap=False)
            if r is not None:
                quad, score = _safe_order(r[0]), float(r[1])
        else:
            mask = _ai_mask(scene.small, key)
            if mask.shape[:2] != (scene.h, scene.w):
                mask = cv2.resize(mask, (scene.w, scene.h), interpolation=cv2.INTER_LINEAR)
            masks[key] = (mask, float(spec["weight"]))
            r = _extract_quad_from_ai_mask(mask, scene.small, 0.025, scene.expected, snap=False)
            if r is not None:
                quad, score = _safe_order(r[0] / scene.scale), float(r[1])
        if quad is None:
            notes.append(f"{spec['label']} không tìm được khung.")
        else:
            src.quads.append((quad, score))
        sources.append(src)          # không tìm được gì vẫn tính là một phiếu "không"
    except Exception as exc:         # thiếu rembg, lỗi mô hình...
        notes.append(f"{spec['label']}: {exc}")


def _is_confident(cands: list) -> bool:
    return bool(cands) and cands[0].adj >= CONFIDENT_ADJ and cands[0].votes >= CONFIDENT_VOTE and not cands[0].issues


def gather_candidates(image: np.ndarray, template_name: str, model_key: str):
    """Chạy các nguồn, bỏ phiếu, trộn khung, chấm bằng một thước chung. Trả về (danh sách Candidate, ghi chú)."""
    adaptive = model_key == "adaptive"
    if adaptive:
        model_key = "ensemble"
    notes: list[str] = []
    try:
        scene = _Scene(image, template_name)
    except DocumentScanError as exc:
        return [], [str(exc)]
    sources: list = []
    masks: dict = {}

    _run_geometric(scene, sources, notes)
    try:
        quad, score, method = find_document_quad(scene.image)
        sources.append(_Source("scanner", method, 0.7, "geo", [(quad, score)]))
    except DocumentScanError:
        pass
    except (ValueError, cv2.error) as exc:
        notes.append(f"Scanner: {exc}")
    if USE_BACKGROUND:
        _run_background(scene, sources, masks, notes)           # suy ra chủ thể từ nền, không cần AI
    keys = _ai_keys_for(model_key)
    if model_key == "ensemble":
        rgb = cv2.cvtColor(scene.small, cv2.COLOR_BGR2RGB)
        for model in models.active():
            # Do not bypass the manual review policy for experimental adapters.
            if model.review_only:
                continue
            try:
                mask = models.segment(rgb, model)
                masks[model.key] = (mask, 1.0)
                result = _extract_quad_from_ai_mask(mask, scene.small, 0.025, scene.expected, snap=False)
                source = _Source(model.key, model.key, 1.0, "ai")
                if result is not None:
                    quad = _safe_order(result[0] / scene.scale)
                    if quad is not None:
                        source.quads.append((quad, float(result[1])))
                sources.append(source)
            except Exception as exc:
                notes.append(f"{model.key}: {exc}")
    for key in keys:
        _run_ai(scene, key, sources, masks, notes)
    history = {}
    proposals = {}
    if adaptive:
        from .feedback import weights
        from .ai import _docaligner_corners
        from .document_ai import detect_boxes
        history = weights(template_name)
        docs = models.document_models()
        if "corners" in docs:
            try:
                net = models.session(docs["corners"].path)
                pts = _docaligner_corners(net, scene.small)
                if pts is None and "boxes" in docs:
                    # Boxes locate a search region, never count them as precise corners.
                    boxes = detect_boxes(models.session(docs["boxes"].path), scene.small)
                    if len(boxes) == 1:
                        (x,y,w,h), _ = boxes[0]
                        left, top = max(0,int(x-.1*w)), max(0,int(y-.1*h))
                        roi = scene.small[top:int(y+1.1*h), left:int(x+1.1*w)]
                        pts = _docaligner_corners(net, roi)
                        if pts is not None:
                            pts += np.float32([left,top])
                if pts is not None:
                    q = _safe_order(pts/scene.scale)
                    if q is not None and not quad_issues(q, image.shape, None):
                        sources.append(_Source("docaligner", "DocAligner", 1., "ai", [(q,.9)]))
            except Exception as exc:
                notes.append(f"DocAligner: {exc}")
        used = {src.family for src in sources}
        for key, spec in MODEL_SPECS.items():
            if spec["tier"] > 0 and key not in used and _ai_ready(key)[0]:
                _run_ai(scene, key, sources, masks, notes)
        for src in sources:
            if src.quads:
                proposals[src.family] = max(src.quads, key=lambda pair: pair[1])[0].copy()
                src.weight *= history.get(src.family, 1.)
        if history:
            notes.insert(0, "Đã dùng trọng số từ các khung đã lưu.")
    cands = _build_candidates(scene, sources, masks, history)

    if model_key == "ensemble" and not adaptive:
        extra = [k for k, v in MODEL_SPECS.items() if v["tier"] > 0 and k not in keys and _ai_ready(k)[0]]
        if extra and not _is_confident(cands):
            for key in extra:
                _run_ai(scene, key, sources, masks, notes)
            cands = _build_candidates(scene, sources, masks)
    for candidate in cands:
        candidate.proposals = proposals
        candidate.source = "adaptive" if adaptive else model_key
        candidate.issues.append(("review", "Kiểm tra khung trước khi lưu"))
    return cands, notes
