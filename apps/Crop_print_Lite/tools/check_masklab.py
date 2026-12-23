"""Run from app root with python -m tools.check_masklab PATH_TO_SCANIC_TESTIMAGES"""
import sys,json
from pathlib import Path
import cv2
import numpy as np
from studio.detect.pipeline import gather_candidates,can_auto_save
from studio.detect.geometry import quad_iou

def run(root, model="auto"):
    labels=json.loads((root/'ground-truth.json').read_text())['images']
    for f in sorted(root.iterdir()):
        if f.name not in labels:continue
        image=cv2.imread(str(f),cv2.IMREAD_COLOR|cv2.IMREAD_IGNORE_ORIENTATION)
        q=np.float32([[pt['x'],pt['y']] for pt in labels[f.name]['corners'].values()])
        for key in [model]:
            cs,notes=gather_candidates(image,'Original ratio',key)
            iou=round(quad_iou(cs[0].quad,q),4) if cs else '-'
            print(f.name,cs[0].source if cs else key,iou,'AUTO' if cs and can_auto_save(cs[0],.90) else 'REVIEW',notes[0],flush=True)
if __name__=='__main__':run(Path(sys.argv[1]),sys.argv[2] if len(sys.argv)>2 else "auto")
