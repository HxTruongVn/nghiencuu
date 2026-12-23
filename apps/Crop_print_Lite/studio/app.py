from __future__ import annotations

import sys
from PyQt6.QtWidgets import QApplication
from studio.ui.main_window import HxTruongMainWindow
from studio.ui.widgets import ComboWheelGuard


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    guard = ComboWheelGuard(app)
    app.installEventFilter(guard)
    initial = sys.argv[1] if len(sys.argv) > 1 else None
    win = HxTruongMainWindow(initial_path=initial)
    win.show()
    sys.exit(app.exec())
