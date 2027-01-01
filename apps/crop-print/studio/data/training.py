from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
import cv2
import numpy as np
from studio.config import DATASET_MAX_SIDE
from studio.detect.geometry import order_points, quad_iou


def log_training_sample(dataset_dir: Path, src_path: Path, img: np.ndarray, quad: np.ndarray, *,
                        template: str, touched: bool, cands: list, model_key: str,
                        group_id="", group_size=0, document=0, rotation=0, page_number=0) -> Path:
    """Ghi ảnh (thu nhỏ) + 4 góc bạn đã xác nhận ra `dataset_dir` để sau này huấn luyện mô hình riêng.
    images/<tên>.jpg + labels/<tên>.json (toạ độ theo ảnh đã thu nhỏ). Lưu lại cùng tên sẽ ghi đè (không trùng lặp)."""
    if group_id:
        if not 1 <= document <= group_size:
            raise ValueError("Số thứ tự tài liệu không hợp lệ")
        # Restore original orientation before sharing a label across rotated rows.
        quad = order_points(quad)
        for _ in range((rotation // 90) % 4):
            quad = np.column_stack((quad[:, 1], img.shape[1] - 1 - quad[:, 0]))
            img = np.rot90(img)
        img = np.ascontiguousarray(img)
    h, w = img.shape[:2]
    s = min(1.0, DATASET_MAX_SIDE / float(max(h, w)))
    small = img if s >= 1.0 else cv2.resize(img, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
    q = order_points(quad)
    sx, sy = small.shape[1] / w, small.shape[0] / h
    scale_xy = np.array([sx, sy], dtype=np.float32)
    key = hashlib.sha1(f"{Path(src_path).resolve()}|{w}x{h}".encode("utf-8", "ignore")).hexdigest()[:8]
    page_suffix = f"_p{page_number:03d}" if page_number else ""
    stem = f"{re.sub(r'[^0-9A-Za-z_-]+', '_', Path(src_path).stem)[:40]}_{key}{page_suffix}"
    img_dir, lab_dir = dataset_dir / "images", dataset_dir / "labels"
    img_dir.mkdir(parents=True, exist_ok=True)
    lab_dir.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 92])
    if not ok:
        raise ValueError("không mã hoá được ảnh")
    if group_id:
        # Each split has its own set. Never combine a partial review with an older one.
        key = hashlib.sha256(group_id.encode() + buf.tobytes()).hexdigest()[:16]
        stem += "_group_" + key
        path = lab_dir / f"{stem}.json"
        if path.exists():
            label = json.loads(path.read_text(encoding="utf-8"))
        else:
            buf.tofile(str(img_dir / f"{stem}.jpg"))
            label = dict(schema_version=3, image=f"images/{stem}.jpg", width=small.shape[1],
                         height=small.shape[0], document_count=group_size, documents={},
                         template="Original ratio")
        label["documents"][str(document)] = dict(quad=(q * scale_xy).round(2).tolist(),
                                                 template=template, touched=bool(touched))
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(label, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)
        return path
    buf.tofile(str(img_dir / f"{stem}.jpg"))
    best = cands[0] if cands else None
    label = {
        "schema_version": 2,
        "detector": (best.source or model_key) if best else model_key,
        "image": f"images/{stem}.jpg",
        "source": Path(src_path).name, "page_suffix": page_suffix,
        "width": int(small.shape[1]), "height": int(small.shape[0]),
        "orig_width": int(w), "orig_height": int(h), "scale": round(float(s), 6),
        "scale_xy": [sx, sy],
        "quad": [[round(float(x), 2), round(float(y), 2)] for x, y in (q * scale_xy)],
        "quad_order": "TL,TR,BR,BL",
        "template": template,
        "touched": bool(touched),
        "model": model_key,
        "auto_method": best.method if best else None,
        "auto_score": round(float(best.adj), 4) if best else None,
        "auto_iou": round(float(quad_iou(best.quad, q)), 4) if best else None,
        "auto_votes": round(float(best.votes), 4) if best else None,
        "candidates": [{"quad": (c.quad * scale_xy).tolist(), "score": float(c.adj),
                        "method": c.method, "issues": c.issues, "features": c.feats,
                        "iou": float(quad_iou(c.quad, q))} for c in cands],
        "auto_feats": {k: round(float(v), 4) for k, v in best.feats.items()} if best else None,
    }
    (lab_dir / f"{stem}.json").write_text(json.dumps(label, ensure_ascii=False, indent=1), encoding="utf-8")
    return lab_dir / f"{stem}.json"
