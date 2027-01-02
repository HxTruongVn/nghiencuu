"""Mount sheet controls in the modal designer, with rollback on dismissal."""
from dataclasses import replace

from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QPushButton,
                               QScrollArea, QTabWidget, QWidget, QVBoxLayout)

from studio.layout.settings import canvas_px


class SheetDraft:
    host = None

    def attach_sheet(self, host, page):
        self.host = host
        self.original = host.settings()
        self.output = (host.ed_base.text(), host.cb_print_mode.currentIndex(),
                       host.cb_printer.currentText(), host.ed_copies.text())
        self.panels = QTabWidget()
        self.panels.setObjectName("advancedPages")
        self.panels.setMinimumWidth(364)
        self.panels.setMaximumWidth(410)
        self.panels.setDocumentMode(True)
        self.panels.tabBar().setExpanding(True)
        self.workspace.addWidget(self.panels)
        slot_body = QWidget()
        slot_layout = QVBoxLayout(slot_body)
        slot_layout.addWidget(self.slot_panel)
        source = host.design_pages[1][1].layout()
        self.spacing_home = source
        self.spacing_index = source.indexOf(host.btn_spacing)
        source.removeWidget(host.btn_spacing)
        host.btn_spacing.hide()
        self.gap_index = next(i for i in range(source.count()) if source.itemAt(i).layout() is not None)
        gaps = source.takeAt(self.gap_index).layout()
        gaps.setParent(None)
        slot_layout.addLayout(gaps)
        self.slot_layout = slot_layout
        self.inline_border = None
        self.preview.changed.connect(self.refresh_inline_border)
        slot_scroll = QScrollArea()
        slot_scroll.setWidgetResizable(True)
        slot_scroll.setFrameShape(QScrollArea.NoFrame)
        slot_scroll.setWidget(slot_body)
        self.panels.addTab(slot_scroll, "Ô phôi")
        self.scrollers = []
        for title, body in host.design_pages:
            if body is host.design_pages[1][1]:
                continue
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QScrollArea.NoFrame)
            scroll.setWidget(body)
            body.show()
            self.scrollers.append(scroll)
            self.panels.addTab(scroll, "Xếp phôi" if body is host.design_pages[1][1] else title)
        card = host.grid_section.parentWidget()
        self.home = card.parentWidget().layout()
        self.home_index = self.home.indexOf(card)
        host.design_pages[0][1].layout().insertWidget(3, card)
        card.show()
        host.btn_max.hide()
        host.repeat_mode.hide()
        host.less.hide()
        self.panels.setCurrentIndex(0 if page == 2 else min(page, 2))
        self.panels.currentChanged.connect(self._switch_panel)
        self.save_copy = self.buttons.addButton("Lưu preset mới", QDialogButtonBox.ActionRole)
        self.save_copy.setAutoDefault(False)
        self.save_copy.clicked.connect(self.save_design)
        for body in self.scrollers:
            for button in body.findChildren(QPushButton):
                button.setAutoDefault(False)
        self.resize(min(1120, self.screen().availableGeometry().width()-24), self.height())
        self.sync_controls()
        self.update_sheet()
        self.refresh_inline_border()

    def refresh_inline_border(self):
        if not self.host:
            return
        from studio.ui.spacing_dialog import SpacingDialog
        grid = self.preview.grid
        address = label = None
        if grid and len(self.preview.selected) == 1:
            i = next(iter(self.preview.selected))
            address, label = grid.address(i), grid.display_address(i)
        old = self.inline_border
        if old is not None and old.address == address:
            return
        if old is not None:
            self.slot_layout.removeWidget(old)
            old.hide()
            old.deleteLater()
        panel = SpacingDialog(self, replace(self.result_settings(), repeat_design=False), address, label, embedded=True)
        self.inline_border = panel
        self.slot_layout.addWidget(panel)
        def finish(result):
            if result == QDialog.Accepted:
                self.host.spacing = panel.result_spacing
                self.host._sync_layout_flags()
                self.update_sheet()
            if self.inline_border is panel:
                self.inline_border = None
                self.slot_layout.removeWidget(panel)
                panel.deleteLater()
                self.refresh_inline_border()
        panel.finished.connect(finish)
        panel.show()

    def _switch_panel(self, index):
        if index and self.apply.isEnabled() and self.preview.selected:
            if not self.resize_selection():
                self.panels.setCurrentIndex(0)
                return
        if self.host._redraw_timer.isActive():
            self.host._redraw_timer.stop()
            self.update_sheet()

    def sync_controls(self):
        host = self.host
        host._base_fields(self.formula, self.edits)
        host._sync_layout_flags()
        self.save_copy.setEnabled(self.apply.isEnabled())

    def detach_sheet(self):
        host = self.host
        card = host.grid_section.parentWidget()
        self.home.insertWidget(self.home_index, card)
        card.show()
        host.btn_max.show()
        gaps = self.slot_layout.takeAt(1).layout()
        gaps.setParent(None)
        self.spacing_home.insertLayout(self.gap_index, gaps)
        self.spacing_home.insertWidget(self.spacing_index, host.btn_spacing)
        host.btn_spacing.hide()
        for scroll in self.scrollers:
            page = scroll.takeWidget()
            page.setParent(host)
            page.hide()
        if self.result() != QDialog.Accepted:
            for key in host.inputs:
                host._set_val(key, str(getattr(self.original, key)))
            host.spacing = self.original.spacing
            for key, check in host.layout_flags.items():
                check.setChecked(getattr(self.original, key))
            host.chk_auto_rotate.setChecked(self.original.auto_rotate)
            base, mode, printer, copies = self.output
            host.ed_base.setText(base)
            host.cb_print_mode.setCurrentIndex(mode)
            host.cb_printer.setCurrentText(printer)
            host.ed_copies.setText(copies)
            host._base_fields(host.formula, host.edits)
        host._repeat_controls()
        self.host = None

    def result_settings(self):
        return replace(self.settings, formula=self.formula, edits=self.edits,
                       repeat_design=self.repeat_design)

    def update_sheet(self):
        if self.timer.isActive():
            self.refresh()
        try:
            draft = replace(self.host.settings(), repeat_design=False)
        except (ValueError, OverflowError) as exc:
            self.preview.set_grid(None, None)
            self.note = f"Kiểm tra thông số tờ · {exc}"
            self.selection()
            self.apply.setEnabled(False)
            self.save_copy.setEnabled(False)
            return False
        if draft.dpi != self.settings.dpi:
            self.library.dpi = draft.dpi
            self.library.refresh()
            self.update_cluster(draft)
        changed = draft != self.settings
        self.settings = draft
        if self.editor.toPlainText().strip() != self.last_source:
            self.refresh()
            if not self.preview.grid:
                self.save_copy.setEnabled(False)
                return False
        if changed or not self.apply.isEnabled():
            selected = self.preview.selected.copy()
            self.render()
            if self.preview.grid:
                self.preview.selected = {i for i in selected if self.preview.grid.active(i)}
                self.selection()
                self.preview.update()
        self.save_copy.setEnabled(self.apply.isEnabled())
        return self.apply.isEnabled()

    def edit_border(self):
        from studio.ui.spacing_dialog import SpacingDialog
        self.host._redraw_timer.stop()
        self.update_sheet()
        grid = self.preview.grid
        address = label = None
        if grid and len(self.preview.selected) == 1:
            i = next(iter(self.preview.selected))
            address, label = grid.address(i), grid.display_address(i)
        self.border_panel = panel = SpacingDialog(
            self, replace(self.result_settings(), repeat_design=False), address, label, embedded=True)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(panel)
        self.stack.addWidget(scroll)
        self.stack.setCurrentWidget(scroll)

        def finish(result):
            self.stack.setCurrentWidget(self.main)
            self.stack.removeWidget(scroll)
            scroll.deleteLater()
            self.border_panel = None
            if result == QDialog.Accepted:
                self.host.spacing = panel.result_spacing
                self.host._sync_layout_flags()
                self.update_sheet()

        panel.finished.connect(finish)

    def prepare_design(self):
        self.host._redraw_timer.stop()
        if not self.update_sheet() or not self.resize_selection() or not self.apply.isEnabled():
            return False
        try:
            settings = self.result_settings()
            self.validate_draft(settings)
            if ((self.host.custom_slots or self.host.slot_rotations)
                    and not self.preview.grid.nested
                    and (settings.count, settings.cols) != (self.original.count, self.original.cols)):
                raise ValueError("Bỏ gán tay và đặt lại xoay trước khi thay đổi số ô hoặc cột.")
            grid = self.preview.grid
            if not grid.active_count or any(x > y for x, y in zip(grid.extent(), canvas_px(settings))):
                raise ValueError("Kiểm tra ô đang bật, khổ giấy, lề và khe trước khi áp dụng.")
        except ValueError as exc:
            self.summary.setText(str(exc))
            return False
        return True

    def save_design(self):
        if not self.prepare_design():
            return
        name = self.preset_name.text().strip()
        if not name:
            self.summary.setText("Nhập tên preset mới để lưu thiết kế.")
            self.preset_name.setFocus()
            return
        try:
            self.host._save_named(name.strip(), True, self.result_settings())
        except (ValueError, OSError) as exc:
            self.summary.setText(str(exc))
            return
        QDialog.accept(self)
