"""Contact-sheet workflow for contact_sheet_with_frame.jsx."""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

from ..domain import FrameSpec, TargetSize
from ..imaging import draw_inside_stroke, open_image, save_image
from .frame import render_frame


def render_contact_sheet(
    sources: list[Image.Image],
    cell_size: TargetSize,
    columns: int = 4,
    gap_px: int = 12,
    margin_px: int = 12,
    frame_spec: FrameSpec | None = None,
    ratio: float = 0.0,
    backend_name: str = "telea",
    background: tuple[int, int, int, int] = (255, 255, 255, 255),
) -> Image.Image:
    if columns <= 0:
        raise ValueError("columns must be positive")
    rows = max(1, math.ceil(len(sources) / columns))
    width = margin_px * 2 + columns * cell_size.width_px + max(0, columns - 1) * gap_px
    height = margin_px * 2 + rows * cell_size.height_px + max(0, rows - 1) * gap_px
    canvas = Image.new("RGBA", (width, height), background)
    effective_spec = frame_spec or FrameSpec(outer=cell_size)
    for index, source in enumerate(sources):
        row, col = divmod(index, columns)
        x = margin_px + col * (cell_size.width_px + gap_px)
        y = margin_px + row * (cell_size.height_px + gap_px)
        cell = render_frame(source, effective_spec, ratio, backend_name)
        cell = cell.resize((cell_size.width_px, cell_size.height_px), Image.Resampling.LANCZOS)
        canvas.alpha_composite(cell, (x, y))
    return canvas


def build_contact_sheet_from_files(
    source_paths: list[str | Path],
    output_path: str | Path,
    cell_size: TargetSize,
    columns: int = 4,
    gap_px: int = 12,
    margin_px: int = 12,
    ratio: float = 0.0,
    backend_name: str = "telea",
) -> Path:
    if not source_paths:
        raise ValueError("No input images")
    images = [open_image(path) for path in source_paths]
    sheet = render_contact_sheet(images, cell_size, columns, gap_px, margin_px, None, ratio, backend_name)
    return save_image(sheet, output_path, cell_size.dpi)
