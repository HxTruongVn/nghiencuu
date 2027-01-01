"""Draft a physical layout without changing the active sheet."""
from dataclasses import replace

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel,
                               QPlainTextEdit, QPushButton, QVBoxLayout)
from studio.layout.nested import EXAMPLE
from studio.layout.settings import make_grid, canvas_px
from studio.layout.render import compose_preview
from studio.ui.widgets import pil_to_qpixmap


def checked_grid(settings):
    grid = make_grid(settings)
    if grid.nested:
        width, height = grid.extent()
        cw, ch = canvas_px(settings)
        if not grid.active_count:
            raise ValueError("Tất cả ô đang ẩn. Hãy bỏ ít nhất một điều kiện ẩn.")
        if width > cw or height > ch:
            raise ValueError(f"Cần {width} × {height} px kể cả lề. Giấy chỉ có {cw} × {ch} px. "
                             "Giảm kích thước, khe hoặc lề, hoặc chọn giấy lớn hơn.")
    return grid


class FormulaDialog(QDialog):
    def __init__(self, parent, settings, check_links):
        super().__init__(parent)
        self.settings = settings
        self.check_links = check_links
        self.setWindowTitle("Phôi theo công thức")
        self.resize(640, 610)
        form = QVBoxLayout(self)
        intro = QLabel("Mỗi nhóm có tọa độ riêng. Ví dụ A1=(3*4) là một ô rộng 3, cao 4. "
                       f"Đơn vị mặc định là {settings.slot_unit}. Mẫu có ghi đơn vị riêng. "
                       "Ảnh đi theo hàng trong từng nhóm, kể cả ô ẩn.")
        intro.setWordWrap(True)
        form.addWidget(intro)
        self.editor = QPlainTextEdit(settings.formula)
        self.editor.setAccessibleName("Công thức phôi")
        self.editor.setPlaceholderText("Để trống để dùng lưới đều, hoặc chọn một mẫu bên dưới.")
        self.editor.setMaximumHeight(125)
        form.addWidget(self.editor)
        actions = QHBoxLayout()
        form.addLayout(actions)
        for label, sample in (("Hai 3×4 + hai 4×6", EXAMPLE),
                              ("Hai mặt thẻ", "A1(A1=(85.6*54);A2=(85.6*54))[gap=4;unit=mm]"),
                              ("Trở về lưới đều", "")):
            button = QPushButton(label)
            button.setAutoDefault(False)
            button.clicked.connect(lambda _, s=sample: self.editor.setPlainText(s))
            actions.addWidget(button)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        form.addWidget(self.preview, 1)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.PlainText)
        form.addWidget(self.summary)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.apply = buttons.button(QDialogButtonBox.Ok)
        self.apply.setText("Áp dụng")
        buttons.button(QDialogButtonBox.Cancel).setText("Hủy")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addWidget(buttons)
        self.timer = QTimer(self, singleShot=True, interval=180)
        self.timer.timeout.connect(self.refresh)
        self.editor.textChanged.connect(self.pending)
        self.refresh()

    def pending(self):
        self.apply.setEnabled(False)
        self.timer.start()

    def refresh(self):
        self.timer.stop()
        self.apply.setEnabled(False)
        self.preview.clear()
        self.formula = self.editor.toPlainText().strip()
        try:
            s = replace(self.settings, formula=self.formula)
            g = checked_grid(s)
            self.check_links(g)
            cw, ch = canvas_px(s)
            if g.nested:
                w, h = g.nested.width, g.nested.height
                size = f"{w*25.4/s.dpi:.2f} × {h*25.4/s.dpi:.2f} mm chưa tính lề"
                preview, _ = compose_preview([], g, cw, ch, min(550/cw, 290/ch),
                                             s.fit, s.bg, {}, None)
                self.preview.setPixmap(pil_to_qpixmap(preview))
                note = " · Ô ẩn vẫn nhận số thứ tự ảnh nhưng không in." if g.active_count < g.count else ""
                self.summary.setText(f"{size} · {g.active_count}/{g.count} ô hiện · {s.dpi} DPI{note}")
            else:
                self.summary.setText("Lưới đều dùng các thông số rộng, cao, số ô, số cột và khe hiện có.")
        except ValueError as exc:
            self.summary.setText(str(exc))
            return
        self.apply.setEnabled(True)

    def accept(self):
        self.refresh()
        if self.apply.isEnabled():
            super().accept()
