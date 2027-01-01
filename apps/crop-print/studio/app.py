from __future__ import annotations

import argparse
from pathlib import Path
import sys

from PySide6.QtWidgets import QApplication
from studio.config import SUPPORTED_EXTENSIONS
from studio.layout.settings import IMAGE_EXTS, natural_key
from studio.ui.main_window import HxTruongMainWindow
from studio.ui.widgets import ComboWheelGuard


def open_inputs(window, args):
    parser = argparse.ArgumentParser(prog="Crop Print")
    parser.add_argument("--layout", action="store_true", help="Đưa ảnh trực tiếp vào Xếp phôi")
    parser.add_argument("paths", nargs="*", type=Path)
    options = parser.parse_args(args)
    if options.layout:
        window.tabs.setCurrentIndex(1)
    if not options.paths:
        return
    extensions = IMAGE_EXTS if options.layout else SUPPORTED_EXTENSIONS
    files = {}
    skipped = 0
    for source in options.paths:
        try:
            entries = (sorted((p for p in source.iterdir() if p.suffix.lower() in extensions),
                              key=lambda p: natural_key(p.name)) if source.is_dir() else [source])
            for path in entries:
                if path.is_file() and path.suffix.lower() in extensions:
                    files[path.resolve()] = None
                else:
                    skipped += 1
        except OSError:
            skipped += 1
    paths = list(files)
    if not paths:
        window.statusBar().showMessage("Không tìm thấy ảnh hỗ trợ. Kiểm tra đường dẫn đầu vào.")
        return
    if options.layout:
        window.grid_tab.load_images(paths)
    else:
        window.crop_tab.set_items(paths, paths[0].parent, reset_output=True)
    if skipped:
        window.statusBar().showMessage(f"Đã nạp {len(paths)} ảnh, bỏ qua {skipped} đường dẫn.")


def main():
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Crop Print")
    app.setStyle("Fusion")
    guard = ComboWheelGuard(app)
    app.installEventFilter(guard)
    win = HxTruongMainWindow()
    screen = win.screen().availableGeometry()
    win.resize(min(win.width(), screen.width()), min(win.height(), screen.height() - 48))
    win.show()
    open_inputs(win, sys.argv[1:])
    sys.exit(app.exec())
