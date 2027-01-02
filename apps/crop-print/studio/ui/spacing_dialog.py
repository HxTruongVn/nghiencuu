"""Edit blank space without changing the physical image size."""
from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox, QColorDialog, QHBoxLayout,
    QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QGridLayout,
    QLabel, QPushButton, QVBoxLayout,
)

from studio.ui.nested_editor import checked_grid
from studio.ui.units import convert


class SpacingDialog(QDialog):
    def __init__(self, parent, settings, address, label=None, embedded=False):
        super().__init__(parent)
        if embedded:
            self.setWindowFlags(Qt.Widget)
        self.setWindowTitle("Viền ngoài và khe bổ sung")
        self.settings = settings
        self.address = address
        options = settings.spacing or {}
        self.overrides = dict(options.get("slots", {}))
        form = QVBoxLayout(self)
        form.addWidget(QLabel("Viền ngoài ảnh · Tỷ lệ % tính theo cạnh ngắn của từng ô"))
        grid = QGridLayout()
        form.addLayout(grid)

        def fields(row, title, labels, values, style=None):
            percent = (style or {}).get("unit") == "%"
            grid.addWidget(QLabel(title), row, 0)
            result = []
            for col, (label, value) in enumerate(zip(labels, values), 1):
                spin = QDoubleSpinBox()
                spin.setDecimals(5)
                spin.setRange(0, 9999999)
                spin.setSingleStep(0.1 if percent or settings.slot_unit == "cm" else 1)
                spin.setSuffix(" %" if percent else " " + settings.slot_unit)
                spin.setValue(value if percent else convert(value, "mm", settings.slot_unit, settings.dpi))
                spin.setProperty("initial", spin.value())
                spin.setProperty("stored", value)
                spin.setProperty("percent", percent)
                spin.setAccessibleName(title + " " + label)
                grid.addWidget(QLabel(label), row-1, col)
                grid.addWidget(spin, row, col)
                result.append(spin)
            return result

        def style_row(style, fields):
            row = QHBoxLayout()
            form.addLayout(row)
            percent = QCheckBox("Theo % cạnh ngắn")
            percent.setChecked(style.get("unit") == "%")
            row.addWidget(percent)

            def toggle_percent(enabled):
                for field in fields:
                    field.setSuffix(" %" if enabled else " " + settings.slot_unit)
                    field.setSingleStep(0.1 if enabled or settings.slot_unit == "cm" else 1)
            percent.toggled.connect(toggle_percent)
            link = QCheckBox("Đều 4 cạnh")
            link.setChecked(len({f.value() for f in fields}) == 1)
            row.addWidget(link)

            def sync(value):
                if link.isChecked():
                    for field in fields:
                        field.blockSignals(True)
                        field.setValue(value)
                        field.blockSignals(False)

            for field in fields:
                field.valueChanged.connect(sync)
            link.clicked.connect(lambda: sync(fields[0].value()))
            color = QComboBox()
            for title, value in (("Theo nền", "paper"), ("Trắng", "#ffffff"),
                                 ("Đen", "#000000"), ("Trong suốt", "transparent")):
                color.addItem(title, value)
            value = style.get("color", "paper")
            if color.findData(value) < 0:
                color.addItem(value, value)
            color.setCurrentIndex(color.findData(value))
            row.addWidget(color)
            color.setEditable(True)
            color.setInsertPolicy(QComboBox.NoInsert)
            choose = QPushButton("Chọn màu")
            choose.setCheckable(True)
            row.addWidget(choose)
            color.setToolTip("Chọn màu có sẵn hoặc nhập #RRGGBB")
            palette = QColorDialog(self)
            palette.setOptions(QColorDialog.DontUseNativeDialog | QColorDialog.NoButtons)
            palette.setWindowFlags(Qt.Widget)
            form.addWidget(palette)
            palette.hide()
            choose.toggled.connect(palette.setVisible)
            palette.currentColorChanged.connect(lambda c: color.setEditText(c.name()))
            return percent, color, link, choose, palette

        labels = ["Trái", "Trên", "Phải", "Dưới"]
        default = options.get("border", [0]*4)
        self.common = fields(1, "Mặc định", labels, default, options)
        self.common_style = style_row(options, self.common)
        self.styles = dict(options.get("styles", {}))
        if address:
            label = label or address
            self.local = QCheckBox(f"Viền riêng ô {label} · Áp dụng cho mọi bản lặp")
            self.local.setChecked(address in self.overrides)
            form.addWidget(self.local)
            grid = QGridLayout()
            form.addLayout(grid)
            self.edges = fields(1, label, labels, self.overrides.get(address, default), self.styles.get(address, options))
            self.local_style = style_row(self.styles.get(address, options), self.edges)
            for field in (*self.edges, *self.local_style):
                field.setEnabled(self.local.isChecked())
                self.local.toggled.connect(field.setEnabled)
        else:
            form.addWidget(QLabel("Chọn ô trên tờ trước khi chỉnh viền để đặt viền riêng."))
        self.flex = QCheckBox("Điều tiết khoảng cách theo lề giấy")
        self.flex.setChecked("caps" in options or bool(options.get("mode")))
        form.addWidget(self.flex)
        self.mode = QComboBox()
        self.mode.addItem("Chỉ định trần tổng · Hai viền + khe", "total")
        self.mode.addItem("Tự động · Giãn hết vùng trong lề", "auto")
        if "caps" in options and "mode" not in options:
            self.mode.addItem("Giữ trần khe bổ sung của preset cũ", "legacy")
        self.mode.setCurrentIndex(self.mode.findData(options.get("mode", "legacy" if "caps" in options else "total")))
        form.addWidget(self.mode)
        grid = QGridLayout()
        form.addLayout(grid)
        self.caps = fields(1, "Trần", ["Ngang", "Dọc"], options.get("caps", [5,5]))

        def update_mode():
            self.mode.setEnabled(self.flex.isChecked())
            for field in self.caps:
                field.setEnabled(self.flex.isChecked() and self.mode.currentData() != "auto")

        self.mode.currentIndexChanged.connect(update_mode)
        self.flex.toggled.connect(update_mode)
        update_mode()
        form.addWidget(QLabel("Khe có thể thu về 0. Viền nằm ngoài kích thước ảnh."))
        if settings.formula:
            form.addWidget(QLabel("Giữ khe bên trong công thức. Trần khe chỉ áp dụng giữa các cụm."))
        self.note = QLabel()
        self.note.setWordWrap(True)
        form.addWidget(self.note)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Áp dụng")
        buttons.button(QDialogButtonBox.Cancel).setText("Hủy")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        reset = QPushButton("Đặt lại toàn bộ")
        reset.clicked.connect(self.reset)
        buttons.addButton(reset, QDialogButtonBox.ResetRole)
        form.addWidget(buttons)

    def reset(self):
        self.overrides.clear()
        self.styles.clear()
        self.common_style[0].setChecked(False)
        self.common_style[1].setCurrentIndex(0)
        self.common_style[1].setEditText(self.common_style[1].itemText(0))
        self.mode.setCurrentIndex(0)
        for field in self.common:
            field.setValue(0)
        if self.address:
            self.local.setChecked(False)
        self.flex.setChecked(False)

    def accept(self):
        def values(fields, percent=False):
            result = []
            for field in fields:
                value = field.value()
                if value == field.property("initial") and percent == field.property("percent"):
                    result.append(field.property("stored"))
                else:
                    result.append(value if percent else convert(value, self.settings.slot_unit, "mm", self.settings.dpi))
            return result

        for controls in [self.common_style] + ([self.local_style] if self.address and self.local.isChecked() else []):
            color = controls[1]
            text = color.currentText().strip()
            index = color.findText(text)
            if index < 0:
                if len(text) != 7 or not text.startswith("#") or not QColor(text).isValid():
                    self.note.setText("Chọn màu có sẵn hoặc nhập mã màu dạng #RRGGBB.")
                    return
                color.addItem(text, text)
                index = color.count()-1
            color.setCurrentIndex(index)
        border = values(self.common, self.common_style[0].isChecked())
        slots = dict(self.overrides)
        if self.address:
            if self.local.isChecked():
                slots[self.address] = values(self.edges, self.local_style[0].isChecked())
            else:
                slots.pop(self.address, None)
        def style(controls):
            return {"unit": "%" if controls[0].isChecked() else "mm",
                    "color": controls[1].currentData()}

        styles = dict(self.styles)
        if self.address:
            if self.local.isChecked():
                styles[self.address] = style(self.local_style)
            else:
                styles.pop(self.address, None)
        options = {"border": border, "slots": slots, "styles": styles, **style(self.common_style)}
        if self.flex.isChecked():
            mode = self.mode.currentData()
            if mode != "legacy":
                options["mode"] = mode
            if mode != "auto":
                options["caps"] = values(self.caps)
        elif not any(border) and not slots:
            options = {}
        self.result_spacing = options or None
        try:
            checked_grid(replace(self.settings, spacing=self.result_spacing))
        except ValueError as exc:
            self.note.setText(str(exc))
            return
        super().accept()
