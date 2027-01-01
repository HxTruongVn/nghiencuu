"""Review-only frame choices. Keep detector results separate for learning and batch."""
import cv2
import numpy as np
from PySide6.QtCore import Qt
from studio.ui.shortcut_mode import bind_local
from studio.ui.icon_set import set_icon
from PySide6.QtWidgets import QPushButton

from studio.detect.documents import document_group
from studio.detect.geometry import Candidate
from studio.detect.pipeline import gather_candidates
from studio.detect.types import DocumentScanError
from studio.imaging.files import full_quad


def _manual(q, name, source):
    return Candidate(q.copy(), 0., name, source=source,
                     issues=[("review", "Kiểm tra khung trước khi lưu.")])


def choices(cands, shape):
    frames = list(cands or [])
    whole = full_quad(shape)
    if not any(np.allclose(c.quad, whole, atol=.5) for c in frames):
        frames.append(_manual(whole, "Cả ảnh · đã cắt sẵn", "whole"))
    return frames


def search_region(image, quad, template, mode, custom):
    h, w = image.shape[:2]
    x, y = np.maximum(0, np.floor(quad.min(axis=0)).astype(int))
    r, b = np.minimum([w,h], np.ceil(quad.max(axis=0)).astype(int)+1)
    if min(r-x, b-y) < 64:
        return []
    roi = image[y:b, x:r].copy()
    found, _ = gather_candidates(roi, template, mode, custom, depth="weak")
    result = []
    for c in found:
        if (c.quad < 0).any() or (c.quad > [r-x-1, b-y-1]).any():
            continue
        points = c.quad + np.float32([x,y])
        if not np.allclose(points, quad, atol=2):
            result.append(_manual(points, "Trong vùng · " + c.method, "region"))
    return result[:6]


class FrameTools:
    def setup_frames(self, toolbar):
        self.region_job = None
        self._sig.region.connect(self.region_ready)
        self.draw_button = QPushButton("Vẽ")
        self.draw_button.setCheckable(True)
        self.draw_button.clicked.connect(self.toggle_draw)
        self.search_button = QPushButton("Tìm")
        self.search_button.clicked.connect(self.find_inside)
        self.delete_button = QPushButton("Xóa")
        self.delete_button.clicked.connect(self.delete_frame)
        for button, icon, caption, key, description in (
            (self.draw_button, "square-dashed", "Vẽ khung mới", "V", "Kéo từ góc này sang góc đối diện."),
            (self.search_button, "scan-search", "Tìm trong khung", "B", "Tìm tài liệu bên trong khung đang chọn."),
            (self.delete_button, "square-x", "Loại khung đang chọn", "Delete", "Giữ nguyên tệp ảnh."),
        ):
            set_icon(button, icon, caption, refs=caption, fallback_keys=(key,),
                     description=description, only=True)
            button.setFixedSize(44, 36)
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            toolbar.addWidget(button, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.canvas.drawingChanged.connect(self.draw_button.setChecked)
        self.canvas.rectangleReady.connect(self.add_rectangle)
        for key, label, action in (
            ("Delete", "Loại khung đang chọn", self.delete_frame),
            ("V", "Vẽ khung mới", self.toggle_draw),
            ("B", "Tìm trong khung", self.find_inside),
            ("Shift+Tab", "Khung trước", lambda: self.cycle_candidate(-1)),
        ):
            # V and B are task commands (their own handlers focus the canvas);
            # Delete and reverse Tab keep their strict canvas-only scope.
            workspace = key in ("V", "B")
            bind_local(self if workspace else self.canvas, key, label, action,
                       workspace=workspace)

    def toggle_draw(self):
        self.canvas.setFocus()
        if self.canvas.cur_img is None:
            self._emit_status("Chưa có ảnh để vẽ khung.")
            return
        if self.auto_running:
            self._emit_status("Đang xử lý loạt. Nhấn Esc để dừng trước khi vẽ khung.")
            return
        if self.chk_full.isChecked():
            self._emit_status("Đang dùng ảnh đã cắt sẵn. Tắt lựa chọn này trước khi vẽ khung.")
            return
        self.canvas.set_drawing(not self.canvas.drawing)
        if self.canvas.drawing:
            self._emit_status("Kéo để vẽ khung. Esc hoặc chuột phải để hủy.")

    def _select_frame(self, index):
        it = self.cur
        self.canvas.set_drawing(False)
        self.region_job = None
        it.sel = index
        it.quad = it.frames[index].quad.copy()
        it.touched = True
        if it.state == "new":
            it.state = "review"
            self.refresh_row(self.idx)
        self.canvas.cands = it.frames
        self.canvas.set_quad_state(it.quad, index)
        self.canvas.setFocus()

    def record_adjustment(self):
        it = self.cur
        self.region_job = None
        if not it.frames or it.quad is None:
            it.sel = self.canvas.sel = -1
            return
        adjusted = _manual(it.quad, "Khung đã chỉnh", "draw")
        if 0 <= it.sel < len(it.frames) and it.frames[it.sel].source == "draw":
            adjusted.feats.update(it.frames[it.sel].feats)
            it.frames[it.sel] = adjusted
        else:
            it.frames.append(adjusted)
            it.sel = len(it.frames)-1
        self.canvas.sel = it.sel
        self.canvas.cands = it.frames

    def add_rectangle(self, points):
        it = self.cur
        if not it or self.auto_running or self.chk_full.isChecked():
            return
        self.canvas.push_history()
        frame = _manual(points, "Khung tự vẽ", "draw")
        frame.feats["explicit_draw"] = True
        it.frames.append(frame)
        self._select_frame(len(it.frames)-1)
        count = len(self.drawn_group())
        if count > 1:
            self._emit_status(f"F2 lưu {count} ảnh riêng. Bấm Tách để duyệt từng khung trước.")
        else:
            self._emit_status("Đã vẽ khung. V để thêm khung khác, F2 lưu khung này hoặc Tìm trong vùng.")

    def delete_frame(self):
        it = self.cur
        if not it or self.auto_running or not it.frames or self.cur_img is None:
            self._emit_status("Chưa có khung để loại hoặc đang xử lý loạt.")
            return
        if self.canvas.drawing:
            self.canvas.set_drawing(False)
            return
        index = it.sel
        if index >= 0 and np.allclose(it.frames[index].quad, full_quad(self.cur_img.shape), atol=.5):
            self._emit_status("Giữ Cả ảnh để có thể chọn lại bằng Tab.")
            return
        self.canvas.push_history()
        if index >= 0:
            it.frames.pop(index)
        self._select_frame(max(0, min(index, len(it.frames)-1)))
        self._emit_status("Đã loại khung trên ảnh này. Z để hoàn tác.")

    def pick_candidate(self, k):
        it = self.cur
        if not it or self.auto_running or not it.frames:
            self._emit_status("Chưa có khung để chọn hoặc đang xử lý loạt.")
            return
        if not 0 <= k < len(it.frames):
            self._emit_status(f"Không có khung số {k+1}.")
            return
        self.canvas.push_history()
        self._select_frame(k)

    def cycle_candidate(self, d):
        it = self.cur
        if it and it.frames:
            self.pick_candidate((it.sel+d) % len(it.frames) if it.sel >= 0 else (0 if d > 0 else len(it.frames)-1))
        else:
            self._emit_status("Chưa có khung để chuyển.")

    def draw_selected(self, drawn):
        it = self.cur
        return bool(drawn and 0 <= it.sel < len(it.frames)
                    and any(f is it.frames[it.sel] for f in drawn))

    def drawn_group(self):
        """Only explicit, distinct rectangles are a request for multiple outputs."""
        it = self.cur
        if not it or it.document or it.out or not it.frames or self.chk_full.isChecked():
            return []
        drawn = [f for f in it.frames if f.feats.get("explicit_draw")]
        if len(drawn) < 2:
            return []
        for i, frame in enumerate(drawn):
            q = frame.quad
            if not cv2.isContourConvex(q) or cv2.contourArea(q) < 1:
                return []
            for other in drawn[:i]:
                overlap = cv2.intersectConvexConvex(q, other.quad)[0]
                if overlap > .1 * min(cv2.contourArea(q), cv2.contourArea(other.quad)):
                    return []
        return drawn

    def group_frames(self):
        it = self.cur
        drawn = self.drawn_group()
        if drawn:
            return drawn
        if not it or not document_group(it.cands):
            return []
        return [f for f in it.frames or [] if any(f is c for c in it.cands)]

    def find_inside(self):
        it = self.cur
        if not it or self.cur_img is None or it.quad is None:
            self._emit_status("Chưa có ảnh và khung để tìm trong vùng.")
            return
        if self.auto_running or self.region_job is not None:
            self._emit_status("Đang xử lý. Chờ hoàn tất hoặc nhấn Esc để hủy.")
            return
        if self.chk_full.isChecked():
            self._emit_status("Đang dùng ảnh đã cắt sẵn. Tắt lựa chọn này trước khi tìm trong vùng.")
            return
        self.canvas.setFocus()
        self.canvas.set_drawing(False)
        mode = self._model_key()
        if mode == "manual":
            mode = "opencv"
        if self.chk_isnet.isChecked():
            mode = "isnet"
        try:
            custom = self.read_options()[2]
        except (DocumentScanError, ValueError):
            custom = None
        self._emit_status("Đang tìm tài liệu trong vùng đã chọn…")
        future = self.pool.submit(search_region, self.cur_img, it.quad.copy(),
                                  self.cb_tmpl.currentText(), mode, custom)
        self.region_job = (future, it, it.quad.copy())
        future.add_done_callback(self._sig.region.emit)

    def region_ready(self, future):
        if not self.region_job or self.region_job[0] is not future:
            return
        _, it, q = self.region_job
        self.region_job = None
        if (it is not self.cur or self.auto_running or self.canvas.drawing
                or it.quad is None or not np.array_equal(q,it.quad)):
            return
        try:
            found = future.result()
        except Exception as exc:
            self._emit_status(f"Giữ khung hiện tại. Lỗi tìm trong vùng: {exc}")
            return
        fresh = [f for f in found if not any(np.allclose(f.quad,c.quad,atol=2) for c in it.frames)]
        if not fresh:
            self._emit_status("Không có khung mới trong vùng. Giữ khung hiện tại.")
            return
        self.canvas.push_history()
        index = len(it.frames)
        it.frames.extend(fresh)
        self._select_frame(index)
        self._emit_status("Đã thêm khung trong vùng. Tab để chọn, Z để quay lại.")
