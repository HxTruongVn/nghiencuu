from __future__ import annotations

import os
import math
import uuid
from pathlib import Path
from typing import Optional
import cv2
import numpy as np
from PIL import Image
from PIL import ImageOps
from studio.config import MAX_OUTPUT_DIMENSION, MAX_OUTPUT_PIXELS, MAX_SOURCE_PIXELS, SUPPORTED_EXTENSIONS, TEMPLATE_DIMENSIONS_MM
from studio.detect.geometry import Candidate, _ensure_image, order_points
from studio.detect.types import DocumentScanError


def _safe_output_size(
    width: float,
    height: float,
    max_dimension: int = MAX_OUTPUT_DIMENSION,
) -> tuple[int, int]:
    if not math.isfinite(float(width)) or not math.isfinite(float(height)):
        raise DocumentScanError("Kích thước đầu ra không hợp lệ.")
    output_width = int(round(width))
    output_height = int(round(height))
    if output_width < 2 or output_height < 2:
        raise DocumentScanError("Kích thước đầu ra phải lớn hơn hoặc bằng 2 px.")
    if max(output_width, output_height) > max_dimension:
        raise DocumentScanError(
            f"Kích thước xuất {output_width}×{output_height}px vượt giới hạn {max_dimension}px/cạnh."
        )
    total_pixels = output_width * output_height
    if total_pixels > MAX_OUTPUT_PIXELS:
        raise DocumentScanError(
            f"Ảnh đầu ra có {total_pixels / 1_000_000:.1f} MP, vượt giới hạn {MAX_OUTPUT_PIXELS / 1_000_000:.0f} MP."
        )
    return output_width, output_height


def expand_quad(points: np.ndarray | list[list[float]], margin_percent: float) -> np.ndarray:
    if not np.isfinite(margin_percent) or margin_percent < 0 or margin_percent > 50:
        raise DocumentScanError("Vùng lân cận phải nằm trong khoảng 0–50%.")
    rect = order_points(points)
    if margin_percent == 0:
        return rect
    center = rect.mean(axis=0)
    factor = 1.0 + float(margin_percent) / 100.0
    return (center + (rect - center) * factor).astype(np.float32)


def crop_and_warp(
    image: np.ndarray,
    points: np.ndarray | list[list[float]],
    template_name: str = "A4",
    dpi: int = 300,
    max_output_dimension: int = MAX_OUTPUT_DIMENSION,
    target_size: Optional[tuple[int, int]] = None,
    adjustments=None,
) -> np.ndarray:
    _ensure_image(image)
    if dpi < 10 or dpi > 2400:
        raise DocumentScanError("DPI phải nằm trong khoảng 10 đến 2400.")

    rect = order_points(points)
    top_width = float(np.linalg.norm(rect[1] - rect[0]))
    bottom_width = float(np.linalg.norm(rect[2] - rect[3]))
    left_height = float(np.linalg.norm(rect[3] - rect[0]))
    right_height = float(np.linalg.norm(rect[2] - rect[1]))

    source_width = max(top_width, bottom_width)
    source_height = max(left_height, right_height)
    if source_width < 2 or source_height < 2:
        raise DocumentScanError("Tứ giác tài liệu quá nhỏ hoặc bị suy biến.")

    if target_size is not None:
        if len(target_size) != 2 or target_size[0] <= 0 or target_size[1] <= 0:
            raise DocumentScanError("Kích thước mục tiêu phải là hai số nguyên dương.")
        target_width, target_height = _safe_output_size(
            target_size[0], target_size[1], max_output_dimension
        )
    elif template_name == "Original ratio":
        target_width, target_height = _safe_output_size(
            source_width, source_height, max_output_dimension
        )
    else:
        if template_name not in TEMPLATE_DIMENSIONS_MM:
            raise DocumentScanError(f"Template không được hỗ trợ: {template_name}")
        short_mm, long_mm = TEMPLATE_DIMENSIONS_MM[template_name]
        landscape = source_width >= source_height
        width_mm = long_mm if landscape else short_mm
        height_mm = short_mm if landscape else long_mm
        px_width = (width_mm / 25.4) * float(dpi)
        px_height = (height_mm / 25.4) * float(dpi)
        target_width, target_height = _safe_output_size(
            px_width, px_height, max_output_dimension
        )

    destination = np.array(
        [
            [0, 0],
            [target_width - 1, 0],
            [target_width - 1, target_height - 1],
            [0, target_height - 1],
        ],
        dtype=np.float32,
    )

    try:
        matrix = cv2.getPerspectiveTransform(rect, destination)
        interp = cv2.INTER_CUBIC if target_width >= source_width else cv2.INTER_AREA
        result = cv2.warpPerspective(
            image,
            matrix,
            (target_width, target_height),
            flags=interp,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=(255,255,255,255),
        )
    except cv2.error as exc:
        raise DocumentScanError(f"Không thể hiệu chỉnh phối cảnh: {exc}") from exc

    if result is None or result.size == 0:
        raise DocumentScanError("Kết quả crop rỗng.")
    if adjustments and any(adjustments):
        result=adjust_image(result,*adjustments)
        h,w=image.shape[:2]
        if (rect<0).any() or (rect>[w-1,h-1]).any():
            valid=cv2.warpPerspective(np.ones((h,w),np.uint8),matrix,
                    (target_width,target_height),flags=cv2.INTER_NEAREST,
                    borderMode=cv2.BORDER_CONSTANT,borderValue=0)
            result[valid==0]=255
    return result


def read_image(path: str | Path) -> np.ndarray:
    image_path = Path(path)
    if not image_path.is_file():
        raise DocumentScanError(f"Không tìm thấy file ảnh: {image_path}")
    if image_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise DocumentScanError("Định dạng ảnh chưa được hỗ trợ.")

    try:
        with Image.open(image_path) as pil:
            width, height = pil.size
            if width < 20 or height < 20:
                raise DocumentScanError("Ảnh quá nhỏ để xử lý.")
            if width * height > MAX_SOURCE_PIXELS:
                raise DocumentScanError(
                    f"Ảnh nguồn {width}×{height}px vượt giới hạn {MAX_SOURCE_PIXELS / 1_000_000:.0f} MP."
                )
            pil = ImageOps.exif_transpose(pil)
            rgb = np.asarray(pil.convert("RGB"), dtype=np.uint8)
        image = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    except DocumentScanError:
        raise
    except Exception as exc:
        raise DocumentScanError(f"Không thể đọc ảnh: {exc}") from exc

    _ensure_image(image)
    return image


def unique_output_path(path: Path) -> Path:
    path = Path(path)
    if not path.exists():
        return path
    for index in range(2, 10000):
        candidate = path.with_name(f"{path.stem}_{index:02d}{path.suffix}")
        if not candidate.exists():
            return candidate
    raise FileExistsError(f"Không tìm được tên file trống cho: {path}")


def atomic_pil_save(image: Image.Image, path: Path, image_format=None, **save_kwargs):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f".{path.stem}.{uuid.uuid4().hex}{path.suffix}")
    try:
        if image_format:
            image.save(temp_path, format=image_format, **save_kwargs)
        else:
            image.save(temp_path, **save_kwargs)
        os.replace(temp_path, path)
    finally:
        if temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass


def write_image(path: str | Path, image: np.ndarray, dpi: int = 300) -> None:
    _ensure_image(image)
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    extension = output_path.suffix.lower() or ".jpg"
    if extension not in SUPPORTED_EXTENSIONS:
        raise DocumentScanError("Định dạng file đầu ra chưa được hỗ trợ.")

    try:
        if image.ndim == 2:
            pil_img = Image.fromarray(image)
        else:
            rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
            pil_img = Image.fromarray(rgb)

        save_kwargs: dict = {"dpi": (int(dpi), int(dpi))}
        if extension in (".jpg", ".jpeg"):
            save_kwargs["quality"] = 95
            save_kwargs["subsampling"] = 0

        atomic_pil_save(pil_img, output_path, **save_kwargs)
    except (OSError, ValueError) as exc:
        raise DocumentScanError(f"Không thể lưu ảnh: {exc}") from exc

    if not output_path.is_file() or output_path.stat().st_size == 0:
        raise DocumentScanError("File đầu ra không được tạo hoặc có kích thước bằng 0.")


def adjust_image(img: np.ndarray, brightness: int = 0, contrast: int = 0, auto: bool = False) -> np.ndarray:
    if img is None or (brightness == 0 and contrast == 0 and not auto):
        return img
    x = np.arange(256, dtype=np.float32)
    if auto:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
        lo, hi = np.percentile(gray, (1, 99))
        if hi - lo > 10:
            x = (x - lo) * (255.0 / (hi - lo))
    c = max(-100, min(100, contrast)) * 1.2
    factor = (259.0 * (c + 255.0)) / (255.0 * (259.0 - c))
    x = factor * (x - 128.0) + 128.0 + max(-100, min(100, brightness)) * 1.0
    lut = np.clip(x, 0, 255).astype(np.uint8)
    return cv2.LUT(img, lut)


def read_rotated(path, rot: int = 0) -> np.ndarray:
    """Đọc ảnh rồi xoay theo chiều kim đồng hồ `rot` độ (bội số của 90)."""
    img = read_image(path)
    return np.ascontiguousarray(np.rot90(img, -(rot // 90) % 4)) if rot % 360 else img


def full_quad(shape) -> np.ndarray:
    h, w = shape[:2]
    return np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], dtype=np.float32)


def full_candidate(shape, score: float, method: str) -> Candidate:
    cand = Candidate(full_quad(shape), score, method)
    cand.adj = score
    return cand
