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

OUTPUT_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".bmp",
    ".tif",
    ".tiff",
    ".webp",
}

RAW_EXTENSIONS = {".cr2", ".cr3", ".nef", ".arw", ".dng", ".raf", ".orf", ".rw2"}
SUPPORTED_EXTENSIONS = OUTPUT_EXTENSIONS | RAW_EXTENSIONS | {
    ".pdf", ".heic", ".heif", ".avif", ".gif", ".psd",
}
CROP_FILTER = "Ảnh và tài liệu (" + " ".join("*" + ext for ext in sorted(SUPPORTED_EXTENSIONS)) + ")"

# Dữ liệu huấn luyện ghi lại từ các lần bạn xác nhận khung (Cắt & lưu)
DATASET_DIR = Path.home() / "HxTruong_Dataset"
DATASET_MAX_SIDE = 1280

MAX_OUTPUT_DIMENSION = 16000
MAX_OUTPUT_PIXELS = 160_000_000
MAX_SOURCE_PIXELS = 120_000_000
Image.MAX_IMAGE_PIXELS = MAX_SOURCE_PIXELS

# Optional detectors used only by ensemble mode.
MODEL_SPECS: dict[str, dict] = {
    "u2net": {"label": "u2net", "kind": "mask", "tier": 0, "weight": 1.0},
    "isnet-general-use": {"label": "isnet", "kind": "mask", "tier": 0, "weight": 1.0},
    "birefnet-general-lite": {"label": "BiRefNet", "kind": "mask", "tier": 1, "weight": 1.2},
    "docaligner": {"label": "DocAligner", "kind": "corners", "tier": 1, "weight": 0.7},
}
AI_LABELS: dict[str, str] = {k: v["label"] for k, v in MODEL_SPECS.items()}
ENSEMBLE_KEYS = tuple(k for k, v in MODEL_SPECS.items() if v["tier"] == 0)

# DocAligner (heatmap 4 góc tài liệu): chạy trực tiếp file ONNX bằng onnxruntime, không cần gói docaligner/capybara.
DOCALIGNER_FILE = "fastvit_sa24_h_e_bifpn_256_fp32.onnx"
DOCALIGNER_INPUT = 256
