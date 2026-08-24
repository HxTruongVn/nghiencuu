"""Standalone frame-product workflow for caf_frame.jsx."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageFilter

from ..backends import make_inpaint_backend
from ..domain import FrameSpec
from ..imaging import (
    add_shadow,
    apply_mask,
    draw_inside_stroke,
    open_image,
    save_image,
    rounded_mask,
)
from .caf import process_image


def _decor_background(source: Image.Image, size: tuple[int, int], mode: str, color: tuple[int, int, int, int], decor: Image.Image | None) -> Image.Image:
    if mode == "blur" or mode == "source-blur":
        bg = source.resize(size, Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(18))
        return bg.convert("RGBA")
    if mode == "decor" and decor is not None:
        return decor.convert("RGBA").resize(size, Image.Resampling.LANCZOS)
    return Image.new("RGBA", size, color)


def render_frame(
    source: Image.Image,
    spec: FrameSpec,
    ratio: float = 0.0,
    backend_name: str = "telea",
    background_mode: str = "color",
    decor: Image.Image | None = None,
) -> Image.Image:
    outer = (spec.outer.width_px, spec.outer.height_px)
    left, top, right, bottom = spec.border.pixels(spec.outer.dpi)
    content_size = (max(1, outer[0] - left - right), max(1, outer[1] - top - bottom))
    backend = make_inpaint_backend(backend_name)
    content, _ = process_image(
        source.convert("RGBA"),
        type(spec.outer)(content_size[0], content_size[1], spec.outer.dpi),
        ratio=ratio,
        mode="hybrid",
        inpaint_backend=backend,
        border_cleanup=True,
    )

    opacity = max(0, min(100, spec.background_opacity))
    background_alpha = max(0, min(255, round(spec.background[3] * opacity / 100)))
    background = tuple(spec.background[:3]) + (background_alpha,)
    canvas = _decor_background(source, outer, background_mode, background, decor)
    content_radius = round(spec.photo_radius_cm * spec.outer.dpi / 2.54) if spec.rounded_photo else 0
    if content_radius:
        content = apply_mask(content, rounded_mask(content.size, content_radius))

    if spec.shadow:
        blur = round(spec.shadow_blur_cm * spec.outer.dpi / 2.54)
        offset = round(spec.shadow_offset_cm * spec.outer.dpi / 2.54)
        canvas = add_shadow(canvas, content, (left, top), blur, spec.shadow_opacity, (offset, offset))
    else:
        canvas.alpha_composite(content, (left, top))

    if spec.photo_stroke:
        stroke = max(1, round(spec.photo_stroke_width_cm * spec.outer.dpi / 2.54))
        content_layer = draw_inside_stroke(content, stroke, spec.photo_stroke_color, content_radius)
        canvas.alpha_composite(content_layer, (left, top))

    if spec.frame_stroke:
        stroke = max(1, round(spec.frame_stroke_width_cm * spec.outer.dpi / 2.54))
        outer_radius = round(spec.frame_radius_cm * spec.outer.dpi / 2.54) if spec.rounded_frame else 0
        canvas = draw_inside_stroke(canvas, stroke, spec.frame_stroke_color, outer_radius)

    if spec.rounded_frame:
        radius = round(spec.frame_radius_cm * spec.outer.dpi / 2.54)
        canvas = apply_mask(canvas, rounded_mask(canvas.size, radius))
    return canvas


def build_frame_from_file(
    source_path: str | Path,
    output_path: str | Path,
    spec: FrameSpec,
    ratio: float = 0.0,
    backend_name: str = "telea",
    background_mode: str = "color",
    decor_path: str | Path | None = None,
) -> Path:
    source = open_image(source_path)
    decor = open_image(decor_path) if decor_path else None
    result = render_frame(source, spec, ratio, backend_name, background_mode, decor)
    return save_image(result, output_path, spec.outer.dpi)
