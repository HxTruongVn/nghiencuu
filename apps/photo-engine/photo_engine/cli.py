"""Command-line entry points for the standalone engine."""
from __future__ import annotations

import argparse
from pathlib import Path

from .domain import BorderSpec, CanvasRequest, FrameSpec, LayoutSlot, LayoutSpec, TargetSize
from .batch import process_batch, process_folder
from .workflows.caf import process_file
from .workflows.contact_sheet import build_contact_sheet_from_files
from .workflows.folder_packing import pack_folder
from .workflows.frame import build_frame_from_file
from .workflows.formula_layout import build_layout_from_file


def _target(args) -> TargetSize:
    return TargetSize.from_cm(args.width_cm, args.height_cm, args.dpi)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Standalone CAF/frame/layout engine")
    sub = parser.add_subparsers(dest="command", required=True)

    caf = sub.add_parser("caf", help="Hybrid canvas extension")
    caf.add_argument("input", type=Path)
    caf.add_argument("output", type=Path)
    caf.add_argument("--width-cm", type=float, required=True)
    caf.add_argument("--height-cm", type=float, required=True)
    caf.add_argument("--dpi", type=int, default=300)
    caf.add_argument("--ratio", type=float, default=0.0)
    caf.add_argument("--mode", choices=["hybrid", "extract"], default="hybrid")
    caf.add_argument("--backend", choices=["telea", "ns", "edge", "none"], default="telea")

    frame = sub.add_parser("frame", help="Render one frame product")
    frame.add_argument("input", type=Path)
    frame.add_argument("output", type=Path)
    frame.add_argument("--width-cm", type=float, required=True)
    frame.add_argument("--height-cm", type=float, required=True)
    frame.add_argument("--dpi", type=int, default=300)
    frame.add_argument("--ratio", type=float, default=0.0)
    frame.add_argument("--border-cm", type=float, default=0.3)
    frame.add_argument("--background-mode", choices=["color", "blur", "decor"], default="color")
    frame.add_argument("--decor", type=Path)
    frame.add_argument("--backend", choices=["telea", "ns", "edge", "none"], default="telea")

    layout = sub.add_parser("layout", help="Formula layout")
    layout.add_argument("input", type=Path)
    layout.add_argument("output", type=Path)
    layout.add_argument("--formula", required=True)
    layout.add_argument("--width-cm", type=float, required=True)
    layout.add_argument("--height-cm", type=float, required=True)
    layout.add_argument("--dpi", type=int, default=300)
    layout.add_argument("--ratio", type=float, default=0.0)
    layout.add_argument("--backend", choices=["telea", "ns", "edge", "none"], default="telea")

    batch = sub.add_parser("batch", help="Process multiple images with CAF")
    batch.add_argument("input", type=Path, nargs="+")
    batch.add_argument("--output-dir", type=Path, required=True)
    batch.add_argument("--width-cm", type=float, required=True)
    batch.add_argument("--height-cm", type=float, required=True)
    batch.add_argument("--dpi", type=int, default=300)
    batch.add_argument("--ratio", type=float, default=0.0)
    batch.add_argument("--mode", choices=["hybrid", "extract"], default="hybrid")
    batch.add_argument("--backend", choices=["telea", "ns", "edge", "none"], default="telea")
    batch.add_argument("--rotation-csv", type=Path)
    batch.add_argument("--stop-on-error", action="store_true")

    sheet = sub.add_parser("contact-sheet", help="Contact sheet")
    sheet.add_argument("input", type=Path, nargs="+")
    sheet.add_argument("--output", type=Path, required=True)
    sheet.add_argument("--width-cm", type=float, required=True)
    sheet.add_argument("--height-cm", type=float, required=True)
    sheet.add_argument("--dpi", type=int, default=300)
    sheet.add_argument("--columns", type=int, default=4)
    sheet.add_argument("--ratio", type=float, default=0.0)
    sheet.add_argument("--backend", choices=["telea", "ns", "edge", "none"], default="telea")

    pack = sub.add_parser("pack-folder", help="Pack a folder into a print sheet")
    pack.add_argument("input", type=Path)
    pack.add_argument("output", type=Path)
    pack.add_argument("--sheet-width-cm", type=float, required=True)
    pack.add_argument("--sheet-height-cm", type=float, required=True)
    pack.add_argument("--slot-width-cm", type=float, required=True)
    pack.add_argument("--slot-height-cm", type=float, required=True)
    pack.add_argument("--dpi", type=int, default=300)
    pack.add_argument("--ratio", type=float, default=0.0)
    pack.add_argument("--mode", choices=["caf", "original"], default="caf")
    pack.add_argument("--no-rotate", action="store_true", help="Disallow 90-degree placement rotation")
    pack.add_argument("--max-nodes", type=int, default=250_000)
    pack.add_argument("--backend", choices=["telea", "ns", "edge", "none"], default="telea")

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "caf":
        request = CanvasRequest(args.input, _target(args), args.ratio, args.mode, args.backend)
        result = process_file(request, args.output)
        print(result.output)
        return 0
    if args.command == "frame":
        target = _target(args)
        spec = FrameSpec(outer=target, border=BorderSpec(args.border_cm, args.border_cm, args.border_cm, args.border_cm))
        build_frame_from_file(args.input, args.output, spec, args.ratio, args.backend, args.background_mode, args.decor)
        print(args.output)
        return 0
    if args.command == "layout":
        spec = LayoutSpec(args.width_cm, args.height_cm, args.dpi)
        build_layout_from_file(args.input, args.output, args.formula, spec, args.ratio, args.backend)
        print(args.output)
        return 0
    if args.command == "batch":
        target = _target(args)
        if len(args.input) == 1 and args.input[0].is_dir():
            report = process_folder(
                args.input[0], args.output_dir, target, ratio=args.ratio, mode=args.mode,
                backend=args.backend, continue_on_error=not args.stop_on_error, rotation_csv=args.rotation_csv,
            )
        else:
            report = process_batch(
                args.input, args.output_dir, target, ratio=args.ratio, mode=args.mode,
                backend=args.backend, continue_on_error=not args.stop_on_error, rotation_csv=args.rotation_csv,
            )
        print(f"success={report.ok_count} failed={report.error_count}")
        return 0 if report.error_count == 0 else 1
    if args.command == "contact-sheet":
        build_contact_sheet_from_files(args.input, args.output, _target(args), args.columns, ratio=args.ratio, backend_name=args.backend)
        print(args.output)
        return 0
    if args.command == "pack-folder":
        spec = LayoutSpec(args.sheet_width_cm, args.sheet_height_cm, args.dpi)
        slot = LayoutSlot(args.slot_width_cm, args.slot_height_cm)
        output, _ = pack_folder(
            args.input, args.output, spec, slot, args.ratio, args.backend,
            mode=args.mode, allow_rotate=not args.no_rotate, max_nodes=args.max_nodes,
        )
        print(output)
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
