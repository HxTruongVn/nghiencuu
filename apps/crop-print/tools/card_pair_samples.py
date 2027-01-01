"""Read local training pairs in memory. Never extract or upload the source archive."""
import argparse
import io
import json
from pathlib import Path
import zipfile

import numpy as np
from PIL import Image, ImageOps

DATA = Path(__file__).resolve().parents[1] / "research" / "card-pairs" / "reference-8e945ca.json"


def _rgb(image, expected):
    if list(image.size) != expected:
        raise ValueError("Kích thước khác bộ mẫu. Kiểm tra lại thứ tự ZIP.")
    return np.array(image.convert("RGB"))


def _read(archive, entries, row, dpi):
    entry = entries[row["entry"]]
    if entry.file_size > 32 * 1024**2:
        raise ValueError("Tệp không khớp bộ mẫu.")
    data = archive.read(entry)
    if entry.filename.lower().endswith(".pdf"):
        import pypdfium2
        with pypdfium2.PdfDocument(data) as doc:
            if len(doc) != 2:
                raise ValueError("Số trang PDF không đúng.")
            page = doc[row["page"]]
            try:
                size = np.ceil(np.array(page.get_size()) * (dpi / 72)).tolist()
                if size != row["size"]:
                    raise ValueError("Sai kích thước PDF.")
                bitmap = page.render(scale=dpi / 72)
                try:
                    return _rgb(bitmap.to_pil(), row["size"])
                finally:
                    bitmap.close()
            finally:
                page.close()
    with Image.open(io.BytesIO(data), formats=["JPEG"]) as im:
        if im.width * im.height > 120_000_000:
            raise ValueError("Ảnh vượt giới hạn.")
        return _rgb(ImageOps.exif_transpose(im), row["size"])


def samples(path=None):
    """Yield RGB uint8, pair flag and approximate reference quads (None if unlabeled)."""
    if path is None:
        from tools.card_synthetic import samples as synthetic
        yield from synthetic()
        return
    manifest = json.loads(DATA.read_text(encoding="utf-8"))
    with zipfile.ZipFile(path) as archive:
        entries = [item for item in archive.infolist() if not item.is_dir()]
        if len(entries) != 30 or not entries[1].filename.lower().endswith(".pdf"):
            raise ValueError("Cần ZIP gốc đúng thứ tự, gồm 29 JPEG và một PDF.")
        for row in manifest["records"]:
            image = _read(archive, entries, row, manifest["pdf_dpi"])
            regions = row.get("regions")
            quads = np.float32([r["reference_xy"] for r in regions]) if regions else None
            yield image, row["pair"], quads


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", nargs="?", type=Path)
    args = parser.parse_args()
    print("Mẫu mô phỏng" if args.archive is None else "Đối chiếu nguồn cục bộ")
    pages = pairs = boxes = 0
    for image, pair, quads in samples(args.archive):
        pages += 1
        pairs += int(pair)
        boxes += 0 if quads is None else len(quads)
        del image
    print(f"{pages} ảnh/trang, {pairs} cặp, {boxes} khung tham chiếu.")
