"""Formula-based layout engine for photo_layout_by_formula.jsx.

The module keeps the formula semantics but renders flattened raster output
through Pillow/OpenCV. Photoshop layer groups and document history are
represented by placement metadata and an optional sidecar.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from ..backends import make_inpaint_backend
from ..domain import LayoutSlot, LayoutSpec, TargetSize
from ..imaging import draw_inside_stroke, open_image, save_image
from .caf import process_image


@dataclass(frozen=True)
class FormulaResult:
    slots: list[LayoutSlot]
    final_width_cm: float | None
    final_height_cm: float | None
    pure_width_cm: float | None
    pure_height_cm: float | None
    margins_cm: tuple[float, float, float, float]
    paper_code: str | None
    has_n: bool
    has_f: bool

    @property
    def resolved_final_size(self) -> tuple[float, float] | None:
        if self.final_width_cm is None or self.final_height_cm is None:
            return None
        return (
            self.final_width_cm + self.margins_cm[0] + self.margins_cm[2],
            self.final_height_cm + self.margins_cm[1] + self.margins_cm[3],
        )


@dataclass(frozen=True)
class Placement:
    x_cm: float
    y_cm: float
    width_cm: float
    height_cm: float
    angle: int
    crop_mode: str


@dataclass
class LayoutPlan:
    placements: list[Placement]
    total_height_cm: float


_NUMBER = r"\d+(?:\.\d+)?"


def parse_formula_spec(formula: str, val_f: float = 30.5) -> FormulaResult:
    raw = (formula or "").upper().replace("|", ";")
    raw = re.sub(r"\s+", ";", raw)
    segments = [item for item in raw.split(";") if item]
    sizes: dict[str, tuple[float, float]] = {}
    raw_slots: list[dict] = []
    size_index = 0
    final_w = final_h = None
    paper_code = None
    has_n = "N" in raw
    has_f = bool(re.search(r"(?:^|;)F(?:$|;)", raw))
    margin_keys = ["ML", "MT", "MR", "MB"]
    margins = {
        key: float(match.group(1)) if (match := re.search(key + f"({_NUMBER})", raw)) else 0.0
        for key in margin_keys
    }
    cp_match = re.search(r"CP\d+", raw)
    if cp_match:
        paper_code = cp_match.group(0)

    for segment in segments:
        final_match = re.match(f"^({_NUMBER})-({_NUMBER})", segment)
        if final_match:
            final_w, final_h = float(final_match.group(1)), float(final_match.group(2))
            continue
        size_match = re.match(rf"^({_NUMBER})\*({_NUMBER})$", segment)
        if size_match and "C" not in segment:
            size_index += 1
            sizes[f"C{size_index}"] = (float(size_match.group(1)), float(size_match.group(2)))
            continue
        ref = re.search(r"C(\d+)", segment)
        if not ref:
            continue
        ref_id = f"C{ref.group(1)}"
        angle_match = re.search(r"G(\d+)", segment)
        cols_match = re.search(r"L(\d+)", segment)
        rows_match = re.search(r"S(\d+)", segment)
        raw_slots.append({
            "ref": ref_id,
            "angle": [0, 90, 180, 270][int(angle_match.group(1))] if angle_match and int(angle_match.group(1)) < 4 else 0,
            "columns": int(cols_match.group(1)) if cols_match else 1,
            "rows": int(rows_match.group(1)) if rows_match else 1,
            "auto_size": ref_id == "C0",
            "size": sizes.get(ref_id),
        })

    if final_w is not None and final_h is not None:
        if has_n:
            final_w, final_h = final_h, final_w
        pure_w, pure_h = final_w, val_f if has_f else final_h
        final_h = pure_h
    else:
        pure_w = pure_h = None

    slots: list[LayoutSlot] = []
    for item in raw_slots:
        size = item["size"] or (0.0, 0.0)
        slots.append(LayoutSlot(
            size[0], size[1], item["angle"], item["columns"], item["rows"],
            "hybrid" if has_f else "fit", item["auto_size"],
        ))
    return FormulaResult(
        slots=slots,
        final_width_cm=final_w,
        final_height_cm=final_h,
        pure_width_cm=pure_w,
        pure_height_cm=pure_h,
        margins_cm=(margins["ML"], margins["MT"], margins["MR"], margins["MB"]),
        paper_code=paper_code,
        has_n=has_n,
        has_f=has_f,
    )


def resolve_original_size(result: FormulaResult, source: Image.Image, dpi: int) -> FormulaResult:
    width_cm = source.width * 2.54 / dpi
    height_cm = source.height * 2.54 / dpi
    slots = [
        LayoutSlot(width_cm, height_cm, slot.angle, slot.columns, slot.rows, slot.crop_mode, False)
        if slot.auto_size else slot
        for slot in result.slots
    ]
    return FormulaResult(
        slots, result.final_width_cm, result.final_height_cm, result.pure_width_cm,
        result.pure_height_cm, result.margins_cm, result.paper_code, result.has_n, result.has_f,
    )


def parse_formula(formula: str, val_f: float = 30.5) -> list[LayoutSlot]:
    """Compatibility helper returning only resolved-or-unresolved slots."""
    return parse_formula_spec(formula, val_f).slots


def _bbox(width: float, height: float, angle: int) -> tuple[float, float]:
    angle = angle % 180
    return (height, width) if angle == 90 else (width, height)


def simulate_layout(slots: list[LayoutSlot], usable_width_cm: float, gap_y_cm: float = 0.15, gap_x_cm: float | None = None) -> LayoutPlan:
    if any(slot.width_cm <= 0 or slot.height_cm <= 0 for slot in slots):
        raise ValueError("All C references must have a size, or be resolved from C0 before simulation")
    boxes = [_bbox(s.width_cm, s.height_cm, s.angle) for s in slots]
    total_columns = sum(s.columns for s in slots)
    required_width = sum(box[0] * s.columns for box, s in zip(boxes, slots))
    actual_gap_x = gap_x_cm if gap_x_cm is not None else ((usable_width_cm - required_width) / max(1, total_columns - 1))
    actual_gap_x = max(0.1 if actual_gap_x < 0 else 0.0, actual_gap_x)
    placements: list[Placement] = []
    cursor_x = 0.0
    total_height = 0.0
    for slot, (box_w, box_h) in zip(slots, boxes):
        group_height = box_h * slot.rows + gap_y_cm * (slot.rows - 1)
        total_height = max(total_height, group_height)
        for col in range(slot.columns):
            for row in range(slot.rows):
                placements.append(Placement(cursor_x, row * (box_h + gap_y_cm), slot.width_cm, slot.height_cm, slot.angle, slot.crop_mode))
            cursor_x += box_w + actual_gap_x
    return LayoutPlan(placements, total_height)


def render_layout(
    source: Image.Image,
    spec: LayoutSpec,
    slots: list[LayoutSlot],
    caf_ratio: float = 0.0,
    stroke_width_px: int = 0,
    stroke_color: tuple[int, int, int, int] = (104, 104, 104, 255),
    backend_name: str = "telea",
    gap_y_cm: float = 0.15,
) -> tuple[Image.Image, LayoutPlan]:
    canvas = Image.new("RGBA", spec.canvas_size_px, (*spec.background, 255))
    plan = simulate_layout(slots, spec.width_cm, gap_y_cm, spec.gap_x_cm)
    backend = make_inpaint_backend(backend_name)
    cache: dict[tuple[int, int, int, str, float], Image.Image] = {}
    for item in plan.placements:
        key = (round(item.width_cm, 5), round(item.height_cm, 5), item.angle, item.crop_mode, round(caf_ratio, 5))
        if key not in cache:
            target = TargetSize(round(item.width_cm * spec.dpi / 2.54), round(item.height_cm * spec.dpi / 2.54), spec.dpi)
            processed, _ = process_image(source, target, caf_ratio, item.crop_mode, backend, border_cleanup=False)
            if stroke_width_px:
                processed = draw_inside_stroke(processed, stroke_width_px, stroke_color)
            if item.angle:
                processed = processed.rotate(-item.angle, expand=True, resample=Image.Resampling.BICUBIC)
            cache[key] = processed
        x = round((spec.margin_left_cm + item.x_cm) * spec.dpi / 2.54)
        y = round((spec.margin_top_cm + item.y_cm) * spec.dpi / 2.54)
        canvas.alpha_composite(cache[key], (x, y))
    return canvas.convert("RGB"), plan


def build_layout_from_file(source_path: str | Path, output_path: str | Path, formula: str, spec: LayoutSpec, caf_ratio: float = 0.0, backend_name: str = "telea", val_f: float = 30.5) -> Path:
    source = open_image(source_path)
    result = resolve_original_size(parse_formula_spec(formula, val_f), source, spec.dpi)
    if not result.slots:
        raise ValueError("Formula does not contain any layout slots")
    final_size = result.resolved_final_size
    effective_spec = spec
    if final_size:
        effective_spec = LayoutSpec(
            final_size[0], final_size[1], spec.dpi, spec.gap_x_cm, spec.gap_y_cm,
            result.margins_cm[0], result.margins_cm[1], result.margins_cm[2], result.margins_cm[3], spec.background,
        )
    canvas, _ = render_layout(source, effective_spec, result.slots, caf_ratio, backend_name=backend_name, gap_y_cm=spec.gap_y_cm)
    return save_image(canvas, output_path, effective_spec.dpi)
