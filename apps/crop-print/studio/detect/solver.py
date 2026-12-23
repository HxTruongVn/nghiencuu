"""Infer only a review proposal from two or three sides close to the image frame."""
import numpy as np
import cv2
from .boundaries import ordered, cross
from studio.config import TEMPLATE_DIMENSIONS_MM

def propose(result,alpha,template,custom=None):
    if result['quad'] or result['status'].startswith('Nhiều'):
        return
    if len(result['lines']) == 3:
        return propose_three(result,alpha,custom or TEMPLATE_DIMENSIONS_MM.get(template))
    if len(result['lines']) != 2:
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

def propose_three(result, alpha, dims):
    """Estimate a fourth side only if the mask extends to the missing frame edge."""
    from itertools import combinations
    lines = [np.asarray(item['coeff']) for item in result['lines']]
    i,j = min(combinations(range(3),2),key=lambda ij:lines[ij[0]][:2] @ lines[ij[1]][:2])
    a,b,base = lines[i], lines[j], lines[3-i-j]
    if a[:2]@b[:2] > -.93 or max(abs(a[:2]@base[:2]),abs(b[:2]@base[:2])) > .32:
        return
    u,v = cross(a,base),cross(b,base)
    if u is None or v is None:
        return
    h,w = alpha.shape
    normal = base[:2]
    axis = int(np.argmax(abs(normal)))
    if abs(normal[axis]) < .94:
        return
    # Measure actual foreground where the two opposite sides reach the frame.
    mask = alpha if axis==0 else alpha.T
    if normal[axis] < 0:
        mask = mask[:,::-1]
    band = max(3,round(.025*min(w,h)))
    if (mask[:,-band:]>127).mean() < .26:
        return
    edge = np.zeros(3)
    edge[axis] = 1.
    edge[2] = -(mask.shape[1]-1) if normal[axis]>0 else 0.
    r,s = cross(a,edge),cross(b,edge)
    if r is None or s is None:
        return
    visible = np.linalg.norm((r+s-u-v)/2)
    width = (np.linalg.norm(u-v)+np.linalg.norm(r-s))/2
    if width < .25*min(w,h) or visible < .32*mask.shape[1]:
        return
    reason = 'mép ảnh'
    if dims:
        ratio = max(dims)/min(dims)
        expected = width*(ratio if visible >= width else 1/ratio)
        if .92*visible <= expected <= 1.28*visible:
            # Extend past the photo only when the destination supports it.
            missing = np.r_[normal,base[2]-expected]
            ru,sv = cross(a,missing),cross(b,missing)
            if ru is not None and sv is not None:
                if normal[axis]*(ru[axis]-r[axis])>0:r=ru
                if normal[axis]*(sv[axis]-s[axis])>0:s=sv
                reason = 'khổ đích và mép ảnh'
    q=ordered([u,v,s,r])
    if q is None or np.any(q < [-.35*w,-.35*h]) or np.any(q > [1.35*w,1.35*h]):
        return
    pred=np.zeros_like(alpha)
    cv2.fillConvexPoly(pred,np.rint(q).astype('i'),255)
    fg=alpha>127
    overlap=float(np.count_nonzero(fg & (pred>0))/max(1,np.count_nonzero(fg | (pred>0))))
    if overlap < .85:
        return
    result.update(quad=q.tolist(),corners=q.tolist(),inferred=True,visible_iou=overlap,
                  status='3 cạnh đo được · 1 cạnh ước lượng theo '+reason)
