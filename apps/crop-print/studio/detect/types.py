from __future__ import annotations

from dataclasses import dataclass
import numpy as np


@dataclass
class DetectionResult:
    image: np.ndarray
    points: np.ndarray
    confidence: float
    score: float
    method: str
    template_name: str
    dpi: int = 300


class DocumentScanError(RuntimeError):
    pass
