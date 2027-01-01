"""Input conventions: BGR for boxes/corners, RGB for the legacy mask API."""
from typing import Optional
import cv2
import numpy as np

from .runtime import session, _isnet_lock, _isnet_net

DOCALIGNER_INPUT = 256

def u2net320(rgb,path):
    net=session(path)
    inputs=net.get_inputs()
    if len(inputs)!=1 or inputs[0].type!='tensor(float)' or inputs[0].shape!=[1,3,320,320]:
        raise ValueError('Cần đầu vào RGB float32 [1,3,320,320]')
    x=cv2.resize(rgb,(320,320),interpolation=cv2.INTER_LANCZOS4).astype('f')
    x/=max(float(x.max()),1.)
    x=(x-np.float32([.485,.456,.406]))/np.float32([.229,.224,.225])
    out=net.run([net.get_outputs()[0].name],{inputs[0].name:x.transpose(2,0,1)[None]})[0]
    if out.shape!=(1,1,320,320) or not np.isfinite(out).all():
        raise ValueError('Cần đầu ra mask [1,1,320,320] hữu hạn')
    raw=out[0,0]
    span=float(np.ptp(raw))
    prob=(raw-raw.min())/span if span>1e-6 else np.zeros_like(raw)
    return cv2.resize(np.uint8(np.clip(prob*255,0,255)),(rgb.shape[1],rgb.shape[0]),interpolation=cv2.INTER_LANCZOS4)

def isnet1024(rgb, path, *, load_dnn=None, load_session=None):
    """IMG.LY 1.4.5 medium. RGB in [0,255], output after sigmoid."""
    x = cv2.dnn.blobFromImage(rgb, 1/256., (1024,1024), (128,128,128), swapRB=False)
    try:
        with _isnet_lock:
            net = (load_dnn or _isnet_net)(path)
            net.setInput(x)
            out = net.forward('output').copy()
    except (cv2.error,ValueError):
        # Some older OpenCV builds cannot import half precision weights.
        out = (load_session or session)(path).run(['output'],{'input':x})[0]
    if out.shape != (1,1,1024,1024) or not np.isfinite(out).all():
        raise ValueError("Mặt nạ IS-Net không hợp lệ")
    alpha = (255*np.clip(out[0,0],0,1)).astype(np.uint8)
    return cv2.resize(alpha,(rgb.shape[1],rgb.shape[0]),interpolation=cv2.INTER_LINEAR)

ADAPTERS={'u2net320':u2net320, 'isnet1024':isnet1024}

def segment(rgb,model):
    alpha=ADAPTERS[model.adapter](rgb,model.path)
    if alpha.shape!=rgb.shape[:2] or alpha.dtype!=np.uint8:
        raise ValueError('Adapter phải trả mask uint8 H×W cùng cỡ ảnh')
    return alpha

def detect_corners(session, bgr: np.ndarray, threshold: float = 0.3) -> Optional[np.ndarray]:
    """Chạy mô hình heatmap 4 góc của DocAligner. Trả về 4 điểm (px của `bgr`) hoặc None nếu không thấy đủ 4 góc."""
    h, w = bgr.shape[:2]
    x = cv2.resize(bgr, (DOCALIGNER_INPUT, DOCALIGNER_INPUT), interpolation=cv2.INTER_LINEAR)
    x = np.transpose(x, (2, 0, 1)).astype(np.float32)[None] / 255.0
    heat = np.asarray(session.run(None, {session.get_inputs()[0].name: x})[0])[0]
    if heat.ndim != 3 or heat.shape[0] < 4:
        return None
    pts = []
    for ch in range(4):
        hm = cv2.resize(heat[ch].astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
        peak = float(hm.max())
        if not np.isfinite(hm).all() or peak < threshold:
            return None
        binary = (hm >= max(threshold, 0.5 * peak)).astype(np.uint8)
        cnts, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not cnts:
            return None
        cnts = sorted(cnts, key=cv2.contourArea, reverse=True)
        c = cnts[0]
        if (cv2.contourArea(c) > .20 * w * h or
                (len(cnts) > 1 and cv2.contourArea(cnts[1]) >= .5 * cv2.contourArea(c))):
            return None
        m = cv2.moments(c)
        if m["m00"] > 1e-6:
            pts.append((m["m10"] / m["m00"], m["m01"] / m["m00"]))
        else:
            pts.append((float(c[:, 0, 0].mean()), float(c[:, 0, 1].mean())))
    return np.asarray(pts, np.float32)


def validate(session, adapter):
    side = 960 if adapter == "boxes" else 256
    x = np.zeros((1, 3, side, side), np.float32)
    y = session.run(None, {session.get_inputs()[0].name: x})[0]
    good = (y.ndim == 3 and y.shape[:2] == (1, 5) if adapter == "boxes"
            else y.ndim == 4 and y.shape[0] == 1 and y.shape[1] >= 4)
    if not good or not y.size or not np.isfinite(y).all():
        raise ValueError("Đầu ra mô hình tài liệu không hợp lệ")


def detect_boxes(session, image):
    h, w = image.shape[:2]
    size = 960
    ratio = size / max(h, w)
    nw, nh = max(1, round(w * ratio)), max(1, round(h * ratio))
    dx, dy = (size - nw) // 2, (size - nh) // 2
    canvas = np.full((size, size, 3), 114, np.uint8)
    canvas[dy:dy+nh, dx:dx+nw] = cv2.resize(image, (nw, nh))
    x = cv2.dnn.blobFromImage(canvas, 1/255., swapRB=True)
    raw = session.run(None, {session.get_inputs()[0].name: x})[0]
    if raw.ndim != 3 or raw.shape[:2] != (1, 5):
        raise ValueError("Cần đầu ra YOLO11 một lớp [1,5,N]")
    rows = raw[0].T
    rows = rows[np.isfinite(rows).all(axis=1) & (rows[:, 4] >= .30)]
    boxes, scores = [], []
    for cx, cy, width, height, score in rows[rows[:, 4].argsort()[::-1][:500]]:
        x1, x2 = np.clip((np.array([cx-width/2, cx+width/2])-dx)*w/nw, 0, w)
        y1, y2 = np.clip((np.array([cy-height/2, cy+height/2])-dy)*h/nh, 0, h)
        if min(x2-x1, y2-y1) < 24 or score > 1:
            continue
        boxes.append([float(x1), float(y1), float(x2-x1), float(y2-y1)])
        scores.append(float(score))
    indices = np.asarray(cv2.dnn.NMSBoxes(boxes, scores, .29, .55)).reshape(-1)
    return [(boxes[i], scores[i]) for i in indices]




def infer(image, model):
    """Run on BGR uint8. Return the capability-specific output in original pixels."""
    if (not isinstance(image, np.ndarray) or image.dtype != np.uint8 or
            image.ndim != 3 or image.shape[2] != 3 or not image.size):
        raise ValueError("Cần ảnh BGR uint8 không rỗng")
    if model.adapter in ADAPTERS:
        return segment(cv2.cvtColor(image, cv2.COLOR_BGR2RGB), model)
    if model.adapter == "boxes":
        return detect_boxes(session(model.path), image)
    if model.adapter == "corners":
        return detect_corners(session(model.path), image)
    raise ValueError("Adapter chưa hỗ trợ")


def probe(model):
    if model.adapter in ADAPTERS:
        infer(np.full((320, 320, 3), 100, np.uint8), model)
    else:
        validate(session(model.path), model.adapter)
