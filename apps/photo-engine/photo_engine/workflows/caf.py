"""Standalone replacement for the geometry and raster part of caf_library.jsx.

This module intentionally does not promise Photoshop Content-Aware Fill parity.
It preserves the workflow contract and delegates filling to a replaceable
InpaintBackend.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PIL import Image

from ..backends import InpaintBackend, make_inpaint_backend
from ..domain import CanvasRequest, JobResult, TargetSize
from ..imaging import (
    border_mask,
    centered_crop,
    centered_expand,
    detect_border_depth,
    open_image,
    rotate_to_target,
    save_image,
)


def _edge_seed_expand(image: Image.Image, size: tuple[int, int]) -> tuple[Image.Image, tuple[int, int]]:
    """Create a deterministic canvas seed by extending the outermost pixels."""
    tw, th = size
    w, h = image.size
    left = max(0, (tw - w) // 2)
    top = max(0, (th - h) // 2)
    right = max(0, tw - w - left)
    bottom = max(0, th - h - top)

    canvas = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    canvas.alpha_composite(image, (left, top))
    if left:
        strip = image.crop((0, 0, 1, h)).resize((left, h), Image.Resampling.NEAREST)
        canvas.alpha_composite(strip, (0, top))
    if right:
        strip = image.crop((w - 1, 0, w, h)).resize((right, h), Image.Resampling.NEAREST)
        canvas.alpha_composite(strip, (left + w, top))
    if top:
        strip = canvas.crop((0, top, tw, top + 1)).resize((tw, top), Image.Resampling.NEAREST)
        canvas.alpha_composite(strip, (0, 0))
    if bottom:
        strip = canvas.crop((0, top + h - 1, tw, top + h)).resize((tw, bottom), Image.Resampling.NEAREST)
        canvas.alpha_composite(strip, (0, top + h))
    return canvas, (left, top)


def _expand_to_target_aspect(image: Image.Image, target: TargetSize) -> tuple[Image.Image, tuple[int, int]]:
    """Match caf_library.extractCafOnly/_runCAF geometry.

    The source is not resampled. Only the missing canvas area required by the
    target aspect ratio is added around the original image.
    """
    source_ratio = image.width / image.height
    target_ratio = target.width_px / target.height_px
    if abs(source_ratio - target_ratio) <= 1e-9:
        return image.copy(), (0, 0)
    if source_ratio > target_ratio:
        new_size = (image.width, max(image.height, round(image.width / target_ratio)))
    else:
        new_size = (max(image.width, round(image.height * target_ratio)), image.height)
    return centered_expand(image, new_size)


def _centered_resize(image: Image.Image, target: TargetSize, ratio: float) -> tuple[Image.Image, tuple[int, int]]:
    fit_scale = min(target.width_px / image.width, target.height_px / image.height)
    crop_scale = max(target.width_px / image.width, target.height_px / image.height)
    scale = fit_scale + (crop_scale - fit_scale) * max(0.0, min(1.0, ratio))
    resized = image.resize(
        (max(1, round(image.width * scale)), max(1, round(image.height * scale))),
        Image.Resampling.LANCZOS,
    )
    if resized.width > target.width_px or resized.height > target.height_px:
        resized = centered_crop(resized, (min(target.width_px, resized.width), min(target.height_px, resized.height)))
    return resized, resized.size


def _clean_source_border(image: Image.Image, backend: InpaintBackend, tolerance: int) -> tuple[Image.Image, int]:
    depth = detect_border_depth(image, tolerance=tolerance)
    if depth <= 0:
        return image, 0
    mask = border_mask(image.size, (depth, depth, image.width - depth, image.height - depth), margin=3)
    cleaned = backend.fill(image, mask)
    return cleaned, depth


def process_image(
    image: Image.Image,
    target: TargetSize,
    ratio: float = 0.0,
    mode: str = "hybrid",
    inpaint_backend: Optional[InpaintBackend] = None,
    border_cleanup: bool = True,
    border_tolerance: int = 10,
) -> tuple[Image.Image, dict]:
    """Process one image and return RGBA output plus audit metadata."""
    backend = inpaint_backend or make_inpaint_backend("telea")
    source = image.convert("RGBA")
    source, rotation = rotate_to_target(source, target.orientation)
    border_depth = 0
    if border_cleanup:
        source, border_depth = _clean_source_border(source, backend, border_tolerance)

    if mode.lower() == "extract":
        expanded, offset = _expand_to_target_aspect(source, target)
        inner = (offset[0], offset[1], offset[0] + source.width, offset[1] + source.height)
        mask = border_mask(expanded.size, inner)
        filled = backend.fill(expanded, mask)
        # The source region is the reference image; only the generated ring is
        # kept by Extract. This mirrors selection.clear() in the JSX workflow.
        result = filled.convert("RGBA")
        alpha = result.getchannel("A").copy()
        from PIL import ImageDraw
        center_mask = Image.new("L", result.size, 0)
        ImageDraw.Draw(center_mask).rectangle(
            (inner[0], inner[1], inner[2] - 1, inner[3] - 1), fill=255
        )
        alpha.paste(0, mask=center_mask)
        result.putalpha(alpha)
        return result, {
            "backend": backend.name,
            "rotation_applied": rotation,
            "border_depth": border_depth,
            "source_size": [source.width, source.height],
            "visible_size": [source.width, source.height],
            "target_size": list(result.size),
            "target_requested_size": [target.width_px, target.height_px],
            "ratio": 0.0,
            "mode": mode,
            "expand_offset": list(offset),
        }

    resized, visible_size = _centered_resize(source, target, ratio)
    if resized.size == (target.width_px, target.height_px):
        result = resized
    else:
        seeded, offset = _edge_seed_expand(resized, (target.width_px, target.height_px))
        inner = (offset[0], offset[1], offset[0] + resized.width, offset[1] + resized.height)
        mask = border_mask(seeded.size, inner)
        filled = backend.fill(seeded, mask)
        # Preserve the source-derived raster exactly in the inner area.
        filled.alpha_composite(resized, offset)
        result = filled

    return result.convert("RGBA"), {
        "backend": backend.name,
        "rotation_applied": rotation,
        "border_depth": border_depth,
        "source_size": [source.width, source.height],
        "visible_size": list(visible_size),
        "target_size": [target.width_px, target.height_px],
        "ratio": max(0.0, min(1.0, ratio)),
        "mode": mode,
    }


def process_file(request: CanvasRequest, output: str | Path | None = None) -> JobResult:
    backend = make_inpaint_backend(request.inpaint_mode)
    result = JobResult(source=request.source, backend_used=backend.name)
    image = open_image(request.source)
    processed, metadata = process_image(
        image,
        request.target,
        request.ratio,
        request.mode,
        backend,
        request.border_cleanup,
        request.border_tolerance,
    )
    if output is None:
        suffix = ".png" if request.output_format == "png" else f".{request.output_format}"
        output = request.source.with_name(request.source.stem + "_CAF" + suffix)
    result.output = save_image(processed, output, request.target.dpi)
    result.rotation_applied = int(metadata["rotation_applied"])
    result.metrics.update({k: float(v) for k, v in {
        "border_depth": metadata["border_depth"],
        "visible_width": metadata["visible_size"][0],
        "visible_height": metadata["visible_size"][1],
    }.items()})
    return result
