from __future__ import annotations

import math
from pathlib import Path
from PIL import Image
from PIL import ImageDraw, ImageFont
from PIL import ImageOps
from studio.imaging.files import atomic_pil_save
from studio.layout.settings import BG_TRANSPARENT, BG_WHITE, FIT_COVER, Grid, MODE_COL_ASSIGN, MODE_ONE_FOR_ALL, MODE_ONE_PER_SHEET, MODE_ROW_ASSIGN, MODE_SEQUENCE, OV_CYCLE, OV_LOOP_SHEETS, OV_SINGLE, TILE_CACHE_MAX_BYTES


def _build_cycle_stream(images: list, total_slots: int, overflow: str) -> list:
    if overflow == OV_CYCLE:
        return [images[i % len(images)] for i in range(total_slots)]
    if overflow == OV_LOOP_SHEETS:
        return [images[i % len(images)] for i in range(total_slots)]
    if overflow == OV_SINGLE:
        return list(images[:total_slots])
    return list(images)


def plan_sheets(
    images,
    count: int,
    one_for_all: bool,
    overflow: str,
    arrange_mode: str = MODE_SEQUENCE,
    cols: int = 1,
    extra_sheets: int = 0,
):
    if not images and extra_sheets <= 0:
        raise ValueError("Chưa có ảnh để xếp.")
    if not images:
        return [[] for _ in range(max(1, extra_sheets))]

    effective_mode = MODE_ONE_FOR_ALL if (one_for_all and arrange_mode == MODE_SEQUENCE) else arrange_mode
    imgs = list(images)

    if effective_mode == MODE_ONE_PER_SHEET:
        # Mỗi ảnh 1 sheet (n ảnh -> n sheet), nối thêm extra_sheets tờ lặp vòng hoặc trống
        sheets = [[img] * count for img in imgs]
        for k in range(max(0, extra_sheets)):
            sheets.append([imgs[(len(imgs) + k) % len(imgs)]] * count)
        return sheets

    if effective_mode == MODE_ONE_FOR_ALL:
        if overflow == OV_LOOP_SHEETS:
            total_s = max(len(imgs), len(imgs) + max(0, extra_sheets))
            return [[imgs[s_i % len(imgs)]] * count for s_i in range(total_s)]
        base_s = 1 if overflow == OV_SINGLE else max(1, len(imgs))
        sheets = [[imgs[0]] * count for _ in range(base_s)]
        for k in range(max(0, extra_sheets)):
            sheets.append([imgs[(1 + k) % len(imgs)]] * count)
        return sheets

    if effective_mode == MODE_COL_ASSIGN:
        c_step = max(1, int(cols))
        rows_cnt = max(1, math.ceil(count / c_step))
        if overflow == OV_SINGLE:
            num_sheets = 1
        elif overflow == OV_LOOP_SHEETS:
            num_sheets = max(1, math.ceil(len(imgs) / c_step)) + max(0, extra_sheets)
        elif overflow == OV_CYCLE:
            num_sheets = 1 + max(0, extra_sheets)
        else:
            num_sheets = max(1, math.ceil(len(imgs) / c_step)) + max(0, extra_sheets)

        sheets = []
        for s_i in range(num_sheets):
            col_offset = s_i * c_step
            row_list = []
            for slot_i in range(count):
                col_i = slot_i % c_step
                img_idx = col_offset + col_i
                if overflow in (OV_CYCLE, OV_LOOP_SHEETS):
                    row_list.append(imgs[img_idx % len(imgs)])
                else:
                    if img_idx < len(imgs):
                        row_list.append(imgs[img_idx])
                    else:
                        row_list.append(None)
            sheets.append(row_list)
        return sheets

    if effective_mode == MODE_ROW_ASSIGN:
        c_step = max(1, int(cols))
        rows_per_sheet = max(1, math.ceil(count / c_step))
        if overflow == OV_SINGLE:
            num_sheets = 1
        elif overflow in (OV_CYCLE, OV_LOOP_SHEETS):
            num_sheets = max(1, math.ceil(len(imgs) / rows_per_sheet)) + max(0, extra_sheets)
        else:
            num_sheets = max(1, math.ceil(len(imgs) / rows_per_sheet)) + max(0, extra_sheets)

        sheets = []
        for s_i in range(num_sheets):
            row_offset = s_i * rows_per_sheet
            row_list = []
            for slot_i in range(count):
                row_i = slot_i // c_step
                img_idx = row_offset + row_i
                if overflow in (OV_CYCLE, OV_LOOP_SHEETS):
                    row_list.append(imgs[img_idx % len(imgs)])
                else:
                    if img_idx < len(imgs):
                        row_list.append(imgs[img_idx])
                    else:
                        row_list.append(None)
            sheets.append(row_list)
        return sheets

    # MODE_SEQUENCE: chạy mỗi slot 1 ảnh và sinh ra nhiều sheet
    if overflow == OV_CYCLE:
        total_slots = count * (1 + max(0, extra_sheets))
        stream = [imgs[i % len(imgs)] for i in range(total_slots)]
        return [stream[i:i + count] for i in range(0, total_slots, count)]
    if overflow == OV_LOOP_SHEETS:
        base_sheets = max(1, math.ceil(len(imgs) / count)) + max(0, extra_sheets)
        total_slots = base_sheets * count
        stream = [imgs[i % len(imgs)] for i in range(total_slots)]
        return [stream[i:i + count] for i in range(0, total_slots, count)]
    if overflow == OV_SINGLE:
        sheets = [list(imgs[:count])]
        for _ in range(max(0, extra_sheets)):
            sheets.append([])
        return sheets

    sheets = [list(imgs[i:i + count]) for i in range(0, len(imgs), count)]
    for _ in range(max(0, extra_sheets)):
        sheets.append([])
    return sheets


def _apply_slot_orientation(im: Image.Image, target_w: int, target_h: int, rot_deg: int = 0, auto_rotate: bool = False) -> Image.Image:
    deg = int(rot_deg) % 360
    if deg == 90:
        im = im.transpose(Image.Transpose.ROTATE_270)
    elif deg == 180:
        im = im.transpose(Image.Transpose.ROTATE_180)
    elif deg == 270:
        im = im.transpose(Image.Transpose.ROTATE_90)
    if auto_rotate and target_w != target_h and im.width != im.height:
        if (target_w > target_h) != (im.width > im.height):
            im = im.transpose(Image.Transpose.ROTATE_270)
    return im


def prepare_tile(path, w: int, h: int, fit: str, rot_deg: int = 0, auto_rotate: bool = False):
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        im = im.convert("RGBA") if im.mode in ("RGBA", "LA", "P") else im.convert("RGB")
        im = _apply_slot_orientation(im, w, h, rot_deg=rot_deg, auto_rotate=auto_rotate)
        if fit == FIT_COVER:
            return ImageOps.fit(im, (w, h), method=Image.LANCZOS, centering=(0.5, 0.5)), (0, 0)
        ratio = min(w / im.width, h / im.height)
        nw, nh = max(1, round(im.width * ratio)), max(1, round(im.height * ratio))
        im = im.resize((nw, nh), Image.LANCZOS)
        return im, ((w - nw) // 2, (h - nh) // 2)


def new_sheet(cw: int, ch: int, bg: str):
    if bg == BG_TRANSPARENT:
        return Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    return Image.new("RGB", (cw, ch), (255, 255, 255))


def paint_border(canvas, grid, index, scale=1, preview=False):
    """Paint only the four outer strips, leaving contain padding and gaps alone."""
    if not grid.borders:
        return
    k = index % len(grid.borders)
    color = grid.border_colors[k]
    if color == "paper":
        return
    if color == "transparent":
        color = (203, 213, 225) if preview else (0, 0, 0, 0)
    x, y, r, b = grid.rect(index)
    lpad, tpad, rpad, bpad = grid.borders[k]
    left, top, right, bottom = x-lpad, y-tpad, r+rpad, b+bpad
    for strip in ((left,top,right,y), (left,b,right,bottom),
                  (left,y,x,b), (r,y,right,b)):
        if strip[2] > strip[0] and strip[3] > strip[1]:
            canvas.paste(color, tuple(round(v*scale) for v in strip))


def _tile_memory_bytes(tile: Image.Image) -> int:
    return tile.width * tile.height * len(tile.getbands())


def render_sheet(paths, g: Grid, cw: int, ch: int, bg: str, fit: str, cache=None, rot_fn=None, auto_rotate: bool = False, layout_rot_deg: int = 0):
    if cache is None:
        cache = {}
    sheet = new_sheet(cw, ch, bg)
    if sheet.mode == "RGB" and "transparent" in g.border_colors:
        sheet = sheet.convert("RGBA")
    cache_bytes = sum(_tile_memory_bytes(tile) for tile, _ in cache.values())

    for i, p in enumerate(paths):
        if p is None or not g.active(i):
            continue
        paint_border(sheet, g, i)
        left, top, right, bottom = g.rect(i)
        width, height = right-left, bottom-top
        path = Path(p)
        rot_deg = int(rot_fn(i, path)) % 360 if rot_fn else 0
        try:
            stat = path.stat()
            key = (str(path.resolve()), stat.st_mtime_ns, stat.st_size, width, height, fit, rot_deg, bool(auto_rotate))
        except OSError:
            key = (str(path), None, None, width, height, fit, rot_deg, bool(auto_rotate))

        if key in cache:
            tile, offset = cache.pop(key)
            cache[key] = (tile, offset)
        else:
            tile, offset = prepare_tile(path, width, height, fit, rot_deg=rot_deg, auto_rotate=auto_rotate)
            tile_bytes = _tile_memory_bytes(tile)
            while cache and (cache_bytes + tile_bytes) > TILE_CACHE_MAX_BYTES:
                oldest_key = next(iter(cache))
                old_tile, _ = cache.pop(oldest_key)
                cache_bytes -= _tile_memory_bytes(old_tile)
            if tile_bytes <= TILE_CACHE_MAX_BYTES:
                cache[key] = (tile, offset)
                cache_bytes += tile_bytes

        dx, dy = offset
        position = (left + dx, top + dy)
        if sheet.mode == "RGBA":
            if tile.mode != "RGBA":
                tile = tile.convert("RGBA")
            sheet.alpha_composite(tile, dest=position)
        else:
            if tile.mode == "RGBA":
                sheet.paste(tile.convert("RGB"), position, tile.getchannel("A"))
            else:
                sheet.paste(tile, position)

    return rotate_layout(sheet, layout_rot_deg)


def rotate_layout(image, degrees):
    op = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180,
          270: Image.Transpose.ROTATE_90}.get(int(degrees) % 360)
    return image.transpose(op) if op is not None else image


def rotate_box(box, width, height, degrees):
    """Rotate half-open rectangles in the same direction as the page."""
    left, top, right, bottom = box
    for _ in range((int(degrees) % 360) // 90):
        left, top, right, bottom = height-bottom, left, height-top, right
        width, height = height, width
    return left, top, right, bottom


def preview_tile(im, w: int, h: int, fit: str, rot_deg: int = 0, auto_rotate: bool = False):
    im = _apply_slot_orientation(im, w, h, rot_deg=rot_deg, auto_rotate=auto_rotate)
    if fit == FIT_COVER:
        return ImageOps.fit(im, (w, h), method=Image.BILINEAR, centering=(0.5, 0.5)), (0, 0)
    ratio = min(w / im.width, h / im.height)
    nw, nh = max(1, round(im.width * ratio)), max(1, round(im.height * ratio))
    return im.resize((nw, nh), Image.BILINEAR), ((w - nw) // 2, (h - nh) // 2)


def compose_preview(
    paths, g: Grid, cw: int, ch: int, sc: float, fit: str, bg: str, page_of: dict, thumb_fn,
    rot_fn=None, auto_rotate: bool = False, hovered_slot: int = -1, layout_rot_deg: int = 0
):
    pw, ph = max(1, round(cw * sc)), max(1, round(ch * sc))
    prev = Image.new("RGB", (pw, ph), (255, 255, 255) if bg == BG_WHITE else (203, 213, 225))
    d = ImageDraw.Draw(prev)
    slot_boxes = []
    for i in range(g.count):
        l, t, r, b = g.rect(i)
        x0, y0, x1, y1 = (round(v * sc) for v in (l, t, r, b))
        slot_boxes.append((x0, y0, x1, y1))
        if not g.active(i):
            continue
        w, h = max(1, x1 - x0), max(1, y1 - y0)
        if x1 <= x0 or y1 <= y0:
            continue
        paint_border(prev, g, i, sc, preview=True)
        label = g.nested.addresses[i] if g.nested else str(i + 1)
        rot_deg = int(rot_fn(i, paths[i])) % 360 if (rot_fn and i < len(paths)) else 0
        p_item = paths[i] if i < len(paths) else None
        if p_item is not None:
            th = thumb_fn(p_item)
            if th is not None:
                tile, (dx, dy) = preview_tile(th, w, h, fit, rot_deg=rot_deg, auto_rotate=auto_rotate)
                position = (x0 + dx, y0 + dy)
                if tile.mode == "RGBA":
                    prev.paste(tile.convert("RGB"), position, tile.getchannel("A"))
                else:
                    prev.paste(tile, position)
            else:
                d.rectangle([x0, y0, x1 - 1, y1 - 1], fill=(120, 120, 120))
            rot_tag = f" ↻{rot_deg}°" if rot_deg else ""
            label = f"{label}:T{page_of.get(p_item, '?')}{rot_tag}"
        elif paths:
            d.rectangle([x0, y0, x1 - 1, y1 - 1], fill=(226, 232, 240))
            if not g.nested:
                label = ""
        else:
            d.rectangle([x0, y0, x1 - 1, y1 - 1], fill=(216, 230, 243))
        outline_col = (250, 204, 21) if (i == hovered_slot and p_item is not None) else ((56, 189, 248) if i == hovered_slot else (112, 144, 172))
        d.rectangle([x0, y0, x1 - 1, y1 - 1], outline=outline_col, width=2 if i == hovered_slot else 1)
        if label and p_item is not None:
            # Annotation must stay inside its slot, never spill into the
            # paper margins or adjacent gap when the preview is small.
            tx0, ty0, tx1, ty1 = d.textbbox((0, 0), label)
            text_w, text_h = tx1 - tx0, ty1 - ty0
            if w >= text_w + 4 and h >= text_h + 3:
                d.rectangle([x0, y0, x0 + text_w + 3, y0 + text_h + 2], fill=(15, 23, 42))
                d.text((x0 + 2 - tx0, y0 + 1 - ty0), label, fill=(255, 255, 255))

    prev = rotate_layout(prev, layout_rot_deg)
    slot_boxes = [rotate_box(box, pw, ph, layout_rot_deg) for box in slot_boxes]
    # Coordinates are a screen overlay, upright even on a rotated sheet.
    draw = ImageDraw.Draw(prev)
    fonts = {}
    for i,(l,t,r,b) in enumerate(slot_boxes):
        if not g.active(i) or (i < len(paths) and paths[i] is not None):
            continue
        label = g.address(i)
        for size in (17,13,10):
            if size not in fonts:
                fonts[size] = ImageFont.load_default(size=size)
            font = fonts[size]
            x0,y0,x1,y1 = draw.textbbox((0,0),label,font=font)
            if x1-x0+4 <= r-l and y1-y0+4 <= b-t:
                draw.text(((l+r-x0-x1)//2,(t+b-y0-y1)//2),label,font=font,fill=(42,75,104))
                break
    return prev, slot_boxes


def render_template(g: Grid, cw: int, ch: int, layout_rot_deg=0):
    sheet = new_sheet(cw, ch, BG_WHITE)
    d = ImageDraw.Draw(sheet)
    for i in range(g.count):
        if not g.active(i):
            continue
        l, t, r, b = g.rect(i)
        d.rectangle([l, t, r - 1, b - 1], fill=(220, 38, 38))
    return rotate_layout(sheet, layout_rot_deg)


def save_sheet(sheet, path: Path, fmt: str, dpi: int, quality: int):
    fmt = fmt.upper()
    if fmt == "JPG":
        if sheet.mode != "RGB":
            flat = Image.new("RGB", sheet.size, (255, 255, 255))
            if sheet.mode == "RGBA":
                flat.paste(sheet.convert("RGB"), (0, 0), sheet.getchannel("A"))
            else:
                flat.paste(sheet.convert("RGB"))
            sheet = flat
        if max(sheet.size) > 65500:
            raise ValueError("JPG giới hạn 65500 px mỗi cạnh. Hãy dùng PNG/TIFF hoặc giảm kích thước.")
        atomic_pil_save(sheet, path, "JPEG", quality=quality, dpi=(dpi, dpi), subsampling=0)
    elif fmt == "TIFF":
        atomic_pil_save(sheet, path, "TIFF", dpi=(dpi, dpi), compression="tiff_lzw")
    elif fmt == "PNG":
        atomic_pil_save(sheet, path, "PNG", dpi=(dpi, dpi), compress_level=3)
    else:
        raise ValueError(f"Định dạng xuất không hợp lệ: {fmt}")


def out_name(base: str, idx: int, total: int, fmt: str) -> str:
    ext = {"JPG": ".jpg", "PNG": ".png", "TIFF": ".tif"}[fmt.upper()]
    return f"{base}{ext}" if total == 1 else f"{base}_{idx:03d}{ext}"


def num(text) -> float:
    try:
        return float(str(text).replace(",", ".").strip())
    except ValueError:
        raise ValueError(f"'{text}' không phải số hợp lệ.")
