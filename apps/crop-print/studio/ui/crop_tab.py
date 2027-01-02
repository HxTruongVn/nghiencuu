from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from dataclasses import dataclass
from dataclasses import field
import logging
from pathlib import Path
import sqlite3
from typing import Optional

import cv2
import numpy as np
from PySide6.QtCore import QObject
from PySide6.QtCore import Qt
from PySide6.QtCore import QTimer
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QProgressBar
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QCheckBox
from PySide6.QtWidgets import QComboBox
from PySide6.QtWidgets import QFileDialog
from PySide6.QtWidgets import QGridLayout
from studio.ui.design import advanced_panel, section
from studio.ui.units import convert, read_length, write_length
from studio.ui.shortcut_mode import bind_local
from studio.ui.icon_set import set_icon
from PySide6.QtWidgets import QGroupBox
from PySide6.QtWidgets import QHBoxLayout
from PySide6.QtWidgets import QLabel
from PySide6.QtWidgets import QLineEdit
from PySide6.QtWidgets import QMainWindow
from PySide6.QtWidgets import QMessageBox
from PySide6.QtWidgets import QPushButton
from PySide6.QtWidgets import QScrollArea
from PySide6.QtWidgets import QSizePolicy
from PySide6.QtWidgets import QSlider
from PySide6.QtWidgets import QSplitter
from PySide6.QtWidgets import QTableWidget
from PySide6.QtWidgets import QTableWidgetItem
from PySide6.QtWidgets import QVBoxLayout
from PySide6.QtWidgets import QWidget
from PySide6.QtWidgets import QHeaderView
from PySide6.QtWidgets import QAbstractItemView
from studio.data.crop_history import remember_crop, split_reopened_crops
from studio.imaging.readers import SourcePage, pages
from studio.config import CROP_FILTER, DATASET_DIR, SUPPORTED_EXTENSIONS, TEMPLATE_DIMENSIONS_MM
from studio.data.storage import load_session, save_session
from studio.data.training import log_training_sample
from studio.detect.geometry import _expected_aspect, default_quad, quad_issues
from studio.detect import models
from studio.detect.documents import document_group
from studio.detect.geometry import order_points, quad_iou
from studio.detect.types import DocumentScanError
from studio.detect.pipeline import _detect_job, can_auto_save
from studio.imaging.files import crop_and_warp, expand_quad, full_quad, read_rotated, unique_output_path, write_image
from studio.layout.settings import natural_key, to_px
from studio.ui.canvas import CropCanvasWidget
from studio.ui.frames import FrameTools, choices
from studio.ui.widgets import NumberSpin, bgr_to_qpixmap


# ==========================================================================
# TAB 1: DUYỆT & CẮT ẢNH (PySide6)
# ==========================================================================
STATE_TEXT = {
    "new": "chưa xem",
    "review": "⚠ cần duyệt",
    "done": "✓ đã cắt",
    "auto": "✓ tự động",
    "skip": "bỏ qua",
    "error": "lỗi",
}

@dataclass
class CropItem:
    path: Path
    state: str = "new"
    quad: Optional[np.ndarray] = None
    cands: Optional[list] = None
    notes: list = field(default_factory=list)
    sel: int = -1
    touched: bool = False
    detecting: bool = False
    out: Optional[Path] = None
    rot: int = 0
    document: int = 0
    group_id: str = ""
    group_size: int = 0
    frames: Optional[list] = None
    page: int = 0
    page_count: int = 1
    source_error: str = ""

    @property
    def source(self):
        return SourcePage(self.path, self.page, self.page_count)

    @property
    def display_name(self):
        return self.source.label + self.path.name


class _CropSignals(QObject):
    region = Signal(object)
    detected = Signal(int, int, int, str, str, object)


class CropTabWidget(FrameTools, QWidget):
    def __init__(self, initial_path: Optional[str] = None, on_saved=None, on_send_to_grid=None, parent=None,
                 on_reopen_crops=None):
        super().__init__(parent)
        self.on_send_to_grid = on_send_to_grid
        self.on_saved = on_saved
        self.on_reopen_crops = on_reopen_crops

        self.items: list[CropItem] = []
        self.idx = -1
        self.sid = 0
        self._config_generation = 0
        self.cur_img: Optional[np.ndarray] = None
        self.last_quad: Optional[np.ndarray] = None
        self.last_shape = None
        self.auto_running = False
        self._table_sync = False
        self._closed = False

        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(90)
        self._preview_timer.timeout.connect(self.update_preview)

        self._sig = _CropSignals()
        self._sig.detected.connect(self.on_detected)

        self.pool = ThreadPoolExecutor(max_workers=1)
        self._build_ui()
        self._restore_session()
        self._setup_shortcuts()
        # Các tùy chọn đầu ra thay đổi trong khi chạy thì dừng batch.
        for edit in (self.ed_out, self.ed_margin, self.ed_tw, self.ed_th, self.ed_thr):
            edit.textChanged.connect(lambda _value: self.stop_auto())
        self.cb_dpi.currentTextChanged.connect(lambda _value: self.stop_auto())
        for slider in (self.sl_bright, self.sl_contrast):
            slider.valueChanged.connect(lambda _value: self.stop_auto())
        self.chk_auto_adj.toggled.connect(lambda _value: self.stop_auto())
        self.refresh_model_state()

        if initial_path:
            QTimer.singleShot(180, lambda: self.load_path(initial_path))

    @property
    def cur(self) -> Optional[CropItem]:
        return self.items[self.idx] if 0 <= self.idx < len(self.items) else None

    def _build_ui(self):
        """Three-pane crop workspace: queue | image workspace | output/settings."""
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(8, 8, 8, 8)
        root_layout.setSpacing(8)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        root_layout.addWidget(splitter, 1)

        # LEFT: source queue and progress
        left = QWidget()
        left.setMinimumWidth(220)
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(4, 4, 6, 4)
        left_lay.setSpacing(7)
        title = QLabel("Danh sách ảnh")
        title.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        title.setObjectName("heading")
        left_lay.addWidget(title)
        self.lbl_progress = QLabel("Đã cắt 0/0 · cần duyệt 0 · bỏ qua 0 · lỗi 0")
        self.lbl_progress.setWordWrap(True)
        self.lbl_progress.setObjectName("tag")
        left_lay.addWidget(self.lbl_progress)
        self.batch_progress = QProgressBar()
        self.batch_progress.setTextVisible(False)
        self.batch_progress.setFixedHeight(5)
        left_lay.addWidget(self.batch_progress)
        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel("Hiển thị"))
        self.cb_filter = QComboBox()
        self.cb_filter.addItems(["Tất cả", "Cần duyệt", "Đã cắt", "Chưa xem", "Lỗi"])
        self.cb_filter.currentIndexChanged.connect(self.rebuild_table)
        filter_row.addWidget(self.cb_filter, 1)
        left_lay.addLayout(filter_row)
        self.table = QTableWidget(0, 3)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setHorizontalHeaderLabels(["#", "Tên ảnh", "Trạng thái"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self.on_table_select)
        left_lay.addWidget(self.table, 1)
        self.sources = left
        self.splitter = splitter
        left.setObjectName("sources")
        splitter.addWidget(left)

        # CENTER: canvas and direct manipulation tools
        center = QWidget()
        center_lay = QVBoxLayout(center)
        center_lay.setContentsMargins(4, 2, 4, 2)
        center_lay.setSpacing(6)
        workspace = QHBoxLayout()
        toolbar = QVBoxLayout()
        btn_z_out = QPushButton("−")
        self.lbl_zoom = QLabel("100%")
        self.lbl_zoom.setMinimumWidth(52)
        self.lbl_zoom.setAlignment(Qt.AlignmentFlag.AlignCenter)
        btn_z_in = QPushButton("+")
        btn_fit = QPushButton("Vừa khung (G)")
        btn_rot_l = QPushButton("Xoay −90° (X)")
        btn_rot_l.clicked.connect(lambda: self.rotate_image(-90))
        btn_rot_r = QPushButton("Xoay +90° (C)")
        btn_rot_r.clicked.connect(lambda: self.rotate_image(90))
        for w in (btn_z_out, self.lbl_zoom, btn_z_in, btn_fit, btn_rot_l, btn_rot_r):
            toolbar.addWidget(w, alignment=Qt.AlignmentFlag.AlignHCenter)
        btn_fit.setText("Vừa")
        btn_rot_l.setText("↶")
        btn_rot_r.setText("↷")
        for button, icon, caption, ref, key in (
            (btn_z_out, "zoom-out", "Thu nhỏ", "Thu nhỏ", "-"),
            (btn_z_in, "zoom-in", "Phóng to", "Phóng to", "+"),
            (btn_fit, "maximize", "Vừa khung nhìn", "Vừa khung nhìn", "G"),
            (btn_rot_l, "rotate-ccw", "Xoay ảnh trái 90°", "Xoay trái 90°", "X"),
            (btn_rot_r, "rotate-cw", "Xoay ảnh phải 90°", "Xoay phải 90°", "C"),
        ):
            set_icon(button, icon, caption, refs=ref, fallback_keys=(key,), only=True)
            button.setFixedSize(44, 36)
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.canvas = CropCanvasWidget()
        self.setup_frames(toolbar)
        toolbar.addStretch(1)
        workspace.addLayout(toolbar)
        center_lay.addLayout(workspace, 1)
        self.canvas.set_touched_callback(self._mark_touched)
        self.canvas.quadChanged.connect(self._on_canvas_changed)
        self.canvas.statusRequested.connect(self._emit_status)
        workspace.addWidget(self.canvas, 1)
        btn_z_out.clicked.connect(lambda: self.canvas.zoom_center(0.8))
        btn_z_in.clicked.connect(lambda: self.canvas.zoom_center(1.25))
        btn_fit.clicked.connect(self.canvas.refit)
        hint = QLabel("V vẽ khung  ·  B tìm trong vùng  ·  Tab đổi khung  ·  Delete loại khung  ·  Z hoàn tác")
        hint.setWordWrap(True)
        hint.setStyleSheet("font-size: 11px;")
        center_lay.addWidget(hint)
        self.lbl_info = QLabel("")
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)


        splitter.addWidget(center)

        # RIGHT: output settings, recognition, preview, advanced controls and actions.
        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setMinimumWidth(300)
        right_scroll.setMaximumWidth(430)
        right = QWidget()
        right.setObjectName("settings")
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(6, 4, 8, 4)
        right_lay.setSpacing(7)
        grp_main = QGroupBox("ĐẦU RA && NHẬN DIỆN")
        g1 = QGridLayout(grp_main)
        g1.setContentsMargins(9, 12, 9, 9)
        g1.setVerticalSpacing(7)
        self.ed_out = QLineEdit()
        self.ed_out.setPlaceholderText("Thư mục lưu ảnh đã cắt")
        self.cb_tmpl = QComboBox()
        self.cb_tmpl.addItems([*TEMPLATE_DIMENSIONS_MM.keys(), "Original ratio"])
        self.cb_tmpl.setCurrentText("Original ratio")
        self.cb_tmpl.currentIndexChanged.connect(self.on_options_changed)
        g1.addWidget(QLabel("Khổ sau cắt"), 1, 0)
        g1.addWidget(self.cb_tmpl, 1, 1, 1, 2)
        self.cb_dpi = QComboBox()
        self.cb_dpi.addItems(["150", "200", "300", "600"])
        self.cb_dpi.setCurrentText("300")
        self.cb_dpi.setEditable(True)
        self.cb_dpi.currentTextChanged.connect(lambda _t: self._preview_timer.start())
        self.cb_model = QComboBox()
        self.cb_model.addItem("Tự động", "auto")
        self.cb_model.addItem("Thủ công", "manual")
        self.cb_model.addItem("OpenCV · không cần AI", "opencv")
        self.cb_model.addItem("Tổng hợp · bỏ phiếu", "ensemble")
        self.cb_model.addItem("Bỏ phiếu · học khi lưu", "adaptive")
        self.cb_model.addItem("Tài liệu · tìm vùng và góc", "document")
        self.cb_model.insertSeparator(6)
        self.cb_model.addItem("＋ Thêm mô hình…", "manage")
        self._mode_index = 0
        self.cb_model.setCurrentIndex(0)
        self.cb_model.currentIndexChanged.connect(self.change_mode)
        g1.addWidget(QLabel("Nhận diện"), 3, 0)
        g1.addWidget(self.cb_model, 3, 1, 1, 2)
        self.document_status = QLabel()
        self.document_status.setWordWrap(True)
        g1.addWidget(self.document_status, 4, 0, 1, 3)
        self.deep_button = QPushButton("Tìm sâu")
        set_icon(self.deep_button, "scan-search", "Tìm sâu / trở lại kết quả ban đầu",
                 refs="Tìm sâu / kết quả ban đầu", fallback_keys=("Y",),
                 description="Kiểm tra mép trang hoặc tìm khung theo khổ đã chọn.")
        self.deep_button.clicked.connect(self.deep_or_restore)
        self.deep_button.setEnabled(False)
        g1.addWidget(self.deep_button, 5, 0, 1, 3)
        self.chk_full = QCheckBox("Ảnh đã cắt sẵn · chỉ đổi kích thước")
        self.chk_full.toggled.connect(lambda _on: self.on_options_changed())
        g1.addWidget(self.chk_full, 6, 0, 1, 3)
        self.chk_edges = QCheckBox("Hiển thị phân tích đường biên")
        self.chk_edges.setChecked(False)
        self.canvas.show_edges = False
        self.chk_edges.setToolTip("Xanh lá: cạnh theo ảnh · Lam: theo mask · Đỏ: sát mép · Tím: nhiễu · Vàng: giao điểm")
        self.chk_edges.toggled.connect(self.toggle_edges)
        self.split_documents = QPushButton()
        self.split_documents.setObjectName("run")
        set_icon(self.split_documents, "scan", "Tách tài liệu để duyệt", refs="Tách tài liệu để duyệt",
                 fallback_keys=("N",), description="Mỗi tài liệu thành một dòng; chưa ghi tệp.", primary=True)
        self.split_documents.hide()
        self.split_documents.clicked.connect(self.split_current)
        right_lay.addWidget(self.split_documents)
        section(right_lay, "crop", "Quy cách và nhận diện", grp_main)

        grp_adv = QWidget()
        recognition = QWidget()
        detect = QGridLayout(recognition)
        adjust = QWidget()
        tone = QGridLayout(adjust)
        g2 = QGridLayout(grp_adv)
        g2.setContentsMargins(9, 12, 9, 9)
        g2.setVerticalSpacing(6)
        g2.addWidget(QLabel("DPI"), 0, 0)
        g2.addWidget(self.cb_dpi, 0, 1, 1, 2)
        self.ed_margin = QLineEdit("0")
        lbl_margin = QLabel("Lân cận (%)")
        g2.addWidget(lbl_margin, 1, 0)
        g2.addWidget(self.ed_margin, 1, 1, 1, 2)
        self.unit = "cm"
        self.ed_tw = QLineEdit()
        self.ed_tw.setPlaceholderText("Rộng cm")
        self.ed_th = QLineEdit()
        self.ed_th.setPlaceholderText("Cao cm")
        self.lbl_custom_size = QLabel("Kích thước ép buộc (cm)")
        g2.addWidget(self.lbl_custom_size, 2, 0, 1, 3)
        g2.addWidget(self.ed_tw, 3, 0)
        g2.addWidget(self.ed_th, 3, 1, 1, 2)
        self.ed_thr = QLineEdit("0.90")
        lbl_threshold = QLabel("Ngưỡng tự lưu (0–1)")
        detect.addWidget(lbl_threshold, 3, 0, 1, 2)
        detect.addWidget(self.ed_thr, 3, 2)
        self.lbl_bright = QLabel("Độ sáng: 0")
        self.sl_bright = QSlider(Qt.Orientation.Horizontal)
        self.sl_bright.setRange(-100, 100)
        self.sl_bright.setValue(0)
        self.sl_bright.valueChanged.connect(self.on_adjust_changed)
        tone.addWidget(self.lbl_bright, 4, 0, 1, 3)
        tone.addWidget(self.sl_bright, 5, 0, 1, 3)
        self.lbl_contrast = QLabel("Tương phản: 0")
        self.sl_contrast = QSlider(Qt.Orientation.Horizontal)
        self.sl_contrast.setRange(-100, 100)
        self.sl_contrast.setValue(0)
        self.sl_contrast.valueChanged.connect(self.on_adjust_changed)
        tone.addWidget(self.lbl_contrast, 6, 0, 1, 3)
        tone.addWidget(self.sl_contrast, 7, 0, 1, 3)
        self.chk_auto_adj = QCheckBox("Tự cân sáng")
        self.chk_auto_adj.toggled.connect(self.on_adjust_changed)
        btn_reset_adj = QPushButton("Đặt lại")
        set_icon(btn_reset_adj, "refresh-ccw", "Đặt lại độ sáng và tương phản", size=16)
        btn_reset_adj.clicked.connect(self.reset_adjust)
        tone.addWidget(self.chk_auto_adj, 8, 0, 1, 2)
        tone.addWidget(btn_reset_adj, 8, 2)
        self.ed_margin.textChanged.connect(lambda _t: self._preview_timer.start())
        self.ed_tw.textChanged.connect(lambda _t: self._preview_timer.start())
        self.ed_th.textChanged.connect(lambda _t: self._preview_timer.start())
        self.ed_thr.textChanged.connect(lambda _t: self._preview_timer.start())
        self.chk_log = QCheckBox("Ghi dữ liệu huấn luyện")
        self.chk_log.setToolTip(f"Lưu ảnh thu nhỏ và 4 góc đã xác nhận vào {DATASET_DIR}")
        detect.addWidget(self.chk_edges, 9, 0, 1, 3)
        detect.addWidget(self.chk_log, 10, 0, 1, 3)
        for field in (self.ed_tw, self.ed_th):
            field.editingFinished.connect(self.on_options_changed)
        self.chk_isnet = QCheckBox("Chỉ thử IS-Net · cần duyệt")
        self.chk_isnet.setToolTip("Dùng riêng IS-Net cho ảnh chưa lưu. Bỏ chọn để trở về tự động.")
        self.chk_isnet.toggled.connect(self.on_options_changed)
        detect.addWidget(self.chk_isnet, 11, 0, 1, 3)
        self.depth_mode = QComboBox()
        self.depth_mode.addItem("Chỉ khi khung yếu", "weak")
        self.depth_mode.addItem("Luôn kiểm tra", "always")
        self.depth_mode.addItem("Tắt · dùng kết quả gốc", "off")
        self.depth_mode.currentIndexChanged.connect(self.on_options_changed)
        detect.addWidget(QLabel("Tìm sâu"), 12, 0)
        detect.addWidget(self.depth_mode, 12, 1, 1, 2)
        self.reset_votes = QPushButton("Đặt lại trọng số đã học")
        set_icon(self.reset_votes, "refresh-ccw", "Đặt lại trọng số đã học", description="Có hộp xác nhận trước khi xóa dữ liệu trọng số.")
        self.reset_votes.clicked.connect(self.clear_votes)
        detect.addWidget(self.reset_votes, 13, 0, 1, 3)
        NumberSpin(self.cb_dpi, 50, 10, 2400)
        NumberSpin(self.ed_margin, 1, 0, 50)
        for field in (self.ed_tw, self.ed_th):
            NumberSpin(field, lambda: 0.1 if self.unit == "cm" else 1, 0)
        NumberSpin(self.ed_thr, 0.01, 0.5, 1.0)
        g2.setRowStretch(4, 1)
        tone.setRowStretch(9, 1)
        self.advanced = advanced_panel(self, right_scroll, right_lay, "advanced", [
            ("Kích thước", grp_adv), ("Nhận diện", recognition), ("Ánh sáng", adjust),
        ])
        self.advanced_summary = QLabel()
        self.advanced_summary.setWordWrap(True)
        right_lay.addWidget(self.advanced_summary)

        def summarize(*_):
            values = [f"{self.cb_dpi.currentText()} DPI"]
            if self.ed_tw.text() or self.ed_th.text():
                values.append(f"{self.ed_tw.text() or '?'} × {self.ed_th.text() or '?'} {self.unit}")
            if self.chk_log.isChecked():
                values.append("Đang ghi dữ liệu huấn luyện")
            if self.chk_isnet.isChecked():
                values.append("Chỉ thử IS-Net")
            self.advanced_summary.setText(" · ".join(values))

        for signal in (self.cb_dpi.currentTextChanged, self.ed_tw.textChanged, self.ed_th.textChanged,
                       self.chk_log.toggled, self.chk_isnet.toggled):
            signal.connect(summarize)
        self.summarize_options = summarize
        summarize()
        detail = QGroupBox()
        QVBoxLayout(detail).addWidget(self.lbl_info)
        self.details = section(right_lay, "analysis", "Phân tích khung", detail, False)

        preview_group = QGroupBox("Xem trước kết quả")
        pv_lay = QVBoxLayout(preview_group)
        self.lbl_res_preview = QLabel("Chưa có khung cắt")
        self.lbl_res_preview.setMinimumHeight(150)
        self.lbl_res_preview.setMaximumHeight(220)
        self.lbl_res_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_res_preview.setStyleSheet("background-color: #202936; color: #bac8d7; border-radius: 5px;")
        pv_lay.addWidget(self.lbl_res_preview)
        section(right_lay, "result", "Kết quả sau khi cắt", preview_group)

        self.btn_crop_save = QPushButton("Cắt && lưu   F2")
        set_icon(self.btn_crop_save, "save", "Cắt và lưu", refs=("Cắt và lưu", "Xuất phôi ra tệp"),
                 fallback_keys=("F2", "Ctrl+R", "Ctrl+S", "Return"),
                 description="Enter trên vùng ảnh. Xuất tệp, không in.", primary=True, tab=0)
        self.btn_crop_save.clicked.connect(self.crop_save)
        nav = QHBoxLayout()
        btn_prev = QPushButton("◀ Trước")
        set_icon(btn_prev, "arrow-left", "Ảnh trước", refs="Ảnh trước", fallback_keys=("A",), only=True)
        btn_prev.clicked.connect(lambda: self.goto(self.idx - 1))
        btn_skip = QPushButton("Bỏ qua")
        set_icon(btn_skip, "skip-forward", "Bỏ qua ảnh này", refs="Bỏ qua ảnh hiện tại", fallback_keys=("W",), description="Đánh dấu bỏ qua; không xóa ảnh.")
        btn_skip.clicked.connect(self.skip)
        btn_next = QPushButton("Sau ▶")
        set_icon(btn_next, "arrow-right", "Ảnh sau", refs="Ảnh sau", fallback_keys=("D",), only=True)
        btn_next.clicked.connect(lambda: self.goto(self.idx + 1))
        for w in (btn_prev, btn_skip, btn_next): nav.addWidget(w)
        left_lay.addLayout(nav)
        edits = QHBoxLayout()
        btn_reuse = QPushButton("Khung trước")
        set_icon(btn_reuse, "refresh-ccw", "Dùng lại khung của ảnh vừa cắt", refs="Dùng lại khung trước", fallback_keys=("Q",))
        btn_reuse.clicked.connect(self.reuse_last)
        btn_def = QPushButton("Mặc định")
        set_icon(btn_def, "scan", "Khôi phục khung mặc định", refs="Khung mặc định", fallback_keys=("E",))
        btn_def.clicked.connect(self.reset_default)
        btn_undo = QPushButton("Hoàn tác")
        set_icon(btn_undo, "undo-2", "Hoàn tác chỉnh khung", refs="Hoàn tác chỉnh khung", fallback_keys=("Z", "Ctrl+Z"))
        btn_undo.clicked.connect(self.undo)
        for w in (btn_reuse, btn_def, btn_undo): edits.addWidget(w)
        center_lay.insertLayout(1, edits)
        btn_full = QPushButton("Lấy cả ảnh")
        set_icon(btn_full, "maximize", "Lấy cả ảnh", refs="Lấy cả ảnh", fallback_keys=("R",))
        btn_full.clicked.connect(self.use_full_image)
        edits.insertWidget(0, btn_full)
        auto_row = QHBoxLayout()
        self.btn_auto = QPushButton("Tự động xử lý loạt…")
        set_icon(self.btn_auto, "play", "Tự động xử lý loạt", refs="Chạy tự động hàng loạt", fallback_keys=("Ctrl+B",))
        self.btn_auto.clicked.connect(self.start_auto)
        self.btn_stop_auto = QPushButton("Dừng")
        set_icon(self.btn_stop_auto, "square", "Dừng xử lý loạt", refs="Dừng tự động", fallback_keys=("Esc",))
        self.btn_stop_auto.setEnabled(False)
        self.btn_stop_auto.clicked.connect(self.stop_auto)
        auto_row.addWidget(self.btn_auto, 1)
        auto_row.addWidget(self.btn_stop_auto)
        left_lay.addLayout(auto_row)
        btn_jump = QPushButton("Tới ảnh cần duyệt")
        set_icon(btn_jump, "search", "Tới ảnh cần duyệt", refs="Tới ảnh cần duyệt", fallback_keys=("F",))
        btn_jump.clicked.connect(self.jump_review)
        left_lay.addWidget(btn_jump)
        if self.on_send_to_grid:
            send = QPushButton("Sang Xếp phôi →")
            send.clicked.connect(self.on_send_to_grid)
            right_lay.addWidget(send)
        right_lay.addStretch(1)
        right_scroll.setWidget(right)
        splitter.addWidget(right_scroll)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes([285, 820, 365])


    def _restore_session(self):
        sess = load_session()
        if sess.get("crop_out_dir"):
            self.ed_out.setText(str(sess["crop_out_dir"]))
        self.depth_mode.setCurrentIndex(max(0, self.depth_mode.findData(sess.get("crop_depth","weak"))))
        mode = sess.get("crop_mode", "auto")
        if mode not in ("auto", "manual", "opencv", "ensemble", "adaptive", "document"):
            mode = "auto"
        if mode == "auto" and not (models.active() or models.document_models()):
            mode = "opencv"
        self.cb_model.setCurrentIndex(self.cb_model.findData(mode))
        if sess.get("crop_template_masklab"):
            self.cb_tmpl.setCurrentText(str(sess["crop_template_masklab"]))
        if sess.get("crop_dpi"):
            self.cb_dpi.setCurrentText(str(sess["crop_dpi"]))
        if "crop_margin" in sess:
            self.ed_margin.setText(str(sess["crop_margin"]))
        if "crop_thr" in sess:
            self.ed_thr.setText(str(sess["crop_thr"]))
        if "crop_log_opt_in" in sess:
            self.chk_log.setChecked(bool(sess["crop_log_opt_in"]))

    def save_crop_session(self):
        save_session({
            "crop_out_dir": self.ed_out.text().strip(),
            "crop_mode": self._model_key(),
            "crop_depth": self.depth_mode.currentData(),
            "crop_template_masklab": self.cb_tmpl.currentText(),
            "crop_dpi": self.cb_dpi.currentText().strip(),
            "crop_margin": self.ed_margin.text().strip(),
            "crop_thr": self.ed_thr.text().strip(),
            "crop_log_opt_in": self.chk_log.isChecked(),
        })

    def _setup_shortcuts(self):
        # Geometry/navigation belongs to the canvas, not the whole tab. This
        # leaves Tab, Space and arrows free for native form/list interactions.
        for seq, label, fn in (
            ("Space", "Cắt và lưu", lambda: self.btn_crop_save.click()),
            ("Return", "Cắt và lưu", lambda: self.btn_crop_save.click()),
            ("Enter", "Cắt và lưu", lambda: self.btn_crop_save.click()),
            ("Tab", "Khung tiếp theo", lambda: self.cycle_candidate(1)),
        ):
            bind_local(self.canvas, seq, label, fn)
        for key, dx, dy in (("Left", -1, 0), ("Right", 1, 0),
                            ("Up", 0, -1), ("Down", 0, 1)):
            bind_local(self.canvas, key, "Nhích góc " + key,
                       lambda x=dx, y=dy: self.canvas.nudge(x, y), repeat=True)
            bind_local(self.canvas, "Shift+" + key, "Nhích góc 10 bước " + key,
                       lambda x=dx, y=dy: self.canvas.nudge(10*x, 10*y), repeat=True)
        for digit in "123456":
            bind_local(self.canvas, digit, "Chọn khung " + digit,
                       lambda d=int(digit): self.pick_candidate(d - 1))

    def _emit_status(self, msg: str):
        win = self.window()
        if isinstance(win, QMainWindow):
            win.statusBar().showMessage(msg)

    def _mark_touched(self):
        if self.cur is not None:
            self.cur.touched = True
            self.record_adjustment()

    def _on_canvas_changed(self):
        self.lbl_zoom.setText(f"{self.canvas.scale * 100:.0f}%")
        self.update_info()
        self._preview_timer.start()

    def load_path(self, path_str: str, *, reset_output=False):
        p = Path(path_str)
        if p.is_dir():
            files = sorted(
                (f for f in p.iterdir() if f.is_file() and f.suffix.lower() in SUPPORTED_EXTENSIONS),
                key=lambda f: natural_key(f.name),
            )
            base = p
        elif p.is_file():
            files, base = [p], p.parent
        else:
            self._emit_status(f"Không tìm thấy: {p}")
            return
        self.set_items(files, base, reset_output=reset_output)

    def set_items(self, files, base: Path, *, reset_output=False, force_crop=False):
        if not files:
            QMessageBox.warning(self, "Không có ảnh", "Không tìm thấy ảnh hỗ trợ.")
            return
        reopened = []
        if self.on_reopen_crops is not None and not force_crop:
            reopened, files = split_reopened_crops(files)
            if not files:
                self.on_reopen_crops(reopened, 0)
                return
        if reset_output:
            base = Path(files[0]).parent
            self.ed_out.clear()
        self.sid += 1
        self.auto_running = False
        self.refresh_model_state()
        self.btn_stop_auto.setEnabled(False)
        self.items = []
        for f in files:
            try:
                sources = pages(f)
            except Exception as exc:
                self.items.append(CropItem(Path(f), state="error", source_error=str(exc), cands=[]))
                continue
            self.items.extend(CropItem(s.path, page=s.index, page_count=s.count) for s in sources)
        self.idx = -1
        if not self.ed_out.text().strip():
            self.ed_out.setText(str(base / "cropped"))
        self.rebuild_table()
        self.refresh_progress()
        self._emit_status(f"Đã nạp {len(self.items)} ảnh. Lưu kết quả tại: {self.ed_out.text()}")
        self.goto(0)
        if reopened:
            self.on_reopen_crops(reopened, len(files))

    def open_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Chọn thư mục ảnh")
        if d:
            self.load_path(d, reset_output=True)

    def open_files(self, *, force_crop=False):
        fs, _ = QFileDialog.getOpenFileNames(
            self, "Chọn ảnh hoặc tài liệu", "", CROP_FILTER
        )
        if fs:
            ordered = sorted((Path(f) for f in fs), key=lambda p: natural_key(p.name))
            self.set_items(ordered, ordered[0].parent, reset_output=True, force_crop=force_crop)

    def pick_out(self):
        d = QFileDialog.getExistingDirectory(self, "Thư mục lưu kết quả")
        if d:
            self.ed_out.setText(d)

    def _model_key(self) -> str:
        return str(self.cb_model.currentData() or "auto")

    def plan_unit(self, target):
        dpi = int(self.cb_dpi.currentText().strip() or "300")
        return [(field, convert(read_length(field), self.unit, target, dpi))
                for field in (self.ed_tw, self.ed_th) if field.text().strip()]

    def apply_unit(self, target, plan):
        self.unit = target
        self.lbl_custom_size.setText(f"Kích thước ép buộc ({target})")
        self.ed_tw.setPlaceholderText("Rộng " + target)
        self.ed_th.setPlaceholderText("Cao " + target)
        for field, value in plan:
            blocked = field.blockSignals(True)
            write_length(field, value, target)
            field.blockSignals(blocked)
        self.summarize_options()
        self._preview_timer.start()

    def read_options(self):
        try:
            dpi = int(self.cb_dpi.currentText().strip() or "300")
        except ValueError as exc:
            raise DocumentScanError("DPI phải là số nguyên.") from exc
        if not 10 <= dpi <= 2400:
            raise DocumentScanError("DPI phải trong khoảng 10–2400.")
        try:
            margin = float(self.ed_margin.text().replace(",", ".").strip() or "0")
        except ValueError as exc:
            raise DocumentScanError("Vùng lân cận phải là số 0–50.") from exc
        if not 0 <= margin <= 50:
            raise DocumentScanError("Vùng lân cận phải trong khoảng 0–50%.")
        tw, th = self.ed_tw.text().strip(), self.ed_th.text().strip()
        if not tw and not th:
            return dpi, margin, None
        if not tw or not th:
            raise DocumentScanError("Kích thước ép buộc phải nhập đủ rộng và cao.")
        try:
            w, h = (to_px(read_length(field), self.unit, dpi) for field in (self.ed_tw, self.ed_th))
        except ValueError as exc:
            raise DocumentScanError(f"Kích thước phải là số, đơn vị {self.unit}.") from exc
        if w < 2 or h < 2:
            raise DocumentScanError("Kích thước quá nhỏ.")
        return dpi, margin, (w, h)

    def adjust_params(self):
        return int(self.sl_bright.value()), int(self.sl_contrast.value()), bool(self.chk_auto_adj.isChecked())

    def on_adjust_changed(self):
        b, c, _ = self.adjust_params()
        self.lbl_bright.setText(f"Độ sáng: {b:+d}" if b else "Độ sáng: 0")
        self.lbl_contrast.setText(f"Tương phản: {c:+d}" if c else "Tương phản: 0")
        self._preview_timer.start()

    def reset_adjust(self):
        self.sl_bright.setValue(0)
        self.sl_contrast.setValue(0)
        self.chk_auto_adj.setChecked(False)
        self.on_adjust_changed()

    def threshold(self) -> float:
        try:
            return min(1.0, max(0.5, float(self.ed_thr.text().replace(",", "."))))
        except ValueError:
            return 0.90

    def on_options_changed(self):
        if self.auto_running:
            self.stop_auto()
        self._config_generation += 1
        for i, it in enumerate(self.items):
            if it.document:
                continue
            if it.state=="review" and not it.touched:
                it.state = "new"
                self.refresh_row(i)
            if it.state in ("new", "review", "error", "skip"):
                it.cands = None
                it.frames = None
                it.sel = -1
                it.notes = []
                if not it.touched:
                    it.quad = None
        self.refresh_model_state()
        self.save_crop_session()
        if self.cur is not None:
            self.goto(self.idx)

    def toggle_edges(self):
        self.canvas.show_edges=self.chk_edges.isChecked()
        self.canvas.update()

    def manage_models(self):
        if self.auto_running or any(it.detecting for it in self.items):
            self._emit_status("Chờ nhận diện kết thúc trước khi quản lý mô hình.")
            return
        from studio.ui.model_manager import ModelManager
        before = bool(models.active())
        had_documents = bool(models.document_models())
        dialog = ModelManager(self)
        dialog.exec()
        if dialog.changed:
            target = self.cb_model.currentIndex()
            if models.document_models() and not had_documents and self._model_key() in ("auto", "opencv"):
                target = self.cb_model.findData("document")
            elif not (models.active() or models.document_models()) and self._model_key() == "auto":
                target = self.cb_model.findData("opencv")
            elif models.active() and not before and self._model_key() == "opencv":
                target = 0
            if target != self.cb_model.currentIndex():
                self.cb_model.setCurrentIndex(target)
            else:
                self.on_options_changed()
        dialog.deleteLater()

    def clear_votes(self):
        from studio.detect.feedback import reset
        if QMessageBox.question(self, "Đặt lại trọng số",
                "Xóa điểm đã học cho tất cả khổ giấy?",
                defaultButton=QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        try:
            reset()
        except (OSError, sqlite3.Error) as exc:
            QMessageBox.warning(self, "Không đặt lại được trọng số", str(exc))
            return
        self.on_options_changed()
        self._emit_status("Đã đặt lại trọng số bỏ phiếu.")

    def refresh_model_state(self):
        self.reset_votes.setVisible(self._model_key() == "adaptive")
        active = models.active()
        docs = models.document_models()
        self.cb_model.setToolTip(f"{len(docs)} mô hình tài liệu, {len(active)} mô hình tách nền · Cài đặt → Quản lý mô hình")
        use_docs = self._model_key() == "document" or (self._model_key() == "auto" and bool(docs))
        self.document_status.setVisible(use_docs and not self.chk_full.isChecked() and not self.chk_isnet.isChecked())
        missing = [name for key, name in (("boxes", "YOLO11"), ("corners", "DocAligner")) if key not in docs]
        if missing:
            self.document_status.setText("Cần duyệt · Bật " + " và ".join(missing) + " trong Quản lý mô hình.")
        else:
            self.document_status.setText("YOLO11 · DocAligner · Kiểm tra cạnh")
        if self._model_key() == "adaptive" and not self.chk_full.isChecked():
            self.document_status.setText("Học khi lưu từng ảnh · chỉ lưu điểm cục bộ")
            self.document_status.show()
        available = any(m.key=="isnet" for m in active)
        if (not available or self._model_key() != "auto") and self.chk_isnet.isChecked():
            self.chk_isnet.blockSignals(True)
            self.chk_isnet.setChecked(False)
            self.chk_isnet.blockSignals(False)
        if not (active or docs) and self._model_key()=="auto" and not self.chk_full.isChecked():
            self.cb_model.setCurrentIndex(self.cb_model.findData("opencv"))
            return
        self.chk_isnet.setEnabled(available and self._model_key()=="auto" and not self.chk_full.isChecked())
        batch = self._model_key() in ("auto", "document") and (
            self.chk_full.isChecked() or (not self.chk_isnet.isChecked() and (not use_docs or not missing)))
        self.btn_auto.setEnabled(batch and not self.auto_running)

    def change_mode(self, index):
        if self.cb_model.currentData()=="auto" and not (models.active() or models.document_models()) and not self.chk_full.isChecked():
            self.cb_model.setCurrentIndex(self.cb_model.findData("opencv"))
            self._emit_status("Đang dùng OpenCV. Mở Quản lý mô hình để bật AI.")
            return
        if self.cb_model.currentData() != "manage":
            self._mode_index = index
            self.on_options_changed()
            return
        self.cb_model.blockSignals(True)
        self.cb_model.setCurrentIndex(self._mode_index)
        self.cb_model.blockSignals(False)
        if self.auto_running or any(it.detecting for it in self.items):
            self._emit_status("Chờ nhận diện xong hoặc dừng xử lý loạt trước khi đổi mô hình.")
            return
        if models.extra or models.trial:
            models.detach()
            trial_index = self.cb_model.findData("trial")
            if trial_index >= 0:
                if self._model_key() == "trial":
                    self.cb_model.setCurrentIndex(self.cb_model.findData("opencv"))
                self.cb_model.removeItem(trial_index)
            if not models.active():self.cb_model.setCurrentIndex(self.cb_model.findData("opencv"))
            self.cb_model.setItemText(self.cb_model.findData("manage"), "＋ Thêm mô hình…")
        else:
            path, _ = QFileDialog.getOpenFileName(self, "Chọn hồ sơ HxVision hoặc U²-Net 320×320", "", "HxVision và ONNX (manifest.json *.onnx)")
            if not path:
                return
            if QMessageBox.question(self, "Thử mô hình", "Chỉ mở tệp từ nguồn bạn tin cậy. Chỉ dùng trong phiên này. Kiểm tra kết quả trước khi lưu. Tiếp tục?", defaultButton=QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            try:
                from studio.resources.manager import has_ai
                if not has_ai():
                    raise RuntimeError("Cài ONNX Runtime từ Quản lý mô hình trước.")
                if Path(path).suffix.lower() == ".json":
                    trial = models.attach_manifest(path)
                    self.cb_model.setItemText(self.cb_model.findData("manage"), "Gỡ gói thử · " + trial.key)
                    self.cb_model.addItem(f"Thử riêng · {trial.key} v{trial.version}", "trial")
                    self.cb_model.setCurrentIndex(self.cb_model.findData("trial"))
                    return
                models.attach(path)
            except Exception as exc:
                QMessageBox.warning(self, "Không nạp được mô hình", str(exc))
                return
            self.cb_model.setItemText(self.cb_model.findData("manage"), "Gỡ khỏi phiên · " + models.extra.path.name)
            if self._mode_index != 0:
                self.cb_model.setCurrentIndex(0)
                return
        self.on_options_changed()

    def deep_or_restore(self):
        it = self.cur
        if (not it or self.auto_running or it.detecting or it.document or it.out
                or self.chk_full.isChecked() or self.cur_img is None):
            return
        if it.touched:
            self._emit_status("Giữ khung đã chỉnh tay.")
            return
        if hasattr(it.notes, "previous"):
            it.frames = None
            it.cands, it.notes = it.notes.previous
            it.quad = None
            it.sel = -1
            it.touched = False
            it.state = "review"
            self.goto(self.idx)
            self.refresh_row(self.idx)
            return
        it.cands = None
        self.request_detect(self.idx, force=True)
        self.update_info()

    def request_detect(self, i: int, force=False):
        if not 0 <= i < len(self.items):
            return
        it = self.items[i]
        if it.source_error or it.cands is not None or it.detecting:
            return
        if self._model_key()=="manual" and not self.chk_full.isChecked():
            it.cands = []
            it.notes = ["Kéo góc hoặc cạnh để đặt khung."]
            return
        try:
            custom = self.read_options()[2]
        except (DocumentScanError, ValueError):
            custom = None
        it.detecting = True
        tmpl = self.cb_tmpl.currentText()
        model = self._model_key()
        sid = self.sid
        gen = self._config_generation

        detector = 'isnet' if model=='auto' and self.chk_isnet.isChecked() else model
        depth = "always" if force else self.depth_mode.currentData()
        fut = self.pool.submit(_detect_job, it.source, tmpl, detector, it.rot, self.chk_full.isChecked(),
                               custom, "off" if it.touched else depth)
        fut.deep_requested = force
        fut.rot = it.rot
        fut.add_done_callback(
            lambda f, idx=i, t=tmpl, m=model, s=sid, g=gen: self._sig.detected.emit(s, g, idx, t, m, f)
        )

    def on_detected(self, sid: int, generation: int, i: int, tmpl: str, model: str, fut):
        if sid != self.sid or i >= len(self.items):
            return
        it = self.items[i]
        it.detecting = False

        stale = (
            generation != self._config_generation
            or tmpl != self.cb_tmpl.currentText()
            or model != self._model_key()
            or fut.rot != it.rot
        )
        if stale:
            it.cands = None
            if i == self.idx or self.auto_running:
                self.request_detect(i)
            return

        try:
            cands, notes = fut.result()
        except Exception as exc:
            cands, notes = [], [f"Lỗi: {exc}"]

        if it.touched and hasattr(notes, "previous"):
            cands, notes = notes.previous
        if getattr(fut, "deep_requested", False) and not hasattr(notes, "previous"):
            notes.insert(0, "Không tìm thấy khung phù hợp hơn.")
        it.cands = cands
        if it.frames is not None and it.touched:
            # A drawing made while recognition was running takes precedence.
            it.frames.extend(c for c in cands if not any(
                np.allclose(c.quad, f.quad, atol=.5) for f in it.frames))
        else:
            it.frames = None
        it.notes = notes
        if (document_group(cands) or (cands and cands[0].issues)) and it.state == "new":
            it.state = "review"
            self.refresh_row(i)
        if cands and not it.touched:
            it.quad = cands[0].quad.copy()
            it.sel = 0

        if i == self.idx:
            self.canvas.graph = getattr(notes, "graph", None)
            self.canvas.quad = it.quad
            if self.canvas.graph and not it.touched:
                self.canvas.refit()
            if self.cur_img is None:
                return
            if it.frames is None:
                it.frames = choices(it.cands, self.cur_img.shape)
            if not cands and not it.touched and not it.document:
                it.quad = full_quad(self.cur_img.shape)
                self.canvas.quad = it.quad
                it.sel = 0
            self.canvas.cands = it.frames
            self.canvas.sel = it.sel
            self.canvas.update()
            self.update_info()
            self._preview_timer.start()  # coalesce recognition completion and rapid navigation
            if getattr(fut, "deep_requested", False) and not hasattr(notes, "previous"):
                self._emit_status(notes[0])
            elif cands:
                bad = ("  ⚠ " + cands[0].issues[0][1]) if cands[0].issues else ""
                score = "" if cands[0].source == "page" else f" điểm {cands[0].adj:.2f}"
                self._emit_status(f"Khung tự động: {cands[0].method}{score}{bad}")
            else:
                self._emit_status("Không tìm thấy tài liệu. R xác nhận cả ảnh hoặc V để vẽ khung.")

        if self.auto_running:
            self.auto_step(i)
            self.check_auto_done()

    def goto(self, i: int):
        if not 0 <= i < len(self.items):
            self._emit_status("Chưa có ảnh để chuyển." if not self.items else
                              "Đang ở ảnh đầu tiên." if i < 0 else "Đang ở ảnh cuối cùng.")
            return
        self.region_job = None
        self._preview_timer.stop()
        self.idx = i
        # Do not display the previous image's output while the new preview
        # is queued. A/D should finish navigation before rendering the preview.
        self.lbl_res_preview.setText("Đang dựng xem trước…")
        self.split_documents.hide()
        it = self.items[i]
        self.deep_button.setEnabled(False)
        self._emit_status(f"Đang mở {it.display_name}...")
        try:
            if it.source_error:
                raise DocumentScanError(it.source_error)
            self.cur_img = read_rotated(it.source, it.rot)
        except DocumentScanError as exc:
            it.state = "error"
            self.cur_img = None
            self.canvas.set_image_data(None, None, [], -1)
            self.update_preview()
            self.update_info()
            self.refresh_row(i)
            self._emit_status(f"Không mở được {it.display_name}: {exc}")
            return

        if it.quad is None:
            if it.cands == [] and not it.document and self._model_key() != "manual":
                it.quad, it.sel = full_quad(self.cur_img.shape), 0
            elif it.cands:
                it.quad, it.sel = it.cands[0].quad.copy(), 0
            else:
                it.quad, it.sel = default_quad(self.cur_img.shape, _expected_aspect(self.cb_tmpl.currentText())), -1

        for k in (i, i + 1):
            self.request_detect(k)

        self.canvas.graph = getattr(it.notes,"graph",None)
        if it.frames is None:
            it.frames = choices(it.cands, self.cur_img.shape)
        self.canvas.set_image_data(self.cur_img, it.quad, it.frames, it.sel)
        self.update_info()
        self._preview_timer.start()
        self._select_table_row_for_item(i)
        self.canvas.setFocus()

    def split_current(self):
        it = self.cur
        if not it or self.auto_running or len(self.group_frames()) < 2 or it.out:
            self._emit_status("Dừng xử lý loạt và chọn ảnh nhiều tài liệu chưa lưu.")
            return
        # Preserve a hand-adjusted frame only when it still matches a single region.
        quads = [candidate.quad.copy() for candidate in self.group_frames()]
        if not self.drawn_group() and it.touched and it.quad is not None:
            matches = [i for i, q in enumerate(quads) if quad_iou(it.quad, q) > .5]
            if len(matches) != 1:
                self._emit_status("Khung đã chỉnh chưa khớp một tài liệu. Chọn lại khung bằng phím số.")
                return
            quads[matches[0]] = it.quad.copy()
        group_id = uuid4().hex
        rows = [CropItem(it.path, page=it.page, page_count=it.page_count, group_id=group_id, group_size=len(quads), state="review", quad=q, cands=[], touched=True,
                         rot=it.rot, document=n, notes=[f"Tài liệu {n}/{len(quads)} · kiểm tra trước khi lưu"])
                for n, q in enumerate(quads, 1)]
        # Pending jobs carry old row numbers. Invalidate them before moving the queue.
        self.sid += 1
        for item in self.items:
            item.detecting = False
        self.items[self.idx:self.idx + 1] = rows
        self.cb_filter.setCurrentIndex(0)
        self.rebuild_table()
        self.refresh_progress()
        self.goto(self.idx)
        self._emit_status(f"Đã tách {len(rows)} tài liệu. F2 lưu từng ảnh, W bỏ qua.")
        return rows

    def rotate_image(self, deg: int):
        it = self.cur
        if it is None or self.cur_img is None:
            return
        it.frames = None
        it.rot = (it.rot + deg) % 360
        if it.document:
            h, w = self.cur_img.shape[:2]
            q = it.quad.copy()
            for _ in range((deg // 90) % 4):
                q = np.column_stack((h - 1 - q[:, 1], q[:, 0]))
                h, w = w, h
            it.quad = order_points(q)
            it.state = "review"
            self.refresh_row(self.idx)
            self.goto(self.idx)
            return
        it.quad, it.cands, it.notes = None, None, []
        it.sel, it.touched, it.state = -1, False, "new"
        self.refresh_row(self.idx)
        self.goto(self.idx)  # đọc lại ảnh đã xoay và tìm khung mới


    def rebuild_table(self):
        mode = self.cb_filter.currentText()
        allowed = {
            "Tất cả": None,
            "Cần duyệt": {"review"},
            "Đã cắt": {"done", "auto"},
            "Chưa xem": {"new"},
            "Lỗi": {"error"},
        }[mode]

        self._table_sync = True
        try:
            self.table.setRowCount(0)
            for i, it in enumerate(self.items):
                if allowed is not None and it.state not in allowed:
                    continue
                r = self.table.rowCount()
                self.table.insertRow(r)
                n_item = QTableWidgetItem(str(i + 1))
                n_item.setData(Qt.ItemDataRole.UserRole, i)
                prefix = f"[{it.document}] " if it.document else ""
                name_item = QTableWidgetItem(prefix + it.display_name)
                name_item.setToolTip(prefix + it.source.label + str(it.path))
                name_item.setData(Qt.ItemDataRole.UserRole, i)
                st_item = QTableWidgetItem(STATE_TEXT[it.state])
                st_item.setData(Qt.ItemDataRole.UserRole, i)
                st_item.setToolTip(STATE_TEXT[it.state])
                self.table.setItem(r, 0, n_item)
                self.table.setItem(r, 1, name_item)
                self.table.setItem(r, 2, st_item)
        finally:
            self._table_sync = False
        self._select_table_row_for_item(self.idx)

    def _select_table_row_for_item(self, item_idx: int):
        if item_idx < 0:
            return
        self._table_sync = True
        try:
            for r in range(self.table.rowCount()):
                it_cell = self.table.item(r, 0)
                if it_cell and it_cell.data(Qt.ItemDataRole.UserRole) == item_idx:
                    self.table.selectRow(r)
                    self.table.scrollToItem(it_cell)
                    break
        finally:
            self._table_sync = False

    def on_table_select(self):
        if self._table_sync:
            return
        rows = self.table.selectionModel().selectedRows()
        if rows:
            item_idx = self.table.item(rows[0].row(), 0).data(Qt.ItemDataRole.UserRole)
            if isinstance(item_idx, int) and item_idx != self.idx:
                self.goto(item_idx)

    def advance(self):
        n = len(self.items)
        for off in range(1, n + 1):
            j = (self.idx + off) % n
            if self.items[j].state in ("new", "review", "error"):
                self.goto(j)
                return
        self._emit_status("Đã xử lý hết tất cả ảnh.")

    def skip(self):
        if self.cur is None:
            return
        self.cur.state = "skip"
        self.refresh_row(self.idx)
        self.advance()

    def jump_review(self):
        n = len(self.items)
        for off in range(1, n + 1):
            j = (self.idx + off) % n
            if self.items[j].state == "review":
                self.goto(j)
                return
        self._emit_status("Không còn ảnh nào cần duyệt.")

    def refresh_row(self, i: int):
        it = self.items[i]
        for r in range(self.table.rowCount()):
            cell = self.table.item(r, 0)
            if cell and cell.data(Qt.ItemDataRole.UserRole) == i:
                st_item = self.table.item(r, 2)
                if st_item:
                    st_item.setText(STATE_TEXT[it.state])
                    st_item.setToolTip(STATE_TEXT[it.state])
                break
        self.refresh_progress()

    def refresh_progress(self):
        c = {k: 0 for k in STATE_TEXT}
        for it in self.items:
            c[it.state] += 1
        self.batch_progress.setRange(0, max(1, len(self.items)))
        self.batch_progress.setValue(len(self.items) - c["new"])
        self.lbl_progress.setText(
            f"Đã cắt {c['done'] + c['auto']}/{len(self.items)} · cần duyệt {c['review']}\nBỏ qua {c['skip']} · lỗi {c['error']}"
        )

    def update_info(self):
        it = self.cur
        if it is None or self.cur_img is None:
            self.deep_button.setEnabled(False)
            self.lbl_info.setText("")
            return
        restore = hasattr(it.notes, "previous")
        self.deep_button.setText("Trở lại kết quả ban đầu" if restore else "Tìm sâu")
        self.deep_button.setEnabled(bool(not it.detecting and not it.document and not it.out
            and not self.chk_full.isChecked() and not self.chk_isnet.isChecked()
            and self._model_key() not in ("manual", "trial") and not it.touched and (restore or not document_group(it.cands))))
        drawn = self.drawn_group()
        count = len(drawn) if self.draw_selected(drawn) else 0
        self.btn_crop_save.setText(f"Lưu {count} ảnh  F2" if count else "Cắt && lưu  F2")
        multiple = len(self.group_frames()) > 1
        self.split_documents.setVisible(multiple and not it.out)
        if multiple:
            self.split_documents.setText(f"Tách {len(self.group_frames())} tài liệu để duyệt")
        H, W = self.cur_img.shape[:2]
        fm = self.lbl_info.fontMetrics()
        short_name = fm.elidedText(it.display_name, Qt.TextElideMode.ElideMiddle, 220)
        lines = [f"{self.idx + 1}/{len(self.items)}  {short_name}  ({W}x{H}px)"]
        frames = it.frames or it.cands or []
        if it.cands is None and not it.touched:
            lines.append("Đang tìm khung tự động..." if it.detecting else "Chưa tìm khung.")
        elif not frames:
            lines.append("Khung chờ chỉnh tay" if not it.touched else "Đã chỉnh tay")
            lines += it.notes[:2]
        else:
            for k, cd in enumerate(frames):
                mark = "►" if k == it.sel else "  "
                warn = " ⚠" if cd.issues and (cd.source != "whole" or it.sel == k) else ""
                score = "" if cd.source in ("page", "whole", "draw", "region") else f" điểm {cd.adj:.2f}"
                lines.append(f"{mark}{k + 1}. {cd.method}{score}{warn}")
            selected = frames[it.sel if 0 <= it.sel < len(frames) else 0]
            if selected.source == "refinement" and not selected.feats["precut"]:
                support = [selected.feats[f"edge_{i}"] for i in range(4)]
                lines.append("Cạnh trên / phải / dưới / trái  " + " · ".join(f"{v:.0%}" for v in support))
            if selected.source == "document":
                f = selected.feats
                lines.append(f"Vùng {f['box_score']:.0%} · Khớp khung {f['agreement']:.0%} · Cạnh yếu nhất {f['min_support']:.0%}")
            lines += [f"⚠ {msg}" for _, msg in selected.issues]
            lines += it.notes[:2]
        if it.touched and it.sel == -1:
            lines.append("Khung: bạn tự chỉnh")
        if it.quad is not None:
            tmpl = self.cb_tmpl.currentText()
            iss = quad_issues(it.quad, self.cur_img.shape, _expected_aspect(tmpl), tmpl)
            lines += ["Ngoài ảnh sẽ được bù trắng" if k=="outside" else f"⚠ {t}" for k,t in iss]
        self.lbl_info.setText("\n".join(lines))
        attention = any("⚠" in line for line in lines)
        self.details.setText("Phân tích khung · cần duyệt" if attention else "Phân tích khung")

    def update_preview(self):
        # A delayed timer or worker result must never render in a hidden/closed
        # workspace (including an inactive tab).
        if self._closed or not self.isVisible():
            return
        it = self.cur
        if it is None or it.quad is None or self.cur_img is None:
            self.lbl_res_preview.setText("Chưa có khung cắt")
            return
        try:
            dpi, margin, target = self.read_options()
            quad = expand_quad(it.quad, 0 if np.allclose(it.quad, full_quad(self.cur_img.shape), atol=2) else margin)
            tmpl = self.cb_tmpl.currentText()
            # QLabel is at most ~420 px across. Validate actual export dimensions
            # but never build the full-resolution raster merely to show a thumbnail.
            res = crop_and_warp(self.cur_img, quad, tmpl, dpi,
                                adjustments=self.adjust_params(),
                                target_size=target, preview_max_side=420)
        except (DocumentScanError, cv2.error, ValueError) as exc:
            self.lbl_res_preview.setText(str(exc))
            return

        pm = bgr_to_qpixmap(res)
        if pm:
            scaled = pm.scaled(
                max(60, self.lbl_res_preview.width() - 8),
                max(60, self.lbl_res_preview.height() - 8),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.lbl_res_preview.setPixmap(scaled)

    def undo(self):
        if self.cur is None or self.auto_running or not self.canvas.undo():
            self._emit_status("Không còn bước nào để hoàn tác.")
            return
        self.region_job = None
        self.cur.quad = self.canvas.quad
        self.cur.frames = self.canvas.cands
        self.cur.sel = self.canvas.sel
        self.cur.touched = True
        self.update_info()
        self.update_preview()

    def reuse_last(self):
        it = self.cur
        if it is None or self.cur_img is None or self.last_quad is None or self.last_shape is None:
            self._emit_status("Chưa có khung ảnh trước để dùng lại.")
            return
        lh, lw = self.last_shape
        if lh <= 0 or lw <= 0:
            return
        h, w = self.cur_img.shape[:2]
        self.canvas.push_history()
        it.quad = (self.last_quad * np.array([w / lw, h / lh], dtype=np.float32)).astype(np.float32)
        it.touched = True
        it.sel = -1
        self.canvas.set_quad_state(it.quad, -1, push_hist=False)

    def use_full_image(self):
        it = self.cur
        if it is None or self.cur_img is None:
            return
        for k, frame in enumerate(it.frames or []):
            if np.allclose(frame.quad, full_quad(self.cur_img.shape), atol=.5):
                self.pick_candidate(k)
                return
        self.canvas.push_history()
        it.quad = full_quad(self.cur_img.shape)
        it.touched = True
        it.sel = -1
        self.canvas.set_quad_state(it.quad, -1)

    def reset_default(self):
        it = self.cur
        if it is None or self.cur_img is None:
            return
        self.canvas.push_history()
        it.quad = default_quad(self.cur_img.shape, _expected_aspect(self.cb_tmpl.currentText()))
        it.touched = True
        it.sel = -1
        self.canvas.set_quad_state(it.quad, -1, push_hist=False)

    def _save_item(self, it: CropItem, img: np.ndarray, quad: np.ndarray) -> Path:
        dpi, margin, target = self.read_options()
        res = crop_and_warp(
            img,
            expand_quad(quad, 0 if np.allclose(quad, full_quad(img.shape), atol=2) else margin),
            template_name=self.cb_tmpl.currentText(),
            dpi=dpi,
            target_size=target,
            adjustments=self.adjust_params(),
        )
        txt = self.ed_out.text().strip()
        out_dir = Path(txt) if txt else it.path.parent / "cropped"
        out_dir.mkdir(parents=True, exist_ok=True)
        suffix = f"_doc{it.document:02d}" if it.document else ""
        out = unique_output_path(out_dir / f"{it.path.stem}{it.source.suffix}{suffix}_cropped.jpg")
        write_image(out, res, dpi=dpi)
        try:
            remember_crop(out, template=self.cb_tmpl.currentText(), dpi=dpi)
        except (OSError, sqlite3.Error):
            logging.getLogger(__name__).warning("Đã lưu ảnh nhưng không ghi được nhật ký xuất.")
        it.out = out
        if self.on_saved:
            self.on_saved(out)
        return out

    def crop_save(self):
        if self.canvas.drawing:
            self._emit_status("Vẽ xong khung hoặc nhấn Esc trước khi lưu.")
            return
        self.region_job = None
        if self.auto_running:
            self._emit_status("Đang xử lý loạt. Nhấn Esc để dừng trước khi cắt riêng.")
            return
        it = self.cur
        if it is None or self.cur_img is None or it.quad is None:
            self._emit_status("Chưa có ảnh.")
            return
        drawn = self.drawn_group()
        if self.draw_selected(drawn):
            try:
                self.read_options()
            except (DocumentScanError, ValueError) as exc:
                self._emit_status(f"Lỗi lưu: {exc}")
                return
            rows = self.split_current()
            for row in rows or []:
                if self.cur is not row or self.cur_img is None:
                    return
                self._save_selected(row)
                if row.out is None:
                    return
            return
        self._save_selected(it)

    def _save_selected(self, it):
        try:
            if self._model_key() != "manual" and not it.cands and not it.touched:
                self._emit_status("Chưa có khung nhận diện. Hãy kéo góc hoặc chọn Cả ảnh trước khi lưu.")
                return
            teach = (self._model_key() == "adaptive" and it.out is None
                     and not self.chk_full.isChecked() and not it.document
                     and not document_group(it.cands) and not it.detecting
                     and not np.allclose(it.quad, full_quad(self.cur_img.shape), atol=2))
            out = self._save_item(it, self.cur_img, it.quad)
        except (DocumentScanError, cv2.error, OSError, ValueError) as exc:
            self._emit_status(f"Lỗi lưu: {exc}")
            return
        it.state = "done"
        self.split_documents.hide()
        self.btn_crop_save.setText("Cắt && lưu   F2")
        log_note = ""
        if teach:
            from studio.detect.feedback import learn
            original = it.notes.previous[0] if hasattr(it.notes, "previous") else it.cands
            if original and original[0].proposals:
                try:
                    learn(self.cb_tmpl.currentText(), original[0].proposals, it.quad)
                except (OSError, sqlite3.Error, ValueError, cv2.error) as exc:
                    log_note = f" (không cập nhật được trọng số: {exc})"
        if self.chk_log.isChecked():
            try:
                log_training_sample(DATASET_DIR, it.path, self.cur_img, it.quad,
                                    template=self.cb_tmpl.currentText(), touched=it.touched,
                                    cands=it.cands or [], model_key=self._model_key(),
                                    group_id=it.group_id, group_size=it.group_size,
                                    document=it.document, rotation=it.rot, page_number=it.page + 1 if it.page_count > 1 else 0)
            except Exception as exc:  # lỗi ghi dữ liệu không được chặn việc cắt ảnh
                log_note = f" (không ghi được dữ liệu huấn luyện: {exc})"
        self.last_quad = it.quad.copy()
        self.last_shape = self.cur_img.shape[:2]
        self.refresh_row(self.idx)
        self._emit_status(f"Đã lưu {out.name}{log_note}")
        self.advance()

    def start_auto(self):
        if self.chk_isnet.isChecked() and not self.chk_full.isChecked():
            self._emit_status("Bỏ chọn Chỉ thử IS-Net để xử lý loạt.")
            return
        if not self.btn_auto.isEnabled() and self._model_key() in ("auto", "document"):
            self._emit_status("Bật cả YOLO11 và DocAligner để xử lý loạt tài liệu.")
            return
        if self._model_key() not in ("auto", "document"):
            self._emit_status("Chọn Tự động để xử lý loạt.")
            return
        if not self.items:
            self._emit_status("Chưa nạp ảnh.")
            return
        try:
            self.read_options()
        except DocumentScanError as exc:
            self._emit_status(str(exc))
            return
        self.region_job = None
        self.canvas.set_drawing(False)
        self.auto_running = True
        self.btn_auto.setEnabled(False)
        self.btn_stop_auto.setEnabled(True)
        self._emit_status(f"Đang tự động: chỉ lưu ảnh có khung không lỗi và điểm ≥ {self.threshold():.2f} (nhấn Esc để dừng).")
        for i, it in enumerate(self.items):
            if not self.auto_running:
                break
            if it.state == "new":
                self.request_detect(i)
        for i, it in enumerate(self.items):
            if not self.auto_running:
                break
            if it.state == "new" and it.cands is not None:
                self.auto_step(i, check=False)
        self.check_auto_done()

    def cancel_or_stop(self):
        if self.canvas.drawing or self.region_job is not None:
            self.canvas.set_drawing(False)
            self.region_job = None
            self._emit_status("Đã hủy thao tác trên khung.")
        else:
            self.stop_auto()

    def stop_auto(self):
        if not self.auto_running:
            return
        self.auto_running = False
        self.refresh_model_state()
        self.btn_stop_auto.setEnabled(False)
        self._emit_status("Đã dừng chạy tự động hàng loạt.")

    def auto_step(self, i: int, check: bool = True):
        if not self.auto_running:
            return
        it = self.items[i]
        if it.state == "new" and it.cands is not None:
            if it.touched:
                it.state = "review"
                self.refresh_row(i)
                if check:
                    self.check_auto_done()
                return
            best = it.cands[0] if it.cands else None
            if can_auto_save(best, self.threshold()):
                try:
                    self._save_item(it, read_rotated(it.source, it.rot), best.quad)
                    it.state = "auto"
                except (DocumentScanError, cv2.error, OSError, ValueError):
                    it.state = "review"
            else:
                it.state = "review"
            self.refresh_row(i)
        if check:
            self.check_auto_done()

    def check_auto_done(self):
        if not self.auto_running:
            return
        if any(it.state == "new" and it.cands is None for it in self.items):
            return
        self.auto_running = False
        self.refresh_model_state()
        self.btn_stop_auto.setEnabled(False)
        c = {k: sum(1 for it in self.items if it.state == k) for k in STATE_TEXT}
        self._emit_status(f"Tự động xong: lưu {c['auto']} ảnh, còn {c['review']} ảnh cần duyệt (bấm F để tới).")

    def hideEvent(self, event):
        self._preview_timer.stop()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._closed and self.cur is not None:
            self._preview_timer.start()

    def closeEvent(self, event):
        self.shutdown()
        super().closeEvent(event)

    def shutdown(self):
        if self._closed:
            return
        self._closed = True
        self._preview_timer.stop()
        # Late results from running workers must not redraw a closed window or
        # schedule more work on the stopped executor.
        self.sid += 1
        self.region_job = None
        self.auto_running = False
        self.save_crop_session()
        self.pool.shutdown(wait=False, cancel_futures=True)
