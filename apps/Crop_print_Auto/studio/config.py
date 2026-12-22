from __future__ import annotations

from pathlib import Path
from PIL import Image


# ==========================================================================
# PHẦN LÕI 1: CẮT ẢNH (HxTruong_Crop)
# ==========================================================================
TEMPLATE_DIMENSIONS_MM: dict[str, tuple[float, float]] = {
    "A3": (297.0, 420.0),
    "A4": (210.0, 297.0),
    "A5": (148.0, 210.0),
    "A6": (105.0, 148.0),
    "CCCD": (53.98, 85.60),
}

TEMPLATE_RATIOS: dict[str, float] = {
    name: dims[0] / dims[1] for name, dims in TEMPLATE_DIMENSIONS_MM.items()
}

SUPPORTED_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".bmp",
    ".tif",
    ".tiff",
    ".webp",
}

# Dữ liệu huấn luyện ghi lại từ các lần bạn xác nhận khung (Cắt & lưu)
DATASET_DIR = Path.home() / "HxTruong_Dataset"
DATASET_MAX_SIDE = 1280

MAX_OUTPUT_DIMENSION = 16000
MAX_OUTPUT_PIXELS = 160_000_000
MAX_SOURCE_PIXELS = 120_000_000
Image.MAX_IMAGE_PIXELS = MAX_SOURCE_PIXELS
