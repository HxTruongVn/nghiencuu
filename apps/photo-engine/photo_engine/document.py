"""Raster document model replacing Photoshop's three-layer safety policy."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from PIL import Image


@dataclass
class DocumentStep:
    name: str
    image: Image.Image
    metadata: dict = field(default_factory=dict)


class ImageDocument:
    """Keep immutable source/backup snapshots and a working history.

    Photoshop's TOP/MIDDLE/BOTTOM layers are represented by snapshots. The
    working image is the only mutable state; source and backup are never
    passed to a backend for mutation.
    """

    def __init__(self, image: Image.Image, source_path: str | None = None) -> None:
        self.source_path = source_path
        self.original = image.convert("RGBA").copy()
        self.backup = self.original.copy()
        self.working = self.original.copy()
        self.history: list[DocumentStep] = []
        self._cursor = -1

    def apply(self, name: str, image: Image.Image, metadata: dict | None = None) -> Image.Image:
        if self._cursor < len(self.history) - 1:
            self.history = self.history[: self._cursor + 1]
        self.working = image.convert("RGBA").copy()
        self.history.append(DocumentStep(name, self.working.copy(), metadata or {}))
        self._cursor = len(self.history) - 1
        return self.working.copy()

    def undo(self) -> Image.Image:
        if self._cursor < 0:
            self.working = self.original.copy()
        else:
            self._cursor -= 1
            self.working = self.original.copy() if self._cursor < 0 else self.history[self._cursor].image.copy()
        return self.working.copy()

    def redo(self) -> Image.Image:
        if self._cursor + 1 < len(self.history):
            self._cursor += 1
            self.working = self.history[self._cursor].image.copy()
        return self.working.copy()

    def reset(self) -> Image.Image:
        self.history.clear()
        self._cursor = -1
        self.working = self.original.copy()
        return self.working.copy()

    def export(self) -> Image.Image:
        return self.working.copy()

    def unchanged_outside(self, mask: Image.Image, tolerance: int = 0) -> bool:
        """Check the working image against original outside a nonzero mask."""
        from PIL import ImageChops
        inverse = ImageChops.invert(mask.convert("L"))
        diff = ImageChops.difference(self.original.convert("RGBA"), self.working.convert("RGBA"))
        if tolerance:
            diff = diff.point(lambda value: 0 if value <= tolerance else 255)
        changed = diff.convert("L")
        return ImageChops.multiply(changed, inverse).getbbox() is None
