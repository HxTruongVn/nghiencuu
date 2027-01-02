"""Edit blank space without changing the physical image size."""
from dataclasses import replace

from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QGridLayout,
    QLabel, QPushButton, QVBoxLayout,
)

from studio.ui.nested_editor import checked_grid


class SpacingDialog(QDialog):
    def __init__(self, parent, settings, address):
        super().__init__(parent)
        self.setWindowTitle("Viền ngoài và khe bổ sung")
        self.settings = settings
        self.address = address
        options = settings.spacing or {}
        self.overrides = dict(options.get("slots", {}))
        form = QVBoxLayout(self)
        form.addWidget(QLabel("Viền để trống bên ngoài ảnh (mm) · Không thu nhỏ ảnh"))
        grid = QGridLayout()
        form.addLayout(grid)

        def fields(row, title, labels, values):
            grid.addWidget(QLabel(title), row, 0)
            result = []
            for col, (label, value) in enumerate(zip(labels, values), 1):
                spin = QDoubleSpinBox()
                spin.setRange(0, 99999)
                spin.setDecimals(3)
                spin.setSingleStep(0.1)
                spin.setValue(value)
                spin.setAccessibleName(title + " " + label)
                grid.addWidget(QLabel(label), row-1, col)
                grid.addWidget(spin, row, col)
                result.append(spin)
            return result

        labels = ["Trái", "Trên", "Phải", "Dưới"]
        default = options.get("border", [0]*4)
        self.common = fields(1, "Mặc định", labels, default)
        if address:
            self.local = QCheckBox(f"Viền riêng ô {address} · Áp dụng cho mọi bản lặp")
            self.local.setChecked(address in self.overrides)
            form.addWidget(self.local)
            grid = QGridLayout()
            form.addLayout(grid)
            self.edges = fields(1, address, labels, self.overrides.get(address, default))
            for field in self.edges:
                field.setEnabled(self.local.isChecked())
                self.local.toggled.connect(field.setEnabled)
        else:
            form.addWidget(QLabel("Chọn ô trên tờ trước khi mở hộp này để đặt viền riêng."))
        self.flex = QCheckBox("Khe linh động · Có thể giảm tới 0 mm, giữ nguyên viền")
        self.flex.setChecked("caps" in options)
        form.addWidget(self.flex)
        grid = QGridLayout()
        form.addLayout(grid)
        unit = {"cm": 10, "mm": 1, "px": 25.4/settings.dpi}[settings.slot_unit]
        preferred = [v * unit for v in (settings.gap_x, settings.gap_y)]
        self.caps = fields(1, "Trần khe (mm)", ["Ngang", "Dọc"],
                           options.get("caps", [max(5, round(v, 3)) for v in preferred]))
        for field in self.caps:
            field.setEnabled(self.flex.isChecked())
            self.flex.toggled.connect(field.setEnabled)
        form.addWidget(QLabel(f"Khe ưu tiên {preferred[0]:g} × {preferred[1]:g} mm · Bật giãn đều để nới khe."))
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
        for field in self.common:
            field.setValue(0)
        if self.address:
            self.local.setChecked(False)
        self.flex.setChecked(False)

    def accept(self):
        border = [f.value() for f in self.common]
        slots = dict(self.overrides)
        if self.address:
            if self.local.isChecked():
                slots[self.address] = [f.value() for f in self.edges]
            else:
                slots.pop(self.address, None)
        options = {"border": border, "slots": slots} if any(border) or slots else {}
        if self.flex.isChecked():
            options["caps"] = [f.value() for f in self.caps]
        self.result_spacing = options or None
        try:
            checked_grid(replace(self.settings, spacing=self.result_spacing))
        except ValueError as exc:
            self.note.setText(str(exc))
            return
        super().accept()
