"""Draft a physical layout without changing the active sheet."""

from dataclasses import replace

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractSpinBox, QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSpinBox, QStackedWidget, QLineEdit,
    QVBoxLayout,
    QWidget,
)

from studio.ui.sheet_draft import SheetDraft
from studio.ui.slot_count import SlotCount
from studio.ui.quick_sizes import RowActions, SizeLibrary, dropped
from studio.ui.units import convert
from studio.layout.settings import canvas_px, make_grid
from studio.layout.visual import Parser, name, physical, resolve


def checked_grid(settings):
    grid = make_grid(settings)
    if grid.nested:
        width, height = grid.extent()
        cw, ch = canvas_px(settings)
        if not grid.active_count:
            raise ValueError("Tất cả ô đang ẩn. Hãy bỏ ít nhất một điều kiện ẩn.")
        if width > cw or height > ch:
            raise ValueError(
                f"Cần {width} × {height} px kể cả lề. Giấy chỉ có {cw} × {ch} px. "
                "Giảm kích thước, khe hoặc lề, hoặc chọn giấy lớn hơn."
            )
    return grid


class SheetView(QWidget):
    changed = Signal()
    placed = Signal(object, int)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(290, 260)
        self.setAcceptDrops(True)
        self.hover_slot = None
        self.labels = []
        self.blank = None
        self.show_empty = False
        self.setCursor(Qt.CrossCursor)
        self.grid = None
        self.selected = set()
        self.start = self.end = None

    def set_grid(self, grid, size):
        self.grid, self.size_px = grid, size
        self.selected.clear()
        self.blank = None
        self.start = self.end = None
        self.update()

    def boxes(self):
        if self.grid is None:
            return []
        w, h = self.size_px
        scale = min((self.width() - 20) / w, (self.height() - 20) / h)
        self.paper = QRectF(
            (self.width() - w * scale) / 2,
            (self.height() - h * scale) / 2,
            w * scale,
            h * scale,
        )
        result = []
        for i in range(self.grid.count):
            l, t, r, b = self.grid.rect(i)
            result.append(
                QRectF(
                    self.paper.x() + l * scale,
                    self.paper.y() + t * scale,
                    (r - l) * scale,
                    (b - t) * scale,
                )
                if self.grid.active(i)
                else QRectF()
            )
        return result

    def empty_slots(self, boxes):
        if not self.grid or not self.show_empty:
            return []
        scale = self.paper.width()/self.size_px[0]
        ml, mt, mr, mb = self.grid.margins()
        right = self.paper.right()-mr*scale
        bottom = self.paper.bottom()-mb*scale
        by_top = {}
        for b in boxes:
            by_top.setdefault(b.top(), []).append(b)
        slots = []
        for row, group in enumerate(by_top.values()):
            last = max(b.right() for b in group)
            high = max(b.height() for b in group)
            if right-last >= 32 and high >= 24:
                slots.append((-2-row, name(row+1, len(group)+1),
                              QRectF(last+3, group[0].top(), right-last-3, high)))
        top = max((b.bottom() for b in boxes), default=self.paper.top()+mt*scale)+4
        if bottom-top >= 25:
            slots.append((-2-len(by_top), name(len(by_top)+1, 1),
                          QRectF(self.paper.left()+ml*scale, top, right-self.paper.left()-ml*scale,
                                 min(bottom-top, 48))))
        return slots

    def target_at(self, boxes, pos):
        for i, box in enumerate(boxes):
            if box.contains(pos):
                return i
        return next((k for k, _, rect in self.empty_slots(boxes) if rect.contains(pos)), -1)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#202b37"))
        boxes = self.boxes()
        if not self.grid:
            return
        painter.fillRect(self.paper, QColor("white"))
        scale = self.paper.width()/self.size_px[0]
        ml, mt, mr, mb = self.grid.margins()
        inside = self.paper.adjusted(ml*scale, mt*scale, -mr*scale, -mb*scale)
        if inside.isValid() and any((ml, mt, mr, mb)):
            painter.fillRect(self.paper, QColor("#e0e4eb"))
            painter.fillRect(inside, QColor("white"))
            painter.setPen(QPen(QColor("#8493a6"), 1, Qt.DashLine))
            painter.drawRect(inside)
        for i, box in enumerate(boxes):
            if box.isEmpty():
                continue
            if self.grid.borders:
                l, t, r, b = self.grid.borders[i]
                color = self.grid.border_colors[i]
                outer = box.adjusted(-l*scale, -t*scale, r*scale, b*scale)
                if any((l,t,r,b)):
                    painter.fillRect(outer, QColor(color if color.startswith("#") else "white"))
                    painter.setPen(QPen(QColor("#8293a5"), 1, Qt.DotLine))
                    painter.drawRect(outer)
            chosen = i in self.selected if self.hover_slot is None else i == self.hover_slot
            painter.fillRect(box, QColor("#99d9ff" if chosen else "#e6eff6"))
            painter.setPen(
                QPen(QColor("#006bac" if chosen else "#7693aa"), 2 if chosen else 1)
            )
            painter.drawRect(box)
            painter.setPen(QColor("#16334f"))
            title = self.grid.display_address(i)
            painter.save()
            font = painter.font()
            for size in (12, 10, 8):
                font.setPixelSize(size)
                painter.setFont(font)
                metrics = painter.fontMetrics()
                if metrics.horizontalAdvance(title) + 2 <= box.width() and metrics.height() <= box.height():
                    if i < len(self.labels) and box.height() > 34 and box.width() > 35:
                        font.setPixelSize(10)
                        painter.setFont(font)
                        if painter.fontMetrics().horizontalAdvance(self.labels[i]) + 3 < box.width():
                            title += "\n" + self.labels[i]
                    painter.drawText(box, Qt.AlignCenter, title)
                    break
            painter.restore()
        for key, label, rect in self.empty_slots(boxes):
            chosen = key in (self.blank, self.hover_slot)
            painter.fillRect(rect, QColor("#ceebff" if chosen else "#f5f8fb"))
            painter.setPen(QPen(QColor("#3274a8" if chosen else "#8099ae"), 1, Qt.DashLine))
            painter.drawRect(rect)
            painter.setPen(QColor("#355d7a"))
            text = "+ " + label
            painter.drawText(rect, Qt.AlignCenter, text if painter.fontMetrics().horizontalAdvance(text) < rect.width() else "+")
        if self.start is not None:
            painter.setPen(QPen(QColor("#0091ff"), 1, Qt.DashLine))
            painter.drawRect(QRectF(self.start, self.end).normalized())

    def dragEnterEvent(self, event):
        if self.grid and dropped(event.mimeData()):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        boxes = self.boxes()
        pos = event.position()
        if not self.grid or not self.paper.contains(pos):
            self.hover_slot = None
            event.ignore()
        else:
            self.hover_slot = self.target_at(boxes, pos)
            event.acceptProposedAction()
        self.update()

    def dragLeaveEvent(self, event):
        self.hover_slot = None
        self.update()

    def dropEvent(self, event):
        pair = dropped(event.mimeData())
        self.hover_slot = None
        self.update()
        boxes = self.boxes()
        pos = event.position()
        if pair and self.grid and self.paper.contains(pos):
            index = self.target_at(boxes, pos)
            self.placed.emit(pair, index)
            event.acceptProposedAction()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.start = self.end = event.position()

    def mouseMoveEvent(self, event):
        if self.start is not None:
            self.end = event.position()
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.LeftButton or self.start is None:
            return
        pos = event.position()
        area = QRectF(self.start, pos).normalized()
        click = (pos - self.start).manhattanLength() < 5
        self.start = self.end = None
        hits = {
            i
            for i, b in enumerate(self.boxes())
            if not b.isEmpty()
            and (
                b.contains(pos)
                if click
                else b.intersects(area.adjusted(-0.1, -0.1, 0.1, 0.1))
            )
        }
        key = self.target_at(self.boxes(), pos) if click and not hits else -1
        self.blank = key if key <= -2 else None
        if self.blank is not None:
            self.selected.clear()
        elif event.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier):
            self.selected ^= hits
        else:
            self.selected = hits
        self.changed.emit()
        self.update()


class FormulaDialog(SheetDraft, SlotCount, RowActions, QDialog):
    def __init__(self, parent, settings, check_links):
        super().__init__(parent)
        self.settings, self.check_links = replace(settings, repeat_design=False), check_links
        self.formula, self.edits = settings.formula, tuple(settings.edits)
        self.last_source = ""
        self.history, self.future = [], []
        self.setWindowTitle("Thiết kế phôi")
        self.resize(970, 650)
        self.empty = False
        self.stack = QStackedWidget()
        self.main = QWidget()
        self.stack.addWidget(self.main)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.stack)
        form = QVBoxLayout(self.main)
        row = QHBoxLayout()
        form.addLayout(row)
        row.addWidget(QLabel("Phôi cơ bản"))
        self.samples = QComboBox()
        self.samples.addItems(
            [
                "Chọn mẫu…",
                "Lưới đang cấu hình",
                "Hai hàng 6×4 + 3×4 + 3×4",
                "Hai 3×4 + hai 4×6",
                "Hai mặt thẻ",
                "Bắt đầu từ một ô",
            ]
        )
        self.samples.activated.connect(self.sample)
        row.addWidget(self.samples, 1)

        def button(row, label, callback):
            b = QPushButton(label)
            b.setAutoDefault(False)
            b.clicked.connect(callback)
            row.addWidget(b)
            return b

        self.create = button(row, "Tạo mới", self.new_layout)
        row.insertWidget(0, self.create)
        self.quantity = QSpinBox()
        self.quantity.hide()
        self.minus = QPushButton(self)
        self.plus = QPushButton(self)
        self.minus.hide()
        self.plus.hide()
        self.grid_rows, self.grid_cols = QSpinBox(), QSpinBox()
        for label, spin in (("Số dòng", self.grid_rows), ("Số cột", self.grid_cols)):
            row.addWidget(QLabel(label))
            spin.setRange(1, 99)
            spin.setKeyboardTracking(False)
            spin.setButtonSymbols(QSpinBox.NoButtons)
            spin.setFixedWidth(48)
            button(row, "−", spin.stepDown).setFixedWidth(26)
            row.addWidget(spin)
            button(row, "+", spin.stepUp).setFixedWidth(26)
            spin.valueChanged.connect(self.set_grid_dimensions)
        self.total_slots = QLabel()
        row.addWidget(self.total_slots)
        self.undo = button(
            row, "Hoàn tác", lambda: self.restore(self.history, self.future)
        )
        self.redo = button(
            row, "Làm lại", lambda: self.restore(self.future, self.history)
        )
        self.toggle = button(row, "Công thức", self.toggle_editor)
        self.toggle.setCheckable(True)
        self.editor = QPlainTextEdit()
        self.editor.setAccessibleName("Công thức phôi")
        self.editor.setPlaceholderText("Để trống để trở về lưới đều.")
        self.editor.setMaximumHeight(94)
        self.editor.hide()
        form.addWidget(self.editor)
        intro = QLabel(
            "Chọn ô rồi nhấp cỡ hoặc kéo cỡ vào ô. Thả lên khoảng trắng để nối tiếp. Ctrl + nhấp để chọn nhiều ô."
        )
        intro.setWordWrap(True)
        form.addWidget(intro)
        if getattr(parent, "images", None):
            form.addWidget(
                QLabel(
                    "Đổi số ô sẽ xếp lại ảnh theo thứ tự nguồn. Kiểm tra các tờ trước khi xuất."
                )
            )
        self.preview = SheetView()
        self.preview.changed.connect(self.selection)
        self.preview.setFocusPolicy(Qt.ClickFocus)
        self.preview.placed.connect(self.place_size)
        self.workspace = workspace = QHBoxLayout()
        form.addLayout(workspace, 1)
        self.library = SizeLibrary(settings)
        self.library.setMaximumWidth(210)
        self.library.chosen.connect(self.place_size)
        workspace.addWidget(self.library)
        left = self.library.layout_box
        button(left, "+ Thêm cỡ…", lambda: self.library.custom(self.entered_size() or (30, 40)))
        left.addWidget(QLabel("<b>Cụm phôi</b>"))
        self.mix = button(left, "", lambda: self.row_action("mix"))
        self.update_cluster(settings)
        workspace.addWidget(self.preview, 1)
        self.slot_panel = QWidget()
        right = QVBoxLayout(self.slot_panel)
        workspace.addWidget(self.slot_panel)
        self.position = QLabel()
        right.addWidget(self.position)
        self.paper_info = QLabel()
        self.paper_info.setWordWrap(True)
        self.paper_info.setMaximumWidth(215)
        self.paper_info.setMinimumWidth(180)
        row = QHBoxLayout()
        form.addLayout(row)
        self.all = button(row, "Chọn hết", self.select_all)
        row.addWidget(QLabel("Chia ô thành:"))
        self.rows, self.cols = QSpinBox(), QSpinBox()
        for label, spin, value in (("Dòng", self.rows, 1), ("Cột", self.cols, 2)):
            row.addWidget(QLabel(label))
            spin.setRange(1, 32)
            spin.setValue(value)
            row.addWidget(spin)
        self.divide = button(row, "Chia đều", lambda: self.edit("split"))
        self.wide = button(row, "Chia cột 2:1:1", lambda: self.edit("wide"))
        self.wide.setToolTip(
            "Chia mỗi ô thành ba cột. Cột đầu rộng gấp đôi mỗi cột sau."
        )
        self.join = button(row, "Gộp ô", lambda: self.edit("merge"))
        self.width_input, self.height_input = QDoubleSpinBox(), QDoubleSpinBox()
        for title, field in (("Rộng", self.width_input), ("Cao", self.height_input)):
            line = QHBoxLayout()
            right.addLayout(line)
            line.addWidget(QLabel(title))
            field.setDecimals(4)
            field.setRange(0, 999999)
            field.setSpecialValueText("Giữ riêng")
            field.setSuffix(" " + settings.slot_unit)
            field.setSingleStep(0.1 if settings.slot_unit == "cm" else 1)
            field.setToolTip("Đặt 0 để giữ kích thước hiện tại của từng ô trên trục này.")
            line.addWidget(field, 1)
        self.size_button = button(right, "Đổi cỡ từng ô", self.resize_selection)
        self.rotate = button(right, "Xoay phôi 90°", self.rotate_size)
        self.remove = button(right, "Xóa ô đã chọn    Del", lambda: self.row_action("remove"))
        self.append = button(right, "+ Thêm phôi kế tiếp", self.add_next)
        right.addSpacing(6)
        right.addWidget(QLabel("<b>Hàng đang chọn</b>"))
        self.copy_row = button(right, "Lặp thêm 1 hàng", lambda: self.row_action("copy"))
        self.fill_row = button(right, "Lặp vừa giấy    M", lambda: self.row_action("fill"))
        right.addStretch()
        right.addWidget(QLabel("<b>Thông số tờ</b>"))
        right.addWidget(self.paper_info)
        self.repeat = QCheckBox("Lặp cụm vừa giấy · Chỉnh một cụm ở đây, áp dụng cho cả tờ")
        if settings.repeat_limit:
            self.repeat.setText(f"Lặp từng cụm · tối đa {settings.repeat_limit} cụm trên tờ")
        self.repeat.setChecked(settings.repeat_design)
        self.repeat.clicked.connect(self.render)
        form.addWidget(self.repeat)
        hint = QHBoxLayout()
        hint.addWidget(QLabel("Gợi ý phần giấy trống"))
        self.choices = QComboBox()
        self.choices.setAccessibleName("Vị trí và cỡ phôi còn vừa")
        hint.addWidget(self.choices, 1)
        self.insert_choice = button(hint, "Đặt ô", self.use_choice)
        self.library.updated.connect(self.suggest)
        form.addLayout(hint)
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setWordWrap(True)
        form.addWidget(self.summary)
        self.buttons = buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.apply = buttons.button(QDialogButtonBox.Ok)
        self.apply.setAutoDefault(False)
        self.apply.setDefault(False)
        self.apply.setText("Áp dụng")
        self.apply.setObjectName("run")
        buttons.button(QDialogButtonBox.Cancel).setText("Hủy")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        footer = QHBoxLayout()
        self.preset_name = QLineEdit()
        self.preset_name.returnPressed.connect(lambda: self.save_design() if self.host else None)
        self.preset_name.setPlaceholderText("Tên preset mới")
        self.preset_name.setVisible(parent is not None)
        footer.addWidget(self.preset_name, 1)
        footer.addWidget(buttons)
        form.addLayout(footer)
        self.timer = QTimer(self, singleShot=True, interval=220)
        self.timer.timeout.connect(self.refresh)
        self.editor.textChanged.connect(self.pending)
        self.render()
        initial = getattr(getattr(parent, "pv_widget", None), "selected_slot", -1)
        if settings.repeat_design and self.preview.grid and initial >= 0:
            initial %= self.preview.grid.count
        if self.preview.grid and self.preview.grid.active(initial):
            self.preview.selected = {initial}
            self.selection()

    def update_cluster(self, settings):
        def dimension(mm):
            return f"{convert(mm, 'mm', settings.slot_unit, settings.dpi):.4g}"
        self.mix.setText(f"{dimension(60)}×{dimension(40)} + 2 ô {dimension(30)}×{dimension(40)}")

    def keyPressEvent(self, event):
        if self.quantity.hasFocus() and event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.quantity.interpretText()
            event.accept()
            return
        if self.stack.currentIndex() and event.key() == Qt.Key_Escape:
            self.border_panel.reject()
            return
        if (event.key() == Qt.Key_Delete and self.stack.currentIndex() == 0
                and self.remove.isEnabled() and not isinstance(self.focusWidget(),
                    (QLineEdit, QPlainTextEdit, QAbstractSpinBox, QComboBox))):
            self.remove.click()
            return
        mode = getattr(self.parent().window(), "shortcut_mode", None) if self.parent() else None
        if (self.slot_panel.isVisible() and event.key() == Qt.Key_M and not event.modifiers() and self.fill_row.isEnabled()
                and getattr(mode, "enabled", True) and not self.editor.hasFocus() and not self.preset_name.hasFocus()
                and not any(w.hasFocus() for w in (self.width_input, self.height_input, self.rows, self.cols))):
            if not event.isAutoRepeat():
                self.fill_row.click()
            return
        super().keyPressEvent(event)

    def entered_size(self):
        if not self.width_input.value() or not self.height_input.value():
            return None
        return tuple(round(convert(field.value(), self.settings.slot_unit, "mm", self.settings.dpi), 6)
                     for field in (self.width_input, self.height_input))

    def add_next(self):
        pair = self.entered_size()
        if pair:
            self.place_size(pair, self.preview.blank if self.preview.blank is not None else -1)
        else:
            self.summary.setText("Nhập đủ rộng và cao để thêm phôi.")

    def rotate_size(self):
        ids = sorted(self.preview.selected)
        if self.change(self.formula, self.edits + (("rotate", ids, 1, 1),)):
            self.preview.selected = set(ids)
            self.selection()
            self.preview.update()

    def toggle_editor(self, checked):
        self.editor.setVisible(checked)
        if checked:
            self.editor.setFocus()

    def sample(self, index):
        if index == 5:
            self.new_rows([[self.entered_size() or (30, 40)]], [0])
        elif index:
            self.change("", () if index == 1 else (("template", [index - 1], 1, 1),))

    def selection(self):
        n = len(self.preview.selected)
        self.join.setEnabled(n >= 2)
        self.divide.setEnabled(n > 0)
        self.wide.setEnabled(n > 0)
        self.all.setEnabled(bool(self.preview.grid and self.preview.grid.count))
        grid = self.preview.grid
        label = grid.display_address(next(iter(self.preview.selected))) if n == 1 else f"{n} ô"
        if self.preview.blank is not None:
            label = next((a for k, a, _ in self.preview.empty_slots(self.preview.boxes())
                          if k == self.preview.blank), "")
        self.size_button.setText(f"Đặt vào {label}" if n else "Đổi cỡ từng ô")
        self.position.setText(f"<b>Đang chọn · {label}</b>" if n or self.preview.blank is not None else "<b>Chọn ô trên tờ</b>")
        self.append.setText(f"Đặt vào {label}" if self.preview.blank is not None else "+ Thêm phôi kế tiếp")
        self.library.setEnabled(bool(grid))
        self.size_button.setEnabled(bool(n))
        self.rotate.setEnabled(bool(n))
        allowed = bool(grid and self.preview.show_empty)
        self.sync_quantity()
        self.remove.setEnabled(bool(n))
        self.copy_row.setEnabled(allowed and bool(n))
        self.fill_row.setEnabled(allowed and bool(n))
        self.mix.setEnabled(allowed)
        self.append.setEnabled(bool(grid))
        self.start_size = []
        for axis, field in enumerate((self.width_input, self.height_input)):
            field.setEnabled(bool(grid))
            values = {self.sizes[i][axis] for i in self.preview.selected}
            if n:
                field.setValue(values.pop() if len(values) == 1 else 0)
            elif grid:
                field.setValue(self.sizes[-1][axis] if self.sizes else
                               convert((30,40)[axis], "mm", self.settings.slot_unit, self.settings.dpi))
            self.start_size.append(field.value())
        info = self.note
        if n == 1:
            i = next(iter(self.preview.selected))
            w, h = self.sizes[i]
            info += f" · {self.preview.grid.display_address(i)} · {w:g} × {h:g} {self.settings.slot_unit}"
        elif n:
            info += f" · Chọn {n} ô"
            if n <= 6:
                info += " · " + ", ".join(self.preview.grid.display_address(i)
                                         for i in sorted(self.preview.selected))
        if grid and not self.preview.show_empty:
            info += " · Thêm hoặc xóa sẽ chuyển các ô sang tọa độ cố định."
        self.summary.setText(info)
        self.suggest()

    def resize_selection(self):
        selected = sorted(self.preview.selected)
        scale = {"mm": 1, "cm": 10, "px": 25.4 / self.settings.dpi}[self.settings.slot_unit]
        dims = [field.value() * scale if field.value() and field.value() != old else None
                for field, old in zip((self.width_input, self.height_input), self.start_size)]
        if not selected or not any(dims):
            return True
        return self.apply_size(selected, dims)

    def apply_size(self, selected, dims):
        edits = self.edits
        if edits and edits[-1][0] == "resize" and list(edits[-1][1]) == selected:
            dims = [v if v is not None else old for v, old in zip(dims, edits[-1][2:])]
            edits = edits[:-1]
        if self.change(self.formula, edits + (("resize", selected, *dims),)):
            self.preview.selected = set(selected)
            self.preview.update()
            self.selection()
            return True
        return False

    def select_all(self):
        self.preview.setFocus()
        grid = self.preview.grid
        self.preview.blank = None
        self.preview.selected = {i for i in range(grid.count) if grid.active(i)}
        self.preview.update()
        self.selection()

    def edit(self, kind):
        dims = (
            (self.rows.value(), self.cols.value())
            if kind == "split"
            else (1, 3)
            if kind == "wide"
            else (1, 1)
        )
        op = (kind, sorted(self.preview.selected), *dims)
        self.change(self.formula, self.edits + (op,))

    def validate_draft(self, draft):
        grid = checked_grid(draft)
        self.check_links(grid)
        if self.repeat.isChecked() and (draft.formula or draft.edits):
            checked_grid(replace(draft, repeat_design=True))

        return grid

    def sync_quantity(self):
        super().sync_quantity()
        grid = self.preview.grid
        if not hasattr(self, "grid_rows"):
            return
        regular = bool(grid is not None and not grid.nested and not (self.settings.spacing or {}).get("slots"))
        cols = max(1, self.settings.cols)
        rows = max(1, (grid.count + cols - 1) // cols) if grid else 1
        for spin, value in ((self.grid_rows, rows), (self.grid_cols, cols)):
            spin.blockSignals(True)
            spin.setValue(value)
            spin.setEnabled(regular)
            spin.setToolTip("Lưới đều" if regular else "Bố cục tùy chỉnh: dùng công cụ chia, gộp hoặc thêm ô.")
            spin.blockSignals(False)
        self.total_slots.setText(f"{grid.count if grid else 0} ô")

    def set_grid_dimensions(self, *_):
        grid = self.preview.grid
        if grid is None or grid.nested or (self.settings.spacing or {}).get("slots"):
            return
        rows, cols = self.grid_rows.value(), self.grid_cols.value()
        draft = replace(self.settings, count=rows*cols, cols=cols, formula="", edits=())
        try:
            test = self.validate_draft(draft)
            if any(x > y for x, y in zip(test.extent(), self.preview.size_px)):
                raise ValueError("Lưới vượt khổ giấy.")
        except ValueError as exc:
            self.summary.setText(str(exc))
            self.sync_quantity()
            return
        self.history.append(self.snapshot())
        self.future.clear()
        self.empty = False
        self.settings = draft
        self.formula, self.edits = "", ()
        if self.host:
            self.host._set_val("cols", str(cols))
        self.set_base(draft.count, draft.spacing)
        self.render()

    def snapshot(self):
        return self.formula, self.edits, self.empty, self.settings.spacing, self.repeat.isChecked(), self.settings.count, self.settings.cols

    def new_layout(self):
        self.history.append(self.snapshot())
        self.future.clear()
        self.timer.stop()
        self.preview.selected.clear()
        self.empty = True
        self.formula, self.edits = "", ()
        self.repeat.setChecked(False)
        self.preset_name.clear()
        spacing = self.settings.spacing
        if spacing:
            spacing = dict(spacing, slots={}, styles={})
            self.settings = replace(self.settings, spacing=spacing)
            if self.host:
                self.host.spacing = spacing
        if self.host:
            self.panels.setCurrentIndex(0)
        self.render()

    def change(self, formula, edits):
        try:
            draft = replace(self.settings, formula=formula, edits=edits)
            self.validate_draft(draft)
        except ValueError as exc:
            self.summary.setText(str(exc))
            return False
        if self.empty or (formula, edits) != (self.formula, self.edits):
            self.history.append(self.snapshot())
            self.future.clear()
        self.empty = False
        self.formula, self.edits = formula, edits
        self.render()
        return True

    def restore(self, stack, other):
        other.append(self.snapshot())
        self.formula, self.edits, self.empty, spacing, repeat, count, cols = stack.pop()
        self.settings = replace(self.settings, cols=cols)
        if self.host:
            self.host._set_val("cols", str(cols))
        self.set_base(count, spacing)
        self.repeat.setChecked(repeat)
        self.render()

    @property
    def repeat_design(self):
        return bool(self.formula or self.edits) and self.repeat.isChecked()

    def pending(self):
        self.repeat.setEnabled(False)
        self.apply.setEnabled(False)
        if self.host:
            self.save_copy.setEnabled(False)
        self.preview.set_grid(None, None)
        self.note = "Đang kiểm tra công thức…"
        self.selection()
        self.timer.start()

    def refresh(self):
        self.timer.stop()
        if not self.change(self.editor.toPlainText().strip(), ()):
            self.apply.setEnabled(False)

    def render(self):
        self.timer.stop()
        draft = replace(self.settings, formula=self.formula, edits=self.edits)
        index = 0 if self.formula else 1
        if self.edits:
            index = self.edits[0][1][0] + 1 if self.edits[0][0] == "template" else 1
        custom = bool(self.edits and self.edits[0][0] == "rows")
        self.samples.setItemText(0, "Bản đồ tùy chỉnh" if custom or self.formula else "Chọn mẫu…")
        self.samples.setCurrentIndex(0 if custom else index)
        self.repeat.setEnabled(bool(self.formula or self.edits))
        self.undo.setEnabled(bool(self.history))
        self.redo.setEnabled(bool(self.future))
        self.apply.setEnabled(False)
        try:
            cw, ch = canvas_px(draft)
            if self.empty:
                grid = replace(make_grid(replace(draft, spacing=None, count=1, cols=1)), count=0)
                self.samples.setItemText(0, "Tờ trống")
                self.samples.setCurrentIndex(0)
            else:
                grid = make_grid(draft)
            self.editor.blockSignals(True)
            try:
                source = resolve(draft)
                self.last_source = source
                if self.editor.toPlainText().strip() != source:
                    self.editor.setPlainText(source)
            finally:
                self.editor.blockSignals(False)
            if source:
                scale = {"mm": 1, "cm": 10, "px": 25.4 / draft.dpi}[draft.slot_unit]
                self.sizes = [(float(w)/scale, float(h)/scale)
                              for _, _, _, w, h, _ in physical(Parser(source).parse(), draft)[2]]
            else:
                self.sizes = [(draft.slot_w, draft.slot_h)] * grid.count
            self.preview.show_empty = (not self.formula and grid.active_count == grid.count
                                       and not (draft.spacing or {}).get("slots")
                                       and all(op[0] in ("rows", "template", "resize", "rotate") for op in self.edits))
            self.preview.labels = [f"{w:.4g} × {h:.4g}" for w, h in self.sizes]
            self.preview.set_grid(grid, (cw, ch))
            unit = draft.slot_unit
            def length(px):
                return f"{convert(px, 'px', unit, draft.dpi):.4g}"
            margin = " / ".join(f"{x:.4g}" for x in draft.margins())
            free = ch - (sum(grid.margins()[1::2]) if self.empty else grid.extent()[1])
            self.paper_info.setText(
                f"{length(cw)} × {length(ch)} {unit} · {draft.dpi} DPI\n"
                f"Lề T / Trên / P / Dưới\n{margin} {unit}\n"
                f"Khe đặt {draft.gap_x:.4g} × {draft.gap_y:.4g} {unit}\n"
                f"Còn dọc {length(free)} {unit}"
            )
            self.note = f"{grid.active_count}/{grid.count} ô hiện · {draft.dpi} DPI"
            if grid.active_count < grid.count:
                self.note += " · Ô ẩn vẫn giữ thứ tự ảnh"
            if self.empty:
                self.note = "Tờ trống · Chọn cỡ trong thư viện hoặc đặt gợi ý đầu tiên vào A1."
            elif grid.extent()[0] > cw or grid.extent()[1] > ch:
                self.note += " · Lưới vượt khổ giấy"
            fits = bool(grid.active_count and grid.extent()[0] <= cw and grid.extent()[1] <= ch)
            if self.repeat_design and fits:
                sheet = checked_grid(replace(draft, repeat_design=True))
                self.note = f"{sheet.copy_count} cụm · {sheet.active_count} ô hiện trên tờ"
            self.apply.setEnabled(fits)
        except ValueError as exc:
            self.preview.set_grid(None, None)
            self.note = str(exc)
        self.selection()
        if self.host:
            self.sync_controls()

    def accept(self):
        if self.host:
            if self.prepare_design():
                super().accept()
            return
        if self.timer.isActive():
            self.refresh()
        if self.apply.isEnabled() and self.resize_selection() and self.apply.isEnabled():
            super().accept()
