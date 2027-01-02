"""Shared length conversions. Never use a rounded preview as the next source."""
from fractions import Fraction
from math import isfinite

UNITS = ("cm", "mm", "px")
PAPER = ("cv_w", "cv_h")
LENGTHS = PAPER + ("slot_w", "slot_h", "margin_left", "margin_top",
                   "margin_right", "margin_bottom", "gap_x", "gap_y")


def convert(value, source, target, dpi):
    if source not in UNITS or target not in UNITS:
        raise ValueError("Đơn vị phải là cm, mm hoặc px.")
    if not 10 <= dpi <= 2400:
        raise ValueError("DPI phải trong khoảng 10–2400.")
    value = float(str(value).strip().replace(",", "."))
    if not isfinite(value):
        raise ValueError("Kích thước không hợp lệ.")
    factors = {"cm": 10, "mm": 1, "px": Fraction(254, 10*dpi)}
    return float(Fraction(str(value)) * factors[source] / factors[target])


def display(value):
    return f"{value:.6f}".rstrip("0").rstrip(".")


def read_length(field):
    text = field.text().strip()
    if text == field.property("convertedText"):
        return field.property("convertedValue")
    return float(text.replace(",", "."))


def write_length(field, value, unit):
    if unit == "px" and abs(value) >= 1:
        text = display(round(value, 1 if abs(value) >= 1000 else 2))
    else:
        text = display(value)
    if not field.property("tracksConversion"):
        field.setProperty("tracksConversion", True)
        field.textEdited.connect(lambda _: field.setProperty("convertedText", None))
    field.setProperty("convertedText", text)
    field.setProperty("convertedValue", value)
    field.setText(text)
    field.setCursorPosition(0)


def bind_formula(text, source, target):
    """Pin implicit dimensions before changing the editor's default unit."""
    if not text or source == target:
        return text
    from studio.layout.visual import Parser, encode
    root = Parser(text).parse()
    if all("unit" in node.attrs for node in root.children):
        return text
    for node in root.children:
        node.attrs.setdefault("unit", source)
    return encode(root)
