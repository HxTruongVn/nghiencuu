from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from studio.layout.settings import CUSTOM, MODE_ONE_FOR_ALL, MODE_SEQUENCE
from studio.ui.main_window import HxTruongMainWindow


def test_workspace_setup():
    app = QApplication.instance() or QApplication([])
    w = HxTruongMainWindow()
    w.resize(1280, 740)
    w.show()
    w.activateWindow()
    app.processEvents()
    crop, grid = w.crop_tab, w.grid_tab
    try:
        assert not crop.cb_dpi.isVisible() and crop.cb_model.isVisible()
        QTest.keyClick(w, Qt.Key_Comma, Qt.ControlModifier)
        app.processEvents()
        assert crop.cb_dpi.isVisible()
        crop.advanced_pages.setCurrentIndex(1)
        assert crop.ed_thr.isVisible()
        crop.chk_log.click()
        crop.advanced.click()
        assert "ghi dữ liệu" in crop.advanced_summary.text()
        crop.chk_log.click()
        w.tabs.setCurrentIndex(1)
        app.processEvents()
        assert grid.cb_preset.isVisible() and grid.btn_save_as.isVisible()
        assert not grid.inputs["margin_left"].isVisible()
        assert not grid.inputs["cv_w"].isVisible()
        grid.inputs["paper"].setCurrentText(CUSTOM)
        assert grid.inputs["cv_w"].isVisible()
        grid.inputs["paper"].setCurrentText("A4")
        old = grid.settings()
        QTest.keyClick(w, Qt.Key_Comma, Qt.ControlModifier)
        for i, widget in enumerate((grid.inputs["margin_left"], grid.btn_spacing, grid.cb_printer)):
            grid.advanced_pages.setCurrentIndex(i)
            QTest.qWait(30)
            assert widget.isVisible()
            assert grid.settings_scroll.horizontalScrollBar().maximum() == 0
        assert grid.settings() == old
        assert not grid.inputs["quality"].isVisible()
        grid.inputs["fmt"].setCurrentText("JPG")
        assert grid.inputs["quality"].isVisible()
        grid.inputs["dpi"].setText("254")
        w._reset_layout()
        assert not grid.advanced.isChecked() and not crop.advanced.isChecked()
        assert grid.advanced_pages.currentIndex() == 0
        assert grid.settings().dpi == 254
        assert grid.settings_scroll.verticalScrollBar().value() == 0
    finally:
        w.close()
        app.processEvents()


def test_preset_updates_basic_and_advanced_fields():
    app = QApplication.instance() or QApplication([])
    w = HxTruongMainWindow()
    tab = w.grid_tab
    try:
        tab.cb_arrange.setCurrentText(MODE_ONE_FOR_ALL)
        tab.presets["custom"] = dict(paper=CUSTOM, fmt="JPG", arrange_mode=MODE_SEQUENCE)
        tab.cb_preset.addItem("custom")
        tab.cb_preset.setCurrentText("custom")
        assert not tab.inputs["cv_w"].isHidden()
        assert not tab.inputs["quality"].isHidden()
        assert tab.settings().arrange_mode == MODE_SEQUENCE
        tab.presets["default"] = dict(paper="A4", fmt="PNG")
        tab.cb_preset.addItem("default")
        tab.cb_preset.setCurrentText("default")
        assert tab.inputs["cv_w"].isHidden() and tab.inputs["quality"].isHidden()
    finally:
        w.close()
        app.processEvents()
