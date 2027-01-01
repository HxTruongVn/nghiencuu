"""Repeat a finished group without expanding the editable formula or its history."""
from .nested import Layout


def _axis(tree, axis, available, gap, spread, compact, limit=0):
    length = (tree.width, tree.height)[axis]
    # Templates and mouse edits may have already distributed unused paper
    # across the design. Reclaim only empty bands, never pixels of a slot.
    # Explicit formula spacing, padding and hidden reservations stay intact.
    tracks = []
    if spread and compact and all(tree.enabled):
        for rect in sorted(tree.rects, key=lambda r: r[axis]):
            start, end = rect[axis], rect[axis+2]
            if tracks and start <= tracks[-1][1]:
                tracks[-1][1] = max(end, tracks[-1][1])
            else:
                tracks.append([start, end])
    if not tracks:
        tracks = [[0, length]]
    used = sum(end-start for start,end in tracks)
    gap = 0 if spread else gap
    count = (available+gap)//(used+gap) if used else 0
    if limit:
        count = min(count, limit)
    if count < 1:
        raise ValueError("Không đủ chỗ cho một cụm phôi sau khi trừ bốn lề.")
    # Keep the exact original geometry if there is no additional copy.
    if count == 1 and compact and spread:
        return 1, length, lambda i,p: p
    free = available-count*used
    spaces = len(tracks)*count-1
    offsets = {}
    cursor = 0
    for j,(left,right) in enumerate(tracks):
        offsets[left] = (j, cursor-left)
        cursor += right-left
    from bisect import bisect_right
    starts = list(offsets)

    def place(i,p):
        j, offset = offsets[starts[bisect_right(starts,p)-1]]
        if spread:
            shift = round((i*len(tracks)+j)*free/spaces) if spaces else free//2
        else:
            shift = i*gap
        return p+offset+i*used+shift

    return count, place(count-1, tracks[-1][1]), place


def repeat_layout(tree, width, height, gx, gy, spread_x, spread_y, compact, limit=0):
    if not any(tree.enabled):
        raise ValueError("Hãy hiện ít nhất một ô trước khi lặp cụm.")
    cols,w,x = _axis(tree,0,width,gx,spread_x,compact,limit)
    rows,h,y = _axis(tree,1,height,gy,spread_y,compact,(limit+cols-1)//cols)
    total = min(limit, cols*rows) if limit else cols*rows
    if total*len(tree.rects) > 10000:
        raise ValueError("Lặp vượt 10.000 ô. Hãy tăng kích thước phôi hoặc giảm khổ giấy.")
    if cols*rows == 1:
        return tree, (1,1)
    addresses,rects = [],[]
    for row in range(rows):
        for col in range(cols):
            number = row*cols+col+1
            if number > total:
                break
            for address,(l,t,r,b) in zip(tree.addresses,tree.rects):
                addresses.append(f"P{number}/{address}")
                rects.append((x(col,l),y(row,t),x(col,r),y(row,b)))
    return Layout(w,h,tuple(addresses),tuple(rects),tree.enabled*total), (cols,rows)
