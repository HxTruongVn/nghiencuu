"""Reserve blank borders outside image rectangles, then fit extra gaps in pixels."""
from dataclasses import replace
from math import isfinite
import re

from .nested import ADDRESS, Layout
from .repeat import repeat_layout
from .settings import canvas_px, make_grid, to_px


def parse(options, dpi):
    def pixels(values, count):
        if not isinstance(values, (list, tuple)) or len(values) != count or any(
            type(v) not in (int, float) or not 0 <= v <= 99999 or not isfinite(v)
            for v in values
        ):
            raise ValueError("Viền và trần khe phải là số không âm (mm).")
        return tuple(max(1, to_px(v, "mm", dpi)) if v else 0 for v in values)

    if not isinstance(options, dict) or not isinstance(options.get("slots", {}), dict):
        raise ValueError("Cấu hình viền không hợp lệ.")
    default = pixels(options.get("border", [0]*4), 4)
    slots = {k: pixels(v, 4) for k, v in options.get("slots", {}).items()}
    if any(not isinstance(key, str) or not all(re.fullmatch(ADDRESS, part)
           for part in key.split("/")) for key in slots):
        raise ValueError("Địa chỉ ô có viền không hợp lệ.")
    caps = pixels(options["caps"], 2) if "caps" in options else None
    return default, slots, caps


def axis(rects, borders, axis, length, available, preferred, cap, spread, fixed, limit):
    # Sweep the original edges. An end precedes a start at the same coordinate.
    # Preserve every existing separation on an explicit formula. Otherwise use
    # the most restrictive previous outer edge, including unequal neighbours.
    starts = sorted(rects, key=lambda i: rects[i][axis])
    ends = sorted(rects, key=lambda i: rects[i][axis+2])
    if not starts:
        raise ValueError("Hãy hiện ít nhất một ô.")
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
        by_row = {}
        extent = length if fixed else 0
        for i in starts:
            start = rects[i][axis]
            while cursor < len(ends) and rects[ends[cursor]][axis+2] <= start:
                j = ends[cursor]
                end = positions[j] + rects[j][axis+2] - rects[j][axis] + borders[j][axis+2]
                shift = end - rects[j][axis+2] if fixed else end
                edge = shift if edge is None else max(edge, shift)
                if bands:
                    key = rects[j][1], rects[j][3]
                    by_row[key] = max(shift, by_row.get(key, 0))
                cursor += 1
            if fixed:
                outer = start + (edge or 0)
            else:
                prior = edge
                if bands:
                    relevant = bands[rects[i][1], rects[i][3]]
                    prior = max((by_row[k] for k in relevant if k in by_row), default=None)
                outer = 0 if prior is None else prior + gap
            positions[i] = outer + borders[i][axis]
            end = outer + borders[i][axis] + borders[i][axis+2] + rects[i][axis+2] - start
            extent = max(extent, end + (length - rects[i][axis+2] if fixed else 0))
        return extent, positions

    size, positions = place(low)
    count = min(limit, max(1, (available + low) // (size + low)))
    while low < high:
        gap = (low + high + 1) // 2
        trial, coords = place(gap)
        if trial * count + gap * (count - 1) <= available:
            size, positions, low = trial, coords, gap
        else:
            high = gap - 1
    spare = max(0, available - size * count - low * (count - 1))
    return size, positions, low, count, spare // 2 if spread else 0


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
    wrapped = not s.formula and s.edits and s.edits[0][0] != "template"
    borders = [overrides.get(a, overrides.get(a[3:], default)
                             if wrapped and a.startswith("A1/") else default)
               for a in tree.addresses]
    visible = {i: rect for i, rect in enumerate(tree.rects) if rect[2] > rect[0]}
    repeat = s.repeat_design and base.nested is not None
    limit = (s.repeat_limit or 10001) if repeat else 1
    gx, gy = (to_px(v, s.slot_unit, s.dpi) for v in (s.gap_x, s.gap_y))
    w, xs, gx, cols, dx = axis(visible, borders, 0, tree.width, width, gx,
                               caps and caps[0], s.spread_x, bool(s.formula), limit)
    h, ys, gy, _, dy = axis(visible, borders, 1, tree.height, height, gy,
                             caps and caps[1], s.spread_y, bool(s.formula), (limit+cols-1)//cols)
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
    default, overrides, caps = parse(s.spacing, s.dpi)
    counts = []
    for axis, (space, size, spread, gap) in enumerate((
        (width, s.slot_w, s.spread_x, s.gap_x), (height, s.slot_h, s.spread_y, s.gap_y)
    )):
        step = to_px(size, s.slot_unit, s.dpi)
        gap = 0 if caps or spread else to_px(gap, s.slot_unit, s.dpi)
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
