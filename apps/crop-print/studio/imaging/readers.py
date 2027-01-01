"""Page-aware input for Crop Print. Readers return detached RGB pixels."""
from contextlib import contextmanager
from dataclasses import dataclass
import math
from pathlib import Path
from threading import Lock

from PIL import Image, ImageOps

from studio.config import MAX_SOURCE_PIXELS, RAW_EXTENSIONS, SUPPORTED_EXTENSIONS
from studio.detect.types import DocumentScanError

PDF_DPI = 300
MAX_PAGES = 500
_pdf_lock = Lock()  # PDFium must not run concurrently, even on different files.
_heif_lock = Lock()
_heif_ready = False


@dataclass(frozen=True)
class SourcePage:
    path: Path
    index: int = 0
    count: int = 1

    @property
    def label(self):
        return f"Trang {self.index + 1}/{self.count} · " if self.count > 1 else ""

    @property
    def suffix(self):
        return f"_p{self.index + 1:03d}" if self.count > 1 else ""


@dataclass
class DecodedPage:
    image: Image.Image
    format: str
    dpi: tuple | None = None
    alpha: Image.Image | None = None


def _check(width, height):
    if min(width, height) < 20:
        raise DocumentScanError("Ảnh quá nhỏ để xử lý.")
    if width * height > MAX_SOURCE_PIXELS:
        raise DocumentScanError(f"Ảnh nguồn {width}×{height}px vượt giới hạn {MAX_SOURCE_PIXELS / 1e6:.0f} MP.")


@contextmanager
def _pdf(path):
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:
        raise DocumentScanError("Thiếu pypdfium2. Cập nhật thư viện Crop Print.") from exc
    with _pdf_lock:
        try:
            doc = pdfium.PdfDocument(path)
        except pdfium.PdfiumError as exc:
            raise DocumentScanError("Không mở được PDF. Kiểm tra mật khẩu hoặc tệp bị hỏng.") from exc
        try:
            yield doc
        finally:
            doc.close()


def pages(path):
    path = Path(path)
    ext = path.suffix.lower()
    count = 1
    if ext == ".pdf":
        with _pdf(path) as doc:
            count = len(doc)
    elif ext in (".tif", ".tiff"):
        with Image.open(path) as image:
            if image.format == "TIFF":
                while count <= MAX_PAGES:
                    try:
                        image.seek(count)
                    except EOFError:
                        break
                    count += 1
    if not 1 <= count <= MAX_PAGES:
        raise DocumentScanError(f"Tệp cần có từ 1 đến {MAX_PAGES} trang. Hãy chia nhỏ tệp.")
    return [SourcePage(path, i, count) for i in range(count)]


def _render_pdf(src):
    with _pdf(src.path) as doc:
        if not 0 <= src.index < len(doc):
            raise DocumentScanError("Trang PDF không còn tồn tại.")
        page = doc[src.index]
        try:
            scale = PDF_DPI / 72
            _check(*(math.ceil(v * scale) for v in page.get_size()))
            bitmap = page.render(scale=scale, draw_annots=True)
            try:
                image = bitmap.to_pil().convert("RGB")
            finally:
                bitmap.close()
        finally:
            page.close()
    return DecodedPage(image, "PDF", (PDF_DPI, PDF_DPI))


def _enable_heif():
    global _heif_ready
    with _heif_lock:
        if not _heif_ready:
            try:
                from pillow_heif import register_heif_opener
            except ImportError as exc:
                raise DocumentScanError("Thiếu pillow-heif. Cập nhật thư viện Crop Print.") from exc
            register_heif_opener()
            _heif_ready = True


def _raw(path):
    try:
        import rawpy
    except ImportError as exc:
        raise DocumentScanError("Đọc RAW cần cài requirements-raw.txt vào môi trường Crop Print.") from exc
    with rawpy.imread(str(path)) as raw:
        _check(raw.sizes.raw_width, raw.sizes.raw_height)
        pixels = raw.postprocess(use_camera_wb=True, output_bps=8)
    _check(pixels.shape[1], pixels.shape[0])
    return DecodedPage(Image.fromarray(pixels), "RAW")


def decode(source):
    src = source if isinstance(source, SourcePage) else SourcePage(Path(source))
    path = src.path
    ext = path.suffix.lower()
    if not path.is_file():
        raise DocumentScanError(f"Không tìm thấy file ảnh: {path}")
    if ext not in SUPPORTED_EXTENSIONS:
        raise DocumentScanError("Định dạng ảnh chưa được hỗ trợ.")
    if not 0 <= src.index < src.count:
        raise DocumentScanError("Số trang không hợp lệ.")
    try:
        if ext == ".pdf":
            return _render_pdf(src)
        if ext in RAW_EXTENSIONS:
            return _raw(path)
        if ext in (".heic", ".heif"):
            _enable_heif()
        with Image.open(path) as image:
            fmt = image.format
            if src.index:
                if fmt != "TIFF":
                    raise DocumentScanError("Chỉ hỗ trợ nhiều trang cho PDF và TIFF.")
                image.seek(src.index)
            _check(*image.size)
            dpi = image.info.get("dpi")
            oriented = ImageOps.exif_transpose(image)
            if "A" in oriented.getbands() or "transparency" in oriented.info:
                rgba = oriented.convert("RGBA")
                alpha = rgba.getchannel("A")
                rgb = Image.new("RGB", rgba.size, "white")
                rgb.paste(rgba, mask=alpha)
                return DecodedPage(rgb, fmt, dpi, alpha)
            return DecodedPage(oriented.convert("RGB"), fmt, dpi)
    except DocumentScanError:
        raise
    except Exception as exc:
        raise DocumentScanError(f"Không thể đọc ảnh: {exc}") from exc
