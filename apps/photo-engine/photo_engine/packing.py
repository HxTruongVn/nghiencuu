"""Deterministic virtual free-rectangle planner.

This ports the packing *behavior* of caf_folder_packing.jsx without opening
Photoshop documents. It plans with physical centimetre dimensions first and
leaves raster processing to the executor.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Iterable

EPS = 1e-7


@dataclass(frozen=True)
class VirtualItem:
    item_id: int
    source: str
    width_cm: float
    height_cm: float
    area_cm2: float | None = None
    can_rotate: bool = True
    mode: str = "caf"

    @property
    def area(self) -> float:
        return self.area_cm2 if self.area_cm2 and self.area_cm2 > 0 else self.width_cm * self.height_cm


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    width: float
    height: float

    @property
    def area(self) -> float:
        return max(0.0, self.width) * max(0.0, self.height)


@dataclass(frozen=True)
class Placement:
    item: VirtualItem
    x: float
    y: float
    width: float
    height: float
    rotated: bool = False


@dataclass
class PagePlan:
    placements: list[Placement]
    remaining: list[VirtualItem]
    free_rects: list[Rect]
    canvas_width: float
    canvas_height: float
    strategy: str = ""
    nodes: int = 0

    @property
    def count(self) -> int:
        return len(self.placements)

    @property
    def used_area(self) -> float:
        return sum(p.width * p.height for p in self.placements)

    @property
    def waste(self) -> float:
        return self.canvas_width * self.canvas_height - self.used_area

    @property
    def fragmentation(self) -> int:
        return len(self.free_rects)

    @property
    def largest_free_area(self) -> float:
        return max((rect.area for rect in self.free_rects), default=0.0)


def _contained(a: Rect, b: Rect) -> bool:
    return a.x >= b.x - EPS and a.y >= b.y - EPS and a.x + a.width <= b.x + b.width + EPS and a.y + a.height <= b.y + b.height + EPS


def prune_free_rects(rects: Iterable[Rect]) -> list[Rect]:
    candidates = [r for r in rects if r.width > EPS and r.height > EPS]
    return [r for i, r in enumerate(candidates) if not any(i != j and _contained(r, other) for j, other in enumerate(candidates))]


def split_free_rects(free_rects: list[Rect], used: Rect) -> list[Rect]:
    result: list[Rect] = []
    for rect in free_rects:
        ix1, iy1 = max(rect.x, used.x), max(rect.y, used.y)
        ix2, iy2 = min(rect.x + rect.width, used.x + used.width), min(rect.y + rect.height, used.y + used.height)
        if ix1 >= ix2 - EPS or iy1 >= iy2 - EPS:
            result.append(rect)
            continue
        if ix1 > rect.x + EPS:
            result.append(Rect(rect.x, rect.y, ix1 - rect.x, rect.height))
        if ix2 < rect.x + rect.width - EPS:
            result.append(Rect(ix2, rect.y, rect.x + rect.width - ix2, rect.height))
        if iy1 > rect.y + EPS:
            result.append(Rect(rect.x, rect.y, rect.width, iy1 - rect.y))
        if iy2 < rect.y + rect.height - EPS:
            result.append(Rect(rect.x, iy2, rect.width, rect.y + rect.height - iy2))
    return prune_free_rects(result)


def _score(rect: Rect, width: float, height: float) -> tuple[float, float, float]:
    leftover_w = rect.width - width
    leftover_h = rect.height - height
    return min(leftover_w, leftover_h), max(leftover_w, leftover_h), rect.area - width * height


def _signature(item: VirtualItem) -> tuple[float, float, bool]:
    return round(item.width_cm, 6), round(item.height_cm, 6), item.can_rotate


def _candidate_placements(free_rects: list[Rect], item: VirtualItem, allow_rotate: bool) -> list[tuple[Placement, tuple[float, float, float]]]:
    orientations = [(item.width_cm, item.height_cm, False)]
    if allow_rotate and item.can_rotate and abs(item.width_cm - item.height_cm) > EPS:
        orientations.append((item.height_cm, item.width_cm, True))
    found: list[tuple[Placement, tuple[float, float, float]]] = []
    seen: set[tuple[float, float, float, float, bool]] = set()
    for rect in free_rects:
        for width, height, rotated in orientations:
            if width > rect.width + EPS or height > rect.height + EPS:
                continue
            key = (round(rect.x, 6), round(rect.y, 6), round(width, 6), round(height, 6), rotated)
            if key in seen:
                continue
            seen.add(key)
            found.append((Placement(item, rect.x, rect.y, width, height, rotated), _score(rect, width, height)))
    found.sort(key=lambda pair: pair[1])
    return found


def _metrics(plan: PagePlan) -> tuple[int, float, int, float]:
    return plan.count, plan.waste, plan.fragmentation, -plan.largest_free_area


def _better(a: PagePlan, b: PagePlan | None) -> bool:
    if b is None:
        return True
    if a.count != b.count:
        return a.count > b.count
    if abs(a.waste - b.waste) > EPS:
        return a.waste < b.waste
    if a.fragmentation != b.fragmentation:
        return a.fragmentation < b.fragmentation
    return a.largest_free_area > b.largest_free_area + EPS


def _area_upper_bound(items: list[VirtualItem], width: float, height: float) -> int:
    if not items:
        return 0
    minimum = min(item.area for item in items)
    return min(len(items), max(0, int((width * height + EPS) // minimum))) if minimum > 0 else 0


def _search(placements: list[Placement], remaining: list[VirtualItem], free_rects: list[Rect], width: float, height: float, allow_rotate: bool, target: int, max_nodes: int, state: dict) -> None:
    state["nodes"] += 1
    if state["nodes"] > max_nodes:
        state["aborted"] = True
        return
    if len(placements) == target:
        candidate = PagePlan(list(placements), list(remaining), list(free_rects), width, height, nodes=state["nodes"])
        if _better(candidate, state.get("best")):
            state["best"] = candidate
        return
    if not remaining or len(placements) + len(remaining) < target:
        return
    min_area = min(item.area for item in remaining)
    if min_area > 0 and len(placements) + min(len(remaining), int((sum(r.area for r in free_rects) + EPS) // min_area)) < target:
        return
    representatives: list[int] = []
    seen: set[tuple[float, float, bool]] = set()
    for index, item in enumerate(remaining):
        sig = _signature(item)
        if sig not in seen:
            seen.add(sig)
            representatives.append(index)
    for index in representatives:
        item = remaining[index]
        for candidate, _ in _candidate_placements(free_rects, item, allow_rotate):
            next_remaining = remaining[:index] + remaining[index + 1:]
            next_free = split_free_rects(free_rects, Rect(candidate.x, candidate.y, candidate.width, candidate.height))
            _search(placements + [candidate], next_remaining, next_free, width, height, allow_rotate, target, max_nodes, state)


def _sorters() -> list[tuple[str, callable]]:
    return [
        ("natural", lambda item: item.item_id),
        ("area", lambda item: (-item.area, item.item_id)),
        ("long-side", lambda item: (-max(item.width_cm, item.height_cm), item.item_id)),
        ("short-side", lambda item: (-min(item.width_cm, item.height_cm), item.item_id)),
        ("perimeter", lambda item: (-(item.width_cm + item.height_cm), item.item_id)),
        ("width", lambda item: (-item.width_cm, item.item_id)),
        ("height", lambda item: (-item.height_cm, item.item_id)),
    ]


def choose_best_page(items: list[VirtualItem], canvas_width: float, canvas_height: float, allow_rotate: bool = True, max_nodes: int = 250_000) -> PagePlan:
    if not items:
        return PagePlan([], [], [Rect(0, 0, canvas_width, canvas_height)], canvas_width, canvas_height)
    n_max = _area_upper_bound(items, canvas_width, canvas_height)
    for target in range(n_max, 0, -1):
        best: PagePlan | None = None
        for name, sorter in _sorters():
            ordered = sorted(items, key=sorter)
            state = {"nodes": 0, "aborted": False, "best": None}
            _search([], ordered, [Rect(0, 0, canvas_width, canvas_height)], canvas_width, canvas_height, allow_rotate, target, max_nodes, state)
            candidate = state.get("best")
            if candidate is not None:
                candidate.strategy = name
                candidate.nodes = state["nodes"]
                if _better(candidate, best):
                    best = candidate
        if best is not None and best.count == target:
            return best
    return PagePlan([], list(items), [Rect(0, 0, canvas_width, canvas_height)], canvas_width, canvas_height)


def plan_all_pages(items: list[VirtualItem], canvas_width: float, canvas_height: float, allow_rotate: bool = True, max_nodes: int = 250_000) -> list[PagePlan]:
    remaining = list(items)
    pages: list[PagePlan] = []
    while remaining:
        page = choose_best_page(remaining, canvas_width, canvas_height, allow_rotate, max_nodes)
        if not page.placements:
            break
        pages.append(page)
        placed_ids = {placement.item.item_id for placement in page.placements}
        remaining = [item for item in remaining if item.item_id not in placed_ids]
    if remaining:
        pages.append(PagePlan([], remaining, [Rect(0, 0, canvas_width, canvas_height)], canvas_width, canvas_height))
    return pages
