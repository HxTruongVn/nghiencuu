import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_window_opens():
    from PySide6.QtWidgets import QApplication
    from studio.ui.main_window import HxTruongMainWindow

    app = QApplication.instance() or QApplication([])
    assert HxTruongMainWindow().windowTitle()

