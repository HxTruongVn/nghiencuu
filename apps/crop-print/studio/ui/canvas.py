from __future__ import annotations

import math
from typing import Optional
import numpy as np
from PySide6.QtCore import QPointF
from PySide6.QtCore import QRectF
from PySide6.QtCore import Qt
from PySide6.QtCore import Signal
from PySide6.QtGui import QBrush
from PySide6.QtGui import QColor
from PySide6.QtGui import QFont
from PySide6.QtGui import QPainter
from PySide6.QtGui import QPen
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QWidget
from studio.detect.geometry import Candidate
from studio.layout.settings import seg_dist
from studio.ui.widgets import bgr_to_qpixmap


class CropCanvasWidget(QWidget):
    quadChanged = Signal()
    rectangleReady = Signal(object)
    drawingChanged = Signal(bool)
    statusRequested = Signal(str)

    HANDLE_R = 7.0
    PICK_R = 16.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(320, 260)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self.cur_img: Optional[np.ndarray] = None
        self.cur_pixmap: Optional[QPixmap] = None
        self.quad: Optional[np.ndarray] = None
        self.cands: list[Candidate] = []
        self.sel: int = -1
        self.active_pt: Optional[int] = None

        self.graph = None
        self.show_edges = True
        self.scale = 1.0
        self.ox = 0.0
        self.oy = 0.0
        self._need_fit = True
        self._drag = None
        self.history = []
        self.drawing = False
        self._touched_cb = None
        self._nudged = False

    def set_touched_callback(self, cb):
        self._touched_cb = cb

    def set_image_data(self, img: Optional[np.ndarray], quad: Optional[np.ndarray], cands: list[Candidate], sel: int):
        self.set_drawing(False)
        if img is None:self.graph=None
        self.cur_img = img
        self.cur_pixmap = bgr_to_qpixmap(img)
        self.quad = quad
        self.cands = cands or []
        self.sel = sel
        self.active_pt = None
        self._nudged = False
        self.history.clear()
        self._need_fit = True
        self.refit()
        self.update()

    def set_quad_state(self, quad: Optional[np.ndarray], sel: int, push_hist: bool = False):
        if push_hist:
            self.push_history()
        self.quad = quad
        self.sel = sel
        self.update()
        self.quadChanged.emit()

    def push_history(self):
        if self.quad is not None:
            self.history.append((self.quad.copy(), self.sel, list(self.cands)))
            del self.history[:-50]

    def undo(self) -> bool:
        if not self.history:
            return False
        self.quad, self.sel, self.cands = self.history.pop()
        self.active_pt = None
        self.set_drawing(False)
        self.update()
        self.quadChanged.emit()
        return True

    def i2c(self, p) -> tuple[float, float]:
        return ((float(p[0]) - self.ox) * self.scale, (float(p[1]) - self.oy) * self.scale)

    def c2i(self, x: float, y: float) -> np.ndarray:
        return np.array([x / self.scale + self.ox, y / self.scale + self.oy], dtype=np.float32)

    def refit(self):
        if self.cur_img is None:
            self.update()
            return
        cw, ch = self.width(), self.height()
        if cw < 30 or ch < 30:
            self._need_fit = True
            return
        h, w = self.cur_img.shape[:2]
        points=[[0,0],[w,h]]
        if self.quad is not None:points.extend(self.quad.tolist())
        if self.graph:points.extend(self.graph["corners"])
        low=np.min(points,axis=0)
        high=np.max(points,axis=0)
        dw,dh=high-low
        self.scale=float(min(cw/dw,ch/dh)*.90)
        self.ox,self.oy=map(float,(high+low)/2-np.array([cw,ch])/(2*self.scale))
        self._need_fit = False
        self.update()

    def zoom_at(self, cx: float, cy: float, factor: float):
        if self.cur_img is None:
            return
        ix, iy = self.c2i(cx, cy)
        self.scale = min(max(self.scale * factor, 0.02), 40.0)
        self.ox = float(ix) - cx / self.scale
        self.oy = float(iy) - cy / self.scale
        self.update()
        self.quadChanged.emit()

    def zoom_center(self, factor: float):
        self.zoom_at(self.width() / 2.0, self.height() / 2.0, factor)

    def nudge(self, dx_screen: float, dy_screen: float):
        if self.quad is None:
            return
        if self.active_pt is None:
            self.statusRequested.emit("Bấm vào 1 góc trước, rồi dùng phím mũi tên để nhích.")
            return
        self.push_history()
        step_x = dx_screen / self.scale
        step_y = dy_screen / self.scale
        self.quad[self.active_pt] += np.array([step_x, step_y], dtype=np.float32)
        self._nudged = True
        if self._touched_cb:
            self._touched_cb()
        self.update()
        self.quadChanged.emit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._need_fit:
            self.refit()
        else:
            self.update()

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta != 0:
            pos = event.position()
            self.zoom_at(pos.x(), pos.y(), 1.2 if delta > 0 else 1.0 / 1.2)

    def set_drawing(self, enabled):
        self.drawing = bool(enabled and self.cur_img is not None)
        self._drag = None
        self.active_pt = None
        self.setCursor(Qt.CursorShape.CrossCursor if self.drawing else Qt.CursorShape.ArrowCursor)
        self.drawingChanged.emit(self.drawing)
        self.update()

    def _draw_point(self, event):
        h, w = self.cur_img.shape[:2]
        pos = event.position()
        return np.clip(self.c2i(pos.x(), pos.y()), 0, np.float32([w-1, h-1]))

    def mousePressEvent(self, event):
        self.setFocus()
        if self.drawing and self.cur_img is not None:
            if event.button() == Qt.MouseButton.RightButton:
                self.set_drawing(False)
            elif event.button() == Qt.MouseButton.LeftButton:
                start = self._draw_point(event)
                self._drag = ("draw", start, start)
            return
        if self.quad is None or self.cur_img is None:
            return
        ex, ey = event.position().x(), event.position().y()

        if event.button() == Qt.MouseButton.RightButton:
            self._drag = ("pan", ex, ey, self.ox, self.oy)
            return

        if event.button() == Qt.MouseButton.LeftButton:
            pts = [self.i2c(p) for p in self.quad]
            dists = [math.hypot(ex - x, ey - y) for x, y in pts]
            k = int(np.argmin(dists))
            if dists[k] <= self.PICK_R:
                self.push_history()
                self.active_pt = k
                self._drag = ("pt", k)
                self._apply_drag(ex, ey)
                return

            best_edge = None
            for a in range(4):
                d_edge = seg_dist((ex, ey), pts[a], pts[(a + 1) % 4])
                if d_edge <= 9.0 and (best_edge is None or d_edge < best_edge[0]):
                    best_edge = (d_edge, a)

            if best_edge is not None:
                a = best_edge[1]
                b = (a + 1) % 4
                p0 = self.quad.copy()
                edge = p0[b] - p0[a]
                n = np.array([-edge[1], edge[0]], dtype=np.float32)
                n /= max(float(np.linalg.norm(n)), 1e-9)
                self.push_history()
                self._drag = ("edge", a, p0, n, self.c2i(ex, ey))
                return

            self._drag = ("pan", ex, ey, self.ox, self.oy)

    def _apply_drag(self, ex: float, ey: float):
        if not self._drag or self.quad is None or self.cur_img is None:
            return
        kind = self._drag[0]
        H, W = self.cur_img.shape[:2]
        if kind == "pt":
            k = self._drag[1]
            x, y = self.c2i(ex, ey)
            self.quad[k] = (
                x,
                y,
            )
            if self._touched_cb:
                self._touched_cb()
            self.update()
            self.quadChanged.emit()
        elif kind == "edge":
            _, a, p0, n, start = self._drag
            delta = n * float(np.dot(self.c2i(ex, ey) - start, n))
            b = (a + 1) % 4
            self.quad[a], self.quad[b] = p0[a] + delta, p0[b] + delta
            if self._touched_cb:
                self._touched_cb()
            self.update()
            self.quadChanged.emit()
        elif kind == "pan":
            self.ox = self._drag[3] - (ex - self._drag[1]) / self.scale
            self.oy = self._drag[4] - (ey - self._drag[2]) / self.scale
            self.update()

    def mouseMoveEvent(self, event):
        if self._drag and self._drag[0] == "draw":
            self._drag = ("draw", self._drag[1], self._draw_point(event))
            self.update()
        elif self._drag:
            self._apply_drag(event.position().x(), event.position().y())

    def mouseReleaseEvent(self, event):
        if self._drag and self._drag[0] == "draw":
            a, b = self._drag[1], self._draw_point(event)
            self._drag = None
            self.update()
            if np.min(np.abs(a-b)) < 8:
                self.statusRequested.emit("Vùng quá nhỏ. Kéo lại hoặc bấm chuột phải để hủy.")
                return
            x, y = np.minimum(a,b)
            r, bottom = np.maximum(a,b)
            self.set_drawing(False)
            self.rectangleReady.emit(np.float32([[x,y],[r,y],[r,bottom],[x,bottom]]))
            return
        self._drag = None
        self.update()
        self.quadChanged.emit()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#181b22"))

        if self.cur_pixmap is None or self.cur_img is None:
            cx, cy = self.width() / 2, self.height() / 2
            painter.setPen(QPen(QColor("#435469"), 1, Qt.PenStyle.DashLine))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(15, 15, -15, -15), 10, 10)
            painter.setPen(QPen(QColor("#82bce9"), 2))
            painter.drawRoundedRect(QRectF(cx - 25, cy - 67, 50, 40), 5, 5)
            painter.drawEllipse(QPointF(cx + 12, cy - 56), 4, 4)
            painter.drawPolyline([QPointF(cx - 24, cy - 34), QPointF(cx - 9, cy - 51),
                                  QPointF(cx + 2, cy - 39), QPointF(cx + 9, cy - 44),
                                  QPointF(cx + 24, cy - 30)])
            painter.setPen(QColor("#e6eef5"))
            font = painter.font()
            font.setPixelSize(17)
            font.setBold(True)
            painter.setFont(font)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Thả ảnh hoặc thư mục vào đây")
            font.setPixelSize(12)
            font.setBold(False)
            painter.setFont(font)
            painter.setPen(QColor("#b2c4d7"))
            painter.drawText(self.rect().translated(0, 30), Qt.AlignmentFlag.AlignCenter,
                             "Ctrl+O   Mở ảnh     ·     Ctrl+Shift+O   Mở thư mục")
            return

        W, H = self.cur_img.shape[:2][1], self.cur_img.shape[:2][0]
        cw, ch = float(self.width()), float(self.height())
        x0 = max(0.0, self.ox)
        y0 = max(0.0, self.oy)
        x1 = min(float(W), self.ox + cw / self.scale)
        y1 = min(float(H), self.oy + ch / self.scale)

        if x1 > x0 and y1 > y0:
            dx = (x0 - self.ox) * self.scale
            dy = (y0 - self.oy) * self.scale
            dw = max(1, round((x1 - x0) * self.scale))
            dh = max(1, round((y1 - y0) * self.scale))
            src_rect = QRectF(x0, y0, x1 - x0, y1 - y0)
            dst_rect = QRectF(dx, dy, dw, dh)
            painter.drawPixmap(dst_rect, self.cur_pixmap, src_rect)

        if self.quad is None:
            return

        if self._drag and self._drag[0] == "draw":
            a, b = (QPointF(*self.i2c(p)) for p in self._drag[1:])
            painter.setPen(QPen(QColor("#62ecbc"), 2, Qt.PenStyle.DashLine))
            painter.setBrush(QBrush(QColor(55, 210, 170, 40)))
            painter.drawRect(QRectF(a, b).normalized())
            return

        # Vẽ các ứng viên phụ nét đứt cyan
        pen_cand = QPen(QColor("#22d3ee"), 1.4, Qt.PenStyle.DashLine)
        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        for k, cd in enumerate(self.cands):
            if k == self.sel or cd.source == "whole":
                continue
            pts = [QPointF(*self.i2c(p)) for p in cd.quad]
            painter.setPen(pen_cand)
            for a in range(4):
                painter.drawLine(pts[a], pts[(a + 1) % 4])
            painter.drawText(pts[0] + QPointF(6, -6), str(k + 1))

        # Vẽ khung chính màu vàng
        pts = [QPointF(*self.i2c(p)) for p in self.quad]
        pen_main = QPen(QColor("#facc15"), 2.4, Qt.PenStyle.SolidLine)
        painter.setPen(pen_main)
        for a in range(4):
            painter.drawLine(pts[a], pts[(a + 1) % 4])

        if self.graph and self.show_edges:
            from .mask_overlay import draw
            painter.save()
            draw(painter,self.graph,QPointF(*self.i2c((0,0))),self.scale,[])
            painter.restore()

        # Vẽ 4 nút kéo góc
        r = self.HANDLE_R
        for idx_pt, pt in enumerate(pts):
            fill_col = QColor("#ef4444") if idx_pt == self.active_pt else QColor("#facc15")
            painter.setPen(QPen(QColor("#111827"), 2))
            painter.setBrush(QBrush(fill_col))
            painter.drawEllipse(pt, r, r)

        if self.sel >= 0 and self.sel < len(self.cands):
            cd = self.cands[self.sel]
            painter.setPen(QColor("#facc15"))
            painter.drawText(
                pts[0] + QPointF(0, -12),
                f"{self.sel + 1}: {cd.method}" + ("" if cd.source in ("page", "whole", "draw", "region") else f" {cd.adj:.2f}"),
            )

        # Kính lúp khi đang kéo hoặc nhích góc
        if self.active_pt is not None and (self._nudged or (self._drag and self._drag[0] == "pt")):
            ix, iy = float(self.quad[self.active_pt][0]), float(self.quad[self.active_pt][1])
            if not (0 <= ix < W and 0 <= iy < H):return
            half = 24
            sx = max(0, int(ix - half))
            sy = max(0, int(iy - half))
            sw = min(W - sx, half * 2)
            sh = min(H - sy, half * 2)
            if sw > 0 and sh > 0:
                crop_pm = self.cur_pixmap.copy(sx, sy, sw, sh).scaled(
                    180, 180, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation
                )
                cx_pt, _ = self.i2c((ix, iy))
                lx = self.width() - 190 if cx_pt < self.width() / 2.0 else 10
                ly = 10
                painter.drawPixmap(lx, ly, crop_pm)
                painter.setPen(QPen(QColor("#facc15"), 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(lx, ly, 180, 180)
                painter.setPen(QPen(QColor("#ef4444"), 1))
                painter.drawLine(lx + 90, ly, lx + 90, ly + 180)
                painter.drawLine(lx, ly + 90, lx + 180, ly + 90)
