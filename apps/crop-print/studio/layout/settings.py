from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path
import numpy as np
from studio.config import MAX_OUTPUT_PIXELS


def natural_key(name: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def seg_dist(p, a, b) -> float:
    p, a, b = np.asarray(p, float), np.asarray(a, float), np.asarray(b, float)
    ab = b - a
    t = 0.0 if float(ab @ ab) < 1e-9 else max(0.0, min(1.0, float((p - a) @ ab) / float(ab @ ab)))
    return float(np.linalg.norm(p - (a + t * ab)))


# ==========================================================================
# PHẦN LÕI 2: XẾP PHÔI (Slot Grid)
# ==========================================================================
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"}

PAPERS = {
    "A0": (841, 1189), "A1": (594, 841), "A2": (420, 594), "A3": (297, 420),
    "A4": (210, 297), "A5": (148, 210), "A6": (105, 148),
    "B4": (250, 353), "B5": (176, 250),
    "Letter": (215.9, 279.4), "Legal": (215.9, 355.6), "Tabloid": (279.4, 431.8),
    "Ảnh 10x15": (100, 150), "Ảnh 13x18": (130, 180),
    "Ảnh 15x21": (150, 210), "Ảnh 20x30": (200, 300),
}
CUSTOM = "Tùy chọn"

FIT_COVER, FIT_CONTAIN = "Lấp đầy", "Vừa khung"
OV_PAGINATE, OV_SINGLE, OV_CYCLE, OV_LOOP_SHEETS = (
    "Chia nhiều tờ",
    "Chỉ 1 tờ (bỏ ảnh thừa)",
    "Lặp ảnh cho đủ phôi",
    "Lặp nối tiếp qua các tờ",
)

MODE_SEQUENCE = "Tuần tự mỗi ô 1 ảnh"
MODE_ONE_PER_SHEET = "Mỗi ảnh 1 sheet (n ảnh = n sheet)"
MODE_ONE_FOR_ALL = "1 ảnh cho tất cả ô"
MODE_COL_ASSIGN = "Ấn định theo cột (cột 1 = ảnh A, cột 2 = ảnh B...)"
MODE_ROW_ASSIGN = "Ấn định theo hàng (hàng 1 = ảnh A, hàng 2 = ảnh B...)"
PORTRAIT, LANDSCAPE = "Dọc", "Ngang"
BG_WHITE, BG_TRANSPARENT = "Trắng", "Trong suốt"
PR_DIALOG = "Hộp thoại in ảnh Windows"
PR_EXACT = "In thẳng đúng 100% (cần pywin32)"
TILE_CACHE_MAX_BYTES = 256 * 1024 * 1024


@dataclass
class Settings:
    slot_w: float = 8.6
    slot_h: float = 5.4
    slot_unit: str = "cm"
    count: int = 8
    cols: int = 2
    margin: float = 1.0
    gap_x: float = 0.5
    gap_y: float = 0.5
    fit: str = FIT_COVER
    auto_rotate: bool = False
    paper: str = "A4"
    orient: str = PORTRAIT
    cv_w: float = 210.0
    cv_h: float = 297.0
    cv_unit: str = "mm"
    dpi: int = 300
    bg: str = BG_WHITE
    overflow: str = OV_PAGINATE
    arrange_mode: str = MODE_SEQUENCE
    fmt: str = "PNG"
    quality: int = 95
    # Keep margin as the legacy uniform fallback for old presets and callers.
    margin_left: float | None = None
    margin_top: float | None = None
    margin_right: float | None = None
    margin_bottom: float | None = None

    def margins(self) -> tuple[float, float, float, float]:
        return tuple(self.margin if v is None else v for v in (
            self.margin_left, self.margin_top, self.margin_right, self.margin_bottom))


def validate_settings(s: Settings) -> None:
    numeric_values = (s.slot_w, s.slot_h, s.margin, *s.margins(), s.gap_x, s.gap_y, s.cv_w, s.cv_h)
    if not all(math.isfinite(float(value)) for value in numeric_values):
        raise ValueError("Các kích thước phải là số hữu hạn.")
    if min(s.slot_w, s.slot_h, s.cv_w, s.cv_h) <= 0:
        raise ValueError("Kích thước phôi và canvas phải lớn hơn 0.")
    if min(s.margin, *s.margins(), s.gap_x, s.gap_y) < 0:
        raise ValueError("Lề và khoảng cách không được âm.")
    if not 1 <= int(s.count) <= 10000:
        raise ValueError("Số lượng phôi phải nằm trong khoảng 1–10000.")
    if not 1 <= int(s.cols) <= 1000:
        raise ValueError("Số cột phải nằm trong khoảng 1–1000.")
    if not 10 <= int(s.dpi) <= 2400:
        raise ValueError("DPI phải nằm trong khoảng 10–2400.")
    if not 1 <= int(s.quality) <= 100:
        raise ValueError("Chất lượng JPG phải nằm trong khoảng 1–100.")
    if s.slot_unit not in ("mm", "cm", "px") or s.cv_unit not in ("mm", "cm", "px"):
        raise ValueError("Đơn vị kích thước không hợp lệ.")
    if s.fit not in (FIT_COVER, FIT_CONTAIN):
        raise ValueError("Chế độ khớp ảnh không hợp lệ.")
    if s.bg not in (BG_WHITE, BG_TRANSPARENT):
        raise ValueError("Kiểu nền không hợp lệ.")
    if s.overflow not in (OV_PAGINATE, OV_SINGLE, OV_CYCLE, OV_LOOP_SHEETS):
        raise ValueError("Chế độ xử lý ảnh thừa/thiếu không hợp lệ.")
    if s.arrange_mode not in (MODE_SEQUENCE, MODE_ONE_PER_SHEET, MODE_ONE_FOR_ALL, MODE_COL_ASSIGN, MODE_ROW_ASSIGN):
        raise ValueError("Chế độ sắp xếp ảnh theo sheet/cột không hợp lệ.")
    if s.fmt.upper() not in ("JPG", "PNG", "TIFF"):
        raise ValueError("Chỉ hỗ trợ JPG, PNG và TIFF.")
    if s.paper != CUSTOM and s.paper not in PAPERS:
        raise ValueError("Khổ giấy không hợp lệ.")
    if s.orient not in (PORTRAIT, LANDSCAPE):
        raise ValueError("Hướng giấy không hợp lệ.")


def to_px(value: float, unit: str, dpi: int) -> int:
    if not math.isfinite(float(value)) or dpi < 1:
        raise ValueError("Kích thước và DPI phải là số hữu hạn, DPI phải dương.")
    unit = str(unit).lower()
    if unit == "px":
        return round(value)
    if unit == "mm":
        return round(value / 25.4 * dpi)
    if unit == "cm":
        return round(value / 2.54 * dpi)
    raise ValueError(f"Đơn vị không được hỗ trợ: {unit}")


@dataclass
class Grid:
    slot_w: int
    slot_h: int
    cols: int
    count: int
    margin: int
    gap_x: int
    gap_y: int
    margin_left: int | None = None
    margin_top: int | None = None
    margin_right: int | None = None
    margin_bottom: int | None = None

    def margins(self) -> tuple[int, int, int, int]:
        return tuple(self.margin if v is None else v for v in (
            self.margin_left, self.margin_top, self.margin_right, self.margin_bottom))

    @property
    def rows(self) -> int:
        return -(-self.count // self.cols)

    def rect(self, i: int):
        col, row = i % self.cols, i // self.cols
        ml, mt, _, _ = self.margins()
        left = ml + col * (self.slot_w + self.gap_x)
        top = mt + row * (self.slot_h + self.gap_y)
        return left, top, left + self.slot_w, top + self.slot_h

    def extent(self):
        cols = min(self.cols, self.count)
        ml, mt, mr, mb = self.margins()
        w = ml + mr + cols * self.slot_w + (cols - 1) * self.gap_x
        h = mt + mb + self.rows * self.slot_h + (self.rows - 1) * self.gap_y
        return w, h

    def clearances(self, cw: int, ch: int, degrees: int = 0):
        """Actual paper-to-grid clearances, including surplus space; L,T,R,B.
        Whole-sheet rotation is clockwise and rotates the clearances with it.
        """
        ml, mt, mr, mb = self.margins()
        w, h = self.extent()
        left, top, right, bottom = ml, mt, cw - (w - mr), ch - (h - mb)
        for _ in range((int(degrees) % 360) // 90):
            left, top, right, bottom = bottom, left, top, right
        return left, top, right, bottom


def make_grid(s: Settings) -> Grid:
    validate_settings(s)
    d, u = s.dpi, s.slot_unit
    sw, sh = to_px(s.slot_w, u, d), to_px(s.slot_h, u, d)
    if min(sw, sh) < 1:
        raise ValueError("Kích thước phôi nhỏ hơn 1 pixel ở DPI hiện tại.")
    ml, mt, mr, mb = (to_px(v, u, d) for v in s.margins())
    return Grid(
        sw,
        sh,
        s.cols,
        s.count,
        to_px(s.margin, u, d),
        to_px(s.gap_x, u, d),
        to_px(s.gap_y, u, d),
        margin_left=ml, margin_top=mt, margin_right=mr, margin_bottom=mb,
    )


def canvas_px(s: Settings):
    w = to_px(s.cv_w, s.cv_unit, s.dpi)
    h = to_px(s.cv_h, s.cv_unit, s.dpi)
    if w <= 0 or h <= 0:
        raise ValueError("Kích thước canvas phải lớn hơn 0.")
    if w * h > MAX_OUTPUT_PIXELS:
        raise ValueError(f"Canvas {w}×{h}px vượt giới hạn {MAX_OUTPUT_PIXELS / 1_000_000:.0f} MP.")
    return w, h


def max_slots(cw: int, ch: int, g: Grid):
    ml, mt, mr, mb = g.margins()
    cols = (cw - ml - mr + g.gap_x) // (g.slot_w + g.gap_x)
    rows = (ch - mt - mb + g.gap_y) // (g.slot_h + g.gap_y)
    return max(0, int(cols)), max(0, int(rows))


def list_images(folder: str):
    files = [p for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS]
    return sorted(files, key=lambda p: natural_key(p.name))


def parse_pages(text: str, total: int):
    text = (text or "").strip().lower()
    if total < 1:
        raise ValueError("Chưa có ảnh nào.")
    if text in ("", "all", "tat ca", "tất cả"):
        return list(range(1, total + 1))
    pages = []
    for tok in re.split(r"[,;\s]+", text):
        if not tok:
            continue
        m = re.fullmatch(r"(\d*)\s*-\s*(\d*)", tok)
        if m and (m.group(1) or m.group(2)):
            a = int(m.group(1)) if m.group(1) else 1
            b = int(m.group(2)) if m.group(2) else total
            if a > b:
                raise ValueError(f"Khoảng trang '{tok}' bị ngược (đầu > cuối).")
            rng = list(range(a, b + 1))
        elif tok.isdigit():
            rng = [int(tok)]
        else:
            raise ValueError(f"Không hiểu '{tok}'. Ví dụ đúng: 2-8 hoặc 1,3,5-7")
        bad = [n for n in rng if n < 1 or n > total]
        if bad:
            raise ValueError(f"Trang {bad[0]} ngoài phạm vi 1-{total}.")
        pages.extend(rng)
    if not pages:
        raise ValueError("Chưa chọn trang nào.")
    return pages


def compress_pages(nums):
    nums = sorted(set(nums))
    out, i = [], 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        out.append(str(nums[i]) if i == j else f"{nums[i]}-{nums[j]}")
        i = j + 1
    return ",".join(out)
