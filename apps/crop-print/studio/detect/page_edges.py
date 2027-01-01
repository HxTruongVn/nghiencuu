"""Recover a page that fills the short axis, without assuming a paper format."""
import cv2
import numpy as np

from .geometry import _safe_order, _snap_quad_to_edges, _resize_for_detection, quad_iou, quad_issues


def _boundary(im, start, end, sign):
    """Score sustained colour changes across the page, not thin printed rules."""
    h,w = im.shape[:2]
    x = np.linspace(.12*w,.88*w,64).astype(int)
    gap = max(3,round(w*.015))
    best = None
    for slope in np.linspace(-.14,.14,29):
        centers = np.arange(start,end)
        y = centers[:,None] + np.rint((x-w/2)*slope).astype(int)
        if not len(y):
            continue
        y = np.clip(y,3*gap,h-3*gap-1)
        inside = im[y+sign*gap,x]
        delta = inside - im[y-sign*gap,x]
        far = im[y+sign*3*gap,x] - im[y-sign*3*gap,x]
        # Both distances must show a step in the same channel and direction.
        magnitude = np.minimum(abs(delta),abs(far)) * (delta*far > 0)
        coherent = np.abs(np.median(np.sign(delta)*np.minimum(magnitude,45),axis=1))
        strength = coherent.max(axis=1)
        # Prefer the actual step over other nearby samples on a plateau.
        sharp = np.abs(im[y+1,x]-im[y-1,x]).max(axis=2)
        score = strength + .45*np.minimum(sharp,35).mean(axis=1)
        k = int(score.argmax())
        if strength[k] >= 10 and (best is None or score[k] > best[0]):
            best = float(score[k]), float(centers[k]), float(slope)
    return best


def _corners(image, net):
    from .ai import _docaligner_corners
    w = image.shape[1]
    for fraction in (.18,.23):
        pad = round(fraction*w)
        padded = cv2.copyMakeBorder(image,0,0,pad,pad,cv2.BORDER_REPLICATE)
        raw = _docaligner_corners(net,padded)
        if raw is None:
            continue
        q = _safe_order(raw - np.float32([pad,0]))
        if q is not None and np.ptp(q[:,0]) > .77*w:
            return q
    return None


def page_proposal(image, first, net=None, force=False):
    """Use coordinates in the unpadded image. Never synthesize clipped pixels."""
    original_shape = image.shape
    h,w = image.shape[:2]
    if min(h,w) < 100 or (not force and max(h,w) < 1.5*min(h,w)):
        return None
    rotated = w > h
    if rotated:
        image = cv2.rotate(image, cv2.ROTATE_90_CLOCKWISE)
        h,w = image.shape[:2]
    if image.ndim == 2:
        image = cv2.cvtColor(image,cv2.COLOR_GRAY2BGR)
    elif image.shape[2] == 4:
        image = image[:,:,:3]
    image,scale = _resize_for_detection(image,800)
    h,w = image.shape[:2]
    if min(h,w) < 64:
        return None
    if first is not None and not force:
        # A landscape card on a portrait background is not a full page.
        dx,dy = np.ptp(first,axis=0)
        if (dx if rotated else dy) < .29*h/scale:
            return None
    seed = _corners(image,net) if net is not None else None
    if seed is not None and np.ptp(seed[:,1]) < .40*h:
        return None
    blur = cv2.GaussianBlur(image,(3,3),0).astype(np.float32)
    top = _boundary(blur,round(.04*h),round(.36*h),1)
    bottom = _boundary(blur,round(.64*h),round(.96*h),-1)
    if not top or not bottom or bottom[1]-top[1] < .45*h:
        return None
    if seed is None:
        # Re-evaluate an edge on the backing sheet if its inner colour does
        # not match the body of the document.
        for side in (1,-1):
            boundary = top if side == 1 else bottom
            y = int(boundary[1]) + side * round(.052*w)
            yref = y + side*round(.10*h)
            body = np.median(blur[yref-6:yref+6,w//6:-w//6],axis=(0,1))
            half = max(3,round(.024*w))
            sample = np.median(blur[y-half:y+half+1,w//6:-w//6],axis=(0,1))
            if np.max(abs(sample-body)) > 30:
                if side == 1:
                    top = _boundary(blur,y,round(.38*h),1)
                else:
                    bottom = _boundary(blur,round(.62*h),y,-1)
        if not top or not bottom:
            return None
    if seed is not None:
        def align(line, side, sign):
            center = float(np.mean(side[:,1]))
            if abs(center-line[1]) < .035*h:
                return line
            # A bag, a sheet underneath, or a desk seam can be stronger.
            radius = round(.028*h)
            return _boundary(blur,max(1,round(center)-radius),min(h,round(center)+radius),sign)
        top = align(top,seed[:2],1)
        bottom = align(bottom,seed[2:],-1)
        if not top or not bottom:
            return None
    if abs(top[2]-bottom[2]) > .18:
        return None
    y1,y2 = round(top[1]),round(bottom[1])
    if y2-y1 < max(.45*h,.95*w):
        return None
    # Reject pairs of unrelated boundaries or two different objects.
    mid = blur[y1+5:y2-5,round(w*.1):round(w*.9)]
    strips = np.array([np.median(chunk,axis=(0,1)) for chunk in np.array_split(mid,8)])
    if np.max(np.abs(strips-np.median(strips,axis=0))) > 38:
        return None
    # The page should reach both sides or nearly so.
    span = blur[y1+round(.10*w):y2-round(.10*w)]
    profile = np.median(span,axis=0)
    distance = np.max(np.abs(profile-np.median(strips,axis=0)),axis=1)
    good = np.flatnonzero(distance < 28)
    if len(good) < .78*w or good[0] > .12*w or good[-1] < .88*w:
        return None
    xs = [good[0],good[-1],good[-1],good[0]] if seed is None else seed[:,0]
    points = []
    for i,x in enumerate(xs):
        _,center,slope = top if i<2 else bottom
        # Avoid cutting content off if the edge cannot be located near the rim.
        if x < .035*w:
            x = 0
        if x > .965*w:
            x = w-1
        points.append([x,center+(x-w/2)*slope])
    quad = np.float32(points)
    if quad_issues(quad,image.shape,None) or (quad[:,1]<0).any() or (quad[:,1]>=h).any():
        return None
    improved,support = _snap_quad_to_edges(image,quad,band_ratio=.035,max_shift_ratio=.045)
    for i,j,k in ((0,1,0),(2,3,2)):
        if support[k] > .55:
            for idx in (i,j):
                if abs(improved[idx,1]-quad[idx,1]) < .035*w:
                    quad[idx,1] = improved[idx,1]
    if min(support[0],support[2]) < .32:
        return None
    if rotated:
        quad = _safe_order(np.column_stack((quad[:,1],w-1-quad[:,0])))
        if quad is None:
            return None
    quad /= scale
    quad = np.clip(quad, 0, np.float32([original_shape[1]-1, original_shape[0]-1]))
    if quad_issues(quad, original_shape, None):
        return None
    if first is not None and quad_iou(quad,first) > .96:
        return None
    return quad,seed is not None
