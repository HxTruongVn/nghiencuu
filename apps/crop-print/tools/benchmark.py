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
        yield path.stem, img, order_points(label["quad"]), label.get("template","Original ratio")


def benchmark(samples, model="auto", threshold=.90):
    rows=[]
    for name,image,truth,template in samples:
        t=time.perf_counter()
        cands,notes=gather_candidates(image,template,model)
        c=cands[0] if cands else None
        diag=float(np.hypot(*image.shape[:2]))
        def corner_error(quad):
            if truth is None:
                return None
            q=order_points(quad)
            correct=order_points(truth)
            return min(float(np.max(np.linalg.norm(q-np.roll(correct,i,axis=0),axis=1)))/diag for i in range(4))
        iou=quad_iou(c.quad,truth) if c is not None and truth is not None else None
        err=corner_error(c.quad) if c is not None else None
        # both area overlap and maximum individual corner error
        correct=(iou is not None and iou >= .95 and err <= .02)
        auto=can_auto_save(c,threshold)
        rows.append(dict(name=name, template=template, truth_available=truth is not None,
                         candidates=len(cands), top_iou=iou, max_corner_error=err,
                         best_candidate_iou=max((quad_iou(x.quad,truth) for x in cands), default=0.) if truth is not None else None,
                         score=c.adj if c else None, auto=auto, correct=correct,
                         issues=c.issues if c else [], notes=notes, seconds=round(time.perf_counter()-t,3),
                         proposals=[{"quad":x.quad.tolist(),"score":x.adj,"method":x.method,"features":x.feats,"issues":x.issues} for x in cands]))
    n=len(rows)
    auto=sum(x["auto"] for x in rows)
    right=sum(x["auto"] and x["correct"] for x in rows)
    return dict(total=n,auto_saved=auto,correct_auto=right,incorrect_auto=auto-right,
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
    samples=dataset_cases(args.dataset) if args.dataset else ((n,img,q,"CCCD") for n,img,q in cases())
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
