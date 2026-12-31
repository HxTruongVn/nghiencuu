from __future__ import annotations

from typing import Optional
import cv2
import numpy as np
from PIL import Image
from PySide6.QtCore import QEvent
from PySide6.QtCore import QObject
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QComboBox


# ==========================================================================
# TIỆN ÍCH CHUYỂN ĐỔI ẢNH SANG QPIXMAP
# ==========================================================================
def bgr_to_qpixmap(img: Optional[np.ndarray]) -> Optional[QPixmap]:
    if img is None or not isinstance(img, np.ndarray) or img.size == 0:
        return None
    if img.ndim == 2:
        h, w = img.shape
        qimg = QImage(img.data, w, h, w, QImage.Format.Format_Grayscale8).copy()
    else:
        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        qimg = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888).copy()
    return QPixmap.fromImage(qimg)


def pil_to_qpixmap(im: Optional[Image.Image]) -> Optional[QPixmap]:
    if im is None:
        return None
    if im.mode == "RGBA":
        data = im.tobytes("raw", "RGBA")
        qimg = QImage(data, im.width, im.height, im.width * 4, QImage.Format.Format_RGBA8888).copy()
    else:
        rgb = im.convert("RGB")
        data = rgb.tobytes("raw", "RGB")
        qimg = QImage(data, rgb.width, rgb.height, rgb.width * 3, QImage.Format.Format_RGB888).copy()
    return QPixmap.fromImage(qimg)


# ==========================================================================
# TAB 1: CANVAS TƯƠNG TÁC + KÍNH LÚP (PySide6)
# ==========================================================================
class NumberSpin(QObject):
    """Lăn chuột hoặc ↑ ↓ để đổi giá trị ô số. Shift: bước ×10, Ctrl: bước ×0.1.
    step có thể là hàm (khi bước phụ thuộc đơn vị đang chọn)."""

    def __init__(self, widget, step=1, lo=0, hi=1e9):
        super().__init__(widget)
        self.widget, self.step, self.lo, self.hi = widget, step, lo, hi
        widget.installEventFilter(self)

    def eventFilter(self, obj, ev):
        kind = ev.type()
        if kind in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride):
            if kind == QEvent.Type.ShortcutOverride and ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                # Enter trong ô số chỉ để chốt giá trị: giữ lại, không cho phím tắt "Cắt & lưu" của cửa sổ lấy mất.
                ev.accept()
                return True
            direction = {Qt.Key.Key_Up: 1, Qt.Key.Key_Down: -1}.get(ev.key())
            if direction is None:
                return False
            if kind == QEvent.Type.KeyPress:
                self.bump(direction, ev.modifiers())
        elif kind == QEvent.Type.Wheel:
            # Ô trống nghĩa là "không đặt" (vd. kích thước ép buộc): lăn lướt qua không được tự điền số -> nhường cho thanh cuộn.
            if not isinstance(self.widget, QComboBox) and not self.widget.text().strip():
                return False
            delta = ev.angleDelta().y() or ev.angleDelta().x()
            if delta:
                self.bump(1 if delta > 0 else -1, ev.modifiers())
        else:
            return False
        ev.accept()
        return True

    def bump(self, direction, mods):
        step = self.step() if callable(self.step) else self.step
        if mods & Qt.KeyboardModifier.ShiftModifier:
            step *= 10
        elif mods & Qt.KeyboardModifier.ControlModifier:
            step /= 10
        is_combo = isinstance(self.widget, QComboBox)
        text = self.widget.currentText() if is_combo else self.widget.text()
        try:
            value = float(text.replace(",", ".")) + direction * step
        except ValueError:
            value = self.lo
        value = round(min(self.hi, max(self.lo, value)), 3)
        new = str(int(value)) if value == int(value) else str(value)
        if is_combo:
            self.widget.setCurrentText(new)
        else:
            self.widget.setText(new)
            self.widget.textEdited.emit(new)


class ComboWheelGuard(QObject):
    """Chặn lăn chuột vô tình làm đổi lựa chọn trong danh sách thả xuống."""

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.Wheel and isinstance(obj, QComboBox) and not obj.isEditable():
            ev.ignore()
            return True
        return False
