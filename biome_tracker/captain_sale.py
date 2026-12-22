"""The green Sell confirmation button is the only sale control inspected."""
import cv2
import numpy as np

from .fishing_controls import label_matches


def capture_plan(point, rect):
    left, top, width, height = rect
    x, y = point
    scale = min(3.0, max(.38, min(width / 1920, height / 1017)))
    dx, dy = round(310 * scale), round(91 * scale)
    x0, y0 = max(left, x-dx), max(top, y-dy)
    x1, y1 = min(left+width, x+dx+1), min(top+height, y+dy+1)
    return (x0, y0, x1-x0, y1-y0), scale


def _markers(mask, scale):
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    corners = {}
    for x,y,w,h,area in stats[1:].tolist():
        if (max(3, 5*scale) <= w <= 27*scale and max(3, 5*scale) <= h <= 27*scale
                and .62 < w/h < 1.6 and .18 < area/(w*h) < .76):
            # Measure the actual vertical span, including the bottom stroke.
            corners[x+w//2,y+h//2] = (y, y+h-1)
    return corners


def inspect_sale(image, origin, scale, point):
    # All four green corners must enclose the saved click. Never retarget it.
    x, y = point[0]-origin[0], point[1]-origin[1]
    r, g, b = np.asarray(image.convert("RGB"), dtype=np.int16).transpose(2, 0, 1)
    green = (g >= 115) & (g-r >= 24) & (g-b >= 24)
    corners = _markers(green, scale)
    if len(corners) > 56:
        return False, "confirmation ambiguous"
    partial = False
    for ax, ay in corners:
        for bx, by in corners:
            bw = bx-ax
            margin = max(2, bw*.024)
            if not (135*scale < bw < 485*scale and ax < x < bx and abs(ay-by) <= margin):
                continue
            if abs(ay-y) < bw*.32:
                partial = True
            # The centers define the frame geometry. The click must lie strictly
            # inside the two top edges and both corresponding bottom edges.
            if y <= max(corners[ax,ay][0], corners[bx,by][0]):
                continue
            for cx, cy in corners:
                bh = cy-ay
                if not (bw*.11 < bh < bw*.32 and y < corners[cx,cy][1] and abs(cx-ax) <= margin):
                    continue
                if not any(abs(dx-bx) <= margin and abs(dy-cy) <= margin and y < corners[dx,dy][1]
                           for dx, dy in corners):
                    continue
                mx, my = (ax+bx)/2, (ay+cy)/2
                ink = green[round(my-bh*.32):round(my+bh*.32+1),
                            round(mx-bw*.24):round(mx+bw*.24+1)]
                if .06 < ink.mean() < .80 and label_matches(ink, "Sell"):
                    return True, "Sell confirmation visible"
    return False, "confirmation ambiguous" if partial else "Sell confirmation absent"
