"""Mask coordinates refer to the EXIF-corrected image. No template prior in fitting."""
import cv2
import numpy as np

def line_fit(points,center):
    dx,dy,x,y=cv2.fitLine(np.float32(points),cv2.DIST_HUBER,0,.01,.01).ravel()
    line=np.array([-dy,dx,dy*x-dx*y],float)
    return line if center@line[:2]+line[2]>=0 else -line

def distance(p,line):
    return p@line[:2]+line[2]

def tangent(line):
    return np.array([line[1],-line[0]])

def snap(rgb,line,points,r):
    # Look only near observed mask support. Reject isolated gradients and text.
    n=line[:2]
    t=tangent(line)
    low,high=np.percentile(points@t,[6,94])
    base=np.linspace(low,high,96)[:,None]*t-n*line[2]
    d=np.arange(-r,r+1)
    xy=np.float32(base[:,None,:]+d[None,:,None]*n)
    profile=cv2.remap(rgb,xy[:,:,0],xy[:,:,1],cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE).astype('f')
    grad=np.linalg.norm(profile[:,2:]-profile[:,:-2],axis=2)
    idx=np.argmax(grad*np.exp(-.85*(d[1:-1]/r)**2),axis=1)
    strong=grad[np.arange(len(idx)),idx]>np.maximum(12,2.5*np.median(grad,axis=1))
    if strong.sum()<45:return line,0.
    chosen=xy[np.arange(len(idx)),idx+1]
    new=line_fit(chosen[strong],base.mean(axis=0)+n*2*r)
    keep=strong & (np.abs(distance(chosen,new))<max(1.7,.14*r))
    if keep.mean()<.50 or new[:2]@n<.985:return line,0.
    new=line_fit(chosen[keep],base.mean(axis=0)+n*2*r)
    # A thin dark halo can produce a high gradient on an otherwise faint edge.
    offset=max(3,r//3)
    steps=np.arange(offset,offset+3)
    xy=np.float32(chosen[keep,None,:]+np.r_[-steps,steps][None,:,None]*new[:2])
    colors=cv2.remap(rgb,xy[:,:,0],xy[:,:,1],cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)
    contrast=np.linalg.norm(np.median(colors[:,:3],axis=1)-np.median(colors[:,3:],axis=1),axis=1)
    support=float(keep.mean())
    if np.median(contrast)<22:
        support=min(support,.50)
    return new,support

def cross(a,b):
    p=np.cross(a,b)
    if abs(p[2])<.20:return None
    return p[:2]/p[2]

def ordered(q):
    q=np.float32(q)
    if q.shape!=(4,2) or not np.isfinite(q).all():return None
    # Preserve cyclic adjacency. A self-intersecting input is invalid.
    if not cv2.isContourConvex(q) or cv2.contourArea(q)<100:return None
    if cv2.contourArea(q,oriented=True)<0:q=q[::-1]
    return np.roll(q,-int(np.argmin(q.sum(axis=1))),axis=0)

def solve(rgb,alpha,level=127):
    h,w=alpha.shape
    side=min(h,w)
    tol=max(2.,.006*side)
    border=max(3,.012*side)
    out=dict(lines=[],corners=[],quad=None,border=[],excluded=[],status='Không đủ dữ liệu')
    binary=cv2.threshold(alpha,int(level),255,cv2.THRESH_BINARY)[1]
    contours=sorted(cv2.findContours(binary,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_NONE)[0],
                    key=cv2.contourArea,reverse=True)
    if not contours or cv2.contourArea(contours[0])<.02*h*w:return out
    multi=len(contours)>1 and cv2.contourArea(contours[1])>.20*cv2.contourArea(contours[0])
    contour=contours[0][:,0].astype(float)
    p=contour[::max(1,len(contour)//2000)]
    center=p.mean(axis=0)
    rim=((p<border)|(p>[w-1-border,h-1-border])).any(axis=1)
    out['border']=p[rim].tolist()
    usable=p[~rim]
    pool=usable.copy()
    rng=np.random.default_rng(71)
    # RANSAC with a one-sided support constraint: an outer edge should
    # not divide the foreground into two large pieces.
    lines=[]
    for _ in range(4):
        if len(pool)<12:break
        best=0
        winner=None
        for i,j in rng.integers(len(pool),size=(220,2)):
            v=pool[i]-pool[j]
            length=np.linalg.norm(v)
            if length<side*.075:continue
            n=np.array([-v[1],v[0]])/length
            if (center-pool[i])@n<0:n=-n
            d=(pool-pool[i])@n
            mask=abs(d)<tol
            if mask.sum()<=best:continue
            if np.mean((p-pool[i])@n < -tol*2.5)>.05:continue
            best=int(mask.sum())
            winner=mask
        if best<max(10,.028*len(p)):break
        line=line_fit(pool[winner],center)
        near=abs(distance(pool,line))<tol*1.6
        pts=pool[near]
        pool=pool[~near]
        if len(pts)<10:continue
        line=line_fit(pts,center)
        if any(line[:2]@a[:2]>.94 for a in lines):continue
        if np.ptp(pts@tangent(line))<.105*side:continue
        line,support=snap(rgb,line,pts,max(4,min(40,round(side*.018))))
        # Some nets hallucinate a narrow background band on a cropped side.
        # Never close the page on a frame-parallel, unsupported mask edge.
        if support==0:
            gaps=np.column_stack((pts[:,0],pts[:,1],w-1-pts[:,0],h-1-pts[:,1]))
            if np.min(np.percentile(gaps,80,axis=0))<max(6,.05*side):
                out['border'].extend(pts.tolist())
                continue
        lines.append(line)
        t=tangent(line)
        ends=np.percentile(pts@t,[1,99])[:,None]*t-line[2]*line[:2]
        out['lines'].append(dict(coeff=line.tolist(),ends=ends.tolist(),support=support))
    if lines:
        rejected=np.min([abs(distance(usable,L)) for L in lines],axis=0)>tol*2.5
        out['excluded']=usable[rejected & (np.minimum(usable,[w-1,h-1]-usable).min(axis=1)>.05*side)].tolist()
    else:out['excluded']=usable.tolist()
    out['status']=f'{len(lines)}/4 cạnh · thiếu dữ kiện, chưa nắn'
    if multi:
        out['status']='Nhiều vùng lớn · cần chọn tài liệu'
        return out
    # Only retain intersections inside all observed half-planes.
    lines.sort(key=lambda L:np.arctan2(L[1],L[0]))
    for i,a in enumerate(lines):
        if len(lines)==2 and i==1:break
        q=cross(a,lines[(i+1)%len(lines)])
        if q is None or np.max(abs(q-center))>2*max(w,h):continue
        if min(distance(q,L) for L in lines)<-tol:continue
        out['corners'].append(q.tolist())
    if len(lines)!=4 or len(out['corners'])!=4:return out
    q=ordered(out['corners'])
    if q is None:return out
    # Compare clipped quadrilateral to the visible exterior; ignore interior holes.
    mask=np.zeros_like(binary)
    cv2.fillConvexPoly(mask,np.int32(np.rint(q)),255)
    binary.fill(0)
    cv2.drawContours(binary,[contours[0]],-1,255,-1)
    overlap=cv2.countNonZero(mask&binary)/max(1,cv2.countNonZero(mask|binary))
    out['visible_iou']=overlap
    if overlap<.82:
        out['status']='Khung lệch vùng nhìn thấy · chưa nắn'
        return out
    out['quad']=q.tolist()
    outside=int(np.any((q<0)|(q>[w-1,h-1]),axis=1).sum())
    out['status']=f'4 cạnh · {outside} góc ngoài ảnh · khớp mask {overlap:.0%}'
    if any(L['support']==0 for L in out['lines']):out['status']+=' · cần kiểm tra biên'
    return out

