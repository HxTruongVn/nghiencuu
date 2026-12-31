import cv2
import numpy as np
import time
from . import models
from .geometry import Candidate,quad_issues
from .boundaries import solve
from .solver import propose
from .documents import separate_documents

class DetectionNotes(list):
    """Keep the original two-value detector API, including incomplete edges."""
    def __init__(self,result):
        super().__init__([result['status']])
        self.graph={k:result[k] for k in ('lines','corners','quad')}
        for key in ('border','excluded'):
            pts=result[key]
            self.graph[key]=pts[::max(1,len(pts)//150)]

def detect_mask(rgb,model,template,custom=None):
    start=time.perf_counter()
    alpha=models.segment(rgb,model)
    elapsed=time.perf_counter()-start
    group = separate_documents(rgb, model.key, alpha)
    if group:
        if model.review_only:
            for candidate in group:
                candidate.issues.append(("trial", "Mô hình thử nghiệm · cần xác nhận"))
        return group, [group[0].issues[0][1]]
    result=solve(rgb,alpha,127)
    propose(result,alpha,template,custom)
    notes=DetectionNotes(result)
    notes[0]=model.key+' · '+notes[0]
    if not result['quad']:
        return [],notes
    q=np.float32(result['quad'])
    h,w=alpha.shape
    support=min(item['support'] for item in result['lines'])
    overlap=float(result['visible_iou'])
    issues=[(k,t) for k,t in quad_issues(q,alpha.shape,None) if k!='outside']
    if result.get('inferred'):
        issues.append(('inferred','Kiểm tra cạnh ước lượng trước khi lưu'))
    if model.review_only:
        issues.append(('trial','Mô hình thử nghiệm · cần xác nhận'))
    if np.any((q<0)|(q>[w-1,h-1])):
        issues.append(('partial','Góc ngoài ảnh · kiểm tra phần bù trắng'))
    elif result['border']:
        issues.append(('rim','Viền sát mép ảnh · cần duyệt'))
    if support<.60:
        issues.append(('weak','Cạnh yếu · cần duyệt'))
    if overlap<.90:
        issues.append(('mask','Khung chưa khớp vùng tách'))
    score=.75*overlap+.25*support
    feats={'mask_iou':overlap,'min_support':support,'mask_threshold':127,
           'inference_seconds':elapsed,'inferred':float(result.get('inferred',False))}
    candidate=Candidate(q,score,'Khung đề xuất',adj=score,issues=issues,feats=feats)
    candidate.source=model.key
    return [candidate],notes
