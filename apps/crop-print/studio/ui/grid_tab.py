from __future__ import annotations

import math
import re
import threading
from dataclasses import asdict, replace
from pathlib import Path
from typing import Optional
from PIL import Image
from PIL import ImageOps
from PySide6.QtCore import QObject
from PySide6.QtCore import Qt
from PySide6.QtCore import QTimer
from PySide6.QtCore import Signal
from PySide6.QtGui import QColor
from PySide6.QtGui import QFont
from PySide6.QtGui import QPainter
from PySide6.QtGui import QPen
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QCheckBox
from PySide6.QtWidgets import QComboBox
from PySide6.QtWidgets import QFileDialog
from PySide6.QtWidgets import QGridLayout
from studio.ui.design import section
from studio.ui.units import LENGTHS, PAPER, bind_formula, convert, read_length, write_length
from PySide6.QtWidgets import QGroupBox
from PySide6.QtWidgets import QHBoxLayout
from PySide6.QtWidgets import QLabel
from PySide6.QtWidgets import QLineEdit, QInputDialog
from studio.ui.source_list import SourceList
from PySide6.QtWidgets import QMainWindow
from PySide6.QtWidgets import QMessageBox
from PySide6.QtWidgets import QProgressBar
from PySide6.QtWidgets import QPushButton
from PySide6.QtWidgets import QScrollArea
from PySide6.QtWidgets import QSplitter
from PySide6.QtWidgets import QVBoxLayout
from PySide6.QtWidgets import QWidget
from PySide6.QtCore import QItemSelectionModel
from studio.data.storage import load_presets, load_session, save_presets, save_session
from studio.imaging.files import unique_output_path
from studio.layout.printing import default_printer, list_printers, print_dialog, print_exact
from studio.layout.render import compose_preview, num, out_name, plan_sheets, render_sheet, render_template, save_sheet
from studio.layout.settings import BG_TRANSPARENT, BG_WHITE, CUSTOM, FIT_CONTAIN, FIT_COVER, Grid, LANDSCAPE, MODE_COL_ASSIGN, MODE_ONE_FOR_ALL, MODE_ONE_PER_SHEET, MODE_ROW_ASSIGN, MODE_SEQUENCE, OV_CYCLE, OV_LOOP_SHEETS, OV_PAGINATE, OV_SINGLE, PAPERS, PORTRAIT, PR_DIALOG, PR_EXACT, Settings, TILE_CACHE_MAX_BYTES, canvas_px, compress_pages, list_images, make_grid, max_slots, natural_key, parse_pages, validate_settings
from studio.ui.widgets import NumberSpin, pil_to_qpixmap
from studio.ui.shortcut_mode import bind_local
from studio.ui.icon_set import set_icon
from studio.ui.nested_editor import FormulaDialog, checked_grid

# ==========================================================================
# TAB 2: XẾP PHÔI & IN (PySide6)
# ==========================================================================
class _GridSignals(QObject):
    progress = Signal(int, str)
    finished = Signal(list, bool, str)


class SlotPreviewWidget(QWidget):
    """Pure sheet view. Left-click selects; no edit is inferred from clicks."""
    selectionChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(220)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setStyleSheet("background-color: #111622; border: 1px solid #475569;")
        self._pixmap: Optional[QPixmap] = None
        self._error_text: str = ""
        self._slot_boxes: list[tuple[int, int, int, int]] = []
        self._has_image_flags: list[bool] = []
        self._active_flags: list[bool] = []
        self.selected_slot = -1

    def select_slot(self, index: int):
        index = index if self._pixmap is not None and self.is_active(index) else -1
        if index != self.selected_slot:
            self.selected_slot = index
            self.selectionChanged.emit(index)
            self.update()

    def is_active(self, index: int):
        return 0 <= index < len(self._active_flags) and self._active_flags[index]

    def has_image(self, index: int):
        return self.is_active(index) and 0 <= index < len(self._has_image_flags) and self._has_image_flags[index]

    def set_preview(self, pm: Optional[QPixmap], slot_boxes: list, has_image_flags: list, active_flags=None):
        self._pixmap = pm
        self._error_text = ""
        self._slot_boxes = slot_boxes or []
        self._has_image_flags = has_image_flags or []
        self._active_flags = list(active_flags) if active_flags is not None else [True] * len(self._slot_boxes)
        self.select_slot(self.selected_slot)
        self.update()

    def set_error(self, text: str):
        self._pixmap = None
        self._error_text = text
        self._slot_boxes = []
        self._has_image_flags = []
        self._active_flags = []
        self.select_slot(-1)
        self.update()

    def _hit_slot(self, pos) -> int:
        if not self._pixmap or not self._slot_boxes:
            return -1
        ox = (self.width() - self._pixmap.width()) // 2
        oy = (self.height() - self._pixmap.height()) // 2
        px = pos.x() - ox
        py = pos.y() - oy
        for idx, (x0, y0, x1, y1) in enumerate(self._slot_boxes):
            if self.is_active(idx) and x0 <= px < x1 and y0 <= py < y1:
                return idx
        return -1

    def mouseMoveEvent(self, event):
        # No raster rebuild on hover.
        hit = self._hit_slot(event.position())
        self.setCursor(Qt.CursorShape.PointingHandCursor if hit >= 0 else Qt.CursorShape.ArrowCursor)

    def leaveEvent(self, event):
        self.setCursor(Qt.CursorShape.ArrowCursor)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setFocus()
            self.select_slot(self._hit_slot(event.position()))
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#111622"))
        painter.setPen(QPen(QColor("#475569"), 1))
        painter.drawRect(0, 0, self.width() - 1, self.height() - 1)
        if self._error_text:
            painter.setPen(QColor("#f87171"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._error_text)
            return
        if self._pixmap is None:
            return
        ox = (self.width() - self._pixmap.width()) // 2
        oy = (self.height() - self._pixmap.height()) // 2
        painter.drawPixmap(ox, oy, self._pixmap)
        if self.is_active(self.selected_slot):
            l, t, r, b = self._slot_boxes[self.selected_slot]
            painter.setPen(QPen(QColor("#f59e0b"), 2))
            painter.drawRect(ox+l, oy+t, max(1,r-l-1), max(1,b-t-1))


class SettingsScroll(QScrollArea):
    """Reserve room for the form when Windows fonts or scroll bars change."""
    def __init__(self):
        super().__init__()
        self.horizontalScrollBar().rangeChanged.connect(self._fit_form)

    def _fit_form(self, minimum, maximum):
        if maximum > minimum and self.isVisible():
            needed = self.width() + maximum - minimum
            self.setMinimumWidth(min(needed, self.maximumWidth()))

    def showEvent(self, event):
        super().showEvent(event)
        bar = self.horizontalScrollBar()
        self._fit_form(bar.minimum(), bar.maximum())


class SlotGridTabWidget(QWidget):
    def __init__(self, get_cropped=None, parent=None):
        super().__init__(parent)
        self.designer = None
        self.unit = "cm"
        self.shared_unit = False
        self.formula = ""
        self.edits = ()
        self.repeat_design = False
        self.repeat_limit = 0
        self.spacing = None
        self._addresses = ()
        self._preview_grid = None
        self.get_cropped = get_cropped
        self.images: list[Path] = []
        self._thumbs: dict[tuple, Optional[Image.Image]] = {}
        self.slot_rotations: dict[tuple[int, int], int] = {}
        self.sheet_rotations: dict[int, int] = {}
        self.custom_slots: dict[tuple[int, int], Path] = {}
        self.extra_blank_sheets: int = 0
        self._selection_sheet: int = -1
        self.pv_idx = 0
        self.last_saved: list[Path] = []
        self._print_after = False
        self._orders = []
        self.working = False
        self.cancel_event = threading.Event()
        self.presets = load_presets()

        self._redraw_timer = QTimer(self)
        self._redraw_timer.setSingleShot(True)
        self._redraw_timer.setInterval(120)
        self._redraw_timer.timeout.connect(self.redraw)

        self._sig = _GridSignals()
        self._sig.progress.connect(self.on_worker_progress)
        self._sig.finished.connect(self.on_worker_finished)

        self._build_ui()
        self._restore_grid_session()
        self.redraw()

    def _build_ui(self):
        root_lay = QVBoxLayout(self)
        root_lay.setContentsMargins(8, 8, 8, 8)
        root_lay.setSpacing(7)

        # Preset bar remains common to the whole sheet workflow.
        presets = QGroupBox()
        preset_bar = QGridLayout(presets)
        quick_presets = QHBoxLayout()
        self.cb_preset = QComboBox()
        self.cb_preset.addItems(sorted(self.presets.keys()))
        self.cb_preset.setPlaceholderText("Chọn preset…")
        self.cb_preset.setCurrentIndex(-1)
        self.cb_preset.currentTextChanged.connect(self.apply_preset)
        self.cb_preset.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.cb_preset.setMinimumContentsLength(9)
        quick_presets.addWidget(self.cb_preset, 1)
        self.ed_preset_name = QLineEdit()
        self.ed_preset_name.setPlaceholderText("Tên preset mới...")

        preset_bar.addWidget(self.ed_preset_name, 1, 0, 1, 2)
        btn_save_p = QPushButton("Lưu preset")
        set_icon(btn_save_p, "save", "Lưu preset", size=16)
        btn_save_p.clicked.connect(self.save_preset)
        btn_del_p = QPushButton("Xóa preset")
        set_icon(btn_del_p, "trash-2", "Xóa preset", size=16)
        btn_del_p.clicked.connect(self.delete_preset)
        preset_bar.addWidget(btn_save_p, 2, 0)
        preset_bar.addWidget(btn_del_p, 2, 1)
        self.btn_save_as = QPushButton("Lưu thành…")
        self.btn_save_as.clicked.connect(self.save_as_preset)
        quick_presets.addWidget(self.btn_save_as)


        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        root_lay.addWidget(splitter, 1)

        # LEFT: source image list and page assignment.
        left = QWidget()
        left.setMinimumWidth(245)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(5, 4, 6, 4)
        ll.setSpacing(7)
        lbl_sources = QLabel("Ảnh nguồn")
        lbl_sources.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        lbl_sources.setObjectName("heading")
        ll.addWidget(lbl_sources)
        source_buttons = QGridLayout()
        b1_add = QPushButton("Thêm thư mục")
        set_icon(b1_add, "folder-plus", "Nạp thêm thư mục", refs="Thêm thư mục", fallback_keys=("Ctrl+Shift+I",), description="Gộp thêm ảnh vào danh sách.", size=16)
        b1_add.clicked.connect(lambda: self.pick_folder(append=True))
        b2_add = QPushButton("Thêm ảnh")
        set_icon(b2_add, "file-plus", "Thêm ảnh", refs="Thêm ảnh", fallback_keys=("Ctrl+I",), description="Nối thêm ảnh vào danh sách.", size=16)
        b2_add.clicked.connect(lambda: self.pick_files(append=True))
        b3 = QPushButton("Ảnh đã cắt")
        set_icon(b3, "images", "Lấy ảnh đã cắt", refs="Lấy ảnh đã cắt", description="Nhập ảnh đã cắt trong phiên.", size=16)
        b3.clicked.connect(self.pick_cropped)
        btn_clear_list = QPushButton("Xóa danh sách")
        set_icon(btn_clear_list, "x", "Xóa danh sách nguồn", description="Không xóa tệp ảnh.", size=16)
        btn_clear_list.clicked.connect(self.clear_images)
        for i, button in enumerate((b2_add, b1_add, b3, btn_clear_list)):
            source_buttons.addWidget(button, i // 2, i % 2)
        ll.addLayout(source_buttons)
        filters = QHBoxLayout()
        for label, action in [("Chỉ xếp ảnh chọn", self.only_selected), ("Tất cả", self.all_sources)]:
            btn = QPushButton(label)
            btn.clicked.connect(action)
            filters.addWidget(btn)
        ll.addLayout(filters)
        self.ed_pages = QLineEdit()
        self.ed_pages.setPlaceholderText("Lọc theo số thứ tự, ví dụ 1-3, 5")
        self.ed_pages.textEdited.connect(self.apply_filter)
        ll.addWidget(self.ed_pages)
        assign_row = QHBoxLayout()
        self.cb_arrange = QComboBox()
        self.cb_arrange.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cb_arrange.setMinimumContentsLength(10)
        self.cb_arrange.addItems([MODE_SEQUENCE, MODE_ONE_PER_SHEET, MODE_ONE_FOR_ALL, MODE_COL_ASSIGN, MODE_ROW_ASSIGN])
        self.cb_arrange.currentTextChanged.connect(lambda _t: self._redraw_timer.start())
        self.inputs = {"arrange_mode": self.cb_arrange}
        assign_row.addWidget(QLabel("Kiểu xếp"))
        assign_row.addWidget(self.cb_arrange, 1)
        arrange = QGroupBox()
        options = QVBoxLayout(arrange)
        options.addLayout(assign_row)
        overflow_row = QHBoxLayout()
        overflow_row.addWidget(QLabel("Ảnh thừa"))
        self.cb_overflow = QComboBox()
        self.cb_overflow.addItems([OV_PAGINATE, OV_SINGLE, OV_CYCLE, OV_LOOP_SHEETS])
        self.cb_overflow.currentTextChanged.connect(lambda _t: self._redraw_timer.start())
        self.inputs["overflow"] = self.cb_overflow
        overflow_row.addWidget(self.cb_overflow, 1)
        options.addLayout(overflow_row)
        source_actions = QHBoxLayout()
        btn_reset_rot = QPushButton("Đặt lại xoay")
        set_icon(btn_reset_rot, "refresh-ccw", "Đặt lại xoay", description="Đưa góc xoay mọi ô và tờ về 0°.", size=16)
        btn_reset_rot.clicked.connect(self.reset_slot_rotations)
        btn_clear_custom = QPushButton("Xóa gán tay")
        set_icon(btn_clear_custom, "image-minus", "Xóa gán tay", description="Bỏ mọi ảnh gán thủ công, không xóa tệp.", size=16)
        btn_clear_custom.clicked.connect(self.clear_custom_slots)
        source_actions.addWidget(btn_reset_rot)
        source_actions.addWidget(btn_clear_custom)
        ll.addWidget(QLabel("Kéo ảnh lên / xuống để đổi thứ tự xếp"))
        self.list_widget = SourceList()
        self.list_widget.moved.connect(self.move_rows)
        actions = QHBoxLayout()
        for label, icon, caption, keys, action in (
            ("Lên", "arrow-up", "Di chuyển nhóm lên", ("Ctrl+Up",), lambda: self.nudge(-1)),
            ("Xuống", "arrow-down", "Di chuyển nhóm xuống", ("Ctrl+Down",), lambda: self.nudge(1)),
            ("Hoàn tác", "undo-2", "Hoàn tác thứ tự", ("Z","Ctrl+Z"), self.undo_order),
        ):
            btn = QPushButton(label)
            set_icon(btn, icon, caption, refs=caption, fallback_keys=keys, size=16)
            btn.clicked.connect(action)
            actions.addWidget(btn)
        ll.addWidget(self.list_widget, 1)
        ll.addLayout(actions)
        self.sources = left
        self.splitter = splitter
        left.setObjectName("sources")
        splitter.addWidget(left)

        # CENTER: sheet preview with page navigation.
        center = QWidget()
        center_lay = QVBoxLayout(center)
        center_lay.setContentsMargins(4, 3, 4, 3)
        center_lay.setSpacing(6)
        preview_title = QLabel("Xem trước tờ in")
        preview_title.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        preview_title.setObjectName("heading")
        preview_header = QHBoxLayout()
        preview_header.addWidget(preview_title, 1)
        center_lay.addLayout(preview_header)
        self.pv_widget = SlotPreviewWidget()
        self.pv_widget.selectionChanged.connect(self._update_preview_tools)
        workspace = QHBoxLayout()
        tools = QVBoxLayout()
        tools.setSpacing(4)

        def tool(label, icon, caption, ref, key, callback, description=""):
            button = QPushButton(label)
            button.setFixedSize(44, 34)
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            set_icon(button, icon, caption, refs=ref, fallback_keys=(key,),
                     description=description, only=True)
            button.clicked.connect(callback)
            tools.addWidget(button, alignment=Qt.AlignmentFlag.AlignHCenter)
            return button

        tools.addWidget(QLabel("Ô chọn"), alignment=Qt.AlignmentFlag.AlignHCenter)
        self.btn_assign_slot = tool("Gán", "image-plus", "Gán ảnh vào ô chọn", "Gán ảnh vào ô chọn", "T", self.assign_selected_slot, "Chọn một ảnh trong danh sách nguồn trước.")
        self.btn_unassign_slot = tool("Bỏ gán", "image-minus", "Bỏ gán tay ô chọn", "Bỏ gán tay ô chọn", "Delete", self.unassign_selected_slot, "Không xóa ảnh nguồn. Delete khi focus vùng xem trước.")
        self.btn_slot_left = tool("↶ Ô", "rotate-ccw", "Xoay ô chọn trái 90°", "Xoay ô chọn trái", "X", lambda: self.rotate_selected_slot(-90))
        self.btn_slot_right = tool("↷ Ô", "rotate-cw", "Xoay ô chọn phải 90°", "Xoay ô chọn phải", "C", lambda: self.rotate_selected_slot(90))
        tools.addSpacing(8)
        tools.addWidget(QLabel("Mọi ảnh"), alignment=Qt.AlignmentFlag.AlignHCenter)
        self.btn_contents_left = tool("↶ Ảnh", "rotate-ccw", "Xoay mọi nội dung trái 90°", "Xoay mọi nội dung trái", "Alt+X", lambda: self.rotate_contents(-90), "Không xoay tờ giấy.")
        self.btn_contents_right = tool("↷ Ảnh", "rotate-cw", "Xoay mọi nội dung phải 90°", "Xoay mọi nội dung phải", "Alt+C", lambda: self.rotate_contents(90), "Không xoay tờ giấy.")
        tools.addSpacing(8)
        tools.addWidget(QLabel("Cả tờ"), alignment=Qt.AlignmentFlag.AlignHCenter)
        self.btn_sheet_left = tool("↶ Tờ", "rotate-ccw", "Xoay cả tờ trái 90°", "Xoay cả tờ trái", "Shift+X", lambda: self.rotate_sheet(-90), "Xoay giấy, lưới và lề.")
        self.btn_sheet_right = tool("↷ Tờ", "rotate-cw", "Xoay cả tờ phải 90°", "Xoay cả tờ phải", "Shift+C", lambda: self.rotate_sheet(90), "Xoay giấy, lưới và lề.")
        tools.addStretch(1)
        workspace.addLayout(tools)
        arrange_tools = QHBoxLayout()
        center_lay.addLayout(arrange_tools)
        workspace.addWidget(self.pv_widget, 1)
        center_lay.addLayout(workspace, 1)
        bind_local(self.pv_widget, "Tab", "Chọn ô phôi tiếp theo", lambda: self.cycle_slot(1))
        bind_local(self.pv_widget, "Shift+Tab", "Chọn ô phôi trước", lambda: self.cycle_slot(-1))
        bind_local(self.pv_widget, "Delete", "Bỏ gán tay ô chọn", self.unassign_selected_slot)
        nav_bar = QHBoxLayout()
        btn_prev_s = QPushButton("◀ Tờ trước")
        set_icon(btn_prev_s, "arrow-left", "Tờ trước", refs="Tờ trước", fallback_keys=("A","PgUp"), only=True)
        btn_prev_s.clicked.connect(lambda: self.nav(-1))
        self.lbl_sheet_num = QLabel("")
        self.lbl_sheet_num.setMinimumWidth(88)
        self.lbl_sheet_num.setAlignment(Qt.AlignmentFlag.AlignCenter)
        btn_next_s = QPushButton("Tờ sau ▶")
        set_icon(btn_next_s, "arrow-right", "Tờ sau", refs="Tờ sau", fallback_keys=("D","PgDown"), only=True)
        btn_next_s.clicked.connect(lambda: self.nav(1))
        nav_bar.addWidget(btn_prev_s)
        nav_bar.addWidget(self.lbl_sheet_num)
        nav_bar.addWidget(btn_next_s)
        nav_bar.addStretch(1)
        self.btn_del_sheet = QPushButton("Bớt tờ")
        set_icon(self.btn_del_sheet, "file-minus-2", "Bớt tờ", refs="Bớt tờ", description="Xóa bớt một tờ thêm thủ công.", size=16)
        self.btn_del_sheet.setEnabled(False)
        self.btn_del_sheet.clicked.connect(self.remove_blank_sheet)
        btn_add_sheet = QPushButton("Thêm tờ")
        set_icon(btn_add_sheet, "file-plus-2", "Thêm tờ", refs="Thêm tờ", description="Thêm một tờ hoặc kéo dài vòng lặp.", size=16)
        btn_add_sheet.clicked.connect(self.add_blank_sheet)
        nav_bar.addWidget(btn_add_sheet)
        nav_bar.addWidget(self.btn_del_sheet)
        center_lay.addLayout(nav_bar)
        self.lbl_grid_info = QLabel("")
        self.lbl_grid_info.setWordWrap(True)

        center_lay.addWidget(self.lbl_grid_info)
        self.center_hint = QLabel("Nhấp ô để chọn · dùng thanh công cụ để thao tác · Tab đổi ô")
        self.center_hint.setWordWrap(True)
        self.center_hint.setStyleSheet("font-size: 11px;")
        center_lay.addWidget(self.center_hint)
        self._update_preview_tools()
        splitter.addWidget(center)

        # RIGHT: paper/grid/output/print settings and primary actions.
        settings_scroll = SettingsScroll()
        settings_scroll.setWidgetResizable(True)
        settings_scroll.setMinimumWidth(300)
        settings_scroll.setMaximumWidth(460)
        settings_root = QWidget()
        settings_root.setObjectName("settings")
        settings_lay = QVBoxLayout(settings_root)
        settings_lay.setContentsMargins(5, 3, 7, 4)
        settings_lay.setSpacing(7)
        settings_lay.addLayout(quick_presets)
        section(settings_lay, "presets", "Quản lý preset", presets, False)
        paper_page, layout_page, output_page = QWidget(), QWidget(), QWidget()
        paper_lay = QVBoxLayout(paper_page)
        layout_lay = QVBoxLayout(layout_page)
        output_lay = QVBoxLayout(output_page)
        for page in (paper_lay, layout_lay, output_lay):
            page.setContentsMargins(2, 5, 2, 2)
            page.setSpacing(4)
        paper_options = QGridLayout()
        paper_lay.addLayout(paper_options)
        gaps = QGridLayout()
        layout_lay.addLayout(gaps)
        section(settings_lay, "arrange", "Cách xếp ảnh", arrange)
        s_def = Settings(cv_w=21, cv_h=29.7, cv_unit=self.unit)

        def add_line(layout, r, c, label, key, default_val, w=68):
            layout.addWidget(QLabel(label), r, c)
            ed = QLineEdit(str(default_val))
            ed.setMaximumWidth(w)
            ed.textChanged.connect(lambda _t: self._redraw_timer.start())
            layout.addWidget(ed, r, c + 1)
            self.inputs[key] = ed
            return ed

        def add_combo(layout, r, c, label, key, items, default_val, w=92):
            layout.addWidget(QLabel(label), r, c)
            cb = QComboBox()
            cb.addItems(items)
            cb.setCurrentText(str(default_val))
            cb.setMaximumWidth(w)
            cb.currentTextChanged.connect(lambda _t: self._redraw_timer.start())
            layout.addWidget(cb, r, c + 1)
            self.inputs[key] = cb
            return cb

        grp_cv = QGroupBox("KHỔ GIẤY")
        gc = QGridLayout(grp_cv)
        cb_paper = add_combo(gc, 0, 0, "Khổ", "paper", [*PAPERS.keys(), CUSTOM], s_def.paper, 110)
        cb_paper.currentTextChanged.connect(lambda _t: self.fill_paper())
        cb_orient = add_combo(gc, 0, 2, "Hướng", "orient", [PORTRAIT, LANDSCAPE], s_def.orient, 84)
        cb_orient.currentTextChanged.connect(lambda _t: self.change_orient())
        ed_cw = add_line(gc, 1, 0, "Rộng", "cv_w", s_def.cv_w, 72)
        ed_ch = add_line(gc, 1, 2, "Cao", "cv_h", s_def.cv_h, 72)
        ed_cw.textEdited.connect(lambda _t: self._set_val("paper", CUSTOM))
        ed_ch.textEdited.connect(lambda _t: self._set_val("paper", CUSTOM))
        add_line(paper_options, 0, 0, "DPI", "dpi", s_def.dpi, 72)
        add_combo(paper_options, 0, 2, "Nền", "bg", [BG_WHITE, BG_TRANSPARENT], s_def.bg, 110)
        self.paper_dimensions = [gc.itemAtPosition(1, c).widget() for c in range(4)]
        cb_paper.currentTextChanged.connect(self._show_custom_paper)
        self._show_custom_paper(cb_paper.currentText())
        self.paper_section = section(paper_lay, "cv", "Khổ giấy · cm", grp_cv, True)
        paper_lay.insertWidget(0, self.paper_section.parentWidget())

        grp_grid = QGroupBox("KÍCH THƯỚC && BỐ TRÍ PHÔI")
        gs = QGridLayout(grp_grid)
        add_line(gs, 0, 0, "Rộng phôi", "slot_w", s_def.slot_w, 68)
        add_line(gs, 0, 2, "Cao phôi", "slot_h", s_def.slot_h, 68)
        add_line(gs, 2, 0, "Số phôi", "count", s_def.count, 68)
        # The designer has a single live count above the canvas. The seed
        # remains available for replaying split operations and old presets.
        for column in (0, 1):
            gs.itemAtPosition(2, column).widget().hide()
        add_line(gs, 2, 2, "Số cột", "cols", s_def.cols, 68)
        # Grid dimensions are edited only in the designer header.
        for column in (2, 3):
            gs.itemAtPosition(2, column).widget().hide()
        add_line(gaps, 0, 0, "Khe ngang", "gap_x", s_def.gap_x, 68)
        add_line(gaps, 0, 2, "Khe dọc", "gap_y", s_def.gap_y, 68)
        add_combo(gs, 1, 0, "Cách đặt", "fit", [FIT_COVER, FIT_CONTAIN], s_def.fit, 96)
        self.chk_auto_rotate = QCheckBox("Tự xoay ảnh khớp chiều ô")
        self.chk_auto_rotate.setToolTip("Tự xoay 90° khi chiều ảnh ngược với khung phôi")
        self.chk_auto_rotate.toggled.connect(lambda _c: self._redraw_timer.start())
        layout_lay.addWidget(self.chk_auto_rotate)
        btn_max = QPushButton("Xếp tối đa theo khổ giấy")
        set_icon(btn_max, "layout-grid", "Xếp tối đa theo khổ giấy", refs="Xếp tối đa / bật tắt lặp cụm", description="Lưới đều xếp tối đa. Phôi thiết kế lặp cả cụm theo lề và khe. Nhấn M lần nữa để về một cụm.")
        self.btn_max = btn_max
        self.btn_formula = QPushButton("Thiết kế / đổi cỡ ô…  Ctrl+G")
        self.btn_formula.setToolTip("Thiết kế phôi, giấy, lề, viền, khe và preset (Ctrl+G)")
        self.btn_formula.clicked.connect(self.edit_formula)
        preview_header.addWidget(self.btn_formula)
        btn_max.clicked.connect(self.fill_max)
        self.base_sizes = [gs.itemAtPosition(0, c).widget() for c in range(4)]
        self.repeat_mode = QComboBox()
        self.repeat_mode.addItems(["M · Vừa giấy", "M · Từng cụm"])
        self.repeat_mode.currentIndexChanged.connect(self.change_repeat_mode)
        self.less = QPushButton("Bớt 1 cụm")
        self.less.clicked.connect(lambda: self.step_repeat(-1))
        gs.addWidget(self.repeat_mode, 7, 0, 1, 2)
        gs.addWidget(self.less, 7, 2, 1, 2)
        self.repeat_mode.hide()
        self.less.hide()
        gs.addWidget(btn_max, 5, 0, 1, 4)
        self.btn_spacing = QPushButton("Viền ngoài và khe…")
        self.btn_spacing.setToolTip("Chọn ô để sửa viền riêng hoặc chỉnh mặc định toàn tờ.")
        self.btn_spacing.clicked.connect(self.edit_spacing)
        layout_lay.insertWidget(0, self.btn_spacing)
        # Separate the four paper edges from the gaps between photo slots.
        grp_margin = QGroupBox()
        gm = QGridLayout(grp_margin)
        for row, column, label, key in (
            (0, 0, "Trái", "margin_left"), (0, 2, "Phải", "margin_right"),
            (1, 0, "Trên", "margin_top"), (1, 2, "Dưới", "margin_bottom"),
        ):
            field = add_line(gm, row, column, label, key, s_def.margin, 68)
            field.setToolTip("Lề tối thiểu cạnh " + label.lower() + " của khổ giấy gốc · cùng đơn vị phôi")
        self.btn_equal_margins = QPushButton("Đều 4 cạnh theo Trái")
        set_icon(self.btn_equal_margins, "equal", "Đều 4 cạnh theo Trái", description="Sao chép lề trái sang ba cạnh còn lại; không khóa các ô.")
        self.btn_equal_margins.clicked.connect(self.equal_margins)
        gm.addWidget(self.btn_equal_margins, 2, 0, 1, 4)
        self.margin_section = section(paper_lay, "margins", "Lề giấy · cm", grp_margin, True)
        self.margin_section.setToolTip("Lề theo khổ giấy gốc. Xoay cả tờ sẽ xoay các lề. "
                                       "Khi không giãn đều, phần giấy dư nằm ở phải/dưới.")
        self.grid_section = section(settings_lay, "grid", "Kích thước và bố trí phôi · cm", grp_grid, True)
        self.inputs["dpi"].textChanged.connect(self._dpi_changed)

        # Independent switches: both distribution axes = four directions;
        # row/column masks reserve their original numbered positions.
        grp_spread = QGroupBox()
        gl = QGridLayout(grp_spread)
        self.layout_flags = {}
        for row, col, key, title, tip in (
            (0, 0, "spread_x", "Hai mép dọc", "Giãn theo chiều ngang giữa lề trái và phải. Giữ nguyên rộng phôi; không dùng khe ngang thủ công."),
            (0, 1, "spread_y", "Hai mép ngang", "Giãn theo chiều dọc giữa lề trên và dưới. Giữ nguyên cao phôi; không dùng khe dọc thủ công."),
            (2, 0, "odd_cols", "Cột lẻ", "Bật/tắt cột 1, 3, 5… tại vị trí cố định."),
            (2, 1, "even_cols", "Cột chẵn", "Bật/tắt cột 2, 4, 6… tại vị trí cố định."),
            (3, 0, "odd_rows", "Hàng lẻ", "Bật/tắt hàng 1, 3, 5… tại vị trí cố định."),
            (3, 1, "even_rows", "Hàng chẵn", "Bật/tắt hàng 2, 4, 6… tại vị trí cố định."),
        ):
            check = QCheckBox(title)
            check.setChecked(getattr(s_def, key))
            check.setToolTip(tip)
            self.layout_flags[key] = check
            check.toggled.connect(self._layout_flags_changed)
            gl.addWidget(check, row, col)
        note = QLabel("Bật cả hai = giãn 4 hướng. Tắt hàng/cột không dồn ô.")
        note.setWordWrap(True)
        gl.addWidget(note, 1, 0, 1, 2)
        section(layout_lay, "spread", "Giãn đều và bật/tắt ô", grp_spread, True)
        def toggle_tool(check, icon, title):
            button = QPushButton()
            button.setCheckable(True)
            button.setChecked(check.isChecked())
            button.setFixedSize(36, 30)
            set_icon(button, icon, title, description=check.toolTip(), only=True)
            button.toggled.connect(check.setChecked)
            check.toggled.connect(button.setChecked)
            check.setVisible(False)
            arrange_tools.addWidget(button)
            return button
        for key, icon, title in (
            ("spread_x", "arrow-right", "Giãn ngang"),
            ("spread_y", "arrow-down", "Giãn dọc"),
            ("odd_cols", "layout-grid", "Cột lẻ"),
            ("even_cols", "layout-grid", "Cột chẵn"),
            ("odd_rows", "layout-grid", "Hàng lẻ"),
            ("even_rows", "layout-grid", "Hàng chẵn"),
        ):
            toggle_tool(self.layout_flags[key], icon, title)
        both = QPushButton()
        both.setCheckable(True)
        both.setFixedSize(36, 30)
        set_icon(both, "maximize", "Giãn đều 4 hướng", only=True)
        def sync_both(*_):
            both.blockSignals(True)
            both.setChecked(all(self.layout_flags[k].isChecked() for k in ("spread_x", "spread_y")))
            both.blockSignals(False)
        def spread_both(on):
            for k in ("spread_x", "spread_y"):
                self.layout_flags[k].setChecked(on)
            sync_both()
        both.clicked.connect(spread_both)
        for k in ("spread_x", "spread_y"):
            self.layout_flags[k].toggled.connect(sync_both)
        sync_both()
        arrange_tools.insertWidget(2, both)
        toggle_tool(self.chk_auto_rotate, "rotate-cw", "Tự xoay ảnh khớp chiều ô")
        arrange_tools.addStretch(1)

        for key in LENGTHS:
            step = 0.5 if key in PAPER else 0.1
            NumberSpin(self.inputs[key], lambda step=step: step if self.unit == "cm" else 1, 0)
        NumberSpin(self.inputs["dpi"], 50, 10, 2400)
        NumberSpin(self.inputs["count"], 1, 1, 999)
        NumberSpin(self.inputs["cols"], 1, 1, 99)

        grp_out = QGroupBox("XUẤT FILE")
        go = QGridLayout(grp_out)
        add_combo(go, 0, 0, "Định dạng", "fmt", ["PNG", "JPG", "TIFF"], s_def.fmt, 80)
        add_line(go, 0, 2, "Chất lượng", "quality", s_def.quality, 60)
        self.quality_fields = [go.itemAtPosition(0, c).widget() for c in (2, 3)]
        self.inputs["fmt"].currentTextChanged.connect(self._show_quality)
        self._show_quality(s_def.fmt)
        self.ed_out_dir = QLineEdit(str(Path.home() / "SlotGrid_Output"))
        self.ed_out_dir.setPlaceholderText("Chọn thư mục lưu tờ in")
        self.ed_base = QLineEdit("to_in")
        go.addWidget(QLabel("Tên file"), 2, 0)
        go.addWidget(self.ed_base, 2, 1, 1, 3)
        NumberSpin(self.inputs["quality"], 1, 1, 100)
        section(output_lay, "out", "Tệp xuất", grp_out, True)

        grp_print = QGroupBox("IN ẤN")
        gp = QGridLayout(grp_print)
        self.cb_print_mode = QComboBox()
        self.cb_print_mode.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cb_print_mode.addItems([PR_DIALOG, PR_EXACT])
        gp.addWidget(QLabel("Kiểu in"), 0, 0)
        gp.addWidget(self.cb_print_mode, 0, 1, 1, 3)
        self.cb_printer = QComboBox()
        self.cb_printer.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cb_printer.setEditable(True)
        self.cb_printer.addItems(list_printers())
        dp = default_printer()
        if dp:
            self.cb_printer.setCurrentText(dp)
        gp.addWidget(QLabel("Máy in"), 1, 0)
        gp.addWidget(self.cb_printer, 1, 1, 1, 3)
        self.ed_copies = QLineEdit("1")
        self.ed_copies.setMaximumWidth(60)
        NumberSpin(self.ed_copies, 1, 1, 999)
        btn_print_last = QPushButton("In các tờ vừa xuất")
        set_icon(btn_print_last, "printer", "In các tờ vừa xuất", refs="In các tờ vừa xuất", fallback_keys=("Ctrl+P",))
        btn_print_last.clicked.connect(self.print_last)
        gp.addWidget(QLabel("Số bản"), 2, 0)
        gp.addWidget(self.ed_copies, 2, 1)
        section(output_lay, "print", "Máy in", grp_print, True)
        local_note = QLabel("Tên tệp, máy in, kiểu in và số bản chỉ lưu trên máy này.")
        local_note.setWordWrap(True)
        output_lay.addWidget(local_note)
        options.addLayout(source_actions)
        self.settings_scroll = settings_scroll
        self.design_pages = [("Giấy và lề", paper_page), ("Viền và khe", layout_page),
                             ("Xuất và in", output_page)]
        for _, page in self.design_pages:
            page.setParent(self)
            page.hide()
        self.sheet_button = QPushButton("Thiết kế giấy, lề, viền và khe…   Ctrl+,")
        self.sheet_button.clicked.connect(lambda: self.edit_formula(page=1))
        settings_lay.addWidget(self.sheet_button)
        for page in (paper_lay, layout_lay, output_lay):
            page.addStretch(1)
        self.advanced_summary = QLabel()
        self.advanced_summary.setWordWrap(True)
        settings_lay.addWidget(self.advanced_summary)

        self.btn_export = QPushButton("Xuất phôi   F2")
        set_icon(self.btn_export, "download", "Xuất phôi", refs=("Cắt và lưu","Xuất phôi ra tệp"), fallback_keys=("F2","Ctrl+R","Ctrl+S"), description="Xuất các tờ ra tệp, không in.", primary=True, tab=1)
        self.btn_export.clicked.connect(lambda: self.start_export(False))
        self.btn_export_print = QPushButton("Xuất && in")
        set_icon(self.btn_export_print, "printer", "Xuất và in", refs="Xuất && In phôi", fallback_keys=("Ctrl+Shift+P",), description="Xuất tệp rồi mở lệnh in.")
        self.btn_export_print.setMinimumHeight(32)
        self.btn_export_print.clicked.connect(lambda: self.start_export(True))
        progress_row = QHBoxLayout()
        btn_tpl = QPushButton("Xuất lưới mẫu")
        set_icon(btn_tpl, "layout-grid", "Xuất lưới mẫu", refs="Xuất lưới mẫu", fallback_keys=("Ctrl+Shift+G",))
        btn_tpl.clicked.connect(self.export_template)
        self.btn_cancel = QPushButton("Hủy")
        set_icon(self.btn_cancel, "x", "Hủy tác vụ xuất/in", refs="Hủy xuất/in đang chạy", fallback_keys=("Esc",))
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.cancel_event.set)
        output_actions = QHBoxLayout()
        output_actions.addWidget(btn_tpl)
        output_actions.addWidget(btn_print_last)
        settings_lay.addLayout(output_actions)
        self.btn_cancel.hide()
        self.prog_bar = QProgressBar()
        self.prog_bar.setValue(0)
        progress_row.addWidget(self.prog_bar, 1)
        progress_row.addWidget(self.btn_cancel)
        center_lay.addLayout(progress_row)
        self.prog_bar.hide()
        settings_lay.addStretch(1)
        settings_scroll.setWidget(settings_root)
        splitter.addWidget(settings_scroll)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes([300, 800, 380])

    def _layout_flags_changed(self, _checked=None):
        self._sync_layout_flags()
        self._redraw_timer.start()

    def _sync_layout_flags(self):
        formula, edits, repeat = self.formula, self.edits, self.repeat_design
        if self.designer:
            formula, edits, repeat = self.designer.formula, self.designer.edits, self.designer.repeat_design
        mode = (self.spacing or {}).get("mode")
        managed = mode in ("total", "auto")
        for axis in ("x", "y"):
            spread = self.layout_flags["spread_" + axis]
            spread.setEnabled(not managed and (not formula or repeat))
            editable = not formula or bool(edits) or repeat
            self.inputs["gap_" + axis].setEnabled(editable and not managed and not spread.isChecked())
        for key, widget in self.layout_flags.items():
            if not key.startswith("spread_"):
                widget.setEnabled(not (formula or edits))
        self.btn_spacing.setText({"auto": "Viền · Giãn theo lề…", "total": "Viền · Trần tổng…"}
                                 .get(mode, "Viền ngoài và khe…"))

    def _unit_titles(self):
        self.paper_section.setText("Khổ giấy · " + self.unit)
        self.grid_section.setText("Kích thước và bố trí phôi · " + self.unit)
        self.margin_section.setText("Lề giấy · " + self.unit)

    def _dpi_changed(self):
        if self.unit == "px" and self._get_val("paper") != CUSTOM:
            try:
                self.fill_paper()
            except (ValueError, OverflowError):
                pass  # Allow incomplete DPI while the user types.

    def plan_unit(self, target):
        dpi = int(num(self._get_val("dpi")))
        values = {key: convert(read_length(self.inputs[key]), self.unit, target, dpi)
                  for key in LENGTHS}
        return values, bind_formula(self.formula, self.unit, target)

    def apply_unit(self, target, plan):
        values, self.formula = plan
        self.unit = target
        self.shared_unit = True
        for key, value in values.items():
            write_length(self.inputs[key], value, target)
        self._unit_titles()
        self.redraw()

    def _get_val(self, key: str) -> str:
        w = self.inputs[key]
        if key in LENGTHS and w.text() == w.property("convertedText"):
            return str(read_length(w))
        if isinstance(w, QComboBox):
            return w.currentText()
        return w.text()

    def _set_val(self, key: str, val: str):
        w = self.inputs[key]
        if isinstance(w, QComboBox):
            w.blockSignals(True)
            w.setCurrentText(val)
            w.blockSignals(False)
            if key == "paper":
                self._show_custom_paper(w.currentText())
            elif key == "fmt":
                self._show_quality(w.currentText())
        else:
            w.blockSignals(True)
            if key in LENGTHS:
                try:
                    write_length(w, num(val), self.unit)
                finally:
                    w.blockSignals(False)
            else:
                w.setText(val)
                w.blockSignals(False)

    def _emit_status(self, msg: str):
        win = self.window()
        if isinstance(win, QMainWindow):
            win.statusBar().showMessage(msg)

    def equal_margins(self):
        value = self._get_val("margin_left")
        try:
            # Validate before changing independent values.
            left = num(value)
            if not math.isfinite(left) or left < 0:
                raise ValueError("Lề phải là số hữu hạn, không âm.")
        except ValueError as exc:
            self._emit_status(str(exc))
            return
        for edge in ("top", "right", "bottom"):
            self._set_val("margin_" + edge, value)
        self.redraw()

    def settings(self) -> Settings:
        s = Settings(
            formula=self.formula, edits=self.edits, repeat_design=self.repeat_design, repeat_limit=self.repeat_limit,
            spacing=self.spacing,
            slot_w=num(self._get_val("slot_w")),
            slot_h=num(self._get_val("slot_h")),
            slot_unit=self.unit,
            count=int(num(self._get_val("count"))),
            cols=int(num(self._get_val("cols"))),
            margin=num(self._get_val("margin_left")),
            margin_left=num(self._get_val("margin_left")),
            margin_top=num(self._get_val("margin_top")),
            margin_right=num(self._get_val("margin_right")),
            margin_bottom=num(self._get_val("margin_bottom")),
            gap_x=num(self._get_val("gap_x")),
            gap_y=num(self._get_val("gap_y")),
            fit=self._get_val("fit"),
            auto_rotate=bool(self.chk_auto_rotate.isChecked()),
            paper=self._get_val("paper"),
            orient=self._get_val("orient"),
            cv_w=num(self._get_val("cv_w")),
            cv_h=num(self._get_val("cv_h")),
            cv_unit=self.unit,
            dpi=int(num(self._get_val("dpi"))),
            bg=self._get_val("bg"),
            overflow=self._get_val("overflow"),
            arrange_mode=self._get_val("arrange_mode"),
            fmt=self._get_val("fmt"),
            quality=int(num(self._get_val("quality"))),
            **{key: flag.isChecked() for key, flag in self.layout_flags.items()},
        )
        validate_settings(s)
        return s

    def _show_quality(self, fmt):
        for field in self.quality_fields:
            field.setVisible(fmt == "JPG")

    def _show_custom_paper(self, paper):
        for field in self.paper_dimensions:
            field.setVisible(paper == CUSTOM)

    def fill_paper(self):
        key = self._get_val("paper")
        if key == CUSTOM or key not in PAPERS:
            return
        a, b = PAPERS[key]
        land = self._get_val("orient") == LANDSCAPE
        try:
            dpi = int(num(self._get_val("dpi")))
            if not 10 <= dpi <= 2400:
                return
        except (ValueError, OverflowError):
            return
        for key, mm in zip(PAPER, sorted((a, b), reverse=land)):
            write_length(self.inputs[key], convert(mm, "mm", self.unit, dpi), self.unit)
        self._redraw_timer.start()

    def change_orient(self):
        if self._get_val("paper") == CUSTOM:
            w, h = self._get_val("cv_w"), self._get_val("cv_h")
            self._set_val("cv_w", h)
            self._set_val("cv_h", w)
            self._redraw_timer.start()
        else:
            self.fill_paper()

    def _check_links(self, grid):
        addresses = grid.base_addresses
        if not self._addresses and addresses and self._preview_grid and not self._preview_grid.nested:
            old = tuple(self._preview_grid.address(i) for i in range(self._preview_grid.count))
            if addresses in (old, tuple("A1/" + a for a in old)):
                return
        if addresses != self._addresses and (self.custom_slots or self.slot_rotations):
            raise ValueError("Địa chỉ ô sẽ thay đổi. Hãy lưu kết quả rồi bỏ gán tay và đặt lại xoay trước khi đổi cấu trúc.")

    def _base_fields(self, text, edits):
        for widget in self.base_sizes:
            widget.setVisible(not text and not (edits and edits[0][0] in ("template", "rows")))
        for key in ("count", "cols"):
            self.inputs[key].setEnabled(not (text or edits))

    def _set_formula(self, text, grid, edits=(), repeat=False, limit=0):
        self._check_links(grid)
        self.formula = text
        self.edits = tuple(edits)
        designed = bool(text or edits)
        self._addresses = grid.base_addresses
        self.btn_formula.setText("Sửa phôi / đổi cỡ ô…  Ctrl+G" if designed else "Thiết kế / đổi cỡ ô…  Ctrl+G")
        self._base_fields(text, edits)
        for key, flag in self.layout_flags.items():
            flag.setEnabled(not designed or (key.startswith("spread_") and not text))
        self.repeat_design = bool(designed and repeat)
        self.repeat_limit = (limit if repeat else min(1, limit)) if designed else 0
        self.repeat_mode.blockSignals(True)
        self.repeat_mode.setCurrentIndex(int(bool(self.repeat_limit)))
        self.repeat_mode.blockSignals(False)
        self._repeat_controls()
        self._layout_flags_changed()
        self.pv_widget.select_slot(-1)

    def _repeat_controls(self):
        designed = bool(self.formula or self.edits)
        caption = ("Về một cụm phôi" if self.repeat_design else
                   "Lặp cụm vừa giấy" if designed else "Xếp tối đa theo khổ giấy")
        self.repeat_mode.setVisible(designed)
        self.less.setVisible(bool(self.repeat_limit))
        self.less.setEnabled(self.repeat_design)
        if self.repeat_limit:
            caption = "Thêm 1 cụm"
        self.btn_max.setText(caption + ("   M" if designed else ""))
        self.btn_max.setProperty("uiIconCaption", caption)
        self.btn_max.setToolTip(caption + " (M) · Giữ kích thước ô và bốn lề.")
        for key in ("spread_x", "spread_y"):
            self.layout_flags[key].setEnabled(not self.formula or self.repeat_design)

    def change_repeat_mode(self, index):
        if self.working:
            self.repeat_mode.blockSignals(True)
            self.repeat_mode.setCurrentIndex(int(bool(self.repeat_limit)))
            self.repeat_mode.blockSignals(False)
            return
        self.repeat_limit = (self._preview_grid.copy_count if self.repeat_design and self._preview_grid else 1) if index else 0
        self._repeat_controls()
        self._layout_flags_changed()
        self.redraw()
        self.pv_widget.setFocus()

    def step_repeat(self, delta):
        if self.working:
            return
        try:
            settings = self.settings()
            current = checked_grid(settings).copy_count
            target = max(1, current + delta)
            grid = checked_grid(replace(settings, repeat_design=target > 1, repeat_limit=target))
            if grid.copy_count < target:
                self._emit_status(f"Đã vừa {current} cụm. Không đủ chỗ thêm một cụm.")
                return
        except ValueError as exc:
            self._emit_status(str(exc))
            return
        self.repeat_limit = target
        self.repeat_design = target > 1
        self._repeat_controls()
        self._layout_flags_changed()
        self.redraw()
        self.pv_widget.setFocus()
        self._emit_status(f"{target} cụm · {grid.active_count} ô hiện · M thêm một cụm")

    def edit_spacing(self):
        if self.designer:
            self.designer.edit_border()
            return
        from studio.ui.spacing_dialog import SpacingDialog
        if self.working:
            return
        try:
            settings = self.settings()
        except ValueError as exc:
            self._emit_status(str(exc))
            return
        index = self.pv_widget.selected_slot
        grid = self._preview_grid
        address = None
        if grid and grid.active(index):
            address = grid.base_addresses[index % len(grid.base_addresses)] if grid.nested else grid.address(index)
        label = grid.display_address(index).split("/")[-1] if address else None
        dialog = SpacingDialog(self, settings, address, label)
        if dialog.exec():
            self.spacing = dialog.result_spacing
            self._layout_flags_changed()
            self.redraw()
            self.pv_widget.setFocus()
        dialog.deleteLater()

    def edit_formula(self, checked=False, *, page=0):
        if self.working or self.designer:
            self._emit_status("Chờ xuất xong trước khi sửa phôi.")
            return
        try:
            original = self.settings()
        except (ValueError, OverflowError) as exc:
            self._emit_status(str(exc))
            return
        dialog = FormulaDialog(self, original, self._check_links)
        self.designer = dialog
        self._redraw_timer.stop()
        try:
            dialog.attach_sheet(self, page)
            if dialog.exec():
                settings = dialog.result_settings()
                self._set_formula(settings.formula, checked_grid(settings), settings.edits,
                                  settings.repeat_design, settings.repeat_limit)
        finally:
            self.designer = None
            dialog.detach_sheet()
            dialog.deleteLater()
            self._layout_flags_changed()
            self.redraw()
            self.pv_widget.setFocus()

    def fill_max(self):
        if self.formula or self.edits:
            if self.working:
                self._emit_status("Chờ xuất xong trước khi đổi số cụm.")
                return
            if self.repeat_limit:
                return self.step_repeat(1)
            enable = not self.repeat_design
            if enable:
                try:
                    grid = checked_grid(replace(self.settings(), repeat_design=True))
                except ValueError as exc:
                    self._emit_status(str(exc))
                    return
            self.repeat_design = enable
            self._repeat_controls()
            self._layout_flags_changed()
            self.redraw()
            if not enable:
                self._emit_status("Đã trở về một cụm. Thiết kế gốc được giữ nguyên.")
            elif grid.copies == (1,1):
                self._emit_status("Chỉ vừa một cụm. Đổi giấy, lề hoặc khe để tự tính lại.")
            else:
                cols, rows = grid.copies
                self._emit_status(f"{cols} cột × {rows} hàng = {cols*rows} cụm · {grid.active_count} ô hiện · M về một cụm")
            return
        try:
            s = self.settings()
            g = make_grid(s)
            cw, ch = canvas_px(s)
            cols, rows = max_slots(cw, ch, g)
            if cols < 1 or rows < 1:
                ml, mt, mr, mb = g.margins()
                self._emit_status(f"Không đủ vùng xếp phôi sau khi trừ lề ({max(0,cw-ml-mr)}×{max(0,ch-mt-mb)}px).")
                return
            self._set_val("cols", str(cols))
            self._set_val("count", str(cols * rows))
            self._emit_status(f"Canvas {cw}x{ch}px xếp tối đa {cols} cột x {rows} hàng = {cols * rows} vị trí.")
            self.redraw()
        except ValueError as e:
            self._emit_status(f"Lỗi: {e}")

    def thumb(self, path):
        path = Path(path)
        try:
            stat = path.stat()
            key = (str(path.resolve()), stat.st_mtime_ns, stat.st_size)
        except OSError:
            key = (str(path), None, None)

        if key in self._thumbs:
            cached = self._thumbs.pop(key)
            self._thumbs[key] = cached
            return cached

        try:
            with Image.open(path) as im:
                im.draft("RGB", (640, 640))
                im = ImageOps.exif_transpose(im)
                im = im.convert("RGBA") if im.mode in ("RGBA", "LA", "P") else im.convert("RGB")
                im.thumbnail((640, 640))
                result = im.copy()
        except Exception:
            result = None

        self._thumbs[key] = result
        total_bytes = sum(
            img.width * img.height * len(img.getbands())
            for img in self._thumbs.values()
            if img is not None
        )
        while self._thumbs and total_bytes > TILE_CACHE_MAX_BYTES // 2:
            oldest_k = next(iter(self._thumbs))
            old_im = self._thumbs.pop(oldest_k)
            if old_im is not None:
                total_bytes -= old_im.width * old_im.height * len(old_im.getbands())
        return result

    def _update_preview_tools(self, _index=None):
        index = self.pv_widget.selected_slot
        has_page = self.pv_widget._pixmap is not None
        active = has_page and not self.working
        selected = active and self.pv_widget.is_active(index)
        self.btn_assign_slot.setEnabled(selected)
        self.btn_unassign_slot.setEnabled(selected and (self.pv_idx,index) in self.custom_slots)
        self.btn_slot_left.setEnabled(selected and self.pv_widget.has_image(index))
        self.btn_slot_right.setEnabled(selected and self.pv_widget.has_image(index))
        for button in (self.btn_contents_left, self.btn_contents_right, self.btn_sheet_left, self.btn_sheet_right):
            button.setEnabled(active)
        if hasattr(self, "center_hint"):
            label = str(index+1)
            if selected and self._preview_grid:
                label = self._preview_grid.display_address(index)
                path = self._preview_grid.address(index)
                if self.formula and path != label:
                    label += f" (công thức {path})"
            self.center_hint.setText(
                "Đang xuất phôi · chờ hoặc Esc để hủy" if self.working else
                f"Ô {label} đã chọn · thao tác bằng công cụ bên trái" if selected
                else "Nhấp ô để chọn · dùng thanh công cụ để thao tác · Tab đổi ô")

    def cycle_slot(self, delta):
        active = [i for i in range(len(self.pv_widget._slot_boxes)) if self.pv_widget.is_active(i)]
        if active:
            i = self.pv_widget.selected_slot
            pos = (active.index(i) + delta) % len(active) if i in active else (0 if delta > 0 else -1)
            self.pv_widget.select_slot(active[pos])

    def _can_edit_preview(self):
        if self.working:
            self._emit_status("Đang xuất phôi. Chờ hoàn tất hoặc nhấn Esc để hủy.")
            return False
        # Do not edit slot coordinates from a stale preview while a form
        # change or source replacement is waiting in the redraw timer.
        if self._redraw_timer.isActive():
            self._redraw_timer.stop()
            self.redraw()
        if self.pv_widget._pixmap is None:
            self._emit_status("Chưa có tờ xem trước hợp lệ.")
            return False
        return True

    def rotate_selected_slot(self, delta_deg: int):
        if not self._can_edit_preview():
            return
        slot_idx = self.pv_widget.selected_slot
        if not self.pv_widget.has_image(slot_idx):
            self._emit_status("Chọn ô có ảnh trước khi xoay.")
            return
        key = (self.pv_idx, slot_idx)
        new_deg = (self.slot_rotations.get(key, 0) + delta_deg) % 360
        if new_deg:
            self.slot_rotations[key] = new_deg
        else:
            self.slot_rotations.pop(key, None)
        self._emit_status(f"Tờ {self.pv_idx + 1} · Ô phôi #{slot_idx + 1}: xoay {new_deg}°")
        self.redraw()
        self.pv_widget.setFocus()

    def rotate_sheet(self, delta_deg: int):
        if not self._can_edit_preview():
            return
        new_deg = (self.sheet_rotations.get(self.pv_idx, 0) + delta_deg) % 360
        if new_deg:
            self.sheet_rotations[self.pv_idx] = new_deg
        else:
            self.sheet_rotations.pop(self.pv_idx, None)
        self._emit_status(f"Tờ {self.pv_idx + 1}: xoay cả giấy và lưới {new_deg}°")
        self.redraw()
        self.pv_widget.setFocus()

    def rotate_contents(self, delta_deg: int):
        if not self._can_edit_preview():
            return
        try:
            total_slots = make_grid(self.settings()).count
        except ValueError as exc:
            self._emit_status(str(exc))
            return
        for slot_i in range(total_slots):
            key = (self.pv_idx, slot_i)
            new_deg = (self.slot_rotations.get(key, 0) + delta_deg) % 360
            if new_deg:
                self.slot_rotations[key] = new_deg
            else:
                self.slot_rotations.pop(key, None)
        self._emit_status(f"Tờ {self.pv_idx + 1}: xoay nội dung mọi ô {delta_deg:+d}°")
        self.redraw()
        self.pv_widget.setFocus()

    def _pick_image_for_slot(self) -> Optional[Path]:
        rows = self.list_widget.rows()
        if len(rows) == 1 and 0 <= rows[0] < len(self.images):
            return self.images[rows[0]]
        if rows or len(self.images) > 1:
            self._emit_status("Hãy chọn đúng một ảnh nguồn rồi bấm Gán ô.")
            return None
        if self.images:
            return self.images[0]  # only one unambiguous source
        self._emit_status("Hãy mở ảnh nguồn trước khi gán vào ô.")
        return None

    def assign_selected_slot(self):
        if not self._can_edit_preview():
            return
        slot_idx = self.pv_widget.selected_slot
        if not self.pv_widget.is_active(slot_idx):
            self._emit_status("Chọn ô phôi cần gán ảnh.")
            return
        chosen = self._pick_image_for_slot()
        if chosen is None:
            return
        self.custom_slots[(self.pv_idx, slot_idx)] = chosen
        self._emit_status(f"Tờ {self.pv_idx + 1} · Ô phôi #{slot_idx + 1}: đã gán '{chosen.name}'")
        self.redraw()
        self.pv_widget.setFocus()

    def unassign_selected_slot(self):
        if not self._can_edit_preview():
            return
        key = (self.pv_idx, self.pv_widget.selected_slot)
        if key not in self.custom_slots:
            self._emit_status("Ô chọn chưa có ảnh gán tay.")
            return
        self.custom_slots.pop(key)
        self._emit_status(f"Đã bỏ gán tay ô {key[1]+1}. Ảnh nguồn vẫn giữ nguyên.")
        self.redraw()
        self.pv_widget.setFocus()

    def cancel_preview_or_export(self):
        self.cancel_event.set()
        if not self.working:
            self.list_widget.cancel_move()
            self.pv_widget.select_slot(-1)

    def clear_custom_slots(self):
        self.custom_slots.clear()
        self._emit_status("Đã xóa toàn bộ ảnh gán tay vào ô phôi.")
        self.redraw()

    def reset_slot_rotations(self):
        self.slot_rotations.clear()
        self.sheet_rotations.clear()
        self._emit_status("Đã đặt lại góc xoay tất cả ô phôi và layout về 0°.")
        self.redraw()

    def add_blank_sheet(self):
        self.extra_blank_sheets += 1
        self.btn_del_sheet.setEnabled(True)
        try:
            s = self.settings()
            g = make_grid(s)
            base_sheets = plan_sheets(
                self.selected_images(), g.count, s.arrange_mode == MODE_ONE_FOR_ALL, s.overflow,
                arrange_mode=s.arrange_mode, cols=g.cols, extra_sheets=0,
            ) if self.images else []
            self.pv_idx = len(base_sheets) + self.extra_blank_sheets - 1
        except Exception:
            pass
        self._emit_status(f"Đã thêm 1 tờ (tổng tờ thêm tay: {self.extra_blank_sheets}) — chọn ô rồi bấm Gán ô hoặc kéo dài vòng lặp.")
        self.redraw()

    def remove_blank_sheet(self):
        if self.extra_blank_sheets <= 0:
            return
        self.extra_blank_sheets -= 1
        self.btn_del_sheet.setEnabled(self.extra_blank_sheets > 0)
        self._emit_status("Đã xóa bớt 1 tờ thêm tay.")
        self.redraw()

    def _build_all_sheets(self, g: Grid, s: Settings) -> list[list[Optional[Path]]]:
        sheets: list[list[Optional[Path]]] = []
        if self.images:
            planned = plan_sheets(
                self.selected_images(), g.count, s.arrange_mode == MODE_ONE_FOR_ALL, s.overflow,
                arrange_mode=s.arrange_mode, cols=g.cols, extra_sheets=self.extra_blank_sheets,
            )
            sheets = [[Path(p) if p is not None else None for p in row] for row in planned]
        else:
            for _ in range(max(0, self.extra_blank_sheets)):
                sheets.append([])

        # Assignments to slots outside a smaller current grid are retained but
        # do not spill onto the printed sheet. They return if the grid grows.
        active_custom = {(sh, sl): p for (sh, sl), p in self.custom_slots.items()
                         if sh >= 0 and 0 <= sl < g.count}
        max_custom_sheet = max((sh for sh, _ in active_custom), default=-1)
        while len(sheets) <= max_custom_sheet:
            sheets.append([])

        for sheet_i, row in enumerate(sheets):
            max_custom_slot = max((sl for sh, sl in active_custom if sh == sheet_i), default=-1)
            target_len = min(g.count, max(len(row), max_custom_slot + 1))
            padded: list[Optional[Path]] = list(row[:target_len]) + [None] * max(0, target_len - len(row))
            for slot_i in range(target_len):
                if (sheet_i, slot_i) in active_custom:
                    padded[slot_i] = active_custom[(sheet_i, slot_i)]
            sheets[sheet_i] = padded
        return sheets

    def nav(self, delta: int):
        self.pv_idx += delta
        self.redraw()

    def redraw(self):
        self._redraw_timer.stop()
        if self.designer:
            self.designer.update_sheet()
            return
        try:
            s = self.settings()
            g = checked_grid(s)
            cw, ch = canvas_px(s)
        except ValueError as e:
            self.advanced_summary.setText("Kiểm tra thiết lập · " + str(e))
            self.pv_widget.set_error(str(e))
            self.lbl_sheet_num.setText("")
            self._update_preview_tools()
            return

        sheets, err = [], ""
        try:
            sheets = self._build_all_sheets(g, s)
        except ValueError as e:
            err = f" | {e}"

        self.pv_idx = max(0, min(self.pv_idx, len(sheets) - 1)) if sheets else 0
        if self._selection_sheet != self.pv_idx:
            self.pv_widget.select_slot(-1)
            self._selection_sheet = self.pv_idx
        paths = sheets[self.pv_idx] if sheets else []

        W = max(80, self.pv_widget.width() - 16)
        H = max(80, self.pv_widget.height() - 16)
        page_of = {p: i + 1 for i, p in enumerate(self.images)}
        sheet_idx = self.pv_idx
        layout_deg = self.sheet_rotations.get(sheet_idx, 0)
        sideways = layout_deg % 180 == 90
        view_w, view_h = (ch, cw) if sideways else (cw, ch)
        sc = min(W / view_w, H / view_h)
        prev, slot_boxes = compose_preview(
            paths, g, cw, ch, sc, s.fit, s.bg, page_of, self.thumb,
            rot_fn=lambda slot_i, _p: self.slot_rotations.get((sheet_idx, slot_i), 0),
            auto_rotate=s.auto_rotate,
            layout_rot_deg=layout_deg,
        )
        pm = pil_to_qpixmap(prev)
        has_flags = [i < len(paths) and paths[i] is not None for i in range(g.count)]
        self._preview_grid = g
        self._addresses = g.base_addresses
        self.pv_widget.set_preview(pm, slot_boxes, has_flags, [g.active(i) for i in range(g.count)])
        self._update_preview_tools()

        self.lbl_sheet_num.setText(f"Tờ {self.pv_idx + 1}/{len(sheets)}" if sheets else "Chưa có ảnh")
        gw, gh = g.extent()
        warn = "  ⚠ LƯỚI VƯỢT KHỔ GIẤY" if gw > cw or gh > ch else ""
        warn += "  ⚠ MỌI Ô ĐANG TẮT" if not g.active_count else ""
        note = f" | {len(self.selected_images())} ảnh -> {len(sheets)} tờ" if (self.images and sheets) else ""
        cols, rows = (g.rows, g.cols) if sideways else (g.cols, g.rows)
        if sideways:
            gw, gh = gh, gw
        self.margin_section.setText("Lề giấy · " + s.slot_unit)
        # Report actual gap between paper and outermost slot (not image pixels).
        # This includes unused room on right/bottom, and follows sheet rotation.
        mul = {"cm": 2.54 / s.dpi, "mm": 25.4 / s.dpi, "px": 1}[s.slot_unit]
        left, top, right, bottom = [round(v * mul, 2) for v in g.clearances(cw, ch, layout_deg)]
        description = "Phôi thiết kế" if g.nested else f"lưới {cols}x{rows}"
        if self.repeat_design:
            nx,ny = reversed(g.copies) if sideways else g.copies
            description = f"Lặp {g.copy_count} cụm" if self.repeat_limit else f"Lặp {nx}×{ny} cụm"
        mode = (s.spacing or {}).get("mode")
        if mode == "total":
            cx, cy = (convert(v, "mm", self.unit, s.dpi) for v in s.spacing["caps"])
            description += f" · Trần tổng {cx:g} × {cy:g} {self.unit}"
        elif mode == "auto":
            description += " · Giãn theo lề"
        elif s.spacing:
            description += f" · Khe {g.gap_x*mul:.3g} × {g.gap_y*mul:.3g} {self.unit}"
        summary = [f"{s.dpi} DPI", s.fmt, self.btn_spacing.text().rstrip("…") if s.spacing else
                   f"Khe {s.gap_x:g} × {s.gap_y:g} {s.slot_unit}" if not (s.spread_x or s.spread_y) else "Giãn đều"]
        if s.auto_rotate:
            summary.append("Tự xoay")
        if g.active_count < g.count:
            summary.append(f"Ẩn {g.count-g.active_count} ô")
        self.advanced_summary.setText(
            f"{s.paper} · {s.cv_w:.6g} × {s.cv_h:.6g} {s.cv_unit}\n"
            f"Lề trái / trên / phải / dưới · {' / '.join(f'{v:.5g}' for v in s.margins())} {s.slot_unit}\n"
            + " · ".join(summary))
        self.lbl_grid_info.setText(
            f"{view_w}x{view_h}px @{s.dpi}dpi · {layout_deg}° · {description} · bật {g.active_count}/{g.count} ô · cần {gw}x{gh}px{warn}{note}{err}\n"
            f"Lề tới khung ({s.slot_unit}): Trái {left:g} · Phải {right:g} · Trên {top:g} · Dưới {bottom:g}")

    def _refresh_list_widget(self):
        self._orders.clear()
        self.list_widget.populate(self.images)

    def clear_images(self):
        self.pv_widget.select_slot(-1)
        self.images = []
        self.slot_rotations.clear()
        self.sheet_rotations.clear()
        self.custom_slots.clear()
        self.extra_blank_sheets = 0
        self.btn_del_sheet.setEnabled(False)
        self.pv_idx = 0
        self._refresh_list_widget()
        self.ed_pages.setText("")
        self._emit_status("Đã xóa danh sách ảnh tập kết.")
        self._redraw_timer.start()

    def load_images(self, paths, append: bool = False):
        incoming = list(paths)
        if append:
            seen = {str(p.resolve()) if p.exists() else str(p) for p in self.images}
            for p in incoming:
                key = str(p.resolve()) if p.exists() else str(p)
                if key not in seen:
                    self.images.append(p)
                    seen.add(key)
        else:
            self.pv_widget.select_slot(-1)
            self.images = incoming
            self.sheet_rotations.clear()
            self.slot_rotations.clear()
            self.custom_slots.clear()
            self.pv_idx = 0
        self._refresh_list_widget()
        if not append:
            self.ed_pages.setText("")
            self.apply_filter()
        self._emit_status(f"Danh sách tập kết: {len(self.images)} ảnh.")
        self._redraw_timer.start()

    def pick_folder(self, append: bool = False):
        d = QFileDialog.getExistingDirectory(self, "Chọn thư mục ảnh")
        if not d:
            return
        imgs = list_images(d)
        if not imgs:
            QMessageBox.warning(self, "Không có ảnh", "Thư mục không có ảnh hỗ trợ.")
            return
        self.load_images(imgs, append=append)

    def pick_files(self, append: bool = False):
        fs, _ = QFileDialog.getOpenFileNames(
            self, "Chọn ảnh", "", "Ảnh (*.jpg *.jpeg *.png *.tif *.tiff *.bmp *.webp)"
        )
        if fs:
            self.load_images(sorted((Path(f) for f in fs), key=lambda p: natural_key(p.name)), append=append)

    def pick_cropped(self) -> bool:
        if self.working:
            self._emit_status("Hãy đợi xuất phôi xong trước khi nạp ảnh.")
            return False
        paths = [Path(p) for p in (self.get_cropped() if self.get_cropped else []) if Path(p).is_file()]
        if not paths:
            self._emit_status("Chưa có ảnh đã cắt còn trên đĩa trong phiên này.")
            return False
        append = False
        if self.images or self.extra_blank_sheets:
            dialog = QMessageBox(self)
            dialog.setWindowTitle("Lấy ảnh đã cắt")
            dialog.setText(f"Có {len(paths)} ảnh đã cắt. Bạn muốn xếp thế nào?")
            dialog.setInformativeText("Thêm ảnh mới giữ danh sách và bộ lọc hiện tại. "
                                      "Thay danh sách sẽ đặt lại bộ lọc, góc xoay và ô gán tay.")
            add = dialog.addButton("Thêm ảnh mới", QMessageBox.ButtonRole.AcceptRole)
            replace = dialog.addButton("Thay danh sách", QMessageBox.ButtonRole.DestructiveRole)
            dialog.addButton("Hủy", QMessageBox.ButtonRole.RejectRole)
            dialog.setDefaultButton(add)
            dialog.exec()
            if dialog.clickedButton() not in (add, replace):
                return False
            append = dialog.clickedButton() == add
        if append and all(path in self.images for path in paths):
            self._emit_status("Tất cả ảnh đã cắt đều có trong danh sách.")
            return True
        before = len(self.images) if append else 0
        self.load_images(sorted(paths, key=lambda p: natural_key(p.name)), append=append)
        self._emit_status(f"Đã nạp {len(self.images) - before} ảnh. Tổng cộng {len(self.images)} ảnh.")
        return True


    def selected_images(self):
        pages = parse_pages(self.ed_pages.text(), len(self.images)) if self.images else []
        return [self.images[n - 1] for n in pages]

    def apply_filter(self):
        self._orders.clear()
        try:
            self.selected_images()
            self.ed_pages.setStyleSheet("")
        except ValueError:
            self.ed_pages.setStyleSheet("color: #dc2626;")
            return
        self.pv_idx = 0
        self.redraw()

    def only_selected(self):
        rows = self.list_widget.rows()
        if not rows:
            self._emit_status("Chọn ảnh trong danh sách trước.")
            return
        self.ed_pages.setText(compress_pages([i+1 for i in rows]))
        self.apply_filter()

    def all_sources(self):
        self.ed_pages.clear()
        self.apply_filter()

    def nudge(self, step):
        rows = self.list_widget.rows()
        if rows:
            self.move_rows(rows, rows[0]-1 if step < 0 else rows[-1]+2)

    def move_rows(self, rows, target):
        n = len(self.images)
        if not rows or not 0 <= target <= n:
            return
        try:
            pages = parse_pages(self.ed_pages.text(), n)
        except ValueError as exc:
            self._emit_status(str(exc))
            return
        selected = set(rows)
        order = [i for i in range(n) if i not in selected]
        at = target - sum(i < target for i in rows)
        order[at:at] = rows
        if order == list(range(n)):
            return
        self._orders.append((self.images[:], self.ed_pages.text(), rows, self.pv_idx))
        del self._orders[:-30]
        self.images = [self.images[i] for i in order]
        # Keep included photos and their multiplicities, in the new order.
        if self.ed_pages.text().strip():
            new_index = {old+1: j+1 for j, old in enumerate(order)}
            mapped = sorted(new_index[k] for k in pages)
            text = compress_pages(mapped) if len(set(mapped)) == len(mapped) else ",".join(map(str, mapped))
            self.ed_pages.setText(text)
        self._display_order(list(range(at, at+len(rows))))
        self._emit_status(f"Đã chuyển {len(rows)} ảnh đến vị trí {at+1}.")

    def _display_order(self, rows):
        self.list_widget.populate(self.images)
        self.list_widget.setCurrentRow(rows[0], QItemSelectionModel.SelectionFlag.NoUpdate)
        for row in rows:
            self.list_widget.item(row).setSelected(True)
        self.list_widget.scrollToItem(self.list_widget.item(rows[0]))
        self.redraw()

    def undo_order(self):
        if self._orders:
            self.images, text, rows, self.pv_idx = self._orders.pop()
            self.ed_pages.setText(text)
            self._display_order(rows)
            self._emit_status("Đã hoàn tác thứ tự ảnh.")

    def save_as_preset(self):
        base = self.cb_preset.currentText() or self.ed_preset_name.text().strip()
        name, ok = QInputDialog.getText(self, "Lưu thành preset mới", "Tên mới",
                                        text=f"{base} - bản sao" if base else "")
        if ok:
            self._save_named(name.strip(), True)

    def save_preset(self):
        self._save_named(self.ed_preset_name.text().strip(), False)

    def _save_named(self, name, new, draft=None):
        if not name:
            self._emit_status("Hãy nhập tên preset trước khi lưu.")
            return
        try:
            settings = draft if draft is not None else self.settings()
            if settings.formula or settings.edits:
                checked_grid(settings)
            if new and any(n.casefold() == name.casefold() for n in self.presets):
                raise ValueError("Tên preset đã có. Hãy chọn tên khác.")
            if name in self.presets and QMessageBox.question(
                self, "Lưu preset", f'Ghi đè preset "{name}"?', QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No
            ) != QMessageBox.Yes:
                return
            updated = {**self.presets, name: asdict(settings)}
            save_presets(updated)
            self.presets = updated
            self.ed_preset_name.setText(name)
        except (ValueError, OSError) as e:
            if draft is not None:
                raise
            self._emit_status(f"Lỗi: {e}")
            return
        self.cb_preset.blockSignals(True)
        self.cb_preset.clear()
        self.cb_preset.addItems(sorted(self.presets.keys()))
        self.cb_preset.setCurrentText(name)
        self.cb_preset.blockSignals(False)
        self._emit_status(f'Đã lưu preset "{name}".')

    def apply_preset(self):
        name = self.cb_preset.currentText()
        data = self.presets.get(name)
        if not isinstance(data, dict) or not data:
            return
        old = {k: self._get_val(k) for k in self.inputs}
        old_unit = self.unit
        old_rotate = self.chk_auto_rotate.isChecked()
        old_flags = {key: flag.isChecked() for key, flag in self.layout_flags.items()}
        # Migrate old uniform-margin presets without rewriting saved files.
        # Missing or null individual edges inherit the preset's uniform margin.
        data = dict(data)
        edges = ("margin_left", "margin_top", "margin_right", "margin_bottom")
        if "margin" in data or any(k in data for k in edges):
            uniform = data.get("margin", Settings().margin)
            for key in edges:
                if data.get(key) is None:
                    data[key] = uniform
        try:
            dpi = int(num(data.get("dpi", self._get_val("dpi"))))
            source = data.get("slot_unit", self.unit)
            target = self.unit if self.shared_unit else source
            for key in LENGTHS:
                unit = data.get("cv_unit", "mm") if key in PAPER else source
                if key in data:
                    data[key] = convert(data[key], unit, target, dpi)
                elif target != self.unit:
                    data[key] = convert(self._get_val(key), self.unit, target, dpi)
            data["formula"] = bind_formula(data.get("formula", ""), source, target)
            self.unit = target
            for k, v in data.items():
                if k in self.inputs:
                    self._set_val(k, str(v))
            if "auto_rotate" in data:
                self.chk_auto_rotate.setChecked(bool(data["auto_rotate"]))
            defaults = Settings()
            for key, flag in self.layout_flags.items():
                value = data.get(key, getattr(defaults, key))
                if not isinstance(value, bool):
                    raise ValueError(f"Giá trị bật/tắt không hợp lệ: {key}")
                flag.setChecked(value)
            candidate = replace(self.settings(), spacing=data.get("spacing"), formula=data.get("formula", ""), edits=data.get("edits", ()),
                                repeat_design=data.get("repeat_design", False), repeat_limit=data.get("repeat_limit", 0))
            self._set_formula(candidate.formula, checked_grid(candidate), candidate.edits, candidate.repeat_design, candidate.repeat_limit)
            self._unit_titles()
            self.spacing = candidate.spacing
            self._layout_flags_changed()
        except Exception as exc:
            self.unit = old_unit
            for k, v in old.items():
                self._set_val(k, v)
            self.chk_auto_rotate.setChecked(old_rotate)
            for key, flag in self.layout_flags.items():
                flag.setChecked(old_flags[key])
            self._emit_status(f"Preset không hợp lệ: {exc}")
            return
        self.ed_preset_name.setText(name)
        self._emit_status(f'Đã áp dụng preset "{name}".')
        self.redraw()

    def delete_preset(self):
        name = self.cb_preset.currentText()
        if name in self.presets:
            ans = QMessageBox.question(self, "Xóa preset", f'Xóa preset "{name}"?')
            if ans == QMessageBox.StandardButton.Yes:
                del self.presets[name]
                save_presets(self.presets)
                self.cb_preset.blockSignals(True)
                self.cb_preset.clear()
                self.cb_preset.addItems(sorted(self.presets.keys()))
                self.cb_preset.blockSignals(False)
                self._emit_status(f'Đã xóa preset "{name}".')

    def pick_out(self):
        d = QFileDialog.getExistingDirectory(self, "Thư mục lưu kết quả")
        if d:
            self.ed_out_dir.setText(d)

    def prepare_job(self):
        s = self.settings()
        g = checked_grid(s)
        cw, ch = canvas_px(s)
        gw, gh = g.extent()
        if not g.active_count:
            raise ValueError("Tất cả ô đang tắt. Hãy bật ít nhất một hàng và một cột có phôi.")
        if gw > cw or gh > ch:
            raise ValueError(
                f"Lưới cần {gw}x{gh}px nhưng canvas chỉ {cw}x{ch}px. Hãy đổi khổ giấy hoặc bấm 'Xếp tối đa'."
            )
        if cw * ch > 100_000_000:
            ans = QMessageBox.question(
                self,
                "Canvas lớn",
                f"Canvas có {cw * ch / 1_000_000:.1f} MP, có thể tốn nhiều RAM. Tiếp tục?",
            )
            if ans != QMessageBox.StandardButton.Yes:
                raise ValueError("Đã hủy.")
        destination = self.ed_out_dir.text().strip()
        if not destination:
            raise ValueError("Hãy chọn thư mục Lưu vào cho tờ in.")
        out = Path(destination)
        out.mkdir(parents=True, exist_ok=True)
        return s, g, cw, ch, out

    def export_template(self):
        try:
            s, g, cw, ch, out = self.prepare_job()
            path = unique_output_path(out / out_name("luoi_phoi_mau", 1, 1, s.fmt))
            save_sheet(render_template(g, cw, ch, self.sheet_rotations.get(self.pv_idx, 0)), path, s.fmt, s.dpi, s.quality)
            self._emit_status(f"Đã xuất lưới mẫu: {path}")
        except Exception as e:
            self._emit_status(f"Lỗi: {e}")

    def start_export(self, print_after: bool = False):
        if self.working:
            return
        try:
            s, g, cw, ch, out = self.prepare_job()
            if not self.images and self.extra_blank_sheets <= 0:
                raise ValueError("Chưa nạp ảnh. Chọn Mở ảnh hoặc Mở thư mục.")
            sheets = self._build_all_sheets(g, s)
            base = re.sub(r'[\\/:*?"<>|]+', "_", self.ed_base.text().strip() or "to_in")
        except Exception as e:
            self._emit_status(f"Lỗi: {e}")
            return

        self.prog_bar.show()
        self.working = True
        self._update_preview_tools()
        self.last_saved = []
        self._print_after = print_after
        self.cancel_event.clear()
        self.btn_export.setEnabled(False)
        self.btn_export_print.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self.btn_cancel.show()
        self.prog_bar.setRange(0, len(sheets))
        self.prog_bar.setValue(0)
        rot_snapshot = dict(self.slot_rotations)
        for sh_i, deg in self.sheet_rotations.items():
            rot_snapshot[("layout", sh_i)] = deg

        threading.Thread(
            target=self._worker,
            args=(s, g, cw, ch, out, sheets, base, rot_snapshot),
            daemon=True,
        ).start()

    def _worker(self, s: Settings, g: Grid, cw: int, ch: int, out: Path, sheets: list, base: str, rot_map: dict):
        saved = []
        try:
            cache = {}
            for n, paths in enumerate(sheets, 1):
                if self.cancel_event.is_set():
                    self._sig.finished.emit(saved, True, "")
                    return
                self._sig.progress.emit(n - 1, f"Đang dựng tờ {n}/{len(sheets)}...")
                sheet_idx = n - 1
                sheet = render_sheet(
                    paths, g, cw, ch, s.bg, s.fit, cache,
                    rot_fn=lambda slot_i, _p, si=sheet_idx: rot_map.get((si, slot_i), 0),
                    auto_rotate=s.auto_rotate,
                    layout_rot_deg=rot_map.get(("layout", sheet_idx), 0),
                )
                path = unique_output_path(out / out_name(base, n, len(sheets), s.fmt))
                save_sheet(sheet, path, s.fmt, s.dpi, s.quality)
                saved.append(path)
                del sheet
            self._sig.finished.emit(saved, False, "")
        except Exception as exc:
            self._sig.finished.emit(saved, False, str(exc))

    def on_worker_progress(self, val: int, msg: str):
        self.prog_bar.setValue(val)
        self._emit_status(msg)

    def on_worker_finished(self, saved: list, cancelled: bool, err: str):
        self.working = False
        self._update_preview_tools()
        self.prog_bar.hide()
        self.btn_export.setEnabled(True)
        self.btn_export_print.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.hide()
        self.last_saved = saved

        if err:
            self._print_after = False
            self._emit_status(f"Lỗi xuất: {err} (đã lưu {len(saved)} file).")
            return

        if not cancelled:
            self.prog_bar.setValue(self.prog_bar.maximum())
        tail = f" Thư mục: {saved[0].parent}" if saved else ""
        self._emit_status(("Đã hủy. " if cancelled else "Xong. ") + f"{len(saved)} file." + tail)

        if self._print_after and saved and not cancelled:
            self._print_after = False
            self.print_paths(saved)

    def print_last(self):
        if not self.last_saved:
            self._emit_status("Chưa có tờ nào vừa xuất. Nhấn F2 để xuất phôi trước.")
            return
        self.print_paths(self.last_saved)

    def print_paths(self, paths):
        try:
            copies = int(num(self.ed_copies.text()))
            if not 1 <= copies <= 999:
                raise ValueError("Số bản in phải nằm trong khoảng 1–999.")
            if self.cb_print_mode.currentText() == PR_EXACT:
                printer = self.cb_printer.currentText().strip() or default_printer()
                if not printer:
                    raise RuntimeError("Không tìm thấy máy in.")
                dpi = max(1, int(num(self._get_val("dpi"))))
                for p in paths:
                    print_exact(p, printer, copies, dpi)
                self._emit_status(f"Đã gửi {len(paths)} tờ x {copies} bản tới '{printer}'.")
            else:
                for p in paths:
                    for _ in range(copies):
                        print_dialog(p)
                self._emit_status(f"Đã mở lệnh in Windows cho {len(paths)} file.")
        except Exception as e:
            self._emit_status(f"Lỗi in: {e}")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._redraw_timer.start()

    def _restore_grid_session(self):
        sess = load_session()
        if sess.get("grid_out_dir"):
            self.ed_out_dir.setText(str(sess["grid_out_dir"]))
        if sess.get("grid_base"):
            self.ed_base.setText(str(sess["grid_base"]))
        if sess.get("grid_print_mode") in (PR_DIALOG, PR_EXACT):
            self.cb_print_mode.setCurrentText(sess["grid_print_mode"])
        if sess.get("grid_printer"):
            self.cb_printer.setCurrentText(str(sess["grid_printer"]))
        if sess.get("grid_copies"):
            self.ed_copies.setText(str(sess["grid_copies"]))

    def save_grid_session(self):
        save_session({
            "grid_out_dir": self.ed_out_dir.text().strip(),
            "grid_base": self.ed_base.text().strip(),
            "grid_print_mode": self.cb_print_mode.currentText(),
            "grid_printer": self.cb_printer.currentText().strip(),
            "grid_copies": self.ed_copies.text().strip(),
        })
