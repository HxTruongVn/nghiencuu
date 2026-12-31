"""Benchmark ảnh có nhãn. Chạy độc lập với GUI, không tải model, không sửa ảnh.
python -m tools.benchmark [--dataset ~/HxTruong_Dataset] [--output benchmark.json]
"""
from __future__ import annotations
import argparse
import json
import time
from pathlib import Path
import numpy as np
from studio.detect.geometry import quad_iou, order_points
from studio.detect.documents import document_group
from studio.detect.pipeline import gather_candidates, can_auto_save
from studio.imaging.files import read_image
from tools.synthetic_cases import cases


def dataset_cases(root):
    for path in sorted((root / "labels").glob("*.json")):
        label = json.loads(path.read_text(encoding="utf-8"))
        # Original app stores coordinates in the resized labeled image.
        img = read_image(root / label["image"])
        if (img.shape[1], img.shape[0]) != (label["width"], label["height"]):
            raise ValueError(f"Kích thước nhãn không khớp ảnh: {path.name}")
        if label.get("schema_version") == 3:
            docs = label["documents"]
            keys = [str(i+1) for i in range(label["document_count"])]
            if not keys or set(docs) != set(keys):
                print(f"Bỏ qua nhóm chưa duyệt đủ: {path.stem}")
                continue
            truth = np.stack([order_points(docs[k]["quad"]) for k in keys])
        else:
            truth = order_points(label["quad"])
        yield path.stem, img, truth, label.get("template","Original ratio")


def default_cases():
    for name, img, truth in cases():
        if name == "two_documents":
            truth = np.float32([[[x,y],[x+320,y],[x+320,y+400],[x,y+400]]
                                for x,y in ((75,140), (540,160))])
        yield name, img, truth, "CCCD"


def measure(cands, truth, diag):
    # Alternative fits for a single page count as one detection.
    predictions = cands if document_group(cands) else cands[:1]
    targets = [] if truth is None else np.asarray(truth).reshape(-1,4,2)
    pairs = []
    for i, target in enumerate(targets):
        target = order_points(target)
        for j, c in enumerate(predictions):
            q = order_points(c.quad)
            error = min(float(np.max(np.linalg.norm(q-np.roll(target,k,axis=0),axis=1)))
                        for k in range(4))
            overlap = quad_iou(q, target)
            if overlap >= .5:
                pairs.append(dict(target=i, prediction=j, iou=overlap, error_px=error,
                                  correct=overlap >= .95 and error <= .02 * diag))
    used, matched = set(), {}
    for pair in sorted(pairs, key=lambda v: (v["correct"], v["iou"]), reverse=True):
        i, j = pair["target"], pair["prediction"]
        if i not in matched and j not in used:
            matched[i] = pair
            used.add(j)
    return dict(expected=len(targets), detected=len(predictions), matches=list(matched.values()),
                accurate=sum(p["correct"] for p in matched.values()))


def benchmark(samples, model="auto", threshold=.90):
    rows=[]
    for name,image,truth,template in samples:
        t=time.perf_counter()
        cands,notes=gather_candidates(image,template,model)
        c=cands[0] if cands else None
        diag=float(np.hypot(*image.shape[:2]))
        metrics = measure(cands, truth, diag)
        matches = metrics["matches"]
        single = truth is not None and metrics["expected"] == 1
        iou = min((p["iou"] for p in matches), default=None)
        if single and c:
            iou = quad_iou(c.quad, np.asarray(truth).reshape(4,2))
        err = max((p["error_px"]/diag for p in matches), default=None)
        correct = truth is not None and metrics["accurate"] == metrics["expected"] == metrics["detected"]
        auto=can_auto_save(c,threshold)
        rows.append(dict(**metrics, name=name, template=template, truth_available=truth is not None,
                         candidates=len(cands), top_iou=iou, max_corner_error=err,
                         best_candidate_iou=max((quad_iou(x.quad,np.asarray(truth).reshape(4,2)) for x in cands), default=0.) if single else None,
                         score=c.adj if c else None, auto=auto, correct=correct,
                         issues=c.issues if c else [], notes=notes, seconds=round(time.perf_counter()-t,3),
                         proposals=[{"quad":x.quad.tolist(),"score":x.adj,"method":x.method,"features":x.feats,"issues":x.issues} for x in cands]))
    n=len(rows)
    auto=sum(x["auto"] for x in rows)
    right=sum(x["auto"] and x["correct"] for x in rows)
    labeled = [r for r in rows if r["truth_available"]]
    return dict(labeled_images=len(labeled),
                documents=sum(r["expected"] for r in labeled),
                accurate_documents=sum(r["accurate"] for r in labeled),
                missed=sum(r["expected"]-len(r["matches"]) for r in labeled),
                extra=sum(r["detected"]-len(r["matches"]) for r in labeled),
                total=n,auto_saved=auto,correct_auto=right,incorrect_auto=auto-right,
                auto_coverage=auto/n if n else None, auto_precision=right/auto if auto else None,
                top_correct=sum(x["correct"] for x in rows), threshold=threshold, model=model, cases=rows)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset",type=Path)
    parser.add_argument("--model",default="auto")
    parser.add_argument("--threshold",type=float,default=.90)
    parser.add_argument("--output",type=Path,default=Path("benchmark.json"))
    args=parser.parse_args()
    if not 0 <= args.threshold <= 1:
        parser.error("Threshold ngoài 0..1")
    if args.model == "document":
        from studio.detect import models
        from studio.detect.document_ai import validate
        available = models.document_models()
        if len(available) != 2:
            parser.error("Cần bật cả YOLO11 và DocAligner để đo AI. Dùng --model opencv để đo riêng OpenCV.")
        for adapter, model in available.items():
            validate(models.session(model.path), adapter)
    samples=dataset_cases(args.dataset) if args.dataset else default_cases()
    result=benchmark(samples,args.model,args.threshold)
    if not result["total"]:
        parser.error("Không tìm thấy nhãn.")
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    for r in result["cases"]:
        iou="—" if r["top_iou"] is None else f"{r['top_iou']:.3f}"
        score="—" if r["score"] is None else f"{r['score']:.3f}"
        print(f"{r['name']:24s} IoU {iou:5} score {score:5} {'AUTO' if r['auto'] else 'REVIEW'}  {r['seconds']:.3f}s")
    print({k:v for k,v in result.items() if k!="cases"})

if __name__=="__main__":
    main()

