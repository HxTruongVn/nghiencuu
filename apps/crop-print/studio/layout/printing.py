from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from PIL import Image


def list_printers():
    try:
        import win32print
        flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
        return [p[2] for p in win32print.EnumPrinters(flags)]
    except Exception:
        return []


def default_printer() -> str:
    try:
        import win32print
        return win32print.GetDefaultPrinter()
    except Exception:
        return ""


def print_dialog(path):
    if sys.platform.startswith("win"):
        os.startfile(str(path), "print")
    else:
        subprocess.run(["lp", str(path)], check=False)


def print_exact(path, printer: str, copies: int, dpi: int):
    if not 1 <= int(copies) <= 999:
        raise ValueError("Số bản in phải nằm trong khoảng 1–999.")
    if not 10 <= int(dpi) <= 2400:
        raise ValueError("DPI in phải nằm trong khoảng 10–2400.")

    import win32ui
    from PIL import ImageWin

    with Image.open(path) as im:
        img = im.convert("RGB")

    hdc = win32ui.CreateDC()
    try:
        hdc.CreatePrinterDC(printer)
        lx = hdc.GetDeviceCaps(88)
        ly = hdc.GetDeviceCaps(90)
        printable_w = hdc.GetDeviceCaps(8)
        printable_h = hdc.GetDeviceCaps(10)
        if min(lx, ly, printable_w, printable_h) <= 0:
            raise RuntimeError("Driver máy in trả về thông số vùng in không hợp lệ.")
        w = round(img.width / dpi * lx)
        h = round(img.height / dpi * ly)
        if w > printable_w or h > printable_h:
            raise RuntimeError(
                f"Ảnh cần vùng in {w}×{h}px, nhưng máy in chỉ hỗ trợ {printable_w}×{printable_h}px."
            )
        dib = ImageWin.Dib(img)
        doc_started = False
        try:
            hdc.StartDoc(Path(path).name)
            doc_started = True
            for _ in range(copies):
                hdc.StartPage()
                dib.draw(hdc.GetHandleOutput(), (0, 0, w, h))
                hdc.EndPage()
            hdc.EndDoc()
            doc_started = False
        finally:
            if doc_started:
                try:
                    hdc.AbortDoc()
                except Exception:
                    pass
    finally:
        hdc.DeleteDC()
