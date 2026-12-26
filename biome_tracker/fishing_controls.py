"""Local shape checks on fresh frames. All input points remain user supplied."""
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont


# Bright strokes of the in-game confirmation label, cropped to the glyphs.
# No background, panel geometry or screen location is part of the template.
_SELL_LABEL = (
    "...................................####....####",
    "#############......................####....####",
    "##############.....................####....####",
    "####......####.....................####....####",
    "####......####.....................####....####",
    "####......####....#############....####....####",
    "####......###.....##############...####....####",
    "####..............####.....#####...####....####",
    "####..............####.....#####...####....####",
    "#############.....####.....#####...####....####",
    ".#############....##############...####....####",
    "..........####....##############...####....####",
    "..........####....####.............####....####",
    "####......####....####.............####....####",
    "####......####....####.....#####...####....####",
    "####......####....####.....#####...####....####",
    "##############....#############....####....####",
    "#############.....#############....####....####",
)


def _normalized(mask):
    x, y, w, h = cv2.boundingRect(mask)
    return cv2.resize(mask[y:y+h, x:x+w].astype(np.float32), (40, 16), interpolation=cv2.INTER_AREA)


@lru_cache(maxsize=2)
def _lettering(label):
    # Compare only the ink inside a verified frame, never text elsewhere on screen.
    shapes = []
    if label == "Sell":
        bitmap = np.array([[pixel == "#" for pixel in row] for row in _SELL_LABEL], dtype=np.uint8)
        shapes.append(_normalized(bitmap))
    try:
        fonts = [ImageFont.load_default(size=size) for size in (17, 21)]
    except TypeError:
        fonts = [ImageFont.load_default()]
    for name in ("segoeui.ttf", "arialbd.ttf", "times.ttf", "arial.ttf", "georgia.ttf"):
        try:
            fonts.extend(ImageFont.truetype(name, size) for size in (17, 22))
        except OSError:
            continue
    for font in fonts:
        for stroke in (0, 1):
            tile = Image.new("L", (140, 50))
            ImageDraw.Draw(tile).text((4, 2), label, font=font, fill=255, stroke_width=stroke)
            shapes.append(_normalized((np.asarray(tile) > 95).astype(np.uint8)))
    for thickness in (1, 2):
        tile = np.zeros((48, 120), np.uint8)
        cv2.putText(tile, label, (3, 32), cv2.FONT_HERSHEY_SIMPLEX, .7, 1, thickness)
        shapes.append(_normalized(tile))
    return shapes


def label_matches(ink, label):
    mask = ink.astype(np.uint8)
    x, y, w, h = cv2.boundingRect(mask)
    if (h < 6 or w < 12 or not 1.45 <= w/h <= 3.8
            or abs(x + w/2 - mask.shape[1]/2) > max(4, w*.22)
            or not .13 < mask.mean() * mask.size / (w*h) < .76):
        return False
    sample = _normalized(mask)
    if label == "Sell":
        # Both final stems run the full height. A dotted i or a crossbar
        # on an f must not be enough to match "ll".
        if any(sample[:, a:b].min(axis=0).max() < .35 for a, b in ((25, 33), (34, 40))):
            return False
    # A shared suffix alone (e.g. Bell vs Sell) can score highly on a full tile.
    for model in _lettering(label):
        def similarity(a, b):
            return cv2.matchTemplate(sample[:, a:b], model[:, a:b], cv2.TM_CCOEFF_NORMED)[0, 0]
        if (similarity(0, 40) >= .70 and similarity(0, 12) >= .59 and similarity(21, 40) >= .58
                and (label != "Sell" or similarity(30, 40) >= .65)):
            return True
    return False


def cast_state(frame):
    """Classify the fixed BGR probe centered on the user's Fish point."""
    b, g, r = np.moveaxis(frame.astype(np.int16), -1, 0)
    h, w = b.shape
    if (h, w) != (64, 210):
        return "blocked"
    # Relative contrast against the inside of the frame survives a blue or
    # red translucent fill. A solid blue patch has no inward-facing edges.
    blue = (b >= 80) & (b-g >= 10) & (b-r >= 18)
    upper = blue & (b - np.roll(b, -4, axis=0) >= 14)
    lower = blue & (b - np.roll(b, 4, axis=0) >= 14)
    top_rows = np.flatnonzero(upper[:h//2].sum(axis=1) >= 68)
    bottom_rows = np.flatnonzero(lower[h//2+1:].sum(axis=1) >= 68) + h//2+1
    state = "missing"
    for top in top_rows:
        for bottom in bottom_rows:
            height = bottom-top
            if not 10 <= height <= 46:
                continue
            shared = np.flatnonzero(upper[top] & lower[bottom])
            if shared.size < 65:
                continue
            left, right = int(shared[0]), int(shared[-1])
            width = right-left
            if not (left+12 < w//2 < right-12 and 3.6 < width/height < 10):
                continue
            # The vertical strokes can stop short of the middle of the button.
            def corner(x, direction):
                cols = np.arange(max(0,x-3), min(w,x+4))
                inside = cols + direction*5
                stroke = blue[:,cols] & (b[:,cols]-b[:,inside] >= 13)
                return (stroke[top+1:top+7].sum(0) >= 2) & (stroke[bottom-6:bottom].sum(0) >= 2)
            if not corner(left, 1).any() or not corner(right, -1).any():
                continue
            mid = (left+right)//2
            span = int(width*.29)
            pad = max(2, int(height*.10))
            band = b[top+pad:bottom-pad+1, left+4:right-3]
            bg = np.median(np.hstack((band[:,:width//7],band[:,-width//7:])), axis=1)
            roi = np.s_[top+pad:bottom-pad+1, mid-span:mid+span+1]
            ink = (b[roi] >= 80) & (b[roi]-bg[:,None] >= 27) & (b[roi]+12 >= r[roi])
            if label_matches(ink, "Fish"):
                return "ready"
            if state != "label":
                state = "label" if .015 < ink.mean() < .40 else "uncertain"
    return state


def slot_grid(image, scale):
    """An overlaid grid of slots is not a fishing HUD."""
    gray = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(gray, 18, 42)
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    slots = []
    for outline in cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = cv2.boundingRect(outline)
        if (52*scale < w < 152*scale and .8 < w/h < 1.22
                and cv2.contourArea(outline) > .78*w*h):
            if not any(abs(x-a) < .12*w and abs(y-b) < .12*h for a,b,_ in slots):
                slots.append((x,y,w))
    # A couple of square tiles in the game world are not an inventory.
    # Require two aligned rows and columns, not two arbitrary squares.
    for x,y,w in slots:
        same = [(a,b) for a,b,size in slots if abs(size-w)<.15*w]
        right = [a for a,b in same if .85*w<a-x<2*w and abs(b-y)<.12*w]
        below = [b for a,b in same if .85*w<b-y<2*w and abs(a-x)<.12*w]
        if any(abs(a-r)<.12*w and abs(b-d)<.12*w
               for r in right for d in below for a,b in same):
            return True
    return False


def result_state(image, center, scale):
    """Check for a small X at the saved catch point and a panel edge beside it."""
    x, y = center
    gray = cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2GRAY)
    radius = round(26*scale)
    if min(x, y, gray.shape[1]-x, gray.shape[0]-y) < radius:
        return "blocked"
    tile = gray[y-radius:y+radius+1, x-radius:x+radius+1]
    cutoff = max(105, int(np.median(tile))+42)
    _, _, stats, _ = cv2.connectedComponentsWithStats((tile >= cutoff).astype(np.uint8))
    # A horizontal header or long side distinguishes the catch panel from
    # an isolated character in chat. The X itself must cover the click.
    edges = cv2.Canny(gray, 20, 45)
    def line(patch, n):
        return cv2.morphologyEx(patch, cv2.MORPH_OPEN, np.ones((1,n),np.uint8),
                                borderType=cv2.BORDER_CONSTANT, borderValue=0).any()
    header = line(edges[:y+radius, :x], round(83*scale))
    side = line(edges[y:, x-radius:].T, round(72*scale))
    for a, b, w, h, area in stats[1:]:
        if not (7*scale <= w <= 36*scale and .63 < w/h < 1.5
                and abs(a+w/2-radius) <= w*.65 and abs(b+h/2-radius) <= h*.65):
            continue
        mark = cv2.resize((tile[b:b+h,a:a+w] >= cutoff).astype(np.float32), (11,11),
                          interpolation=cv2.INTER_AREA)
        i, j = np.indices(mark.shape)
        d = np.minimum(abs(i-j), abs(i+j-10))
        if (mark[d <= 1].mean() > .36 and mark[d >= 3].mean() < .23
                and min(mark[:4,:4].mean(),mark[-4:,:4].mean(),
                        mark[:4,-4:].mean(),mark[-4:,-4:].mean()) > .15):
            return "result" if header or side else "blocked"
    return "blocked" if header and side else "clear"
