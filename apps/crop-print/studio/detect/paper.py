"""Check paper coverage and transitions on sparse samples in source coordinates."""
import cv2
import numpy as np

from .geometry import (_line_from_points, _line_intersection_coefficients,
                       _estimate_aspect, quad_iou, quad_issues)


def _samples(image, xy):
    h, w = image.shape[:2]
    valid = ((xy >= 0) & (xy <= [w-1, h-1])).all(axis=-1)
    pixels = cv2.remap(image, xy.astype(np.float32), None, cv2.INTER_LINEAR)
    return cv2.cvtColor(pixels, cv2.COLOR_BGR2LAB).astype(np.float32), valid


def _grid(image, q):
    t = np.linspace(.025, .975, 24)[:, None]
    top = q[0] + t*(q[1]-q[0])
    bottom = q[3] + t*(q[2]-q[3])
    lab, valid = _samples(image, top + t[:, None]*(bottom-top))
    return lab[valid]


def _palette(grid):
    # Retain up to three frequent tones, ignoring isolated ink and highlights.
    groups = []
    remaining = grid
    for _ in range(3):
        if len(remaining) < 64:
            break
        bins, counts = np.unique((remaining//24).astype(int), axis=0, return_counts=True)
        center = bins[counts.argmax()]*24 + 12
        near = np.sum((remaining-center)**2, axis=1) < 26**2
        if near.sum() < .10*len(grid):
            break
        groups.append(np.median(remaining[near], axis=0))
        remaining = remaining[~near]
    return groups


def _paper(colors, groups):
    return np.logical_or.reduce([np.sum((colors-c)**2, axis=-1) < 24**2 for c in groups])


def _bands(image, q, offsets):
    sides = np.roll(q, -1, axis=0)-q
    normals = sides[:, ::-1]*[-1, 1]/np.linalg.norm(sides, axis=1)[:, None]
    base = q[:, None] + np.linspace(.10, .90, 48)[None, :, None]*sides[:, None]
    xy = base[:, None] + offsets[None, :, None, None]*normals[:, None, None]
    colors, valid = _samples(image, xy.reshape(-1, 48, 2))
    return colors.reshape(4, -1, 48, 3), valid.reshape(4, -1, 48), normals


def _profile(image, q, groups, gap):
    colors, valid, _ = _bands(image, q, gap*np.array([-1.5, -1, 1, 1.5]))
    outer, inner = colors[:, :2].mean(axis=1), colors[:, 2:].mean(axis=1)
    ok = valid.all(axis=1)
    count = ok.sum(axis=1)
    def fraction(mask):
        return (ok & mask).sum(axis=1)/np.maximum(count, 1)
    contrast = fraction(np.linalg.norm(inner-outer, axis=-1) > 17)
    inside = fraction(_paper(inner, groups))
    outside = fraction(_paper(outer, groups))
    strength = .6*contrast + .4*(inside-outside)
    return strength, inside, outside, count >= 28


def _shift(image, q, groups, gap, weak):
    # Search inward and outward. Require a sustained transition along the side.
    offsets = np.arange(-12, 13)*gap*.65
    colors, valid, normals = _bands(image, q, offsets)
    paper = _paper(colors, groups)
    lines = []
    changed = False
    for i in range(4):
        a, b = q[i], q[(i+1) % 4]
        shift = 0
        if weak[i]:
            ok = valid[i, :-4] & valid[i, 4:]
            delta = np.linalg.norm(colors[i, 4:]-colors[i, :-4], axis=-1)
            transition = ok & paper[i, 4:] & ~paper[i, :-4] & (delta > 22)
            sharp = np.linalg.norm(colors[i, 3:-1]-colors[i, 1:-3], axis=-1)
            scores = (transition*np.minimum(sharp, 40)).mean(axis=1)
            best = int(scores.argmax())
            if transition[best].mean() >= .65 and scores[best] > 14:
                # Centre a step that straddles two equally strong samples.
                nearby = np.abs(np.arange(len(scores))-best) <= 1
                shift = offsets[2:-2][nearby & (scores >= .95*scores[best])].mean()
                changed |= bool(shift)
        line = _line_from_points(np.float32([a, b])+shift*normals[i])
        if line is None:
            return None
        lines.append(line)
    if changed:
        corners = [_line_intersection_coefficients(lines[i-1], lines[i]) for i in range(4)]
        if all(c is not None for c in corners):
            return np.float32(corners)
    return None


def inspect_paper(image, first, ratio=None):
    q = np.float32(first.quad)
    span = min(np.linalg.norm(np.roll(q, -1, axis=0)-q, axis=1))
    if span < 100 or not cv2.isContourConvex(q) or cv2.contourArea(q, oriented=True) <= 0:
        return None
    if image.ndim == 2:
        image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    grid = _grid(image, q)
    groups = _palette(_grid(image, q*.78 + q.mean(axis=0)*.22))
    if not groups:
        return None
    coverage = _paper(grid, groups).mean()
    if coverage < .48:
        return None
    gap = max(3, span*.015)
    strength, inside, outside, valid = _profile(image, q, groups, gap)
    weak = valid & (strength < .40)
    # A clipped outer strip is unknown. Use only visible inside samples
    # to flag excess backing, then require a measurable replacement edge.
    if not valid.all() and max(image.shape[:2]) >= 1.5*min(image.shape[:2]):
        inner, seen, _ = _bands(image, q, gap*np.array([2, 3]))
        foreign = (~valid & (seen.all(axis=1).sum(axis=1) >= 36)
                   & ((_paper(inner, groups) | ~seen).mean(axis=(1, 2)) < .25))
        weak |= foreign
    else:
        foreign = np.zeros(4, dtype=bool)
    if not weak.any():
        return None
    candidates = []
    if first.corner_hint is not None:
        candidates.append((first.corner_hint, 'DocAligner'))
    if weak.sum() <= 2:
        candidates.append((_shift(image, q, groups, gap, weak), 'Dò cạnh'))
    if foreign.any() or np.sum(weak & (inside > .65) & (outside > .65)) >= 3:
        from .page_edges import page_proposal
        page = page_proposal(image, q)
        if page:
            candidates.append((page[0], 'Mép trang'))
    for new, method in candidates:
        if new is None or not np.isfinite(new).all() or quad_issues(new, image.shape, None):
            continue
        if (new < 0).any() or (new > [image.shape[1]-1, image.shape[0]-1]).any():
            continue
        overlap = quad_iou(q, new)
        if overlap > .985 or overlap < (.28 if method == 'Mép trang' else .76):
            continue
        if ratio and abs(_estimate_aspect(new)/ratio-1) > .12:
            continue
        after = _paper(_grid(image, new), groups).mean()
        score, _, _, measured = _profile(image, new, groups, gap)
        check = weak & measured
        if not check.any() or after < max(.48, coverage-.13):
            continue
        if np.any(valid & ~weak & (strength > .50) & (~measured | (score < strength-.20))):
            continue
        gain = np.mean(score[check]-strength[check])
        # An independent four-corner estimate can resolve two nested rims.
        corroborated = (method == "DocAligner" and measured.all()
                        and check.sum() >= 2 and np.all(score >= strength-.05))
        improved = gain > .30 or (gain > .20 and (after > coverage+.07 or corroborated))
        if improved and np.mean(score[check]) > .50:
            return new, method, coverage, after
    return None
