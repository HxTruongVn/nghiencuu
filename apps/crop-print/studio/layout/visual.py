"""Transactional sheet edits. A formula is the portable representation of a draft."""

from dataclasses import replace
from fractions import Fraction as F

from studio.layout.nested import Node, Parser, measure


def name(row, col):
    letters = ""
    while col:
        col, remainder = divmod(col - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters + str(row)


def decimal(n):
    return f"{float(n):.6f}".rstrip("0").rstrip(".")


def encode(node):
    if node.size:
        body = "=(" + "*".join(map(decimal, node.size)) + ")"
    else:
        body = ";".join(encode(child) for child in node.children)
        if not node.name:
            return body
        body = "(" + body + ")"
    fields = [
        f"{k}={v if isinstance(v, str) else decimal(v)}" for k, v in node.attrs.items()
    ]
    return node.name + body + ("[" + ";".join(fields) + "]" if fields else "")


def regular(settings, grid):
    """Seed the draft from the actual grid, retaining distributed spacing."""
    if grid.count > 999 or grid.active_count != grid.count:
        raise ValueError("Hãy bật tất cả ô và chọn tối đa 999 ô trước khi chia lưới.")
    if grid.spread_width or grid.spread_height:
        ml, mt, _, _ = grid.margins()
        children = []
        for i in range(grid.count):
            l, t, r, b = grid.rect(i)
            children.append(
                Node(
                    name(i // grid.cols + 1, i % grid.cols + 1),
                    [],
                    (r - l, b - t),
                    {"x": l - ml, "y": t - mt, "unit": "px"},
                )
            )
        return encode(Node("", children, (), {}))
    size = F(str(settings.slot_w)), F(str(settings.slot_h))
    children = [
        Node(name(i // grid.cols + 1, i % grid.cols + 1), [], size, {})
        for i in range(grid.count)
    ]
    return encode(
        Node(
            "A1",
            children,
            (),
            {
                "unit": settings.slot_unit,
                "colGap": settings.gap_x,
                "rowGap": settings.gap_y,
            },
        )
    )


def leaves(node, unit):
    unit = node.attrs.get("unit", unit)
    if node.size:
        yield node, unit
    for child in node.children:
        yield from leaves(child, unit)


def physical(root, settings):
    factors = {"cm": 10, "mm": 1, "px": F(254, 10 * settings.dpi)}
    return measure(root, "", settings.slot_unit, factors)


def split(source, settings, selected, rows, cols, gaps_mm, ratios=None):
    root = Parser(source).parse()
    slots = list(leaves(root, settings.slot_unit))
    if not selected or rows * cols < 2 or min(rows, cols) < 1 or min(gaps_mm) < 0:
        raise ValueError("Chọn ô, rồi chia thành ít nhất hai phần.")
    if len(slots) + len(selected) * rows * cols > 1000:
        raise ValueError("Chia quá nhiều ô. Hãy giảm số hàng hoặc cột.")
    weights = ratios if ratios is not None else [1] * cols
    if len(weights) != cols or min(weights) <= 0:
        raise ValueError("Tỷ lệ cột không hợp lệ.")
    for i in sorted(selected):
        node, unit = slots[i]
        factor = {"cm": 10, "mm": 1, "px": F(254, 10 * settings.dpi)}[unit]
        gx, gy = (F(v) / factor for v in gaps_mm)
        w, h = node.size
        width = (w - (cols - 1) * gx) / sum(weights)
        height = (h - (rows - 1) * gy) / rows
        if min(width, height) <= 0:
            raise ValueError("Khe quá rộng so với ô đã chọn.")
        node.size = ()
        if cols > 1:
            node.attrs["colGap"] = gx
        if rows > 1:
            node.attrs["rowGap"] = gy
        node.children = [
            Node(name(r + 1, c + 1), [], (width * weights[c], height), {})
            for r in range(rows)
            for c in range(cols)
        ]
    return encode(root)


def merge(source, settings, selected):
    if len(selected) < 2:
        raise ValueError("Chọn ít nhất hai ô để gộp.")
    root = Parser(source).parse()
    _, _, slots = physical(root, settings)
    rects = [(x, y, x + w, y + h) for _, x, y, w, h, _ in slots]
    if any(not s[-1] for s in slots):
        raise ValueError("Hãy hiện tất cả ô trước khi gộp.")
    l, t = (min(rects[i][k] for i in selected) for k in (0, 1))
    r, b = (max(rects[i][k] for i in selected) for k in (2, 3))
    for i, (x, y, right, bottom) in enumerate(rects):
        if i not in selected and x < r and y < b and right > l and bottom > t:
            raise ValueError("Vùng gộp chứa ô chưa chọn. Hãy chọn đủ hình chữ nhật.")
    corners = {(x, y) for i in selected for x in rects[i][::2] for y in rects[i][1::2]}
    if not {(l, t), (r, t), (l, b), (r, b)} <= corners:
        raise ValueError(
            "Hãy chọn vùng hình chữ nhật, không chọn chéo hoặc hình chữ L."
        )

    # Prefer replacing a complete group so other branches retain their paths.
    def replace_group(node, start):
        end = start + sum(1 for _ in leaves(node, settings.slot_unit))
        if node.name and set(range(start, end)) == selected:
            if node.attrs.get("padding") or "x" in node.attrs:
                return False
            node.children = []
            node.size = (r - l, b - t)
            node.attrs = {"unit": "mm"}
            return True
        for child in node.children:
            if replace_group(child, start):
                return True
            start += sum(1 for _ in leaves(child, settings.slot_unit))
        return False

    if replace_group(root, 0):
        return encode(root)

    # A partial merge can span multiple rows. Pin the remaining physical
    # origins rather than widening their columns or moving another photo.
    remaining = [rect for i, rect in enumerate(rects) if i not in selected]
    remaining.append((l, t, r, b))
    children = []
    origins_x = sorted({box[0] for box in rects})
    origins_y = sorted({box[1] for box in rects})
    for x, y, right, bottom in sorted(remaining, key=lambda box: (box[1], box[0])):
        address = name(origins_y.index(y) + 1, origins_x.index(x) + 1)
        # Round shared edges together so adjacent slots cannot overlap.
        x, y, right, bottom = (F(decimal(v)) for v in (x, y, right, bottom))
        children.append(
            Node(address, [], (right - x, bottom - y), {"unit": "mm", "x": x, "y": y})
        )
    return encode(Node("", children, (), {}))


def template(number, settings, grid):
    """Lay out fixed photo sizes with the same four margins and gap policy."""
    choices = {
        1: ((60, 30, 30), (60, 30, 30)),
        2: ((30, 30), (40, 40)),
        3: ((F("85.6"),), (F("85.6"),)),
    }
    if number not in choices:
        raise ValueError("Mẫu phôi không hợp lệ.")
    widths = choices[number]
    heights = {1: (40, 40), 2: (40, 60), 3: (54, 54)}[number]
    return row_layout([[(w, h) for w in row] for row, h in zip(widths, heights)], settings, grid)


def row_layout(rows, settings, grid):
    """Persist physical sizes in mm. Recompute origins for every gap or paper change."""
    from studio.layout.settings import canvas_px

    seq = (tuple, list)
    if (not isinstance(rows, seq) or not rows or
            any(not isinstance(row, seq) or not row for row in rows) or
            sum(map(len, rows)) > 1000):
        raise ValueError("Cần từ 1 đến 1.000 phôi, mỗi hàng có ít nhất một ô.")
    for row in rows:
        for pair in row:
            if (not isinstance(pair, seq) or len(pair) != 2 or
                    any(type(v) not in (int, float, F) or not 0 < v <= 999999 for v in pair)):
                raise ValueError("Kích thước phôi không hợp lệ.")
    rows = [[(F(str(x)), F(str(y))) for x, y in row] for row in rows]
    heights = [max(h for w, h in row) for row in rows]
    mm = F(254, 10 * settings.dpi)
    factor = {"cm": 10, "mm": 1, "px": mm}[settings.slot_unit]
    w, h = canvas_px(settings)
    l, t, r, b = grid.margins()

    def axis(sizes, available, spread, gap):
        free = max(0, available * mm - sum(sizes))
        if spread:
            if len(sizes) == 1:
                return free / 2, 0
            return 0, free / (len(sizes) - 1)
        return 0, F(str(gap)) * factor

    y, gy = axis(heights, h - t - b, settings.spread_y, settings.gap_y)
    children = []
    for row, (pairs, height) in enumerate(zip(rows, heights)):
        sizes = [pair[0] for pair in pairs]
        x, gx = axis(sizes, w - l - r, settings.spread_x, settings.gap_x)
        for col, (width, cell_h) in enumerate(pairs):
            children.append(
                Node(
                    name(row + 1, col + 1),
                    [],
                    (width, cell_h),
                    {"unit": "mm", "x": x, "y": y},
                )
            )
            x += width + gx
        y += height + gy
    return encode(Node("", children, (), {})), (gx, gy)


def resize(source, settings, selected, width, height, *, rotate=False):
    """Apply physical overrides in mm. None keeps each leaf's own dimension."""
    from studio.layout.settings import canvas_px

    root = Parser(source).parse()
    factors = {"cm": 10, "mm": 1, "px": F(254, 10 * settings.dpi)}
    unit = settings.slot_unit
    slots = list(leaves(root, unit))
    positioned = "x" in root.children[0].attrs

    def bounds(child):
        factor = factors[child.attrs.get("unit", unit)]
        w, h, _ = measure(child, "", unit, factors)
        return (child.attrs["x"] * factor, child.attrs["y"] * factor, w, h)

    if positioned:
        old = [bounds(child) for child in root.children]
    for i in selected:
        node, local = slots[i]
        if rotate:
            node.size = node.size[::-1]
            continue
        node.size = tuple(
            F(str(value)) / factors[local] if value is not None else size
            for value, size in zip((width, height), node.size)
        )
    if positioned:
        new = [bounds(child) for child in root.children]
        for axis, key, spread in ((0, "x", settings.spread_x), (1, "y", settings.spread_y)):
            # Rows with different widths may have independent horizontal gaps.
            groups = {}
            for i, box in enumerate(old):
                group = box[1] if axis == 0 else 0
                groups.setdefault(group, {}).setdefault(box[axis], []).append(i)
            for tracks in groups.values():
                starts = sorted(tracks)
                sizes = [max(new[i][axis + 2] for i in tracks[p]) for p in starts]
                cursor = starts[0]
                gap = None
                if spread and not settings.formula:
                    available = canvas_px(settings)[axis]
                    for edge in settings.margins()[axis::2]:
                        available -= round(F(str(edge)) * factors[unit] / factors["px"])
                    free = max(0, available * factors["px"] - sum(sizes))
                    cursor = 0 if len(starts) > 1 else free / 2
                    gap = free / max(1, len(starts) - 1)
                for j, p in enumerate(starts):
                    for i in tracks[p]:
                        child = root.children[i]
                        child.attrs[key] = cursor / factors[child.attrs.get("unit", unit)]
                    if j + 1 < len(starts):
                        previous = max(old[i][axis + 2] for i in tracks[p])
                        cursor += sizes[j] + (gap if gap is not None else starts[j+1] - p - previous)
    return encode(root)


def resolve(settings):
    """Replay the draft against current sheet settings, also after preset reload."""
    from studio.layout.settings import make_grid

    ops = settings.edits
    if not isinstance(ops, (tuple, list)) or len(ops) > 64:
        raise ValueError("Mỗi thiết kế hỗ trợ tối đa 64 thao tác chỉnh phôi.")
    if not ops:
        return settings.formula
    base = make_grid(replace(settings, edits=(), formula="", spacing=None))
    text = settings.formula
    scale = {"mm": 1, "cm": 10, "px": F(254, 10 * settings.dpi)}[settings.slot_unit]
    gaps = []
    for axis, distributed, count, step, manual in (
        (0, settings.spread_x, base.used_cols, 1, settings.gap_x),
        (1, settings.spread_y, base.rows, base.cols, settings.gap_y),
    ):
        if distributed:
            free = base.rect((count - 1) * step)[axis] - base.rect(0)[axis]
            size = base.slot_h if axis else base.slot_w
            gap_px = F(free, count - 1) - size if count > 1 else 0
            gaps.append(gap_px * F(254, 10 * settings.dpi))
        else:
            gaps.append(F(str(manual)) * scale)
    for index, op in enumerate(ops):
        if not isinstance(op, (list, tuple)) or len(op) != 4:
            raise ValueError("Lệnh chia gộp không hợp lệ.")
        kind, indices, rows, cols = op
        if not index and not settings.formula and kind == "rows":
            text, gaps = row_layout(indices, settings, base)
            continue
        if (
            not isinstance(indices, (list, tuple))
            or not indices
            or len(indices) > 1000
            or not all(type(i) is int and i >= 0 for i in indices)
            or (kind != "resize" and not all(type(n) is int and 1 <= n <= 32 for n in (rows, cols)))
        ):
            raise ValueError("Thông số chia gộp không hợp lệ.")
        if not index and kind == "template" and not settings.formula:
            text, gaps = template(indices[0], settings, base)
            continue
        if not text:
            text = regular(settings, base)
        if max(indices) >= sum(
            1 for _ in leaves(Parser(text).parse(), settings.slot_unit)
        ):
            raise ValueError("Ô đã chọn không còn trong lưới gốc.")
        if kind == "resize":
            if (rows is None and cols is None) or any(
                n is not None and (type(n) not in (int, float) or not 0 < n <= 999999)
                for n in (rows, cols)
            ):
                raise ValueError("Kích thước ô không hợp lệ.")
            text = resize(text, settings, set(indices), rows, cols)
        elif kind == "rotate":
            text = resize(text, settings, set(indices), None, None, rotate=True)
        elif kind == "merge":
            text = merge(text, settings, set(indices))
        elif kind in ("split", "wide"):
            text = split(
                text,
                settings,
                set(indices),
                rows,
                cols,
                gaps,
                [2, 1, 1] if kind == "wide" else None,
            )
        else:
            raise ValueError("Lệnh chỉnh phôi không hợp lệ.")
    return text
