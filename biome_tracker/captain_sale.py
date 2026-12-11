"""Visual checks at Captain Flarg's saved click points; none of these move the mouse."""
import base64
import functools
import zlib

import cv2
import numpy as np


@functools.lru_cache(maxsize=3)
def _stamp(name):
    # Small binary silhouettes, not a crop of the game or desktop.
    h, w, bits = {
        "sell": (16, 29, "eJxjYIACxg77Bh7HHoYkHvXPAgmGMxp/9hxhOP9MwS3BkM1YssN+fo8DAwoAAJHrDN0="),
        "close": (26, 26, "eJxjYIABBQYBGQY55gZ2hgLmBj7GA4wHHjBUVDCwWzAw/GFgkGNgYG9gYP7AwHiOgeHhAZCMBTuDDMMDPgYZdqDUAQYHuEkMAFkNDm4="),
        "open": (17, 50, "eJxjYMAA9h9AJJ8NiGTu///+/z+Gx/d+3/99wOL7vM9zPvDZPt//3Ia5v/Kd4HGgRHVf8QHb7/Mez/nA//P//vdAXRVgU+QwzAUAFv4iQw=="),
    }[name]
    raw = zlib.decompress(base64.b64decode(bits))
    return np.unpackbits(np.frombuffer(raw, dtype=np.uint8))[:h*w].reshape(h, w)*255


def _control(rgb, point, name, scale):
    x, y = point
    h, w = rgb.shape[:2]
    dx = round((80 if name != "close" else 23)*scale)
    dy = round((27 if name != "close" else 23)*scale)
    a = rgb[max(y-dy, 0):min(y+dy+1, h), max(x-dx, 0):min(x+dx+1, w)]
    if not a.size:
        return False
    if name == "open":
        r,g,b = a.astype(np.int16).transpose(2,0,1)
        gray = np.clip(g-np.maximum(r,b), 0, 255).astype(np.uint8)
    else:
        gray = a.max(2)
    if int(gray.max()) - int(gray.min()) < 28:
        return False
    template = _stamp(name)
    base = 1.65 if name == "open" else 1.0
    for f in (1, .9, 1.1, .8, 1.25, .7, 1.45):
        s = base*scale*f
        size = (max(5, round(template.shape[1]*s)), max(5, round(template.shape[0]*s)))
        if size[0] > gray.shape[1] or size[1] > gray.shape[0]:
            continue
        model = cv2.resize(template, size, interpolation=cv2.INTER_AREA)
        score = cv2.matchTemplate(gray, model, cv2.TM_CCOEFF_NORMED)
        _, quality, _, (mx,my) = cv2.minMaxLoc(score)
        if quality >= (.75 if name=="close" else .70):
            patch = gray[my:my+size[1], mx:mx+size[0]]
            return float(np.median(patch[model>140])) or 1.0
    return False


def _markers(mask, scale):
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    corners = []
    for x,y,w,h,area in stats[1:].tolist():
        if (max(3, 5*scale) <= w <= 27*scale and max(3, 5*scale) <= h <= 27*scale
                and .62 < w/h < 1.6 and .18 < area/(w*h) < .76):
            corners.append((x+w//2,y+h//2))
    return corners


def _confirm(rgb, point, scale):
    x,y = point
    h,w = rgb.shape[:2]
    left, top = max(0, x-round(310*scale)), max(0, y-round(91*scale))
    a = rgb[top:min(h,y+round(91*scale)), left:min(w,x+round(730*scale))]
    if not a.size:
        return False, False
    r,g,b = a.astype(np.int16).transpose(2,0,1)
    green = (g>=115)&(g-r>=24)&(g-b>=24)
    red = (r>=115)&(r-g>=24)&(r-b>=24)
    gx,gy = x-left,y-top
    def glyph(mask, cx, cy, dx, dy):
        x1,x2 = max(0,round(cx-dx)),min(mask.shape[1],round(cx+dx+1))
        y1,y2 = max(0,round(cy-dy)),min(mask.shape[0],round(cy+dy+1))
        roi=mask[y1:y2,x1:x2]
        return bool(roi.size and .06 < roi.mean() < .80)
    def framed(mask, corners, must_contain=None):
        rows = []
        for ax,ay in corners:
            for bx,by in corners:
                bw=bx-ax
                if not 135*scale < bw < 485*scale or abs(ay-by)>max(2,bw*.024):
                    continue
                for cx,cy in corners:
                    bh=cy-ay
                    if not bw*.11 < bh < bw*.32 or abs(cx-ax)>max(2,bw*.024):
                        continue
                    if not any(abs(dx-bx)<=max(2,bw*.024) and abs(dy-cy)<=max(2,bw*.024) for dx,dy in corners):
                        continue
                    if must_contain is not None and not (ax<must_contain[0]<bx and ay<must_contain[1]<cy):
                        continue
                    mid=((ax+bx)/2,(ay+cy)/2)
                    if glyph(mask,*mid,bw*.24,bh*.32):
                        rows.append((*mid,bw,bh))
        return rows
    # Limit work on noisy world textures. The dialogue lives near the middle of the client.
    gc,rc = _markers(green,scale), _markers(red,scale)
    if max(len(gc),len(rc))>56:
        return False, True
    greens = framed(green,gc,(gx,gy))
    reds = framed(red,rc)
    for cx,cy,bw,bh in greens:
        for rx,ry,rw,rh in reds:
            if (1.05*bw < rx-cx < 1.4*bw and abs(ry-cy)<.2*bh
                    and .85*bw < rw < 1.15*bw and .78*bh < rh < 1.25*bh):
                return True, True
    # A surviving Cancel control to the right can mean a covered/animating Sell.
    return False, bool(greens or any(abs(ry-gy)<rh and .55*rw<rx-gx<1.85*rw for rx,ry,rw,rh in reds))


def capture_plan(point, tab, close, rect, control):
    x,y,w,h = rect
    scale = min(3.0,max(.38,min(w/1920,h/1017)))
    anchors = [point] if control == "open" else [point,tab,close]
    def bounds(p, l,t,r,b):
        return (int(p[0]-l*scale),int(p[1]-t*scale),int(p[0]+r*scale+1),int(p[1]+b*scale+1))
    boxes = [bounds(p,85,32,85,32) for p in anchors]
    if control == "confirm":
        boxes.append(bounds(point,315,95,735,95))
    x0=max(x,min(b[0] for b in boxes)); y0=max(y,min(b[1] for b in boxes))
    x1=min(x+w,max(b[2] for b in boxes)); y1=min(y+h,max(b[3] for b in boxes))
    return (x0,y0,max(0,x1-x0),max(0,y1-y0)), scale


def inspect_sale(image, origin, scale, point, tab, close, control):
    rgb=np.asarray(image.convert("RGB"))
    def local(p):
        return (p[0]-origin[0],p[1]-origin[1])
    if control == "open":
        ok=_control(rgb,local(point),"open",scale)
        return bool(ok),"Open visible" if ok else "dialogue not found"
    close_light = _control(rgb,local(close),"close",scale)
    if not close_light or not _control(rgb,local(tab),"sell",scale):
        return False,"shop not verified"
    if control == "close" and close_light < 173:
        return False,"shop obscured by dialogue"
    if control != "confirm":
        return True,"shop visible"
    yes,partial=_confirm(rgb,local(point),scale)
    if yes:
        return True,"paired Sell and Cancel controls"
    return False,"dialogue ambiguous" if partial or close_light < 173 else "shop visible without confirmation"
