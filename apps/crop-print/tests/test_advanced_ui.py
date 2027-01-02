from PySide6.QtCore import Qt, QTimer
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
        old = grid.settings()
        checks = []

        def inspect():
            d = grid.designer
            try:
                checks.append(d.panels.currentIndex() == 1)
                grid.inputs["paper"].setCurrentText(CUSTOM)
                checks.append(grid.inputs["cv_w"].isVisible())
                grid.inputs["paper"].setCurrentText("A4")
                for i, widget in enumerate((grid.inputs["margin_left"], grid.btn_spacing, grid.cb_printer)):
                    d.panels.setCurrentIndex(i+1)
                    QTest.qWait(30)
                    checks.append(widget.isVisible())
                    checks.append(d.scrollers[i].horizontalScrollBar().maximum() == 0)
                checks.append(not grid.inputs["quality"].isVisible())
                grid.inputs["fmt"].setCurrentText("JPG")
                checks.append(grid.inputs["quality"].isVisible())
                grid.inputs["dpi"].setText("254")
                grid.ed_copies.setText("3")
            finally:
                d.reject()

        QTimer.singleShot(50, inspect)
        QTest.keyClick(w, Qt.Key_Comma, Qt.ControlModifier)
        assert len(checks) == 10 and all(checks)
        assert grid.settings() == old and grid.ed_copies.text() == "1"
        grid.inputs["dpi"].setText("254")
        w._reset_layout()
        assert not crop.advanced.isChecked()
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


def test_designer_preset_roundtrip():
    from studio.ui.nested_editor import checked_grid
    from studio.data.storage import load_presets
    app = QApplication.instance() or QApplication([])
    w = HxTruongMainWindow()
    w.tabs.setCurrentIndex(1)
    w.show()
    grid = w.grid_tab
    snapshots = []

    def edit():
        d = grid.designer
        try:
            grid.inputs["paper"].setCurrentText(CUSTOM)
            for key, value in dict(cv_w=13, cv_h=30, slot_w=3, slot_h=4, count=6, cols=3,
                                   margin_left=.3, margin_top=.4, margin_right=.5, margin_bottom=.6,
                                   gap_x=.2, gap_y=.25, dpi=254).items():
                grid.inputs[key].setText(str(value))
            d.panels.setCurrentIndex(2)
            QTest.qWait(180)
            snapshots.append(d.preview.size_px)
            grid.btn_spacing.click()
            assert d.border_panel.window() is d and app.activeModalWidget() is d
            d.border_panel.common[0].setValue(.05)
            d.border_panel.common_style[1].setEditText("#aaccff")
            d.border_panel.accept()
            assert d.stack.currentWidget() is d.main
            d.preset_name.setText("Tờ 13")
            snapshots.append(d.preview.grid.rect(0))
            d.save_copy.click()
        finally:
            if d.isVisible():
                d.reject()

    QTimer.singleShot(30, edit)
    grid.edit_formula(page=1)
    assert snapshots == [(1300, 3000), (35,45,335,445)]
    data = load_presets()["Tờ 13"]
    assert data["spacing"]["color"] == "#aaccff"
    assert data["spacing"]["border"] == [.5]*4
    assert "printer" not in data
    assert grid.settings().margins() == (.3,.4,.5,.6)
    w.close()
    w = HxTruongMainWindow()
    grid = w.grid_tab
    w.set_unit("mm")
    grid.cb_preset.setCurrentText("Tờ 13")
    s = grid.settings()
    assert s.margins() == (3,4,5,6) and (s.gap_x,s.gap_y) == (2,2.5)
    assert checked_grid(s).rect(0) == snapshots[1]

    def invalid():
        d = grid.designer
        try:
            grid.inputs["cv_w"].setText("50")
            d.accept()
            snapshots.append(d.isVisible())
        finally:
            if d.isVisible():
                d.reject()
    QTimer.singleShot(30, invalid)
    grid.edit_formula()
    assert snapshots[-1] is True and grid.settings() == s
    w.close()


def test_new_layout_inline_controls():
    app = QApplication.instance() or QApplication([])
    w = HxTruongMainWindow()
    w.tabs.setCurrentIndex(1)
    w.show()
    grid = w.grid_tab
    checks = []

    def edit():
        d = grid.designer
        try:
            d.create.click()
            d.edit_border()
            panel = d.border_panel
            panel.common_style[3].click()
            app.processEvents()
            palette = panel.common_style[4]
            checks.append(palette.isVisible() and palette.window() is d)
            panel.reject()
            checks.append(d.empty and not d.apply.isEnabled())
            d.insert_choice.click()
            checks.append(d.preview.grid.count == 1)
            d.preset_name.setText("Tờ mới")
            d.save_copy.click()
        finally:
            if d.isVisible():
                d.reject()

    QTimer.singleShot(40, edit)
    grid.edit_formula()
    assert checks == [True]*3
    assert grid.presets["Tờ mới"]["edits"][0][0] == "rows"
    assert grid._preview_grid.count == 1
    w.close()
    app.processEvents()


def test_preset_quantity_reload():
    app = QApplication.instance() or QApplication([])
    w = HxTruongMainWindow()
    w.tabs.setCurrentIndex(1)
    w.show()
    grid = w.grid_tab
    counts = []

    def edit():
        d = grid.designer
        try:
            if not counts:
                d.create.click()
                d.quantity.setValue(5)
                counts.append(d.preview.grid.count)
                d.preset_name.setText("Năm ô")
                d.save_copy.click()
            else:
                d.minus.click()
                counts.append(d.preview.grid.count)
                d.accept()
        finally:
            if d.isVisible():
                d.reject()

    for _ in range(2):
        QTimer.singleShot(30, edit)
        grid.edit_formula(page=1)
    assert counts == [5, 4]
    assert grid._preview_grid.count == 4
    grid.apply_preset()
    grid.redraw()
    assert grid._preview_grid.count == 5
    w.close()
    app.processEvents()
