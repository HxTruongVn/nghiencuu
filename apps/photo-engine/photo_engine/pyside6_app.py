"""PySide6 desktop application for the standalone workflows.

The UI is an adapter only. Every heavy operation runs in a QRunnable and
invokes the same workflow functions used by the CLI and tests.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Callable

from .domain import BorderSpec, CanvasRequest, FrameSpec, LayoutSlot, LayoutSpec, TargetSize
from .workflows.caf import process_file
from .workflows.folder_packing import pack_folder
from .workflows.frame import build_frame_from_file
from .workflows.formula_layout import build_layout_from_file


def main() -> int:
    from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import (
        QApplication, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
        QLineEdit, QMainWindow, QMessageBox, QPushButton, QSpinBox, QDoubleSpinBox,
        QTabWidget, QVBoxLayout, QWidget,
    )

    class WorkerSignals(QObject):
        done = Signal(str)
        error = Signal(str)

    class Worker(QRunnable):
        def __init__(self, fn: Callable[[], str]) -> None:
            super().__init__()
            self.fn = fn
            self.signals = WorkerSignals()

        @Slot()
        def run(self) -> None:
            try:
                self.signals.done.emit(str(self.fn()))
            except Exception as exc:  # noqa: BLE001 - surfaced to UI
                self.signals.error.emit(str(exc))

    def line(default: str = "") -> QLineEdit:
        field = QLineEdit(default)
        return field

    def pick_file(parent: QWidget, field: QLineEdit, save: bool = False) -> None:
        if save:
            path, _ = QFileDialog.getSaveFileName(parent, "Chọn file output", "", "Images (*.png *.jpg *.jpeg *.tif *.tiff)")
        else:
            path, _ = QFileDialog.getOpenFileName(parent, "Chọn ảnh", "", "Images (*.jpg *.jpeg *.png *.bmp *.tif *.tiff *.webp)")
        if path:
            field.setText(path)

    def pick_folder(parent: QWidget, field: QLineEdit) -> None:
        path = QFileDialog.getExistingDirectory(parent, "Chọn thư mục")
        if path:
            field.setText(path)

    def button_row(parent: QWidget, field: QLineEdit, label: str, folder: bool = False, save: bool = False) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(field)
        button = QPushButton(label)
        button.clicked.connect(lambda: pick_folder(parent, field) if folder else pick_file(parent, field, save))
        row.addWidget(button)
        return row

    class BaseTab(QWidget):
        def __init__(self, pool: QThreadPool, status: QLabel) -> None:
            super().__init__()
            self.pool = pool
            self.status = status

        def run_worker(self, fn: Callable[[], str]) -> None:
            self.status.setText("Đang xử lý…")
            worker = Worker(fn)
            worker.signals.done.connect(lambda path: self.status.setText(f"Đã lưu: {path}"))
            worker.signals.error.connect(lambda message: self._show_error(message))
            self.pool.start(worker)

        def _show_error(self, message: str) -> None:
            self.status.setText("Lỗi")
            QMessageBox.critical(self, "Không thể xử lý", message)

    class CafTab(BaseTab):
        def __init__(self, pool: QThreadPool, status: QLabel) -> None:
            super().__init__(pool, status)
            self.input = line()
            self.output = line()
            self.width = QDoubleSpinBox(); self.width.setRange(0.01, 1000); self.width.setValue(6)
            self.height = QDoubleSpinBox(); self.height.setRange(0.01, 1000); self.height.setValue(9)
            self.dpi = QSpinBox(); self.dpi.setRange(1, 2400); self.dpi.setValue(300)
            self.ratio = QDoubleSpinBox(); self.ratio.setRange(0, 1); self.ratio.setSingleStep(0.05); self.ratio.setValue(0)
            self.mode = QComboBox(); self.mode.addItems(["hybrid", "extract"])
            self.backend = QComboBox(); self.backend.addItems(["telea", "ns", "edge", "none"])
            form = QFormLayout()
            form.addRow("Input", button_row(self, self.input, "Mở ảnh"))
            form.addRow("Output", button_row(self, self.output, "Lưu", save=True))
            form.addRow("Rộng (cm)", self.width); form.addRow("Cao (cm)", self.height)
            form.addRow("DPI", self.dpi); form.addRow("Ratio 0–1", self.ratio)
            form.addRow("Mode", self.mode); form.addRow("Backend", self.backend)
            run = QPushButton("Chạy CAF standalone")
            run.clicked.connect(self.run)
            layout = QVBoxLayout(self); layout.addLayout(form); layout.addWidget(run); layout.addStretch()

        def run(self) -> None:
            source = Path(self.input.text())
            if not source.is_file():
                self._show_error("Input không tồn tại")
                return
            output = Path(self.output.text()) if self.output.text() else source.with_name(source.stem + "_CAF.png")
            request = CanvasRequest(source, TargetSize.from_cm(self.width.value(), self.height.value(), self.dpi.value()), self.ratio.value(), self.mode.currentText(), self.backend.currentText())
            self.run_worker(lambda: str(process_file(request, output).output))

    class FrameTab(BaseTab):
        def __init__(self, pool: QThreadPool, status: QLabel) -> None:
            super().__init__(pool, status)
            self.input = line(); self.output = line()
            self.width = QDoubleSpinBox(); self.width.setRange(0.01, 1000); self.width.setValue(6)
            self.height = QDoubleSpinBox(); self.height.setRange(0.01, 1000); self.height.setValue(9)
            self.dpi = QSpinBox(); self.dpi.setRange(1, 2400); self.dpi.setValue(300)
            self.border = QDoubleSpinBox(); self.border.setRange(0, 100); self.border.setValue(0.3)
            self.ratio = QDoubleSpinBox(); self.ratio.setRange(0, 1); self.ratio.setSingleStep(0.05)
            self.bg = QComboBox(); self.bg.addItems(["color", "blur", "decor"])
            self.decor = line()
            self.backend = QComboBox(); self.backend.addItems(["telea", "ns", "edge", "none"])
            form = QFormLayout()
            form.addRow("Input", button_row(self, self.input, "Mở ảnh")); form.addRow("Output", button_row(self, self.output, "Lưu", save=True))
            form.addRow("Rộng (cm)", self.width); form.addRow("Cao (cm)", self.height); form.addRow("DPI", self.dpi)
            form.addRow("Border mỗi cạnh (cm)", self.border); form.addRow("CAF ratio", self.ratio); form.addRow("Nền", self.bg)
            form.addRow("Decor", button_row(self, self.decor, "Mở ảnh")); form.addRow("Backend", self.backend)
            run = QPushButton("Tạo Frame")
            run.clicked.connect(self.run)
            layout = QVBoxLayout(self); layout.addLayout(form); layout.addWidget(run); layout.addStretch()

        def run(self) -> None:
            source = Path(self.input.text())
            if not source.is_file():
                self._show_error("Input không tồn tại")
                return
            target = TargetSize.from_cm(self.width.value(), self.height.value(), self.dpi.value())
            border = BorderSpec(self.border.value(), self.border.value(), self.border.value(), self.border.value())
            spec = FrameSpec(outer=target, border=border, rounded_frame=True, rounded_photo=False, shadow=True)
            output = Path(self.output.text()) if self.output.text() else source.with_name(source.stem + "_FRAME.png")
            decor = Path(self.decor.text()) if self.decor.text() else None
            self.run_worker(lambda: str(build_frame_from_file(source, output, spec, self.ratio.value(), self.backend.currentText(), self.bg.currentText(), decor)))

    class LayoutTab(BaseTab):
        def __init__(self, pool: QThreadPool, status: QLabel) -> None:
            super().__init__(pool, status)
            self.input = line(); self.output = line(); self.formula = line("4*6|C1L3")
            self.width = QDoubleSpinBox(); self.width.setRange(0.01, 1000); self.width.setValue(12.4)
            self.height = QDoubleSpinBox(); self.height.setRange(0.01, 1000); self.height.setValue(30.5)
            self.dpi = QSpinBox(); self.dpi.setRange(1, 2400); self.dpi.setValue(300)
            self.ratio = QDoubleSpinBox(); self.ratio.setRange(0, 1); self.ratio.setSingleStep(0.05)
            self.backend = QComboBox(); self.backend.addItems(["telea", "ns", "edge", "none"])
            form = QFormLayout()
            form.addRow("Input", button_row(self, self.input, "Mở ảnh")); form.addRow("Output", button_row(self, self.output, "Lưu", save=True))
            form.addRow("Formula", self.formula); form.addRow("Canvas W (cm)", self.width); form.addRow("Canvas H (cm)", self.height)
            form.addRow("DPI", self.dpi); form.addRow("CAF ratio", self.ratio); form.addRow("Backend", self.backend)
            run = QPushButton("Chạy Formula Layout"); run.clicked.connect(self.run)
            layout = QVBoxLayout(self); layout.addLayout(form); layout.addWidget(run); layout.addStretch()

        def run(self) -> None:
            source = Path(self.input.text())
            if not source.is_file():
                self._show_error("Input không tồn tại")
                return
            spec = LayoutSpec(self.width.value(), self.height.value(), self.dpi.value())
            output = Path(self.output.text()) if self.output.text() else source.with_name(source.stem + "_LAYOUT.png")
            self.run_worker(lambda: str(build_layout_from_file(source, output, self.formula.text(), spec, self.ratio.value(), self.backend.currentText())))

    class PackTab(BaseTab):
        def __init__(self, pool: QThreadPool, status: QLabel) -> None:
            super().__init__(pool, status)
            self.input = line(); self.output = line()
            self.sheet_w = QDoubleSpinBox(); self.sheet_w.setRange(0.01, 1000); self.sheet_w.setValue(12.3)
            self.sheet_h = QDoubleSpinBox(); self.sheet_h.setRange(0.01, 1000); self.sheet_h.setValue(29.1)
            self.slot_w = QDoubleSpinBox(); self.slot_w.setRange(0.01, 1000); self.slot_w.setValue(4)
            self.slot_h = QDoubleSpinBox(); self.slot_h.setRange(0.01, 1000); self.slot_h.setValue(6)
            self.dpi = QSpinBox(); self.dpi.setRange(1, 2400); self.dpi.setValue(300)
            self.ratio = QDoubleSpinBox(); self.ratio.setRange(0, 1); self.ratio.setSingleStep(0.05)
            self.mode = QComboBox(); self.mode.addItems(["caf", "original"])
            self.backend = QComboBox(); self.backend.addItems(["telea", "ns", "edge", "none"])
            form = QFormLayout()
            form.addRow("Input folder", button_row(self, self.input, "Mở thư mục", folder=True)); form.addRow("Output", button_row(self, self.output, "Lưu", save=True))
            form.addRow("Sheet W/H (cm)", self.sheet_w); form.addRow("Sheet H (cm)", self.sheet_h)
            form.addRow("Slot W/H (cm)", self.slot_w); form.addRow("Slot H (cm)", self.slot_h)
            form.addRow("DPI", self.dpi); form.addRow("CAF ratio", self.ratio); form.addRow("Mode", self.mode); form.addRow("Backend", self.backend)
            run = QPushButton("Chạy Folder Packing"); run.clicked.connect(self.run)
            layout = QVBoxLayout(self); layout.addLayout(form); layout.addWidget(run); layout.addStretch()

        def run(self) -> None:
            source = Path(self.input.text())
            if not source.is_dir():
                self._show_error("Input folder không tồn tại")
                return
            spec = LayoutSpec(self.sheet_w.value(), self.sheet_h.value(), self.dpi.value())
            slot = LayoutSlot(self.slot_w.value(), self.slot_h.value())
            output = Path(self.output.text()) if self.output.text() else source / "DAN_TRANG.png"
            self.run_worker(lambda: str(pack_folder(source, output, spec, slot, self.ratio.value(), self.backend.currentText(), mode=self.mode.currentText())[0]))

    class MainWindow(QMainWindow):
        def __init__(self) -> None:
            super().__init__()
            self.setWindowTitle("Nghiencuu — Standalone Photo Engine")
            self.resize(760, 620)
            from .shortcut_mode import ShortcutMode
            self.shortcut_mode = ShortcutMode(self)
            self.statusBar().addPermanentWidget(self.shortcut_mode.label)
            self.pool = QThreadPool.globalInstance()
            status = QLabel("Sẵn sàng — không cần Photoshop")
            tabs = QTabWidget()
            tabs.addTab(CafTab(self.pool, status), "CAF")
            tabs.addTab(FrameTab(self.pool, status), "Frame")
            tabs.addTab(LayoutTab(self.pool, status), "Formula Layout")
            tabs.addTab(PackTab(self.pool, status), "Folder Packing")
            host = QWidget(); layout = QVBoxLayout(host); layout.addWidget(tabs); layout.addWidget(status); self.setCentralWidget(host)

    app = QApplication(sys.argv)
    window = MainWindow(); window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
