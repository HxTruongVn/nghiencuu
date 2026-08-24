"""Multi-preset formula composition for photo_layout_by_formula.jsx."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops

from ..backends import make_inpaint_backend
from ..domain import LayoutSpec, TargetSize
from ..imaging import open_image, save_image
from .formula_layout import parse_formula_spec, render_layout, resolve_original_size, simulate_layout


@dataclass(frozen=True)
class PresetRequest:
    key: str
    formula: str
    count: int = 1
    rotate_angle: int = 0

    def __post_init__(self) -> None:
        if self.count < 0:
            raise ValueError("Preset count cannot be negative")
        if self.rotate_angle not in {0, 90, 180, 270}:
            raise ValueError("rotate_angle must be 0, 90, 180 or 270")


@dataclass(frozen=True)
class FormulaSheetRequest:
    canvas: LayoutSpec
    presets: tuple[PresetRequest, ...]
    gap_y_cm: float = 0.15
    caf_ratio: float = 0.0
    backend: str = "telea"
    rotate_all90: bool = False


def _trim_to_content(image: Image.Image, canvas_background: tuple[int, int, int]) -> Image.Image:
    rgb = image.convert("RGB")
    bg = Image.new("RGB", rgb.size, canvas_background)
    bbox = ImageChops.difference(rgb, bg).getbbox()
    return image.crop(bbox) if bbox else image


def render_formula_sheet(source: Image.Image, request: FormulaSheetRequest, append_image: Image.Image | None = None, append_bottom_cm: float | None = None) -> tuple[Image.Image, dict]:
    canvas_w, canvas_h = request.canvas.canvas_size_px
    if append_image is not None:
        if append_image.size != (canvas_w, canvas_h):
            raise ValueError(f"Append canvas {append_image.size} != {(canvas_w, canvas_h)}")
        canvas = append_image.convert("RGBA").copy()
        cursor_y_cm = append_bottom_cm if append_bottom_cm is not None else _read_existing_bottom_cm(append_image, request.canvas)
    else:
        canvas = Image.new("RGBA", (canvas_w, canvas_h), (*request.canvas.background, 255))
        cursor_y_cm = request.canvas.margin_top_cm

    rows: list[dict] = []
    for preset in request.presets:
        if preset.count <= 0 or not preset.formula.strip():
            continue
        parsed = resolve_original_size(parse_formula_spec(preset.formula), source, request.canvas.dpi)
        if not parsed.slots:
            continue
        for repeat in range(preset.count):
            plan = simulate_layout(parsed.slots, request.canvas.width_cm - request.canvas.margin_left_cm - request.canvas.margin_right_cm, request.gap_y_cm, request.canvas.gap_x_cm)
            block_h_cm = max(0.01, plan.total_height_cm)
            block_spec = LayoutSpec(
                request.canvas.width_cm - request.canvas.margin_left_cm - request.canvas.margin_right_cm,
                block_h_cm,
                request.canvas.dpi,
                request.canvas.gap_x_cm,
                request.gap_y_cm,
                0,
                0,
                0,
                0,
                request.canvas.background,
            )
            block, _ = render_layout(source, block_spec, parsed.slots, request.caf_ratio, backend_name=request.backend, gap_y_cm=request.gap_y_cm)
            block_rgba = block.convert("RGBA")
            angle = preset.rotate_angle
            if angle:
                block_rgba = block_rgba.rotate(-angle, expand=True, resample=Image.Resampling.BICUBIC)
            block_w_cm = block_rgba.width * 2.54 / request.canvas.dpi
            block_h_cm_actual = block_rgba.height * 2.54 / request.canvas.dpi
            x_cm = request.canvas.margin_left_cm
            if angle:
                x_cm = request.canvas.margin_left_cm + max(0.0, (request.canvas.width_cm - request.canvas.margin_left_cm - request.canvas.margin_right_cm - block_w_cm) / 2)
            x_px = round(x_cm * request.canvas.dpi / 2.54)
            y_px = round(cursor_y_cm * request.canvas.dpi / 2.54)
            if x_px + block_rgba.width > canvas.width or y_px + block_rgba.height > canvas.height:
                raise ValueError(f"Preset {preset.key} vượt quá chiều cao canvas; hãy tăng canvas H hoặc dùng append canvas lớn hơn")
            canvas.alpha_composite(block_rgba, (x_px, y_px))
            rows.append({
                "key": preset.key,
                "repeat": repeat + 1,
                "formula": preset.formula,
                "rotate_angle": angle,
                "x_cm": x_cm,
                "y_cm": cursor_y_cm,
                "width_cm": block_w_cm,
                "height_cm": block_h_cm_actual,
            })
            cursor_y_cm += block_h_cm_actual + request.gap_y_cm

    if request.rotate_all90:
        # Equivalent to rotating the final group around its own center while
        # keeping the document canvas unchanged.
        content = canvas.crop((0, 0, canvas.width, min(canvas.height, round(cursor_y_cm * request.canvas.dpi / 2.54))))
        rotated = content.rotate(-90, expand=True, resample=Image.Resampling.BICUBIC)
        canvas = Image.new("RGBA", (canvas_w, canvas_h), (*request.canvas.background, 255))
        canvas.alpha_composite(rotated, (0, 0))

    return canvas.convert("RGB"), {
        "canvas_size_px": [canvas.width, canvas.height],
        "cursor_bottom_cm": cursor_y_cm,
        "rotate_all90": request.rotate_all90,
        "rows": rows,
    }


def _read_existing_bottom_cm(image: Image.Image, spec: LayoutSpec) -> float:
    # The raster canvas has no layer bounds. Use the sidecar when available;
    # this fallback starts after the top margin and is safe but conservative.
    return spec.margin_top_cm


def build_formula_sheet_from_file(source_path: str | Path, output_path: str | Path, request: FormulaSheetRequest, append_to: str | Path | None = None) -> tuple[Path, dict]:
    source = open_image(source_path)
    existing = open_image(append_to) if append_to else None
    append_bottom_cm = None
    if append_to:
        sidecar = Path(str(append_to) + ".formula.json")
        if sidecar.exists():
            append_bottom_cm = float(json.loads(sidecar.read_text(encoding="utf-8")).get("cursor_bottom_cm", request.canvas.margin_top_cm))
    result, metadata = render_formula_sheet(source, request, existing, append_bottom_cm)
    output = save_image(result, output_path, request.canvas.dpi)
    sidecar = Path(str(output) + ".formula.json")
    sidecar.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    return output, metadata
