from __future__ import annotations

from pathlib import Path
from typing import Optional
from PySide6.QtCore import QEvent, QTimer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QStackedWidget, QVBoxLayout, QWidget
from studio.data.storage import load_session, save_session
from PySide6.QtGui import QAction, QActionGroup
from studio.ui.units import UNITS
from PySide6.QtWidgets import QButtonGroup, QToolButton
from studio.ui.design import style, THEMES
from studio.ui.icon_set import set_icon, refresh_icons
from PySide6.QtGui import QDragEnterEvent
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QMainWindow
from PySide6.QtWidgets import QMessageBox
from PySide6.QtWidgets import QStatusBar
from PySide6.QtWidgets import QTabWidget
from studio.config import SUPPORTED_EXTENSIONS
from studio.layout.settings import IMAGE_EXTS, list_images, natural_key
from studio.ui.crop_tab import CropTabWidget
from studio.ui.external_apps import ExternalApps
from studio.ui.grid_tab import SlotGridTabWidget


# ==========================================================================
# CỬA SỔ CHÍNH (PySide6 + KÉO THẢ FILE/THƯ MỤC)
# ==========================================================================
class HxTruongMainWindow(QMainWindow):
    def __init__(self, initial_path: Optional[str] = None):
        super().__init__()
        self.setWindowTitle("Crop Print · Cắt ảnh và xếp phôi")
        self.resize(1460, 880)
        self.setMinimumSize(1040, 660)
        self.setAcceptDrops(True)

        self.cropped_list: list[Path] = []

        self.tabs = QTabWidget()

        self.crop_tab = CropTabWidget(
            initial_path=initial_path,
            on_saved=self._on_item_cropped,
            on_reopen_crops=self._on_reopened_crops,
        )
        self.grid_tab = SlotGridTabWidget(get_cropped=lambda: list(self.cropped_list))

        self.tabs.addTab(self.crop_tab, "1. Cắt ảnh")
        self.tabs.addTab(self.grid_tab, "2. Xếp phôi")

        sb = QStatusBar()
        self.setStatusBar(sb)
        from studio.ui.shortcut_mode import ShortcutMode
        self.shortcut_mode = ShortcutMode(self)
        sb.showMessage("Sẵn sàng    ·    F1  Hướng dẫn    ·    F3  Danh sách ảnh    ·    Alt+1 / Alt+2  Chuyển chế độ")

        self._build_workspace()
        self._setup_menubar()
        self.shortcut_mode.attach_local()
        self.change_theme(load_session().get("theme", "light"))

    def _build_workspace(self):
        root = QWidget()
        root.setObjectName("workspace")
        self.tabs.tabBar().hide()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(6, 4, 6, 4)
        header = QHBoxLayout()
        header.setContentsMargins(8, 1, 8, 2)
        brand = QLabel("Crop Print")
        brand.setObjectName("brand")
        header.addWidget(brand)
        header.addSpacing(18)
        self.modes = QButtonGroup(self)
        for index, label in enumerate(("Cắt ảnh", "Xếp phôi")):
            mode = QPushButton(label)
            mode.setCheckable(True)
            mode.setObjectName("mode")
            set_icon(mode, "crop" if index == 0 else "layout-grid", label,
                     refs="Tab 1: Cắt ảnh" if index == 0 else "Tab 2: Xếp phôi",
                     fallback_keys=(f"Alt+{index+1}",))
            self.modes.addButton(mode, index)
            header.addWidget(mode)
        self.modes.idClicked.connect(self.tabs.setCurrentIndex)
        header.addStretch()
        header.addWidget(self.shortcut_mode.label)
        help_button = QPushButton("Phím tắt  F1")
        help_button.setToolTip("Tra phím theo tab (F1) · Tìm và chạy lệnh (Ctrl+K)")
        help_button.clicked.connect(self._show_help)
        header.addWidget(help_button)
        layout.addLayout(header)
        bar = QWidget()
        bar.setObjectName("bar")
        row = QHBoxLayout(bar)
        row.setContentsMargins(8, 6, 8, 6)
        layout.addWidget(bar)
        layout.addWidget(self.tabs, 1)
        self.setCentralWidget(root)

        for label, shortcut, callback in (
            ("Mở ảnh", "Ctrl+O", self._shortcut_open_files),
            ("Mở thư mục", "Ctrl+Shift+O", self._shortcut_open_folder),
        ):
            button = QPushButton(label)
            set_icon(button, "file-image" if shortcut == "Ctrl+O" else "folder-open",
                     label, refs="Mở ảnh lẻ..." if shortcut == "Ctrl+O" else "Mở thư mục...",
                     fallback_keys=(shortcut,), description="Mở vào tab hiện tại, thay danh sách.")
            button.clicked.connect(callback)
            row.addWidget(button)

        row.addSpacing(10)
        row.addWidget(QLabel("Lưu vào"))
        self.destinations = QStackedWidget()
        self.primary = QStackedWidget()
        for edit, button in ((self.crop_tab.ed_out, self.crop_tab.btn_crop_save),
                             (self.grid_tab.ed_out_dir, self.grid_tab.btn_export)):
            edit.setToolTip("Nhấp đúp để chọn thư mục lưu")
            edit.installEventFilter(self)
            self.destinations.addWidget(edit)
            button.setMinimumSize(140, 34)
            button.setObjectName("run")
            self.primary.addWidget(button)
        row.addWidget(self.destinations, 1)
        browse = QPushButton("…")
        browse.setFixedWidth(36)
        set_icon(browse, "folder-open", "Chọn thư mục lưu", refs="Chọn thư mục lưu...", fallback_keys=("Ctrl+L",), only=True)
        browse.clicked.connect(self._pick_output)
        row.addWidget(browse)
        row.addWidget(self.primary)
        self.send_button = QPushButton("Chuyển ảnh đã cắt")
        set_icon(self.send_button, "images", "Sang Xếp phôi", refs="Chuyển ảnh đã cắt sang Xếp phôi", fallback_keys=("Ctrl+T",), description="Lấy ảnh đã lưu trong phiên này.")
        self.send_button.clicked.connect(self._send_cropped_to_grid)
        row.addWidget(self.send_button)
        row.addWidget(self.grid_tab.btn_export_print)

    def change_theme(self, key, remember=False):
        key = key if key in THEMES else "light"
        for action in self.theme_choices.actions():
            action.setChecked(action.data() == key)
        self.setStyleSheet(style(key))
        refresh_icons(self, key)
        self.crop_tab.table.viewport().update()
        for tab in (self.crop_tab, self.grid_tab):
            tab.updateGeometry()
        if remember:
            save_session({"theme": key})

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.MouseButtonDblClick and obj is self.destinations.currentWidget():
            self._pick_output()
            return True
        return super().eventFilter(obj, event)

    def _pick_output(self):
        self.tabs.currentWidget().pick_out()

    def _setup_menubar(self):
        """Menu theo ngữ cảnh: mục/menu của tab nào chỉ hiện khi đang ở tab đó (mục ẩn cũng tắt luôn phím tắt).
        Phím gạch chân (Alt+...) dùng chữ Latin có trên bàn phím; không dùng Đ/Ê/Ư... vì không gõ trực tiếp được."""
        mb = self.menuBar()
        self._tab_actions: dict[int, list] = {0: [], 1: []}
        self._tab_menus: dict[int, list] = {0: [], 1: []}

        def add(menu, label, fn, seq=None, tab=None):
            act = QAction(label, self)
            if tab is None and menu in self._tab_menus[0]:
                tab = 0
            self.shortcut_mode.bind_action(act, label, seq, tab)
            act.triggered.connect(fn)
            menu.addAction(act)
            if tab is not None:
                self._tab_actions[tab].append(act)
            return act

        # Tệp (Alt+T)
        m_file = mb.addMenu("&Tệp")
        add(m_file, "Mở ảnh lẻ...", self._shortcut_open_files, "Ctrl+O")
        add(m_file, "Mở thư mục...", self._shortcut_open_folder, "Ctrl+Shift+O")
        add(m_file, "Mở để cắt lại...", lambda: self.crop_tab.open_files(force_crop=True), "Ctrl+Shift+R", tab=0)
        add(m_file, "Thêm ảnh", lambda: self.grid_tab.pick_files(append=True), "Ctrl+I", tab=1)
        add(m_file, "Thêm thư mục", lambda: self.grid_tab.pick_folder(append=True), "Ctrl+Shift+I", tab=1)
        add(m_file, "Lấy ảnh đã cắt", self.grid_tab.pick_cropped, "Ctrl+T", tab=1)
        m_file.addSeparator()
        add(m_file, "Chọn thư mục lưu...", self._pick_output, "Ctrl+L")
        self.export_action = add(m_file, "Cắt và lưu", lambda: self.primary.currentWidget().click(), ("F2", "Ctrl+R", "Ctrl+S"))
        add(m_file, "Chuyển ảnh đã cắt sang Xếp phôi", self._send_cropped_to_grid, "Ctrl+T", tab=0)
        add(m_file, "Xuất && In phôi", lambda: self.grid_tab.btn_export_print.click(), "Ctrl+Shift+P", tab=1)
        add(m_file, "In các tờ vừa xuất", lambda: self.grid_tab.print_last(), "Ctrl+P", tab=1)
        add(m_file, "Xuất lưới mẫu", self.grid_tab.export_template, "Ctrl+Shift+G", tab=1)
        add(m_file, "Hủy xuất/in đang chạy", self.grid_tab.cancel_preview_or_export, "Escape", tab=1)
        m_file.addSeparator()
        add(m_file, "Thoát", self.close, "Alt+F4")

        # Điều hướng (Alt+H)
        m_nav = mb.addMenu("Điều &hướng")
        add(m_nav, "Ảnh trước", lambda: self.crop_tab.goto(self.crop_tab.idx - 1), ("A", "PgUp", "Ctrl+PgUp"), tab=0)
        add(m_nav, "Ảnh sau", lambda: self.crop_tab.goto(self.crop_tab.idx + 1), ("D", "PgDown", "Ctrl+PgDown"), tab=0)
        add(m_nav, "Bỏ qua ảnh hiện tại", self.crop_tab.skip, "W", tab=0)
        add(m_nav, "Tới ảnh cần duyệt", self.crop_tab.jump_review, "F", tab=0)
        add(m_nav, "Tờ trước", lambda: self.grid_tab.nav(-1), ("A", "PgUp", "Ctrl+PgUp"), tab=1)
        add(m_nav, "Tờ sau", lambda: self.grid_tab.nav(1), ("D", "PgDown", "Ctrl+PgDown"), tab=1)
        add(m_nav, "Ô phôi trước", lambda: self.grid_tab.cycle_slot(-1), "Q", tab=1)
        add(m_nav, "Ô phôi sau", lambda: self.grid_tab.cycle_slot(1), "E", tab=1)
        m_nav.addSeparator()
        add(m_nav, "Tab 1: Cắt ảnh", lambda: self.tabs.setCurrentIndex(0), "Alt+1")
        add(m_nav, "Tab 2: Xếp phôi", lambda: self.tabs.setCurrentIndex(1), "Alt+2")

        add(m_nav, "Chuyển tab tiếp theo", self._shortcut_next_tab, "Ctrl+Tab")
        add(m_nav, "Về vùng xem ảnh", self._focus_canvas, "F6")

        m_crop = mb.addMenu("&Cắt ảnh")
        self._tab_menus[0].append(m_crop)
        add(m_crop, "Hoàn tác chỉnh khung", self.crop_tab.undo, ("Z", "Ctrl+Z"))
        m_crop.addSeparator()
        add(m_crop, "Vẽ khung mới", self.crop_tab.toggle_draw)
        add(m_crop, "Dùng lại khung trước", self.crop_tab.reuse_last, "Q")
        add(m_crop, "Khung mặc định", self.crop_tab.reset_default, "E")
        add(m_crop, "Lấy cả ảnh", self.crop_tab.use_full_image, "R")
        add(m_crop, "Loại khung đang chọn", self.crop_tab.delete_frame)
        m_crop.addSeparator()
        add(m_crop, "Tìm trong khung", self.crop_tab.find_inside)
        add(m_crop, "Tìm sâu / kết quả ban đầu", self._deep_search, "Y")
        add(m_crop, "Tách tài liệu để duyệt", self._split_documents, "N")
        add(m_crop, "Ảnh đã cắt sẵn", self.crop_tab.chk_full.click, "M")
        m_crop.addSeparator()
        add(m_crop, "Xoay trái 90°", lambda: self.crop_tab.rotate_image(-90), "X")
        add(m_crop, "Xoay phải 90°", lambda: self.crop_tab.rotate_image(90), "C")
        m_crop.addSeparator()
        add(m_crop, "Chạy tự động hàng loạt", self.crop_tab.start_auto, "Ctrl+B")
        add(m_crop, "Dừng tự động", self.crop_tab.cancel_or_stop, "Escape")

        m_grid = mb.addMenu("Xếp &phôi")
        self._tab_menus[1].append(m_grid)
        add(m_grid, "Thiết kế phôi…", self.grid_tab.edit_formula, "Ctrl+G", tab=1)
        add(m_grid, "Viền ngoài và khe…", lambda: self.grid_tab.edit_formula(page=2), tab=1)
        add(m_grid, "Lưu thành mẫu mới…", self.grid_tab.save_as_preset, tab=1)
        add(m_grid, "Xếp tối đa / bật tắt lặp cụm", self.grid_tab.fill_max, "M", tab=1)
        m_grid.addSeparator()
        add(m_grid, "Thêm tờ", self.grid_tab.add_blank_sheet, "Ctrl+N", tab=1)
        add(m_grid, "Bớt tờ", lambda: self.grid_tab.btn_del_sheet.click(), "Ctrl+Shift+N", tab=1)
        sources = m_grid.addMenu("Ảnh nguồn")
        add(sources, "Chỉ xếp ảnh chọn", self.grid_tab.only_selected, "S", tab=1)
        add(sources, "Xếp tất cả ảnh", self.grid_tab.all_sources, "W", tab=1)
        add(sources, "Di chuyển nhóm lên", lambda: self.grid_tab.nudge(-1), "Ctrl+Up", tab=1)
        add(sources, "Di chuyển nhóm xuống", lambda: self.grid_tab.nudge(1), "Ctrl+Down", tab=1)
        add(sources, "Hoàn tác thứ tự", self.grid_tab.undo_order, ("Z", "Ctrl+Z"), tab=1)
        m_grid.addSeparator()
        add(m_grid, "Gán ảnh vào ô chọn", self.grid_tab.assign_selected_slot, "T", tab=1)
        add(m_grid, "Bỏ gán tay ô chọn", self.grid_tab.unassign_selected_slot, tab=1)
        add(m_grid, "Xóa gán tay", self.grid_tab.clear_custom_slots, tab=1)
        rotate = m_grid.addMenu("Xoay")
        add(rotate, "Xoay ô chọn trái", lambda: self.grid_tab.rotate_selected_slot(-90), "X", tab=1)
        add(rotate, "Xoay ô chọn phải", lambda: self.grid_tab.rotate_selected_slot(90), "C", tab=1)
        add(rotate, "Xoay mọi nội dung trái", lambda: self.grid_tab.rotate_contents(-90), "Alt+X", tab=1)
        add(rotate, "Xoay mọi nội dung phải", lambda: self.grid_tab.rotate_contents(90), "Alt+C", tab=1)
        add(rotate, "Xoay cả tờ trái", lambda: self.grid_tab.rotate_sheet(-90), "Shift+X", tab=1)
        add(rotate, "Xoay cả tờ phải", lambda: self.grid_tab.rotate_sheet(90), "Shift+C", tab=1)
        add(rotate, "Đặt lại xoay", self.grid_tab.reset_slot_rotations, tab=1)

        m_view = mb.addMenu("H&iển thị")
        add(m_view, "Vừa khung nhìn", self.crop_tab.canvas.refit, "G", tab=0)
        add(m_view, "Phóng to", lambda: self.crop_tab.canvas.zoom_center(1.25), "+", tab=0)
        add(m_view, "Thu nhỏ", lambda: self.crop_tab.canvas.zoom_center(0.8), "-", tab=0)
        m_view.addSeparator()
        self.unit_menu = m_view.addMenu("Đơn vị")
        self.unit_menu.menuAction().setProperty("commandTitle", "Đơn vị")
        self.unit_choices = QActionGroup(self)
        for unit in UNITS:
            action = self.unit_menu.addAction(unit)
            action.setCheckable(True)
            self.unit_choices.addAction(action)
        self.unit_choices.triggered.connect(lambda a: self.set_unit(a.text()))
        saved_unit = load_session().get("display_unit", "cm")
        self.set_unit(saved_unit if saved_unit in UNITS else "cm", remember=False)
        themes = m_view.addMenu("Giao diện")
        self.theme_choices = QActionGroup(self)
        for key, name in (("light", "Sáng"), ("dark", "Tối"), ("ocean", "Đại dương"), ("green", "Xanh lá")):
            action = themes.addAction(name)
            action.setData(key)
            action.setCheckable(True)
            self.theme_choices.addAction(action)
        self.theme_choices.triggered.connect(lambda action: self.change_theme(action.data(), True))
        m_view.addSeparator()
        self.status_action = add(m_view, "Thanh trạng thái", self._toggle_status, "F7")
        self.status_action.setCheckable(True)
        self.status_action.setChecked(bool(load_session().get("show_status", True)))
        self.statusBar().setVisible(self.status_action.isChecked())
        self.notice_timer = QTimer(self, singleShot=True, interval=5000)
        self.notice_timer.timeout.connect(self.statusBar().hide)
        self.statusBar().messageChanged.connect(self._show_notice)

        self.source_action = add(m_view, "Danh sách ảnh", self._show_sources, "F3")
        self.source_action.setCheckable(True)
        self.source_action.setChecked(load_session().get("show_sources", True))
        self._show_sources(self.source_action.isChecked())
        analysis = add(m_view, "Phân tích khung", self.crop_tab.details.click, "H", tab=0)
        analysis.setCheckable(True)
        analysis.setChecked(self.crop_tab.details.isChecked())
        self.crop_tab.details.toggled.connect(analysis.setChecked)
        m_view.addSeparator()
        add(m_view, "Khôi phục bố cục", self._reset_layout, "F9")

        settings = mb.addMenu("Cài đặt")
        add(settings, "Thiết lập nâng cao", self._show_advanced, "Ctrl+,")
        add(settings, "Quản lý mô hình…", self.crop_tab.manage_models)
        add(settings, "Bật/tắt phím đơn", self.shortcut_mode.toggle, "F8")
        self.external_apps = ExternalApps(self)
        mb.addMenu(self.external_apps)
        help_menu = mb.addMenu("Trợ giúp")
        add(help_menu, "Hướng dẫn nhanh", self._show_help, "F1")
        self.palette_action = add(help_menu, "Tìm chức năng…", self._show_commands, "Ctrl+K")
        add(help_menu, "Chẩn đoán phím bật/tắt", self.shortcut_mode.toggle_trace, "F12")
        add(help_menu, "Sao chép chẩn đoán phím", self.shortcut_mode.copy_trace)
        add(help_menu, "Giới thiệu Crop Print", self.show_about_dialog)

        self.tabs.currentChanged.connect(self._update_menu_for_tab)
        self._update_menu_for_tab(self.tabs.currentIndex())

    def _update_menu_for_tab(self, index: int):
        """Chỉ hiện mục/menu của tab đang dùng; mục bị ẩn cũng không còn nhận phím tắt."""
        self.modes.button(index).setChecked(True)
        self.destinations.setCurrentIndex(index)
        self.primary.setCurrentIndex(index)
        self.send_button.setVisible(index == 0)
        self.grid_tab.btn_export_print.setVisible(index == 1)
        self.shortcut_mode.set_action_title(
            self.export_action, "Cắt và lưu" if index == 0 else "Xuất phôi ra tệp")
        for tab, acts in self._tab_actions.items():
            for act in acts:
                act.setVisible(tab == index)
        for tab, menus in self._tab_menus.items():
            for menu in menus:
                menu.menuAction().setVisible(tab == index)
        self.menuBar().update()
        self._focus_canvas()

    def _show_sources(self, visible):
        for tab in (self.crop_tab, self.grid_tab):
            tab.sources.setVisible(visible)
        if self.isVisible():
            save_session({"show_sources": visible})

    def set_unit(self, unit, remember=True):
        try:
            # Validate both tabs before committing either set of values.
            grid = self.grid_tab.plan_unit(unit)
            crop = self.crop_tab.plan_unit(unit)
        except (ValueError, OverflowError):
            unit = self.grid_tab.unit
            self.statusBar().showMessage("Chưa đổi đơn vị. Kiểm tra DPI và các ô kích thước ở hai tab.", 5000)
        else:
            self.grid_tab.apply_unit(unit, grid)
            self.crop_tab.apply_unit(unit, crop)
            if remember:
                save_session({"display_unit": unit})
        self.unit_menu.setTitle("Đơn vị · " + unit)
        for action in self.unit_choices.actions():
            action.setChecked(action.text() == unit)

    def _show_advanced(self):
        tab = self.tabs.currentWidget()
        if tab is self.grid_tab:
            tab.edit_formula(page=1)
            return
        tab.advanced.setChecked(True)
        tab.advanced_pages.tabBar().setFocus()
        tab.settings_scroll.ensureWidgetVisible(tab.advanced.parentWidget(), 0, 6)

    def _reset_layout(self):
        self.source_action.setChecked(True)
        self._show_sources(True)
        for tab in (self.crop_tab, self.grid_tab):
            tab.splitter.setSizes([265, 720, 360])
            if tab is self.crop_tab:
                tab.advanced_pages.setCurrentIndex(0)
            for toggle in tab.findChildren(QToolButton, "section"):
                toggle.setChecked(toggle.property("initial"))
            tab.settings_scroll.verticalScrollBar().setValue(0)
        self.status_action.setChecked(True)
        self._toggle_status(True)

    def _toggle_status(self, visible):
        self.notice_timer.stop()
        self.statusBar().setVisible(visible)
        save_session({"show_status": visible})

    def _show_notice(self, message):
        if message and not self.status_action.isChecked():
            self.statusBar().show()
            self.notice_timer.start()

    def _split_documents(self):
        button = self.crop_tab.split_documents
        if button.isVisible() and button.isEnabled():
            button.click()
        else:
            self.statusBar().showMessage("Chưa có nhóm tài liệu để tách. Vẽ thêm khung hoặc nhận diện lại.")

    def _deep_search(self):
        button = self.crop_tab.deep_button
        if button.isEnabled():
            button.click()
        else:
            self.statusBar().showMessage("Chưa có kết quả để tìm sâu.")

    def _focus_canvas(self):
        widget = self.crop_tab.canvas if self.tabs.currentIndex() == 0 else self.grid_tab.pv_widget
        widget.setFocus()

    def _show_commands(self):
        from studio.ui.command_palette import show_commands
        show_commands(self)

    def _show_help(self):
        from studio.ui.command_palette import show_commands
        show_commands(self, help_only=True)

    def show_about_dialog(self):
        about_html = """
        <h3>Crop Print · HxTruong Studio</h3>
        <p>Giao diện PySide6 · Windows x64</p>
        <p>Công cụ hỗ trợ cắt ảnh theo khung chuẩn và xếp phôi in ấn.</p>
        <hr>
        <p style="color:#64748b;">liên hệ xuantruong286@gmail.com .</p>
        """
        QMessageBox.about(self, "Giới thiệu Crop Print", about_html)

    def _shortcut_next_tab(self):
        self.tabs.setCurrentIndex((self.tabs.currentIndex() + 1) % self.tabs.count())

    def _shortcut_open_files(self):
        if self.tabs.currentIndex() == 0:
            self.crop_tab.open_files()
        else:
            self.grid_tab.pick_files()

    def _shortcut_open_folder(self):
        if self.tabs.currentIndex() == 0:
            self.crop_tab.open_folder()
        else:
            self.grid_tab.pick_folder()

    def _on_item_cropped(self, out_path: Path):
        p = Path(out_path)
        if p not in self.cropped_list:
            self.cropped_list.append(p)
        self.modes.button(0).setText(f"Cắt ảnh  ·  {len(self.cropped_list)} đã lưu")

    def _on_reopened_crops(self, paths: list[Path], remaining: int):
        self.grid_tab.load_images(paths, append=True)
        if remaining:
            message = f"Đã chuyển {len(paths)} ảnh từng xuất sang Xếp phôi; {remaining} ảnh còn lại ở Cắt ảnh."
        else:
            self.tabs.setCurrentIndex(1)
            message = f"Đã mở lại {len(paths)} ảnh từng xuất ở Xếp phôi, không cắt lại."
        self.statusBar().showMessage(message)

    def _send_cropped_to_grid(self):
        if self.grid_tab.pick_cropped():
            self.tabs.setCurrentIndex(1)

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent):
        urls = event.mimeData().urls()
        if not urls:
            return
        paths = [Path(u.toLocalFile()) for u in urls if u.isLocalFile()]
        if not paths:
            return

        if self.tabs.currentIndex() == 0:
            if len(paths) == 1 and paths[0].is_dir():
                self.crop_tab.load_path(str(paths[0]), reset_output=True)
            else:
                imgs = [p for p in paths if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS]
                if imgs:
                    imgs = sorted(imgs, key=lambda p: natural_key(p.name))
                    self.crop_tab.set_items(imgs, imgs[0].parent, reset_output=True)
        else:
            if len(paths) == 1 and paths[0].is_dir():
                self.grid_tab.load_images(list_images(str(paths[0])))
            else:
                imgs = [p for p in paths if p.is_file() and p.suffix.lower() in IMAGE_EXTS]
                if imgs:
                    self.grid_tab.load_images(sorted(imgs, key=lambda p: natural_key(p.name)))

    def closeEvent(self, event):
        if self.grid_tab.working:
            self.statusBar().showMessage("Đang xuất phôi. Chờ hoàn tất hoặc nhấn Hủy trước khi đóng.")
            event.ignore()
            return
        self.crop_tab.shutdown()
        self.grid_tab.save_grid_session()
        super().closeEvent(event)
