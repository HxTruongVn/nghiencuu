"""Replaceable image backends.

The workflows depend on these small interfaces instead of importing Photoshop
or calling a particular AI library directly.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from PIL import Image

from .imaging import inpaint_with_opencv


class InpaintBackend(Protocol):
    name: str

    def fill(self, image: Image.Image, mask: Image.Image) -> Image.Image:
        ...


@dataclass
class OpenCVInpaintBackend:
    mode: str = "telea"
    radius: int = 5
    name: str = "opencv-telea"

    def __post_init__(self) -> None:
        self.mode = self.mode.lower()
        self.name = "opencv-ns" if self.mode in {"ns", "navier-stokes"} else "opencv-telea"

    def fill(self, image: Image.Image, mask: Image.Image) -> Image.Image:
        return inpaint_with_opencv(image, mask, self.mode, self.radius)


@dataclass
class EdgeExtendBackend:
    name: str = "edge-extend"

    def fill(self, image: Image.Image, mask: Image.Image) -> Image.Image:
        """Deterministic no-op fallback for already seeded canvas images."""
        return image.convert("RGBA")


@dataclass
class NoopBackend:
    name: str = "none"

    def fill(self, image: Image.Image, mask: Image.Image) -> Image.Image:
        return image.convert("RGBA")


def make_inpaint_backend(name: str, radius: int = 5) -> InpaintBackend:
    normalized = name.lower().replace("_", "-")
    if normalized in {"telea", "opencv", "opencv-telea"}:
        return OpenCVInpaintBackend("telea", radius)
    if normalized in {"ns", "opencv-ns", "navier-stokes"}:
        return OpenCVInpaintBackend("ns", radius)
    if normalized in {"edge", "edge-extend", "none"}:
        return EdgeExtendBackend() if normalized != "none" else NoopBackend()
    raise ValueError(f"Unknown inpaint backend: {name}")
