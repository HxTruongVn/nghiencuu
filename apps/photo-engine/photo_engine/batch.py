"""Batch execution layer corresponding to caf_ui.jsx input handling."""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

from .domain import CanvasRequest, JobResult, TargetSize
from .workflows.caf import process_file
from .workflows.folder_packing import IMAGE_EXTENSIONS, collect_images


@dataclass
class BatchReport:
    total: int
    succeeded: list[JobResult] = field(default_factory=list)
    failed: list[dict[str, str]] = field(default_factory=list)

    @property
    def ok_count(self) -> int:
        return len(self.succeeded)

    @property
    def error_count(self) -> int:
        return len(self.failed)


def _safe_stem(path: Path) -> str:
    return "".join("_" if char in '/\\:*?"<>|' else char for char in path.stem)


def _output_for(source: Path, output_dir: Path, suffix: str, ext: str) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir / f"{_safe_stem(source)}{suffix}.{ext.lstrip('.') }"


def process_batch(
    sources: list[str | Path],
    output_dir: str | Path,
    target: TargetSize,
    ratio: float = 0.0,
    mode: str = "hybrid",
    backend: str = "telea",
    output_ext: str = "png",
    suffix: str = "_CAF",
    border_cleanup: bool = True,
    border_tolerance: int = 10,
    continue_on_error: bool = True,
    rotation_csv: str | Path | None = None,
) -> BatchReport:
    paths = [Path(source) for source in sources]
    report = BatchReport(len(paths))
    for path in paths:
        try:
            request = CanvasRequest(path, target, ratio, mode, backend, border_cleanup, border_tolerance, output_ext)
            result = process_file(request, _output_for(path, Path(output_dir), suffix, output_ext))
            report.succeeded.append(result)
        except Exception as exc:  # noqa: BLE001 - recorded per-file
            report.failed.append({"source": str(path), "error": str(exc)})
            if not continue_on_error:
                raise
    if rotation_csv:
        write_rotation_csv(report.succeeded, rotation_csv)
    return report


def process_folder(
    source_folder: str | Path,
    output_dir: str | Path,
    target: TargetSize,
    **kwargs,
) -> BatchReport:
    return process_batch(collect_images(source_folder), output_dir, target, **kwargs)


def write_rotation_csv(results: list[JobResult], path: str | Path) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(["source", "output", "rotation_applied"])
        for result in results:
            writer.writerow([str(result.source or ""), str(result.output or ""), result.rotation_applied])
    return output
