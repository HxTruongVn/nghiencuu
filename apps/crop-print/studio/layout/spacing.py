"""Reserve borders outside image rectangles, then fit extra gaps in pixels."""
from dataclasses import replace
from math import isfinite
import re

from .nested import ADDRESS, Layout
from .repeat import repeat_layout
from .settings import canvas_px, make_grid, to_px


def parse(options, dpi, short_side=None):
    def pixels(values, count, percent=False):
        if not isinstance(values, (list, tuple)) or len(values) != count or any(
            type(v) not in (int, float) or not 0 <= v <= 99999 or not isfinite(v)
            for v in values
        ):
            raise ValueError("Viền và trần khe phải là số không âm (mm).")
        if percent:
            if max(values) > 100:
                raise ValueError("Tỷ lệ viền phải từ 0 đến 100%.")
            return tuple(max(1, round(v * short_side / 100)) if v and short_side else 0 for v in values)
        return tuple(max(1, to_px(v, "mm", dpi)) if v else 0 for v in values)

    if not isinstance(options, dict) or not isinstance(options.get("slots", {}), dict):
        raise ValueError("Cấu hình viền không hợp lệ.")
    if options.get("unit") == "%" and "border" not in options:
        raise ValueError("Thiếu tỷ lệ viền.")
    if options.get("mode") not in (None, "total", "auto"):
        raise ValueError("Chế độ trần không hợp lệ.")
    if not isinstance(options.get("styles", {}), dict):
        raise ValueError("Kiểu viền không hợp lệ.")
    for style in [options, *options.get("styles", {}).values()]:
        if not isinstance(style, dict) or style.get("unit", "mm") not in ("mm", "%"):
            raise ValueError("Đơn vị viền phải là mm hoặc %.")
        color = style.get("color", "paper")
        if not isinstance(color, str) or not re.fullmatch(r"paper|transparent|#[0-9a-fA-F]{6}", color):
            raise ValueError("Màu viền không hợp lệ.")
    default = pixels(options.get("border", [0]*4), 4, options.get("unit") == "%")
    slots = {k: pixels(v, 4, options.get("styles", {}).get(k, {}).get("unit") == "%")
             for k, v in options.get("slots", {}).items()}
    if any(not isinstance(key, str) or not all(re.fullmatch(ADDRESS, part)
           for part in key.split("/")) for key in slots):
        raise ValueError("Địa chỉ ô có viền không hợp lệ.")
    caps = pixels(options["caps"], 2) if "caps" in options else None
    if options.get("mode") == "total" and caps is None:
        raise ValueError("Hãy nhập trần tổng ngang và dọc.")
    return default, slots, caps


def axis(rects, borders, axis, length, available, preferred, cap, spread, fixed, limit, total=False):
    # Sweep the original edges. An end precedes a start at the same coordinate.
    # Preserve every existing separation on an explicit formula. Otherwise use
    # the most restrictive previous outer edge, including unequal neighbours.
    starts = sorted(rects, key=lambda i: rects[i][axis])
    ends = sorted(rects, key=lambda i: rects[i][axis+2])
    if not starts:
        raise ValueError("Hãy hiện ít nhất một ô.")
    spread = spread or total
    low = 0 if spread or cap is not None else preferred
    high = (available if cap is None else cap) if spread else preferred
    if cap is not None and high > cap:
        raise ValueError("Khe ưu tiên vượt trần. Hãy tăng trần hoặc giảm khe.")

    # Independent horizontal constraints for separate rows. Vertical placement
    # preserves their original order, including when a tall tile spans rows.
    rows = {}
    if axis == 0 and not fixed:
        for i, (_, top, _, bottom) in rects.items():
            rows.setdefault((top, bottom), None)
    bands = {}
    if len(rows) > 1 and len(rects) <= 1000:
        for top, bottom in rows:
            bands[top, bottom] = [key for key in rows if key[0] < bottom and key[1] > top]

    def place(gap):
        positions = {}
        cursor = 0
        edge = None
        image_edge = None
        by_row = {}
        extent = length if fixed else 0
        for i in starts:
            start = rects[i][axis]
            while cursor < len(ends) and rects[ends[cursor]][axis+2] <= start:
                j = ends[cursor]
                end = positions[j] + rects[j][axis+2] - rects[j][axis] + borders[j][axis+2]
                shift = end - rects[j][axis+2] if fixed else end
                image_end = end - borders[j][axis+2]
                image_edge = image_end if image_edge is None else max(image_edge, image_end)
                edge = shift if edge is None else max(edge, shift)
                if bands:
                    key = rects[j][1], rects[j][3]
                    old, old_image = by_row.get(key, (0, 0))
                    by_row[key] = max(shift, old), max(image_end, old_image)
                cursor += 1
            if fixed:
                outer = start + (edge or 0)
            else:
                prior, prior_image = edge, image_edge
                if bands:
                    relevant = bands[rects[i][1], rects[i][3]]
                    prior = max((by_row[k][0] for k in relevant if k in by_row), default=None)
                    prior_image = max((by_row[k][1] for k in relevant if k in by_row), default=None)
                outer = 0 if prior is None else prior + gap
                if total and prior is not None:
                    # gap now targets the distance between image edges.
                    # Two edges rounded separately can exceed the rounded sum by one pixel.
                    floor = prior - prior_image + borders[i][axis]
                    if cap is not None and floor > cap + 1:
                        raise ValueError("Trần tổng nhỏ hơn hai viền tiếp giáp. Tăng trần hoặc chọn tự động.")
                    outer = prior + max(0, gap - floor)
            positions[i] = outer + borders[i][axis]
            end = outer + borders[i][axis] + borders[i][axis+2] + rects[i][axis+2] - start
            extent = max(extent, end + (length - rects[i][axis+2] if fixed else 0))
        # Repeats are placed using the outer box, so subtract its two insets.
        inset = 0
        if total:
            last = max(positions[i]+rects[i][axis+2]-rects[i][axis] for i in starts)
            inset = min(positions.values()) + extent - last
        return extent, positions, inset

    size, positions, inset = place(low)
    count = min(limit, max(1, (available + low) // (size + low)))
    if count > 1 and total and cap is not None and inset > cap + 1:
        raise ValueError("Trần tổng nhỏ hơn viền ngoài của hai cụm.")
    actual = low
    while low < high:
        gap = (low + high + 1) // 2
        trial, coords, padding = place(gap)
        between = max(0, gap - padding)
        if trial * count + between * (count - 1) <= available:
            size, positions, low, actual = trial, coords, gap, between
        else:
            high = gap - 1
    spare = max(0, available - size * count - actual * (count - 1))
    return size, positions, actual, count, spare // 2 if spread else 0


def spaced_grid(s):
    default, overrides, caps = parse(s.spacing, s.dpi)
    base = make_grid(replace(s, spacing=None, repeat_design=False))
    cw, ch = canvas_px(s)
    ml, mt, mr, mb = base.margins()
    width, height = cw-ml-mr, ch-mt-mb
    if base.nested:
        tree = base.nested
    else:
        rects = []
        for i in range(base.count):
            x, y = i % base.cols * base.slot_w, i // base.cols * base.slot_h
            rects.append((x, y, x+base.slot_w, y+base.slot_h))
        tree = Layout(base.used_cols*base.slot_w, base.rows*base.slot_h,
                      tuple(base.address(i) for i in range(base.count)),
                      tuple(rects), tuple(base.active(i) for i in range(base.count)))
    wrapped = not s.formula and s.edits and s.edits[0][0] not in ("template", "rows")
    styles = s.spacing.get("styles", {})
    borders, colors = [], []
    for address, (l,t,r,b) in zip(tree.addresses, tree.rects):
        key = address
        if wrapped and key.startswith("A1/") and key not in overrides:
            key = key[3:]
        local = key in overrides
        style = styles.get(key, {}) if local else s.spacing
        border = overrides[key] if local else default
        if style.get("unit") == "%":
            values = s.spacing["slots"][key] if local else s.spacing["border"]
            border = tuple(max(1, round(min(r-l, b-t)*v/100)) if v else 0 for v in values)
        borders.append(border)
        colors.append(style.get("color", s.spacing.get("color", "paper")))
    base.borders, base.border_colors = tuple(borders), tuple(colors)
    total = s.spacing.get("mode") in ("total", "auto")
    if s.spacing.get("mode") == "auto":
        caps = None
    visible = {i: rect for i, rect in enumerate(tree.rects) if rect[2] > rect[0]}
    repeat = s.repeat_design and base.nested is not None
    limit = (s.repeat_limit or 10001) if repeat else 1
    gx, gy = (to_px(v, s.slot_unit, s.dpi) for v in (s.gap_x, s.gap_y))
    w, xs, gx, cols, dx = axis(visible, borders, 0, tree.width, width, gx,
                               caps and caps[0], s.spread_x, bool(s.formula), limit, total)
    h, ys, gy, _, dy = axis(visible, borders, 1, tree.height, height, gy,
                             caps and caps[1], s.spread_y, bool(s.formula), (limit+cols-1)//cols, total)
    boxes = tuple((xs[i], ys[i], xs[i]+r-l, ys[i]+b-t) if i in visible else (0,0,0,0)
                  for i, (l,t,r,b) in enumerate(tree.rects))
    placed = replace(tree, width=w, height=h, rects=boxes)
    if repeat:
        placed, base.copies = repeat_layout(placed, width, height, gx, gy, False, False,
                                             False, s.repeat_limit)
        base.copy_count = len(placed.rects) // base.count
        base.count = len(placed.rects)
    if dx or dy:
        placed = replace(placed, width=placed.width+dx, height=placed.height+dy,
                         rects=tuple((x+dx,y+dy,r+dx,b+dy) for x,y,r,b in placed.rects))
    if base.nested:
        base.nested = placed
    else:
        base.placed = placed
        base.spacing_settings = s
    base.gap_x, base.gap_y = gx, gy
    return base


def capacity(s, width, height):
    from .nested import position
    short = to_px(min(s.slot_w, s.slot_h), s.slot_unit, s.dpi)
    default, overrides, caps = parse(s.spacing, s.dpi, short)
    counts = []
    for axis, (space, size, spread, gap) in enumerate((
        (width, s.slot_w, s.spread_x, s.gap_x), (height, s.slot_h, s.spread_y, s.gap_y)
    )):
        step = to_px(size, s.slot_unit, s.dpi)
        gap = 0 if caps or spread or s.spacing.get("mode") else to_px(gap, s.slot_unit, s.dpi)
        extra = default[axis] + default[axis+2]
        tracks = {}
        for address, border in overrides.items():
            if "/" in address:
                continue
            row, col = position(address)
            key = (col, row)[axis]
            tracks[key] = max(tracks.get(key, extra), border[axis] + border[axis+2])
        used = -gap
        for n in range(1, (1000 if axis == 0 else 10000)+2):
            used += gap + step + tracks.get(n, extra)
            if used > space:
                break
        counts.append(n-1)
    return counts[0], min(counts[1], 10000 // max(1, counts[0]))
