"""Count actual draft slots and preserve the seed of replayable edits."""
from dataclasses import replace

from studio.layout.settings import make_grid
from studio.layout.visual import Node, Parser, encode, name, physical
from studio.ui.units import convert


class SlotCount:
    def sync_quantity(self):
        grid = self.preview.grid
        self.quantity.blockSignals(True)
        self.quantity.setRange(0, 1000 if self.edits or self.formula or self.empty else 10000)
        self.quantity.setValue(grid.count if grid else 0)
        self.quantity.blockSignals(False)
        self.quantity.setEnabled(bool(grid))
        self.minus.setEnabled(bool(grid and grid.count))
        self.plus.setEnabled(bool(grid and grid.count < self.quantity.maximum()))

    def set_quantity(self, target):
        try:
            if self.host and self.host._redraw_timer.isActive():
                self.host._redraw_timer.stop()
                self.update_sheet()
            grid = self.preview.grid
            if not grid or grid.count == target:
                return
            if not target:
                self.new_layout()
                return
            if not self.empty and not grid.nested and not (self.settings.spacing or {}).get("slots"):
                draft = replace(self.settings, count=target, formula="", edits=())
                test = self.validate_draft(draft)
                if target > grid.count and any(x > y for x, y in zip(test.extent(), self.preview.size_px)):
                    raise ValueError("Không đủ giấy. Giảm cỡ, khe hoặc lề, hoặc tăng số cột.")
                self.history.append(self.snapshot())
                self.future.clear()
                self.set_base(target, draft.spacing)
                self.render()
                return
            if target < grid.count:
                self.delete_slots(set(range(target, grid.count)))
            else:
                pair = self.entered_size() or self.last_pair()
                self.add_slots(pair, target-grid.count)
        except ValueError as exc:
            self.summary.setText(str(exc))
        finally:
            self.sync_quantity()

    def last_pair(self):
        if not self.sizes:
            return (30, 40)
        return tuple(convert(v, self.settings.slot_unit, "mm", self.settings.dpi) for v in self.sizes[-1])

    def set_base(self, count, spacing):
        self.settings = replace(self.settings, count=count, spacing=spacing)
        if self.host:
            self.host._set_val("count", str(count))
            self.host.spacing = spacing

    def delete_slots(self, ids):
        grid = self.preview.grid
        if not ids or not grid:
            return
        if len(ids) == grid.count:
            self.new_layout()
            return
        if (not grid.nested and not (self.settings.spacing or {}).get("slots")
                and (ids == set(range(grid.count-len(ids), grid.count)) or not self.preview.show_empty)):
            self.set_quantity(grid.count-len(ids))
        elif self.preview.show_empty:
            rows, starts = self.group_rows()
            kept = [[p for j, p in enumerate(row, start) if j not in ids]
                    for start, row in zip(starts, rows)]
            self.commit_removal("", (("rows", [r for r in kept if r], 1, 1),), self.settings.spacing)
        else:
            self.fixed_slots(ids, None, 0)

    def commit_removal(self, formula, edits, spacing):
        # An oversized draft must allow successive deletions before it fits.
        draft = replace(self.settings, formula=formula, edits=edits, spacing=spacing)
        self.check_links(make_grid(draft))
        self.history.append(self.snapshot())
        self.future.clear()
        self.set_base(draft.count, spacing)
        self.formula, self.edits = formula, edits
        self.render()

    def add_slots(self, pair, amount):
        if not self.preview.show_empty:
            self.fixed_slots(set(), pair, amount)
            return
        rows, _ = self.group_rows()
        start = self.preview.grid.count
        if start + amount > 1000:
            raise ValueError("Bố cục theo hàng hỗ trợ tối đa 1.000 ô.")

        def fit_run(base, last, limit):
            # Evaluate whole runs instead of rebuilding the layout for every copy.
            lo, hi = 0, limit
            while lo < hi:
                mid = (lo + hi + 1) // 2
                trial = base + [last + [pair]*mid]
                try:
                    self.validate_draft(replace(self.settings, formula="", edits=(("rows", trial, 1, 1),)))
                    lo = mid
                except ValueError:
                    hi = mid-1
            return lo

        if rows:
            n = fit_run(rows[:-1], rows[-1], amount)
            rows[-1].extend([pair]*n)
            amount -= n
        if amount:
            width = fit_run(rows, [], amount)
            if not width:
                trial = rows + [[pair]]
                self.validate_draft(replace(self.settings, formula="", edits=(("rows", trial, 1, 1),)))
                return
            rows.extend([[pair]*min(width, amount-i) for i in range(0, amount, width)])
        self.new_rows(rows, [sum(map(len, rows))-1])

    def fixed_slots(self, removed, pair, amount):
        """Preserve non-row geometry in physical units when editing individual leaves."""
        grid, s = self.preview.grid, self.settings
        if grid.active_count != grid.count:
            raise ValueError("Hiện đủ các ô trước khi đổi cấu trúc để giữ vị trí ô ẩn.")
        if grid.nested:
            slots = physical(Parser(self.last_source).parse(), s)[2]
        else:
            w, h, dx, dy = [convert(v, s.slot_unit, "mm", s.dpi)
                            for v in (s.slot_w, s.slot_h, s.gap_x, s.gap_y)]
            slots = [(grid.address(i), i % s.cols*(w+dx), i//s.cols*(h+dy), w, h, True)
                     for i in range(grid.count)]
        spacing = s.spacing
        if spacing:
            spacing = dict(spacing, slots={}, styles={})
        boxes = []
        for i, (old, x, y, w, h, _) in enumerate(slots):
            if i in removed:
                continue
            boxes.append(tuple(round(float(v), 6) for v in (x, y, w, h)))
            if spacing:
                for key in ("slots", "styles"):
                    data = s.spacing.get(key, {})
                    address = old if old in data else old.removeprefix("A1/")
                    if address in data:
                        spacing[key][name(1, len(boxes))] = data[address]

        def source():
            return encode(Node("", [Node(name(1, i), [], (w, h), dict(unit="mm", x=x, y=y))
                                    for i, (x, y, w, h) in enumerate(boxes, 1)], (), {}))

        gx, gy = (convert(v, s.slot_unit, "mm", s.dpi) for v in (s.gap_x, s.gap_y))
        for _ in range(amount):
            w, h = pair
            xs = sorted({0, *(round(x+a+gx, 6) for x,y,a,b in boxes)})
            ys = sorted({0, *(round(y+b+gy, 6) for x,y,a,b in boxes)})
            for x, y in ((x,y) for y in ys for x in xs):
                if any(x < l+a+gx-1e-7 and x+w+gx > l+1e-7 and
                       y < t+b+gy-1e-7 and y+h+gy > t+1e-7 for l,t,a,b in boxes):
                    continue
                boxes.append((x,y,w,h))
                try:
                    self.validate_draft(replace(s, formula=source(), edits=(), spacing=spacing))
                    break
                except ValueError:
                    boxes.pop()
            else:
                raise ValueError("Chưa đặt được ô mới. Kiểm tra vùng trống, khe, viền và gán tay.")
        formula = source()
        if removed:
            return self.commit_removal(formula, (), spacing)
        self.validate_draft(replace(s, formula=formula, edits=(), spacing=spacing))
        self.history.append(self.snapshot())
        self.future.clear()
        self.set_base(s.count, spacing)
        self.formula, self.edits = formula, ()
        self.render()
        if amount:
            self.preview.selected = {len(boxes)-1}
            self.selection()
            self.preview.update()
        self.summary.setText(self.note + " · Đã chuyển sang tọa độ cố định. Hoàn tác để trở về cấu trúc cũ.")
