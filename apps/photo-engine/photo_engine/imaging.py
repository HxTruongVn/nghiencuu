"""Pillow/OpenCV primitives used by the standalone workflows."""
from __future__ import annotations

from pathlib import Path
from typing import Iterable

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

try:
    import cv2
    import numpy as np
except ImportError:  # pragma: no cover - optional dependency
    cv2 = None
    np = None


def open_image(path: str | Path) -> Image.Image:
    """Open an image, apply EXIF orientation, and normalize to RGBA."""
    with Image.open(path) as image:
        return ImageOps.exif_transpose(image).convert("RGBA")


def save_image(image: Image.Image, path: str | Path, dpi: int = 300) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    ext = output.suffix.lower()
    if ext in {".jpg", ".jpeg"}:
        image.convert("RGB").save(output, quality=95, dpi=(dpi, dpi), optimize=True)
    elif ext in {".tif", ".tiff"}:
        image.save(output, compression="tiff_lzw", dpi=(dpi, dpi))
    else:
        image.save(output, dpi=(dpi, dpi))
    return output


def orientation(size: tuple[int, int]) -> str:
    w, h = size
    if w == h:
        return "square"
    return "landscape" if w > h else "portrait"


def rotate_to_target(image: Image.Image, target_orientation: str) -> tuple[Image.Image, int]:
    source_orientation = orientation(image.size)
    if source_orientation == "square" or target_orientation == "square":
        return image, 0
    if source_orientation == target_orientation:
        return image, 0
    return image.rotate(90, expand=True, resample=Image.Resampling.BICUBIC), 90


def centered_crop(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    w, h = image.size
    tw, th = size
    left = max(0, (w - tw) // 2)
    top = max(0, (h - th) // 2)
    return image.crop((left, top, left + min(tw, w), top + min(th, h)))


def centered_expand(image: Image.Image, size: tuple[int, int], fill=(0, 0, 0, 0)) -> tuple[Image.Image, tuple[int, int]]:
    tw, th = size
    canvas = Image.new("RGBA", (tw, th), fill)
    left = (tw - image.width) // 2
    top = (th - image.height) // 2
    canvas.alpha_composite(image, (left, top))
    return canvas, (left, top)


def scale_cover(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    tw, th = size
    scale = max(tw / image.width, th / image.height)
    resized = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))), Image.Resampling.LANCZOS)
    return centered_crop(resized, size)


def scale_contain(image: Image.Image, size: tuple[int, int], fill=(0, 0, 0, 0)) -> Image.Image:
    tw, th = size
    scale = min(tw / image.width, th / image.height)
    resized = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))), Image.Resampling.LANCZOS)
    canvas, _ = centered_expand(resized, size, fill)
    return canvas


def hybrid_resize(image: Image.Image, size: tuple[int, int], ratio: float) -> tuple[Image.Image, tuple[int, int], tuple[int, int]]:
    """Return resized image, cropped size, and original size before crop.

    ratio=0 preserves all source content and may require canvas expansion;
    ratio=1 fills the target and may crop.  The interpolation is geometric,
    independent of the chosen inpainting backend.
    """
    ratio = max(0.0, min(1.0, ratio))
    tw, th = size
    fit_scale = min(tw / image.width, th / image.height)
    crop_scale = max(tw / image.width, th / image.height)
    scale = fit_scale + (crop_scale - fit_scale) * ratio
    resized = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))), Image.Resampling.LANCZOS)
    visible = centered_crop(resized, (min(tw, resized.width), min(th, resized.height)))
    return visible, visible.size, resized.size


def border_mask(size: tuple[int, int], inner_box: tuple[int, int, int, int], margin: int = 0) -> Image.Image:
    mask = Image.new("L", size, 255)
    left, top, right, bottom = inner_box
    left += margin
    top += margin
    right -= margin
    bottom -= margin
    if right > left and bottom > top:
        ImageDraw.Draw(mask).rectangle((left, top, right - 1, bottom - 1), fill=0)
    return mask


def detect_border_depth(image: Image.Image, tolerance: int = 10, max_fraction: float = 0.10) -> int:
    """Approximate caf_library.detectBorder using RGB samples.

    The original scans a maximum of 10% of the short edge and checks eight
    points per depth.  Here all samples are read from the RGBA raster.
    """
    rgb = image.convert("RGB")
    w, h = rgb.size
    limit = max(1, int(min(w, h) * max_fraction))
    reference = rgb.getpixel((0, 0))
    points_fn = lambda i: ((i, i), (w // 2, i), (w - 1 - i, i), (i, h // 2),
                           (w - 1 - i, h // 2), (i, h - 1 - i),
                           (w // 2, h - 1 - i), (w - 1 - i, h - 1 - i))
    for depth in range(limit):
        if any(max(abs(a - b) for a, b in zip(rgb.getpixel(p), reference)) > tolerance for p in points_fn(depth)):
            return depth
    return 0


def rounded_mask(size: tuple[int, int], radius: int) -> Image.Image:
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius=max(0, radius), fill=255)
    return mask


def apply_mask(image: Image.Image, mask: Image.Image) -> Image.Image:
    out = image.convert("RGBA").copy()
    out.putalpha(ImageChops.multiply(out.getchannel("A"), mask.convert("L")))
    return out


def draw_inside_stroke(image: Image.Image, width: int, color: tuple[int, int, int, int], radius: int = 0) -> Image.Image:
    out = image.convert("RGBA").copy()
    draw = ImageDraw.Draw(out)
    for offset in range(max(0, width)):
        box = (offset, offset, out.width - 1 - offset, out.height - 1 - offset)
        if box[2] <= box[0] or box[3] <= box[1]:
            break
        if radius > 0:
            draw.rounded_rectangle(box, radius=max(0, radius - offset), outline=color, width=1)
        else:
            draw.rectangle(box, outline=color, width=1)
    return out


def add_shadow(canvas: Image.Image, layer: Image.Image, xy: tuple[int, int], blur: int, opacity: int, offset: tuple[int, int] = (0, 0)) -> Image.Image:
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    alpha = layer.getchannel("A").point(lambda value: round(value * max(0, min(100, opacity)) / 100))
    shadow_layer = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    shadow_layer.putalpha(alpha)
    shadow.alpha_composite(shadow_layer, (xy[0] + offset[0], xy[1] + offset[1]))
    shadow = shadow.filter(ImageFilter.GaussianBlur(max(0, blur)))
    out = canvas.copy().convert("RGBA")
    out.alpha_composite(shadow)
    out.alpha_composite(layer, xy)
    return out


def inpaint_with_opencv(image: Image.Image, mask: Image.Image, mode: str = "telea", radius: int = 5) -> Image.Image:
    if cv2 is None or np is None:
        raise RuntimeError("OpenCV is required for the selected inpaint backend")
    rgb = np.array(image.convert("RGB"))
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    mask_arr = np.array(mask.convert("L"), dtype=np.uint8)
    method = cv2.INPAINT_NS if mode.lower() in {"ns", "navier-stokes"} else cv2.INPAINT_TELEA
    result = cv2.inpaint(bgr, mask_arr, max(1, radius), method)
    return Image.fromarray(cv2.cvtColor(result, cv2.COLOR_BGR2RGB), "RGB").convert("RGBA")
