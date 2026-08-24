"""Domain contracts for the standalone image engine.

This module deliberately contains no PySide6, OpenCV, Pillow or Photoshop
imports.  It describes the data exchanged between workflows and backends.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Optional

Orientation = Literal["landscape", "portrait", "square"]
OutputFormat = Literal["png", "jpg", "jpeg", "tiff"]
InpaintMode = Literal["telea", "ns", "edge", "none"]


def clamp_ratio(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


@dataclass(frozen=True)
class TargetSize:
    width_px: int
    height_px: int
    dpi: int = 300

    def __post_init__(self) -> None:
        if self.width_px <= 0 or self.height_px <= 0:
            raise ValueError("Target pixel size must be positive")
        if self.dpi <= 0:
            raise ValueError("DPI must be positive")

    @classmethod
    def from_cm(cls, width_cm: float, height_cm: float, dpi: int = 300) -> "TargetSize":
        if width_cm <= 0 or height_cm <= 0:
            raise ValueError("Target dimensions in cm must be positive")
        return cls(
            max(1, round(width_cm * dpi / 2.54)),
            max(1, round(height_cm * dpi / 2.54)),
            dpi,
        )

    @property
    def orientation(self) -> Orientation:
        if self.width_px == self.height_px:
            return "square"
        return "landscape" if self.width_px > self.height_px else "portrait"


@dataclass(frozen=True)
class BorderSpec:
    left_cm: float = 0.0
    top_cm: float = 0.0
    right_cm: float = 0.0
    bottom_cm: float = 0.0

    def pixels(self, dpi: int) -> tuple[int, int, int, int]:
        return tuple(max(0, round(v * dpi / 2.54)) for v in (
            self.left_cm, self.top_cm, self.right_cm, self.bottom_cm
        ))


@dataclass(frozen=True)
class FrameSpec:
    outer: TargetSize
    border: BorderSpec = field(default_factory=BorderSpec)
    background: tuple[int, int, int, int] = (255, 255, 255, 255)
    background_opacity: int = 100
    rounded_frame: bool = False
    frame_radius_cm: float = 0.0
    rounded_photo: bool = False
    photo_radius_cm: float = 0.0
    frame_stroke: bool = True
    frame_stroke_width_cm: float = 0.03
    frame_stroke_color: tuple[int, int, int, int] = (145, 145, 145, 255)
    photo_stroke: bool = False
    photo_stroke_width_cm: float = 0.03
    photo_stroke_color: tuple[int, int, int, int] = (255, 255, 255, 255)
    shadow: bool = False
    shadow_blur_cm: float = 0.08
    shadow_opacity: int = 35
    shadow_offset_cm: float = 0.06


@dataclass(frozen=True)
class CanvasRequest:
    source: Path
    target: TargetSize
    ratio: float = 0.0
    mode: Literal["hybrid", "extract"] = "hybrid"
    inpaint_mode: InpaintMode = "telea"
    border_cleanup: bool = True
    border_tolerance: int = 10
    output_format: OutputFormat = "png"

    def __post_init__(self) -> None:
        object.__setattr__(self, "ratio", clamp_ratio(self.ratio))


@dataclass(frozen=True)
class LayoutSlot:
    width_cm: float
    height_cm: float
    angle: int = 0
    columns: int = 1
    rows: int = 1
    crop_mode: Literal["fit", "square", "hybrid", "extract"] = "fit"
    auto_size: bool = False

    def __post_init__(self) -> None:
        if self.auto_size:
            if self.width_cm < 0 or self.height_cm < 0:
                raise ValueError("Auto-size slot dimensions cannot be negative")
        elif self.width_cm <= 0 or self.height_cm <= 0:
            raise ValueError("Slot dimensions must be positive")
        if self.columns <= 0 or self.rows <= 0:
            raise ValueError("Slot repetitions must be positive")


@dataclass(frozen=True)
class LayoutSpec:
    width_cm: float
    height_cm: float
    dpi: int = 300
    gap_x_cm: float = 0.0
    gap_y_cm: float = 0.1974
    margin_left_cm: float = 0.0
    margin_top_cm: float = 0.0
    margin_right_cm: float = 0.0
    margin_bottom_cm: float = 0.0
    background: tuple[int, int, int] = (255, 255, 255)

    @property
    def canvas_size_px(self) -> tuple[int, int]:
        return (
            round((self.width_cm + self.margin_left_cm + self.margin_right_cm) * self.dpi / 2.54),
            round((self.height_cm + self.margin_top_cm + self.margin_bottom_cm) * self.dpi / 2.54),
        )


@dataclass
class JobResult:
    source: Optional[Path] = None
    output: Optional[Path] = None
    backend_used: str = ""
    rotation_applied: int = 0
    warnings: list[str] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.output is not None and not any(self.warnings)
