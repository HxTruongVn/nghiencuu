"""Bounded coordinate grammar. Layout is measured in mm until final rasterization."""
from dataclasses import dataclass
from fractions import Fraction
import re

EXAMPLE = ("A1(A1(A1=(3*4);B1=(3*4))[colGap=0.2];\n"
           "   A2(A1=(4*6);B1=(4*6))[colGap=0.3])\n"
           "[rowGap=0.5;padding=0.5;unit=cm]")
ADDRESS = r"[A-Za-z]{1,4}[1-9][0-9]{0,4}"
NUMBER = r"(?:[0-9]{1,6}(?:\.[0-9]{1,6})?|\.[0-9]{1,6})"


def position(address):
    col = 0
    letters, row = re.fullmatch(r"([A-Z]+)([0-9]+)", address).groups()
    for c in letters:
        col = col * 26 + ord(c) - 64
    return int(row), col


@dataclass
class Node:
    name: str
    children: list
    size: tuple
    attrs: dict


class Parser:
    def __init__(self, source):
        if not isinstance(source, str) or len(source) > 32000:
            raise ValueError("Công thức tối đa 32.000 ký tự.")
        self.text = source
        self.pos = self.count = 0

    def take(self, pattern, optional=False):
        match = re.compile(r"\s*(" + pattern + ")").match(self.text, self.pos)
        if match:
            self.pos = match.end()
            return match[1]
        if not optional:
            raise ValueError(f"Sai cú pháp tại ký tự {self.pos+1}.")

    def group(self, depth=1):
        if depth > 32:
            raise ValueError("Công thức tối đa 32 cấp.")
        nodes = {}
        while True:
            self.count += 1
            if self.count > 1000:
                raise ValueError("Tối đa 1.000 ô và nhóm.")
            name = self.take(ADDRESS).upper()
            if name in nodes:
                raise ValueError(f"Trùng tọa độ {name} trong cùng nhóm.")
            leaf = self.take("=", True)
            self.take(r"\(")
            children, size, attrs = [], (), {}
            if leaf:
                w = self.take(NUMBER)
                self.take(r"\*")
                size = Fraction(w), Fraction(self.take(NUMBER))
                if min(size) <= 0:
                    raise ValueError(f"{name} cần kích thước dương.")
            else:
                children = self.group(depth+1)
            self.take(r"\)")
            if self.take(r"\[", True):
                while True:
                    key = self.take("[a-zA-Z]+")
                    if key in attrs or (leaf and key not in ("unit", "x", "y")):
                        raise ValueError(f"Thuộc tính không hợp lệ hoặc bị lặp ở {name}: {key}")
                    self.take("=")
                    patterns = {"unit": "mm|cm|px", "hideMode": "collapse|reserve",
                                "hideCols": "[A-Za-z]{1,4}", "hideRows": "[1-9][0-9]{0,4}",
                                "hideSlots": ADDRESS}
                    if key in ("padding", "gap", "colGap", "rowGap", "x", "y"):
                        attrs[key] = Fraction(self.take(NUMBER))
                    elif key in patterns:
                        attrs[key] = self.take(r"[^;\]]+").strip()
                    else:
                        raise ValueError(f"Thuộc tính chưa hỗ trợ: {key}")
                    if not self.take(";", True):
                        break
                self.take(r"\]")
            nodes[name] = Node(name, children, size, attrs)
            if not self.take(";", True):
                return [nodes[n] for n in sorted(nodes, key=position)]

    def parse(self):
        nodes = self.group()
        if self.text[self.pos:].strip():
            raise ValueError(f"Dư ký tự sau vị trí {self.pos}.")
        return Node("", nodes, (), {})


def hidden(children, attrs):
    names = {child.name for child in children}
    result = set()
    for key, pattern, axis in (("hideRows", r"[1-9][0-9]{0,4}", 0),
                               ("hideCols", r"[A-Z]{1,4}", 1),
                               ("hideSlots", ADDRESS, None)):
        if key not in attrs:
            continue
        for item in attrs[key].upper().split(","):
            parts = [p.strip() for p in item.split(":")]
            if len(parts) > 2 or not all(re.fullmatch(pattern, p) for p in parts):
                raise ValueError(f"Sai {key}: {item}")
            def limits(p):
                return position(p if axis is None else ("A"+p if axis == 0 else p+"1"))
            lo, hi = limits(parts[0]), limits(parts[-1])
            axes = (0, 1) if axis is None else (axis,)
            found = {n for n in names if all(lo[k] <= position(n)[k] <= hi[k] for k in axes)}
            if not found:
                raise ValueError(f"Không có vùng {item} trong nhóm.")
            result.update(found)
    return result


def starts(tracks, gap, pad):
    cursor, origins = pad, {}
    for index in sorted(tracks):
        origins[index] = cursor
        cursor += tracks[index] + gap
    return origins, cursor-gap+pad if tracks else 0


def measure(node, prefix, unit, factors):
    a = node.attrs
    unit = a.get("unit", unit)
    if unit not in factors:
        raise ValueError("Đơn vị phải là cm, mm hoặc px.")
    factor = factors[unit]
    path = "/".join(filter(None, (prefix, node.name)))
    if node.size:
        w, h = (v*factor for v in node.size)
        return w, h, [(path, 0, 0, w, h, True)]
    mode = a.get("hideMode", "collapse")
    if mode not in ("reserve", "collapse"):
        raise ValueError("hideMode phải là reserve hoặc collapse.")
    masked = hidden(node.children, a)
    widths, heights, boxes = {}, {}, []
    for child in node.children:
        row, col = position(child.name)
        w, h, leaves = measure(child, path, unit, factors)
        visible = child.name not in masked
        if (visible or mode == "reserve") and w and h:
            widths[col] = max(w, widths.get(col, 0))
            heights[row] = max(h, heights.get(row, 0))
        boxes.append((row, col, visible, w, h, leaves))
    if any("x" in child.attrs or "y" in child.attrs for child in node.children):
        if node.name:
            raise ValueError("Tọa độ x,y chỉ dùng ở cấp ngoài cùng.")
        placed, slots = [], []
        for child, (_,_,_,w,h,leaves) in zip(node.children, boxes):
            if not {"x", "y"} <= child.attrs.keys():
                raise ValueError("Mỗi nhóm cùng cấp cần cả x và y.")
            scale = factors[child.attrs.get("unit", unit)]
            left, top = child.attrs["x"]*scale, child.attrs["y"]*scale
            for x,y,r,b in placed:
                if left < r and top < b and left+w > x and top+h > y:
                    raise ValueError("Các phôi chồng lấn. Hãy kiểm tra tọa độ.")
            placed.append((left,top,left+w,top+h))
            slots.extend((n,x+left,y+top,sw,sh,on) for n,x,y,sw,sh,on in leaves)
        return max(r for _,_,r,_ in placed), max(b for _,_,_,b in placed), slots
    pad = a.get("padding", 0)*factor
    gap = a.get("gap", 0)
    xs, width = starts(widths, a.get("colGap", gap)*factor, pad)
    ys, height = starts(heights, a.get("rowGap", gap)*factor, pad)
    # Keep every hidden leaf in source order to preserve page assignments.
    slots = [(name, x+xs.get(c, 0), y+ys.get(r, 0), w, h, enabled and visible)
             for r,c,visible,_,_,leaves in boxes for name,x,y,w,h,enabled in leaves]
    return width, height, slots


@dataclass(frozen=True)
class Layout:
    width: int
    height: int
    addresses: tuple
    rects: tuple
    enabled: tuple


def layout(source, unit, dpi):
    mm_per_px = Fraction(254, 10*int(dpi))
    width, height, slots = measure(Parser(source).parse(), "", unit,
                                   {"mm": 1, "cm": 10, "px": mm_per_px})
    def px(v):
        return round(v / mm_per_px)
    rects = []
    for name,x,y,w,h,on in slots:
        if min(w,h) < mm_per_px:
            raise ValueError(f"Ô {name} nhỏ hơn một pixel.")
        rects.append((px(x),px(y),px(x+w),px(y+h)) if on else (0,0,0,0))
    return Layout(px(width), px(height), tuple(s[0] for s in slots),
                  tuple(rects), tuple(s[-1] for s in slots))
