"""Physical size library and row operations for the layout draft."""
import json
from dataclasses import replace

from PySide6.QtCore import Qt, QMimeData, Signal
from PySide6.QtGui import QDrag, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QDialog, QDoubleSpinBox, QFormLayout,
                               QDialogButtonBox, QPushButton, QVBoxLayout, QWidget,
                               QLabel, QScrollArea, QMenu)

from studio.data.storage import load_session, save_session
from studio.ui.units import convert

MIME = "application/x-crop-print-mm"
STANDARD = [(20, 30), (30, 40), (40, 60), (60, 40), (50, 50), (85.6, 54)]
MIX = [(60, 40), (30, 40), (30, 40)]


def valid(pair):
    return (isinstance(pair, (list, tuple)) and len(pair) == 2 and
            all(type(x) in (int, float) and 0 < x <= 999999 for x in pair))


def dropped(data):
    try:
        pair = json.loads(bytes(data.data(MIME)))
        return tuple(pair) if valid(pair) else None
    except (ValueError, RecursionError):
        return None


class SizeButton(QPushButton):
    def __init__(self, label, pair):
        super().__init__(label)
        self.setAutoDefault(False)
        self.pair = pair
        pix = QPixmap(28, 28)
        pix.fill(Qt.transparent)
        painter = QPainter(pix)
        painter.setPen(Qt.GlobalColor.darkCyan)
        w, h = [max(2, round(x / max(pair) * 25)) for x in pair]
        painter.drawRect((27-w)//2, (27-h)//2, w, h)
        painter.end()
        self.setIcon(QIcon(pix))
        self.setIconSize(pix.size())
        self.origin = None
        self.setMinimumHeight(34)
        self.setToolTip("Nhấp để đặt vào ô chọn hoặc kéo thả lên tờ. Nhấp phải để quản lý.")

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.origin = event.position()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if (self.origin is not None and event.buttons() & Qt.LeftButton and
                (event.position() - self.origin).manhattanLength() >= QApplication.startDragDistance()):
            self.origin = None
            self.setDown(False)
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData(MIME, json.dumps(self.pair).encode())
            drag.setMimeData(mime)
            drag.setPixmap(self.grab())
            drag.exec(Qt.CopyAction)
            return
        super().mouseMoveEvent(event)


class SizeLibrary(QWidget):
    chosen = Signal(object)

    def __init__(self, settings):
        super().__init__()
        self.unit, self.dpi = settings.slot_unit, settings.dpi
        data = load_session().get("quick_sizes_mm", STANDARD)
        self.pairs = [tuple(p) for p in data if valid(p)] if isinstance(data, list) else []
        self.pairs = self.pairs or STANDARD.copy()
        self.layout_box = QVBoxLayout(self)
        self.layout_box.setContentsMargins(0, 0, 0, 0)
        self.layout_box.addWidget(QLabel(f"<b>Thư viện phôi · {self.unit}</b>"))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(172)
        scroll.setFrameShape(QScrollArea.NoFrame)
        self.layout_box.addWidget(scroll)
        self.items = QWidget()
        self.listing = QVBoxLayout(self.items)
        self.listing.setContentsMargins(0, 0, 0, 0)
        self.listing.setAlignment(Qt.AlignTop)
        scroll.setWidget(self.items)
        self.refresh()

    def refresh(self):
        while self.listing.count():
            self.listing.takeAt(0).widget().deleteLater()
        for i, pair in enumerate(self.pairs):
            label = " × ".join(f"{convert(v, 'mm', self.unit, self.dpi):.7g}" for v in pair)
            b = SizeButton(label, pair)
            b.clicked.connect(lambda checked=False, p=pair: self.chosen.emit(p))
            b.setContextMenuPolicy(Qt.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda pos, j=i, btn=b: self.manage(j, btn.mapToGlobal(pos)))
            self.listing.addWidget(b)

    def store(self):
        save_session({"quick_sizes_mm": self.pairs})
        self.refresh()

    def manage(self, i, pos):
        menu = QMenu(self)
        edit = menu.addAction("Sửa kích thước…")
        up = menu.addAction("Đưa lên")
        up.setEnabled(i > 0)
        down = menu.addAction("Đưa xuống")
        down.setEnabled(i + 1 < len(self.pairs))
        remove = menu.addAction("Bỏ khỏi thư viện")
        remove.setEnabled(len(self.pairs) > 1)
        action = menu.exec(pos)
        menu.deleteLater()
        if action == edit:
            self.custom(self.pairs[i], i)
        elif action == remove:
            self.pairs.pop(i)
            self.store()
        elif action in (up, down):
            self.pairs.insert(i + (-1 if action == up else 1), self.pairs.pop(i))
            self.store()

    def custom(self, pair, index=None):
        dialog = QDialog(self)
        dialog.setWindowTitle("Kích thước phôi")
        form = QFormLayout(dialog)
        fields = []
        for title, v in zip(("Rộng", "Cao"), pair):
            spin = QDoubleSpinBox()
            spin.setDecimals(5)
            spin.setRange(.00001, 999999)
            spin.setSuffix(" " + self.unit)
            spin.setValue(convert(v, "mm", self.unit, self.dpi))
            fields.append((spin, spin.value(), v))
            form.addRow(title, spin)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec():
            size = tuple(v if f.value() == old else round(convert(f.value(), self.unit, "mm", self.dpi), 6)
                         for f, old, v in fields)
            if valid(size) and size not in self.pairs:
                if index is None:
                    self.pairs.append(size)
                else:
                    self.pairs[index] = size
                self.store()
        dialog.deleteLater()


class RowActions:
    """Shared draft transactions. Only flat rows may be compacted or extended."""

    def group_rows(self):
        grid = self.preview.grid
        if not grid or grid.active_count != grid.count:
            raise ValueError("Hãy hiện đủ các ô trước khi đổi hàng.")
        if self.formula or any(op[0] in ("split", "wide", "merge") for op in self.edits):
            raise ValueError("Bản đồ có nhóm lồng hoặc công thức riêng. Chọn mẫu theo hàng để thêm, bỏ hoặc lặp hàng.")
        rows, tracks = [], []
        bottom = -1
        for i, pair in enumerate(self.sizes):
            l, t, r, b = grid.rect(i)
            if not tracks or tracks[-1][0] != t:
                if t < bottom:
                    raise ValueError("Phôi lồng lệch hàng. Hãy gộp các ô cùng hàng trước.")
                tracks.append((t, i))
                rows.append([])
            elif l < grid.rect(i-1)[2]:
                raise ValueError("Thứ tự ô không theo chiều từ trái sang phải.")
            bottom = max(bottom, b)
            rows[-1].append(tuple(round(convert(v, self.settings.slot_unit, "mm", self.settings.dpi), 6)
                                  for v in pair))
        return rows, [i for t, i in tracks]

    def new_rows(self, rows, targets):
        if not rows:
            self.summary.setText("Cần giữ ít nhất một ô. Chọn cỡ khác để thay ô cuối.")
            return False
        if (self.settings.spacing or {}).get("slots"):
            self.summary.setText("Hãy bỏ viền riêng từng ô trước khi đánh lại địa chỉ hàng.")
            return False
        if self.change("", (("rows", rows, 1, 1),)):
            self.preview.selected = set(targets)
            self.selection()
            self.preview.update()
            return True
        return False

    def place_size(self, pair, target=None):
        if not self.preview.grid:
            return
        if target is None:
            target = self.preview.blank
        if target is not None and target <= -2:
            self.row_action("insert", (pair, -target-2))
            return
        ids = sorted(self.preview.selected) if target is None else [target]
        if not ids or target == -1:
            self.row_action("append", pair)
            return
        self.apply_size(ids, pair)

    def row_action(self, kind, pair=None):
        try:
            self._row_action(kind, pair)
        except ValueError as exc:
            self.summary.setText(str(exc))

    def _row_action(self, kind, pair):
        rows, starts = self.group_rows()
        selected = self.preview.selected
        count = self.preview.grid.count

        def fits(candidate):
            draft = replace(self.settings, formula="", edits=(("rows", candidate, 1, 1),))
            try:
                self.validate_draft(draft)
                return True
            except ValueError:
                return False

        if kind == "remove":
            keep = [[p for j, p in enumerate(row, start) if j not in selected]
                    for start, row in zip(starts, rows)]
            self.new_rows([row for row in keep if row], [])
        elif kind == "insert":
            size, row = pair
            if row == len(rows):
                self.new_rows(rows + [[size]], [count])
            else:
                rows[row].append(size)
                self.new_rows(rows, [starts[row]+len(rows[row])-1])
        elif kind == "append":
            candidate = rows[:-1] + [rows[-1] + [pair]]
            self.new_rows(candidate if fits(candidate) else rows + [[pair]], [count])
        elif kind == "mix":
            self.new_rows(rows + [MIX], range(count, count+len(MIX)))
        else:
            lines = [row for start, row in zip(starts, rows)
                     if any(i in selected for i in range(start, start + len(row)))]
            if len(lines) != 1:
                raise ValueError("Chọn một ô trong hàng muốn lặp.")
            line = lines[0]
            copies = 1
            if kind == "fill":
                upper = (1000 - count) // len(line)
                while copies < upper and fits(rows + [line] * copies):
                    copies *= 2
                lo, hi = 0, min(copies, upper)
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    if fits(rows + [line] * mid):
                        lo = mid
                    else:
                        hi = mid - 1
                copies = max(1, lo)
            self.new_rows(rows + [line] * copies, range(count, count+len(line)))
