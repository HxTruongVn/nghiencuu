"""Full standalone replacement for caf_folder_packing.jsx.

The planner never opens Photoshop documents. It plans virtual rectangles first,
then executes raster processing and moves successfully placed files out of the
``Chờ xếp`` queue. Files not placed or failed remain in the queue.
"""
from __future__ import annotations

import json
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Literal

from PIL import Image

from ..backends import make_inpaint_backend
from ..domain import LayoutSlot, LayoutSpec, TargetSize
from ..imaging import open_image, save_image
from ..packing import VirtualItem, plan_all_pages
from .caf import process_image

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}
PackingMode = Literal["caf", "original"]


def collect_images(folder: str | Path) -> list[Path]:
    root = Path(folder)
    if not root.is_dir():
        return []
    return sorted(path for path in root.iterdir() if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS)


def _unique_destination(path: Path, destination_dir: Path) -> Path:
    candidate = destination_dir / path.name
    index = 1
    while candidate.exists():
        candidate = destination_dir / f"{path.stem}_{index}{path.suffix}"
        index += 1
    return candidate


def prepare_queue(source_folder: str | Path) -> tuple[Path, list[Path]]:
    """Move root images into ``Chờ xếp`` and return the complete queue."""
    source = Path(source_folder)
    source.mkdir(parents=True, exist_ok=True)
    wait = source / "Chờ xếp"
    wait.mkdir(exist_ok=True)
    for path in collect_images(source):
        shutil.move(str(path), str(_unique_destination(path, wait)))
    queue = collect_images(wait)
    if not queue:
        raise FileNotFoundError("Không có ảnh nào trong thư mục nguồn hoặc Chờ xếp")
    return wait, queue


def _file_physical_size_cm(path: Path, dpi_fallback: int) -> tuple[float, float, float]:
    with Image.open(path) as image:
        dpi_info = image.info.get("dpi", (dpi_fallback, dpi_fallback))
        if isinstance(dpi_info, tuple):
            dpi_x = float(dpi_info[0] or dpi_fallback)
            dpi_y = float(dpi_info[1] or dpi_fallback)
        else:
            dpi_x = dpi_y = float(dpi_info or dpi_fallback)
        dpi_x = dpi_x if dpi_x > 0 else float(dpi_fallback)
        dpi_y = dpi_y if dpi_y > 0 else float(dpi_fallback)
        return image.width * 2.54 / dpi_x, image.height * 2.54 / dpi_y, (dpi_x + dpi_y) / 2


def build_virtual_items(paths: list[Path], mode: PackingMode, target_w_cm: float, target_h_cm: float, dpi: int, allow_rotate: bool) -> list[VirtualItem]:
    items: list[VirtualItem] = []
    for index, path in enumerate(paths):
        if mode == "caf":
            width, height, area = target_w_cm, target_h_cm, target_w_cm * target_h_cm
        else:
            width, height, _ = _file_physical_size_cm(path, dpi)
            area = width * height
        items.append(VirtualItem(index, str(path), width, height, area, allow_rotate, mode))
    return items


def _place_on_canvas(canvas: Image.Image, image: Image.Image, x_cm: float, y_cm: float, width_cm: float, height_cm: float, dpi: int, rotated: bool) -> None:
    if rotated:
        image = image.rotate(90, expand=True, resample=Image.Resampling.BICUBIC)
    target_w = max(1, round(width_cm * dpi / 2.54))
    target_h = max(1, round(height_cm * dpi / 2.54))
    image = image.resize((target_w, target_h), Image.Resampling.LANCZOS)
    x = round(x_cm * dpi / 2.54)
    y = round(y_cm * dpi / 2.54)
    canvas.alpha_composite(image.convert("RGBA"), (x, y))


def _page_output_path(output_path: Path, page_index: int, page_count: int) -> Path:
    if page_count == 1:
        return output_path
    return output_path.with_name(f"{output_path.stem}_{page_index:02d}{output_path.suffix or '.png'}")


def pack_folder(
    source_folder: str | Path,
    output_path: str | Path,
    spec: LayoutSpec,
    slot: LayoutSlot,
    caf_ratio: float = 0.0,
    backend_name: str = "telea",
    append_to: str | Path | None = None,
    mode: PackingMode = "caf",
    allow_rotate: bool = True,
    max_nodes: int = 250_000,
) -> tuple[Path | list[Path], dict]:
    """Pack a queue using CAF or ORIGINAL semantics.

    ``caf`` uses target slot dimensions and hybrid canvas extension.
    ``original`` preserves each image's physical size and never inpaints.
    """
    if mode not in {"caf", "original"}:
        raise ValueError("mode must be 'caf' or 'original'")
    wait_folder, queue = prepare_queue(source_folder)
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    planner_items = build_virtual_items(queue, mode, slot.width_cm, slot.height_cm, spec.dpi, allow_rotate)
    usable_w = max(0.1, spec.width_cm - spec.margin_left_cm - spec.margin_right_cm)
    usable_h = max(0.1, spec.height_cm - spec.margin_top_cm - spec.margin_bottom_cm)
    pages = plan_all_pages(planner_items, usable_w, usable_h, allow_rotate, max_nodes)
    unplaced = pages[-1].remaining if pages and not pages[-1].placements else []
    if unplaced and not pages[-1].placements:
        pages = pages[:-1]
    if not pages:
        raise ValueError("Không có ảnh nào vừa canvas")

    backend = make_inpaint_backend(backend_name)
    output_paths: list[Path] = []
    page_payloads: list[dict] = []
    for page_index, page in enumerate(pages, start=1):
        canvas = Image.new("RGBA", spec.canvas_size_px, (*spec.background, 255))
        placements_payload: list[dict] = []
        for placement in page.placements:
            source_path = Path(placement.item.source)
            try:
                image = open_image(source_path)
                if mode == "caf":
                    target = TargetSize.from_cm(placement.width, placement.height, spec.dpi)
                    image, metadata = process_image(image, target, caf_ratio, "hybrid", backend, border_cleanup=True)
                    backend_used = metadata["backend"]
                else:
                    backend_used = "original"
                x_cm = spec.margin_left_cm + placement.x
                y_cm = spec.margin_top_cm + placement.y
                _place_on_canvas(canvas, image, x_cm, y_cm, placement.width, placement.height, spec.dpi, placement.rotated)
                destination = _unique_destination(source_path, Path(source_folder))
                shutil.move(str(source_path), str(destination))
                placements_payload.append({
                    "source": str(destination),
                    "x_cm": x_cm,
                    "y_cm": y_cm,
                    "width_cm": placement.width,
                    "height_cm": placement.height,
                    "rotated": placement.rotated,
                    "backend": backend_used,
                })
            except Exception as exc:
                placements_payload.append({"source": str(source_path), "error": str(exc)})
        page_path = _page_output_path(output, page_index, len(pages))
        output_paths.append(save_image(canvas, page_path, spec.dpi))
        page_payloads.append({
            "page": page_index,
            "output": str(page_path),
            "planner_strategy": page.strategy,
            "planner_nodes": page.nodes,
            "placements": placements_payload,
            "count": len(page.placements),
        })

    remaining = collect_images(wait_folder)
    sidecar = output.with_suffix(output.suffix + ".layout.json")
    payload = {
        "mode": mode,
        "backend": backend.name if mode == "caf" else "original",
        "canvas_size_px": list(spec.canvas_size_px),
        "dpi": spec.dpi,
        "allow_rotate": allow_rotate,
        "pages": page_payloads,
        "remaining_in_queue": [str(path) for path in remaining],
        "unplaced_count": len(remaining),
    }
    sidecar.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        if not remaining:
            wait_folder.rmdir()
    except OSError:
        pass
    return (output_paths[0] if len(output_paths) == 1 else output_paths), payload
