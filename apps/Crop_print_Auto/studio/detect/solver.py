"""Infer only a review proposal from two opposite sides close to the image frame."""
import numpy as np
import cv2
from .boundaries import ordered, cross
from studio.config import TEMPLATE_DIMENSIONS_MM

def propose(result,alpha,template,custom=None):
    if result['quad'] or len(result['lines'])!=2 or result['status'].startswith('Nhiều'):
        return
    a,b=[np.array(x['coeff']) for x in result['lines']]
    if a[:2]@b[:2]>-.985:return
    h,w=alpha.shape
    vertical=abs(a[0])>.97 and abs(b[0])>.97
    if not vertical and not (abs(a[1])>.97 and abs(b[1])>.97):return
    length,span=(h,w) if vertical else (w,h)
    mask=alpha if vertical else alpha.T
    band=max(3,round(length*.025))
    if min((mask[:band]>127).mean(),(mask[-band:]>127).mean())<.28:return
    axis=np.array([0.,1.] if vertical else [1.,0.])
    def at(t):
        plane=np.r_[axis,-t]
        return cross(a,plane),cross(b,plane)
    u,v=at((length-1)/2)
    width=np.linalg.norm(u-v)
    if width<.3*span:return
    dims=custom or TEMPLATE_DIMENSIONS_MM.get(template)
    extent=length-1
    if dims:
        ratio=max(dims)/min(dims)
        target=width*(ratio if length>=width else 1/ratio)
        if .92*length<=target<=1.18*length:
            extent=max(extent,target)
        else:return
    start=(length-1-extent)/2
    p0,p1=at(start)
    p3,p2=at(start+extent)
    q=ordered([p0,p1,p2,p3])
    if q is None:return
    pred=np.zeros_like(alpha)
    cv2.fillConvexPoly(pred,np.rint(q).astype('i'),255)
    fg=alpha>127
    overlap=float(np.count_nonzero(fg & (pred>0))/max(1,np.count_nonzero(fg | (pred>0))))
    if overlap<.80:return
    result.update(quad=q.tolist(),corners=q.tolist(),inferred=True,visible_iou=overlap,
                  status='2 cạnh đo được · 2 cạnh ước lượng theo '+('khổ đích' if dims else 'mép ảnh'))
