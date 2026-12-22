"""
Memory Match auto-player mixin for EndSol Macro.

Sol's RNG Memory Match (added Eon 1-2, expanded Summer 2026):
  - 5x4 grid of tiles, 10 chances (each chance = 2 tiles flipped)
  - Match identical pairs; matched tiles stay revealed (green)
  - 12 hour cooldown between matches (-3h per ad watched, max 3 ads)
  - Location: near the beach, opposite direction from fishing
  - Rewards: Potions, Void Coin, Rune, Godly/Heavenly/Godlike Potion, etc.

Player logic ( rewrite, image-only - no item-name OCR):
  1. Click Start, wait for the panel to load, wait until tiles render
  2. Each attempt opens exactly 2 tiles (10 attempts per game):
       - a remembered pair (same item art AND same quantity) is collected
         from memory first - never spend attempts blindly;
       - otherwise reveal unknown tiles one by one; every reveal is stored
         in a full 20-tile memory (item art + quantity at that position);
       - a newly revealed tile that matches a remembered tile is paired
         with it immediately (the remembered tile becomes this attempt's
         second flip);
  3. After the second flip the game itself is the arbiter: a scored pair
     stays revealed with a green highlight, a missed pair flips back
     covered. The verdict is read from the board after a configurable
     resolve delay - memory is never "corrected" against the game.
  4. An item type may appear as ONE pair (2 tiles) or TWO pairs (4 tiles),
     never more; any two identical unmatched tiles can be paired.
  5. When all 10 attempts are spent the game reveals every tile and shows
     the Close button (handled by play_memory_match).
"""

import json
import re
import os
import shutil
import time

import numpy as np
from datetime import datetime, timedelta

import sys
if sys.platform == "linux":
    from ports.linux.inputs import autoit, win32gui, keyboard
else:
    import autoit
    import win32gui
from .coordinates import get_client_rect_screen, screenshot_region, valid_client_point, valid_client_region
from .base_support import PREP_MOUSE_EXTRA_DELAY, ensure_english_layout_silent

try:
    from .config import APPDATA_BASE
except Exception:  # pragma: no cover - direct-file import fallback
    APPDATA_BASE = None

if sys.platform != "linux":
    try:
        import keyboard  # character reset (Esc -> R -> Enter)
    except Exception:  # pragma: no cover - keyboard is a hard dependency of the macro
        keyboard = None


# Minimum waits before sampling a flip. After the second tile, poll the
# board so a resolved turn can advance without an extra fixed pause.
MM_START_DELAY = 4.0            # panel load after Start
MM_REVEAL_DELAY = 0.45
MM_SECOND_REVEAL_DELAY = 0.30
MM_RESOLVE_TIMEOUT = 3.0
MM_RESOLVE_POLL_INTERVAL = 0.18
MM_MAX_TURNS = 10
MM_GREEN_FRACTION = 0.2         # matched tiles carry a large green highlight


def _pixel_values(image):
    flattened = getattr(image, "get_flattened_data", None)
    return list(flattened() if flattened else image.getdata())

def _covered_board_centers(image, origin):
    """Find the 5×4 lattice formed by the white stars on covered cards."""
    bright = np.min(np.asarray(image.convert("RGB")), axis=2) >= 230

    def axis_centers(axis, count):
        projection = bright.sum(axis=axis)
        peaks = np.flatnonzero(projection >= bright.shape[axis] * 0.07)
        runs = np.split(peaks, np.flatnonzero(np.diff(peaks) > 1) + 1)
        centers = [int(round(float(run.mean()))) for run in runs if run.size >= 3]
        if len(centers) != count:
            return []
        spacing = np.diff(centers)
        if spacing.min() < len(projection) / (count + 1) or spacing.max() > spacing.min() * 1.12:
            return []
        return centers

    xs = axis_centers(0, 5)
    ys = axis_centers(1, 4)
    if not xs or not ys or not all(bright[y, x] for y in ys for x in xs):
        return None
    x0, y0 = origin
    cells = [(x0 + x, y0 + y, c, r) for r, y in enumerate(ys) for c, x in enumerate(xs)]
    return cells, min(np.diff(xs)), min(np.diff(ys))


def _mm_data_dir(sub: str = "memory_match") -> str:
    """Temporary Memory Match data (captures, baselines, debug shots).

    NOTHING is written inside the macro root: all temporary data lives in
    the user's local application-data folder (%LOCALAPPDATA%/EndSolMacro).
    """
    try:
        if APPDATA_BASE is not None:
            return str(APPDATA_BASE / sub)
    except Exception:
        pass
    return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
                        "EndSolMacro", sub)


def _mm_purge_previous_session(tmpdir: str) -> None:
    """keep ONLY the latest session's captures .

    Every new Memory Match session wipes the previous session's cell
    captures, cover references, baseline and debug shots from the
    screenshot directory; the new session then rewrites everything it
    needs. The folder can no longer grow without bound across days of
    runs. The separate thumb_cache directory is NOT touched."""
    try:
        d = str(tmpdir or "")
        if not d or not os.path.isdir(d):
            return
        import glob as _glob
        for pattern in ("cell_*.png", "cover_ref*.png", "grid_baseline.png"):
            for f in _glob.glob(os.path.join(d, pattern)):
                try:
                    os.remove(f)
                except Exception:
                    pass
        dbg = os.path.join(d, "debug")
        if os.path.isdir(dbg):
            for f in os.listdir(dbg):
                fp = os.path.join(dbg, f)
                try:
                    if os.path.isfile(fp):
                        os.remove(fp)
                except Exception:
                    pass
    except Exception:
        pass

# ---------------------------------------------------------------------------
# Path loading (replay a recorded walk to the Memory Match board)
# ---------------------------------------------------------------------------

_PATHS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "paths")
_MEMORY_MATCH_PATH_FILE = os.path.join(_PATHS_DIR, "memory_match.json")


def _load_path_file(filename: str) -> list:
    """Load a bundled default path file from the project's paths/ directory."""
    try:
        path = os.path.join(_PATHS_DIR, filename)
        if not os.path.exists(path):
            return []
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data.get("events", []) if isinstance(data.get("events"), list) else []
        return []
    except Exception:
        return []


def _load_memory_match_path():
    """Load the recorded walk path. Priority: custom_paths/ > paths/."""
    try:
        from .custom_path_manager import load_path_for_feature_meta
        custom, custom_meta = load_path_for_feature_meta("memory_match")
        if custom:
            return custom, custom_meta
    except Exception:
        pass
    return _load_path_file("memory_match.json"), None


def _build_default_memory_match_path(vip: bool = True):
    """
    Hardcoded walk path that takes the user from spawn to the Memory Match
    board next to the beach. VIP (Game Pass) users get a faster walk; non-VIP
    uses a slower cadence so the macro walks in sync with the slower base speed.
    """
    if vip:
        return [
            {"t": 0.0, "type": "key_down", "key": "w"},
            {"t": 4.6, "type": "key_up", "key": "w"},
            {"t": 4.7, "type": "mouse_move", "x": 960, "y": 540},
            {"t": 4.8, "type": "mouse_down", "button": "right"},
            {"t": 4.9, "type": "mouse_move", "x": 960, "y": 615},
            {"t": 5.3, "type": "mouse_up", "button": "right"},
            {"t": 5.4, "type": "key_down", "key": "w"},
            {"t": 5.6, "type": "key_up", "key": "w"},
            {"t": 5.8, "type": "key_down", "key": "e"},
            {"t": 6.0, "type": "key_up", "key": "e"},
        ]
    return [
        {"t": 0.0, "type": "key_down", "key": "w"},
        {"t": 6.6, "type": "key_up", "key": "w"},
        {"t": 6.7, "type": "mouse_move", "x": 960, "y": 540},
        {"t": 6.8, "type": "mouse_down", "button": "right"},
        {"t": 6.9, "type": "mouse_move", "x": 960, "y": 615},
        {"t": 7.3, "type": "mouse_up", "button": "right"},
        {"t": 7.4, "type": "key_down", "key": "w"},
        {"t": 7.6, "type": "key_up", "key": "w"},
        {"t": 7.8, "type": "key_down", "key": "e"},
        {"t": 8.0, "type": "key_up", "key": "e"},
    ]


_MOVEMENT_KEYS = frozenset({"w", "a", "s", "d", "space"})


def _safe_key_down(key: str):
    try:
        autoit.key_down(key)
    except Exception:
        pass


def _safe_key_up(key: str):
    try:
        autoit.key_up(key)
    except Exception:
        pass


def _release_all_keys():
    for k in ("w", "a", "s", "d", "space", "e"):
        _safe_key_up(k)
    time.sleep(0.05)


def _replay_walk_path(events, sleep_interruptible, should_continue, can_run, speed_multiplier=1.0):
    """Replay a recorded walk path.

    Legacy recordings can include Windows auto-repeat. Hold each key from
    the first key_down to the matching key_up.
    """
    if not events:
        return False
    _kb = keyboard
    if _kb is None:
        return False

    _ALLOWED_KEYS = {"w", "a", "s", "d", "space", "e"}
    evs = [
        e for e in events
        if str(e.get("type", "")) in ("key_down", "key_up")
        and str(e.get("key", "")).lower().strip() in _ALLOWED_KEYS
    ]
    if not evs:
        return False
    evs.sort(key=lambda ev: float(ev.get("t", 0.0)))
    base_t = float(evs[0].get("t", 0.0))
    mult = 1.0
    try:
        mult = float(speed_multiplier)
    except Exception:
        mult = 1.0
    if not (mult and mult > 0.0):
        mult = 1.0

    pressed_keys: set[str] = set()
    start_wall = time.time()
    try:
        for ev in evs:
            if not should_continue() or not can_run():
                return False
            ev_t = (float(ev.get("t", base_t)) - base_t) * mult
            target_wall = start_wall + ev_t
            # Wall-clock wait in small chunks so stop stays responsive.
            while True:
                now = time.time()
                if now >= target_wall:
                    break
                if not should_continue() or not can_run():
                    return False
                time.sleep(min(0.05, max(0.0, target_wall - now)))

            typ = str(ev.get("type", ""))
            k = str(ev.get("key", "")).lower().strip()
            if not k:
                continue
            try:
                if typ == "key_down":
                    if k not in pressed_keys:
                        # Windows auto-repeat of an already-held key — the
                        # key is down, skip the duplicate press.
                        _kb.press(k)
                        pressed_keys.add(k)
                elif typ == "key_up":
                    _kb.release(k)
                    pressed_keys.discard(k)
            except Exception:
                pass
        return bool(should_continue() and can_run())
    finally:
        for key_name in list(pressed_keys):
            try:
                _kb.release(key_name)
            except Exception:
                pass
        _release_all_keys()


# ---------------------------------------------------------------------------
# OCR helpers (uses project's winocr if available)
# ---------------------------------------------------------------------------

def _ocr_image(image_path: str) -> str:
    """Run OCR on an image file, return lowercased text. Falls back to '' on error."""
    try:
        if sys.platform == "linux":
            from ports.linux import ocr as winocr
        else:
            import winocr  # type: ignore
        result = winocr.image_to_text(image_path)
        return (result or "").lower().strip()
    except Exception:
        return ""


def _capture_tile_screenshot(x: int, y: int, w: int, h: int, save_path: str) -> bool:
    """Capture a screen region and save to a file. Returns True on success."""
    try:
        img = screenshot_region((x, y, w, h))
        img.save(save_path)
        return True
    except Exception:
        return False


def _tile_signature(img) -> tuple | None:
    """
    Perceptual signature of a tile screenshot.

    Tiles are IMAGES (only the quantity is text), so matching is done on the
    pixels: downscale to 16x16 RGB and subtract the channel means so small
    lighting/antialiasing differences do not shift the signature.
    """
    try:
        small = img.resize((16, 16)).convert("RGB")
        data = _pixel_values(small)
        n = max(1, len(data))
        mr = sum(p[0] for p in data) / n
        mg = sum(p[1] for p in data) / n
        mb = sum(p[2] for p in data) / n
        sig = []
        for p in data:
            sig.append(p[0] - mr)
            sig.append(p[1] - mg)
            sig.append(p[2] - mb)
        return tuple(sig)
    except Exception:
        return None


def _tile_similarity(a, b) -> float:
    """1.0 = identical tile art, 0.0 = completely different."""
    if a is None or b is None:
        return 0.0
    try:
        total = 0.0
        for va, vb in zip(a, b):
            total += abs(va - vb)
        max_total = 255.0 * max(1, len(a))
        return max(0.0, 1.0 - (total / max_total))
    except Exception:
        return 0.0


def _tile_bg_color(img) -> tuple | None:
    """Median color of the tile's outer ring = card/background base color."""
    try:
        arr = np.asarray(img.convert("RGB")).astype(float)
        h, w, _ = arr.shape
        k = max(2, int(min(h, w) * 0.10))
        ring = np.concatenate([
            arr[:k].reshape(-1, 3), arr[-k:].reshape(-1, 3),
            arr[:, :k].reshape(-1, 3), arr[:, -k:].reshape(-1, 3),
        ])
        return tuple(np.median(ring, axis=0))
    except Exception:
        return None


# A revealed tile shows real item art (hundreds of content pixels on a live
# capture); a COVERED card or a mid-flip frame has almost none. Any capture
# below this content floor is treated as not-a-tile-item (covered/unreadable)
# and NEVER enters memory - covered cells used to pass as "identical items"
# and made the matcher click random covered pairs forever.
_MIN_ICON_PIXELS = 40

# a revealed tile's OPAQUE art is strongly saturated (live board:
# 7000+ saturated px), a covered card is not (<= ~1200 through the dimming
# translucent panel). The gap between the two decides "is this tile showing
# an item" — see _tile_icon_descriptor. Configurable, since the threshold
# depends on the game's art and the panel's translucency.
_MIN_ART_PIXELS = 2500

# DIM ITEMS. Live board (cell_0_0.png): a
# muted brown item keeps only ~1.8k saturated px even at saturation > 30 —
# the 2500 gate read a REVEALED tile as "unreadable" forever and the loop
# re-clicked the open cell endlessly. Dim items still draw their WHITE
# QUANTITY BARS in the lower strip of the tile; covered cards have none
# (their gray emblem ends above the strip, the card back is uniform).
# A dim capture therefore passes the gate only with bar evidence.
# floor lowered 500 -> 200 — a real-board item measured only 297
# saturated px (cell_2_0.png) with 220 bar pixels; covered detection no
# longer relies on the art gate alone (see the covered-reference diff).
_MIN_ART_PIXELS_DIM = 200


def _tile_has_qty_bars(rgb, h: int, w: int) -> bool:
    """White quantity-bar evidence in the LOWER strip of a revealed tile.

    The strip starts below the covered card's emblem (measured: emblem
    ends at y~0.77 of the tile, the bars sit at y 0.80..0.95) and counts
    pixels that are BOTH clearly brighter than the tile's own background
    ring AND low-saturated — the white bars and quantity digits. Covered
    cards keep this region uniform (nothing differs from the background),
    and a mid-flip frame whose background is uniformly bright differs from
    its own background nowhere, so neither can fake the bars."""
    try:
        ring = np.concatenate([
            rgb[:2].reshape(-1, 3), rgb[-2:].reshape(-1, 3),
            rgb[:, :2].reshape(-1, 3), rgb[:, -2:].reshape(-1, 3)])
        bg = np.median(ring, axis=0)
        strip = rgb[int(h * 0.78):int(h * 0.98), int(w * 0.10):int(w * 0.90)]
        if strip.size == 0:
            return False
        mx = strip.max(axis=2)
        mn = strip.min(axis=2)
        sat = np.where(mx > 0, (mx - mn) * 255 // np.maximum(mx, 1), 0)
        bars = (mx > 170) & (sat < 70) & (np.abs(strip - bg).max(axis=2) > 50)
        return int(bars.sum()) >= 24
    except Exception:
        return False


def _tile_icon_descriptor(img) -> tuple | None:
    """
    Identity descriptor of a revealed tile's ITEM ART.

    Why the previous background-subtracted descriptors failed on the live
    board (8-hour session debug archive): the tile cards are
    SEMI-TRANSPARENT, so the game landscape behind them bleeds into every
    capture and changes from frame to frame and cell to cell; captures of the
    same item in different cells are also misaligned by 1-8 px (int rounding
    of the equal-divided grid). Measured consequence: two captures of the SAME
    game-scored pair compared at icon distance 33 (tolerance was 0.9) while
    different items measured 8-78 — the ranges overlapped and the memory
    NEVER matched a single pair in 10 attempts.

    The item art is the only OPAQUE, SATURATED part of a revealed tile:
      1. art mask = HSV pixels with saturation > 90 and value > 60.
         Live board: a revealed item has 7000+ such pixels, a covered card
         at most ~1200 (the dim, desaturated landscape bleed; the covered
         card's own emblem is gray and does not pass the saturation gate);
      2. fewer than _MIN_ART_PIXELS mask pixels = covered card or a
         mid-flip frame -> None (never enters memory as an item). A fully
         desaturated (gray/white) item would also read as covered —
         accepted: it only wastes exploration attempts, never poisons
         the memory, and the game's own verdicts stay correct;
      3. descriptor = the mask's bounding box resized to 16x16 (shape)
         plus the mean RGB inside the mask (color). The bbox self-normalizes
         the position, so a +7 px capture shift changes the distance by ~0.004.

    Measured on the archive: same item shape 0.052 / color 0.9,
    different items 0.198 / 10.7 — see _icon_distance for the scale."""
    try:
        from PIL import Image
        img = img.convert("RGB")
        hsv = np.asarray(img.convert("HSV")).astype(float)
        rgb = np.asarray(img).astype(float)
        h = min(hsv.shape[0], rgb.shape[0])
        w = min(hsv.shape[1], rgb.shape[1])
        s = hsv[:h, :w, 1]
        v = hsv[:h, :w, 2]
        mask = (s > 90) & (v > 60)
        if int(mask.sum()) < _MIN_ART_PIXELS:
            # dim-item second chance — a muted item keeps its white
            # quantity bars even when the art itself has few saturated
            # pixels; a covered card has neither (see _MIN_ART_PIXELS_DIM).
            n_sat = int(mask.sum())
            if n_sat < _MIN_ART_PIXELS_DIM or not _tile_has_qty_bars(rgb, h, w):
                return None
        ys, xs = np.nonzero(mask)
        pad = 2
        by0, by1 = max(0, int(ys.min()) - pad), min(h, int(ys.max()) + 1 + pad)
        bx0, bx1 = max(0, int(xs.min()) - pad), min(w, int(xs.max()) + 1 + pad)
        m = mask[by0:by1, bx0:bx1].astype(float)
        art = rgb[by0:by1, bx0:bx1] * m[:, :, None]
        color = art.reshape(-1, 3).sum(axis=0) / max(1.0, float(mask.sum()))
        shape = np.asarray(Image.fromarray(
            np.clip(m * 255.0, 0, 255).astype("uint8")
        ).resize((16, 16), Image.BOX)).astype(float) / 255.0
        return tuple(shape.ravel()) + tuple(color)
    except Exception:
        return None


def _icon_distance(a, b) -> float:
    """Distance between two icon descriptors: 50*shape + 1.5*color.

    Live-capture separation: the same item measures
    ~4.0 (0.052 shape, 0.9 color), different items 26+ (0.198, 10.7) — the
    default identity tolerance (12) sits ~3x above 'same' and ~2x below
    'different'. The old single-scale metric mixed a 0..1 shape with a
    0..255 color and could never separate the two."""
    if a is None or b is None:
        return 999.0
    try:
        shape = sum(abs(pa - pb) for pa, pb in zip(a[:256], b[:256])) / 256.0
        color = sum(abs(pa - pb) for pa, pb in zip(a[256:], b[256:])) / 3.0
        return 50.0 * shape + 1.5 * color
    except Exception:
        return 999.0


# WHITE/GRAY ITEMS. Live board: a revealed
# tile whose item art is fully desaturated keeps ZERO saturated pixels, so
# the art gate AND the dim gate read it as "unreadable" forever — the
# session aborted with "cells never open" while the tile was actually open
# (cell_3_0.png: sat_px=0, white quantity bars present, strip diff vs its
# own covered reference 36.8). Two such tiles even formed an unplayed pair.
# Such an item is identified from the BACKGROUND-DIFFERENCE silhouette
# instead: pixels that differ from the tile's own background ring by > 40
# in any channel. Measured on the archive: a covered card keeps 1158-1612
# such px, a revealed tile 4300-5600 — the counts separate cleanly, so the
# same count also protects the covered-reference builder from mistaking a
# revealed white tile for the covered card.
_MIN_MONO_PIXELS = 200
_MIN_MONO_REVEAL_PIXELS = 1500
_MONO_REVEAL_AREA_FRACTION = 0.30


def _tile_thin_ring_bg(img) -> tuple | None:
    """Median color of a THIN (2px) outer ring of the tile.

    Unlike _tile_bg_color (10% ring, shared with the quantity descriptor),
    the thin ring never reaches the card's frame/bezel, so the
    background-difference silhouette below measures only real content."""
    try:
        rgb = np.asarray(img.convert("RGB")).astype(float)
        k = 2
        ring = np.concatenate([
            rgb[:k].reshape(-1, 3), rgb[-k:].reshape(-1, 3),
            rgb[:, :k].reshape(-1, 3), rgb[:, -k:].reshape(-1, 3),
        ])
        return tuple(np.median(ring, axis=0))
    except Exception:
        return None


def _tile_bgdiff_pixels(img) -> int:
    """Count of pixels clearly different from the tile's own thin-ring background."""
    try:
        rgb = np.asarray(img.convert("RGB")).astype(float)
        bg = np.array(_tile_thin_ring_bg(img) or (0.0, 0.0, 0.0))
        return int((np.abs(rgb - bg).max(axis=2) > 40).sum())
    except Exception:
        return 0


def _tile_bgdiff_reveal_threshold(width: int, height: int) -> int:
    """Minimum bg-diff pixel count for 'this crop shows a revealed item'.

    Scales with the tile area: on the archive tile (98x107) a
    covered card measures 1158-1612 px (~11-15% of the tile) while a
    revealed tile measures 4300-5600 px (~41-54%) — 30% of the area sits
    ~2x above the covered range and ~1.4x below the revealed range."""
    try:
        return max(_MIN_MONO_REVEAL_PIXELS,
                   int(_MONO_REVEAL_AREA_FRACTION * max(1, int(width)) * max(1, int(height))))
    except Exception:
        return _MIN_MONO_REVEAL_PIXELS


def _tile_mono_descriptor(img) -> tuple | None:
    """Identity descriptor for a fully desaturated (white/gray) item.

    Same 256-shape + 3-color layout as _tile_icon_descriptor, but the mask
    is the BACKGROUND-DIFFERENCE silhouette (pixels that differ from the
    tile's own background ring by > 40 in any channel) instead of the
    saturation mask. Only called for tiles the covered-reference diff
    already proved NOT covered, so the covered card's own emblem can never
    enter the memory through this path.

    Measured on the archive: the same white item in two
    different cells compares at 8.8, different items at 50+ — see
    _identity_distance (mono pairs use mono_tol)."""
    try:
        from PIL import Image
        img = img.convert("RGB")
        rgb = np.asarray(img).astype(float)
        h, w, _ = rgb.shape
        bg = np.array(_tile_thin_ring_bg(img) or (0.0, 0.0, 0.0))
        mask = np.abs(rgb - bg).max(axis=2) > 40
        if int(mask.sum()) < _MIN_MONO_PIXELS:
            return None
        ys, xs = np.nonzero(mask)
        pad = 2
        by0, by1 = max(0, int(ys.min()) - pad), min(h, int(ys.max()) + 1 + pad)
        bx0, bx1 = max(0, int(xs.min()) - pad), min(w, int(xs.max()) + 1 + pad)
        m = mask[by0:by1, bx0:bx1].astype(float)
        color = rgb[by0:by1, bx0:bx1][m > 0].mean(axis=0)
        shape = np.asarray(Image.fromarray(
            np.clip(m * 255.0, 0, 255).astype("uint8")
        ).resize((16, 16), Image.BOX)).astype(float) / 255.0
        return tuple(shape.ravel()) + tuple(color)
    except Exception:
        return None


def _center_signature(img) -> tuple | None:
    """
    4x4 grid of mean colors over the tile's CENTRAL area, background-normalized.

    The memory-match cells are SEMI-TRANSPARENT: the game landscape behind
    them differs per cell, so whole-tile pixel signatures never match for
    two copies of the same item. The item icon itself is opaque and drawn
    centered - but real icons are SMALLER than a 36% crop, so background
    leaks in and (with a worst-channel metric) blew identical-item
    distances past 87 in real logs. Two fixes:
      1. tighter central region (24% - safely inside the icon),
      2. background normalization: the mean color of the tile's outer
         border (pure background, no icon) is subtracted from every grid
         value, cancelling the per-cell landscape tint.
    """
    try:
        w, h = img.size
        # background estimate: outer 10% frame of the tile
        bw = max(2, int(w * 0.10))
        bh = max(2, int(h * 0.10))
        frame = img.crop((0, 0, w, bh))
        frame = frame.resize((max(1, frame.width), max(1, frame.height))).convert("RGB")
        fdata = _pixel_values(frame)
        n = max(1, len(fdata))
        br = sum(p[0] for p in fdata) / n
        bg = sum(p[1] for p in fdata) / n
        bb = sum(p[2] for p in fdata) / n
        # tight central crop - pure icon even when the art is small
        region = 0.24
        cw = max(8, int(w * region))
        ch = max(8, int(h * region))
        box = img.crop(((w - cw) // 2, (h - ch) // 2, (w + cw) // 2, (h + ch) // 2)).convert("RGB")
        grid_n = 4
        cell_w = max(1, box.width // grid_n)
        cell_h = max(1, box.height // grid_n)
        sig: list[float] = []
        for gy in range(grid_n):
            for gx in range(grid_n):
                cell = box.crop((gx * cell_w, gy * cell_h,
                                 (gx + 1) * cell_w if gx < grid_n - 1 else box.width,
                                 (gy + 1) * cell_h if gy < grid_n - 1 else box.height))
                data = _pixel_values(cell)
                n = max(1, len(data))
                sig.append(sum(p[0] for p in data) / n - br)
                sig.append(sum(p[1] for p in data) / n - bg)
                sig.append(sum(p[2] for p in data) / n - bb)
        return tuple(sig)
    except Exception:
        return None


def _center_distance(a, b) -> float:
    """Mean per-channel difference between two center signatures (0 = same).

    A mean metric is robust to a few contaminated grid cells (background
    bleed, glow); the previous worst-channel metric amplified that noise
    and made identical items compare at distance 87+ in real logs.
    """
    if not a or not b:
        return 999.0
    try:
        total = sum(abs(pa - pb) for pa, pb in zip(a, b))
        return total / max(1, len(a))
    except Exception:
        return 999.0


def _fmt_center(c) -> str:
    try:
        if not c:
            return "?"
        return "({},{},{})".format(int(round(c[0])), int(round(c[1])), int(round(c[2])))
    except Exception:
        return "?"


def _tile_qty_descriptor(img) -> tuple | None:
    """
    Background-invariant image descriptor of the tile's bottom strip (the
    quantity text, plus whatever item art reaches into the strip).

    The pairing rule is "same item AND same quantity", so the quantity is
    part of the tile's identity - but it is compared AS AN IMAGE, never
    OCR'd (OCR on the small translucent text was unreliable and cost ~3s
    per cell). Same recipe as the icon descriptor:
      1. background estimate = median color of the tile's outer ring;
      2. content mask = pixels clearly different from that background;
      3. bounding box of the masked content, resized to a fixed 24x12 grid.

    Two tiles with the same quantity render nearly identical masks
    (distance ~0.0); a different quantity changes the digit shapes and the
    box width. A tile whose strip mask comes out empty on ONE side is
    treated as unknown when selecting a pair from memory.
    """
    try:
        arr = np.asarray(img.convert("RGB")).astype(float)
        h, w, _ = arr.shape
        bg = np.array(_tile_bg_color(img) or (0.0, 0.0, 0.0))
        strip = arr[int(h * 0.58):int(h * 0.98), int(w * 0.08):int(w * 0.92)]
        mask = (np.abs(strip - bg).max(axis=2) > 50).astype(float) * 255.0
        ys, xs = np.nonzero(mask > 0)
        if len(xs) < 6:
            return None
        from PIL import Image
        crop = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
        small = Image.fromarray(crop.astype(np.uint8)).resize((24, 12), Image.BOX)
        return tuple(np.asarray(small).astype(float).ravel() / 255.0)
    except Exception:
        return None


def _qty_mask_distance(a: tuple | None, b: tuple | None) -> float:
    """Mean per-pixel difference between two quantity masks (0..1, 0 = same)."""
    if a is None or b is None:
        return 1.0
    try:
        total = sum(abs(pa - pb) for pa, pb in zip(a, b))
        return total / max(1, len(a))
    except Exception:
        return 1.0


def _grid_mean_abs_diff(path_a: str, path_b: str) -> float:
    """Mean absolute pixel difference (0..255) between two grid screenshots."""
    try:
        from PIL import Image
        a = Image.open(path_a).convert("L").resize((160, 120))
        b = Image.open(path_b).convert("L").resize((160, 120))
        da = _pixel_values(a)
        db = _pixel_values(b)
        total = sum(abs(pa - pb) for pa, pb in zip(da, db))
        return total / max(1, len(da))
    except Exception:
        return 0.0


# ---------------------------------------------------------------------------
# Webhook helpers — download thumbnail locally so Discord renders it
# without depending on the upstream CDN.
# ---------------------------------------------------------------------------

_THUMB_CACHE_DIR = _mm_data_dir("thumb_cache")


def _download_thumbnail_to_cache(url: str, biome: str) -> str | None:
    """
    Download a thumbnail URL into a local cache directory and return the file
    path. Returns None on failure (timeout, 4xx/5xx, too big, etc).

    Cached on disk by URL hash so repeat webhook sends don't re-download.
    """
    if not url or not isinstance(url, str):
        return None
    if not (url.startswith("http://") or url.startswith("https://")):
        # Already a local file path or some other scheme — return as-is
        return url if os.path.exists(url) else None
    try:
        import hashlib
        from .base_support import safe_get
        os.makedirs(_THUMB_CACHE_DIR, exist_ok=True)
        cache_key = hashlib.md5(url.encode("utf-8")).hexdigest()[:16]
        ext = os.path.splitext(url.split("?")[0])[-1] or ".png"
        cached = os.path.join(_THUMB_CACHE_DIR, f"{cache_key}{ext}")
        if os.path.exists(cached) and os.path.getsize(cached) > 0:
            return cached
        r = safe_get(url, timeout=10)
        if r is None or not r.ok:
            return None
        content = r.content
        if len(content) > 8 * 1024 * 1024:  # Discord's 8MB attachment cap
            return None
        if not content:
            return None
        with open(cached, "wb") as f:
            f.write(content)
        return cached
    except Exception:
        return None


# ---------------------------------------------------------------------------
# MemoryMatchMixin
# ---------------------------------------------------------------------------

class MemoryMatchMixin:
    """
    Provides Memory Match automation for Sol's RNG.

    Configuration keys (all in config.json):
        memory_match_enabled: bool
        memory_match_play_on_fishing: bool            (also run while fishing)
        memory_match_grid_region: [x, y, w, h]       (calibrated screen rect)
        memory_match_cell_padding: int               (default 4, gap between tiles)
        memory_match_start_button: [x, y]            (calibrated "Start" button)
        memory_match_close_button: [x, y]            (calibrated "Close" button)
        Flip and verdict timings use the module constants.
        memory_match_tile_match_threshold / _center_tolerance / _icon_tolerance /
            _qty_tolerance / _pixel_floor / _min_icon_pixels / _green_fraction:
            identity tuning (see _mm_play_grid)
        memory_match_last_played: ISO timestamp      (cooldown tracking)
    """

    # ---- configuration helpers ----
    def _mm_get(self, key, default=None):
        try:
            cfg = getattr(self, "config", None) or {}
            return cfg.get(key, default)
        except Exception:
            return default

    def _mm_set(self, key, value):
        try:
            self.config[key] = value
        except Exception:
            pass

    def mm_is_enabled(self) -> bool:
        return bool(self._mm_get("memory_match_enabled", False))

    def mm_cooldown_ready(self) -> bool:
        """True if 12h cooldown has passed since last play."""
        last = self._mm_get("memory_match_last_played")
        if not last:
            return True
        try:
            last_dt = datetime.fromisoformat(last)
        except Exception:
            return True
        return datetime.now() - last_dt >= timedelta(hours=12)

    def mm_seconds_until_ready(self) -> int:
        last = self._mm_get("memory_match_last_played")
        if not last:
            return 0
        try:
            last_dt = datetime.fromisoformat(last)
        except Exception:
            return 0
        diff = (datetime.now() - last_dt).total_seconds()
        return max(0, int(12 * 3600 - diff))

    def mm_remaining_human(self) -> str:
        sec = self.mm_seconds_until_ready()
        if sec <= 0:
            return "Ready"
        h = sec // 3600
        m = (sec % 3600) // 60
        return f"{h}h {m}m"

    # ---- main entry point ----
    def _mm_input_rect(self):
        hwnd = getattr(self, "_mm_input_hwnd", None)
        if hwnd and win32gui.GetForegroundWindow() == hwnd:
            rect = get_client_rect_screen(hwnd)
            reference = getattr(self, "_mm_input_frame", None)
            if reference is None or reference == rect:
                return rect
        return None

    def _mm_click(self, point):
        rect = self._mm_input_rect()
        if not valid_client_point(point, rect) or not self.detection_running:
            return False
        autoit.mouse_click("left", int(point[0]), int(point[1]), 1, speed=3)
        return True

    def _mm_controls(self, rect=None):
        grid = self._mm_get("memory_match_grid_region")
        start = self._mm_get("memory_match_start_button")
        close = self._mm_get("memory_match_close_button")
        rect = rect or self._mm_input_rect()
        if (valid_client_region(grid, rect, minimum=(50, 40))
                and valid_client_point(start, rect) and valid_client_point(close, rect)):
            return tuple(map(int, grid)), start, close
        return None

    def _mm_read_controls(self, region):
        rect = self._mm_input_rect()
        if not rect:
            return ""
        x, y, w, h = region
        left, top, width, height = rect
        x1, y1 = max(left, x), max(top, y)
        x2, y2 = min(left + width, x + w), min(top + height, y + h)
        if x2 <= x1 or y2 <= y1:
            return ""
        return str(self.extract_text_winocr((x1, y1, x2 - x1, y2 - y1), preserve_lines=True) or "")

    def _mm_panel_state(self, grid, start):
        from .calibration_detection import memory_match_start_region

        x, y, w, h = grid
        dialog = self._mm_read_controls((x - 80, y - 130, w + 160, h + 240))
        # The start prompt also mentions remaining chances in its warning.
        counter = r"(?:(?:attempts|chances|tries)\s+(?:left|remaining)|(?:left|remaining)\s+(?:attempts|chances|tries))"
        attempts = re.search(rf"^\W*{counter}\s*[:=]?\s*(\d+)\b", dialog, re.I | re.M)
        if attempts:
            return "finished" if int(attempts[1]) == 0 else "active"
        label = self._mm_read_controls(memory_match_start_region(start, grid))
        start_label = r"[^\w?]*st[ao]rt\s+memory\s+m[ao]tch[^\w?]*"
        if any(re.fullmatch(start_label, line, re.I) for line in label.splitlines()):
            return "ready"
        title = bool(re.search(r"\bmemory\s+m[ao]tch\b", dialog, re.I))
        if title:
            if re.search(r"\b(?:available (?:in|after)|next (?:match|game)|cool\s*down|watch (?:an )?ad)\b", dialog, re.I):
                return "cooldown"
            if re.search(r"\bst[ao]rt\s+memory\s+m[ao]tch\s*\?", dialog, re.I):
                return "start_unconfirmed"
            stats = self._mm_read_controls((x - round(w * 0.34), y, round(w * 0.30), round(h * 0.39)))
            if re.search(r"^\s*chances\s*$", stats, re.I | re.M) and re.search(r"^\s*matched\s*$", stats, re.I | re.M):
                close = self._mm_get("memory_match_close_button")
                return "finished" if close and self._mm_close_label_visible(close) else "active"
            if not re.search(r"\bready\s*!|^\s*E\s*$", dialog, re.I | re.M):
                return "unknown"
        if re.search(r"\b(?:attempts|chances|tries)\s*:", dialog, re.I):
            return "unknown"
        return "absent"

    def _mm_dismiss_start_panel(self, grid, start):
        if self._mm_panel_state(grid, start) not in {"ready", "cooldown", "start_unconfirmed"}:
            return False
        menu = self._mm_get("glitched_menu_button")
        if not self._mm_click(menu) or not self._mm_sleep(0.35):
            return False
        return self._mm_click(menu)

    def _mm_interact(self):
        if not self._mm_input_rect() or not self.detection_running:
            return False
        ensure_english_layout_silent()
        if not self._mm_input_rect() or not self.detection_running:
            return False
        try:
            autoit.send("{E down}")
            return self._mm_sleep(0.15)
        finally:
            autoit.send("{E up}")

    def play_memory_match(self) -> dict:
        """
        Reset, walk to Memory Match board, click E, play one match.

        Sequence (mirrors the Obby / Eden path prelude so the recorded walk
        always starts from the same deterministic state):
            1. activate Roblox window
            2. reset character (Esc -> R -> Enter, respawn at spawn point)
            3. close chat / leftover collections UI + align camera (blocking)
            4. replay the walk path (custom recorded path > built-in default)
            5. click Start and WAIT until the tiles are actually rendered
            6. play the match with a full 20-tile memory and strict pairing

        Returns:
            {
                "ok": bool,
                "error": str | None,
                "matches": int,   # how many pairs successfully made
                "turns_used": int,
            }
        """
        result = {"ok": False, "error": None, "matches": 0, "turns_used": 0}
        if getattr(self, "_mm_session_active", False):
            result["error"] = "Another Memory Match session is already running"
            return result
        self._mm_session_active = True
        protect_open_match = False
        finished = False
        try:
            if not self.detection_running or not self._game_ready_for_actions() or self._is_fishing_blocked():
                result["error"] = "The game is not ready for Memory Match."
                return result

            if not self.activate_roblox_window():
                result["error"] = "Could not focus the calibrated Roblox window."
                return result
            self._mm_input_hwnd = self._preferred_main_hwnd(self._find_roblox_hwnds())
            rect = get_client_rect_screen(self._mm_input_hwnd) if self._mm_input_hwnd else None
            controls = self._mm_controls(rect)
            if not controls:
                result["error"] = "Memory Match calibration is missing or outside the Roblox window."
                return result
            self._mm_input_frame = rect
            if not self._mm_input_rect():
                result["error"] = "Could not focus the calibrated Roblox window."
                return result
            grid, start_btn, close_btn = controls
            state = self._mm_panel_state(grid, start_btn)
            if state == "cooldown":
                dismissed = self._mm_dismiss_start_panel(grid, start_btn)
                result["error"] = "Memory Match is on cooldown." if dismissed else "Memory Match is on cooldown; menu did not close."
                self._mm_retry_later()
                return result
            if state in {"active", "finished", "unknown"}:
                result["error"] = "A Memory Match dialog is already open."
                self._mm_retry_later()
                protect_open_match = state in {"active", "finished"}
                return result

            sleep_interruptible = self._mm_sleep
            should_continue = lambda: bool(self.detection_running)
            can_run = lambda: bool(self._mm_input_rect())
            if state not in {"ready", "start_unconfirmed"}:
                if not self._feature_walk_prelude("MemoryMatch"):
                    result["error"] = "Cancelled"
                    return result
                controls = self._mm_controls()
                if not controls:
                    result["error"] = "Memory Match calibration no longer matches the Roblox client."
                    return result
                grid, start_btn, close_btn = controls

                # 4. Walk to board via replayed path
                events, path_meta = _load_memory_match_path()
                if events:
                    source = "bundled" if (path_meta or {}).get("bundled") else "custom"
                    self._mm_log(f"[MemoryMatch] Using {source} route ({len(events)} events).")
                else:
                    # No user-recorded path — fall back to a hardcoded default walk
                    # (VIP / non-VIP aware). The user can record their own path via
                    # the Custom Paths tab for higher accuracy.
                    has_vip = bool(self.config.get("gamepass_vip", False) or
                                    self.config.get("has_gamepass", False) or
                                    self.config.get("vip", False))
                    events = _build_default_memory_match_path(vip=has_vip)
                    self._mm_log(
                        f"[MemoryMatch] No recorded path; using built-in default walk "
                        f"(VIP={has_vip})."
                    )

                # Non-VIP characters walk slower — stretch movement timing the
                # same way the fishing paths do (non_vip_movement_path x1.22).
                # Custom paths carry a walk-speed stamp: if the path was recorded
                # in the current mode it plays back exactly as recorded; only a
                # mode mismatch stretches/compresses the timing.
                try:
                    from .fishing import NON_VIP_WALK_SPEED_MULTIPLIER
                    _nv = float(NON_VIP_WALK_SPEED_MULTIPLIER)
                except Exception:
                    _nv = 1.22
                non_vip_now = bool(self.config.get("non_vip_movement_path", False))
                if path_meta is not None:
                    try:
                        from .custom_path_manager import resolve_walk_multiplier
                        eff = resolve_walk_multiplier(path_meta, non_vip_now)
                    except Exception:
                        eff = None
                else:
                    eff = None
                walk_mult = eff if eff is not None else (_nv if non_vip_now else 1.0)
                speed = walk_mult * float(self._mm_get("memory_match_playback_multiplier", 1.0))
                if not _replay_walk_path(events, sleep_interruptible, should_continue, can_run, speed):
                    result["error"] = "Cancelled"
                    return result

                # The Memory Match dialog opens with E. Custom walk recordings
                # often capture the walk only — if the recording contains no E
                # press, interact once after the walk (same as the default path).
                if not any(str(e.get("key", "")).lower() == "e" for e in events):
                    self._mm_log("[MemoryMatch] Path has no E press — interacting (E) to open the game.")
                    if not self._mm_interact():
                        result["error"] = "Could not interact with Memory Match."
                        return result

            # 5. Wait for UI to appear, snapshot the empty board, click "Start"
            if not sleep_interruptible(1.2):
                result["error"] = "Cancelled"
                return result
            for attempt in range(3):
                state = self._mm_panel_state(grid, start_btn)
                if state in {"ready", "cooldown", "active", "finished"}:
                    break
                if attempt == 0 and state == "absent" and not self._mm_interact():
                    result["error"] = "Could not interact with Memory Match."
                    return result
                if attempt < 2 and not sleep_interruptible(0.45):
                    result["error"] = "Cancelled"
                    return result
            if state != "ready":
                if state == "cooldown":
                    dismissed = self._mm_dismiss_start_panel(grid, start_btn)
                    result["error"] = "Memory Match is on cooldown." if dismissed else "Memory Match is on cooldown; menu did not close."
                elif state in {"active", "finished"}:
                    result["error"] = "A Memory Match dialog is already open."
                    protect_open_match = True
                else:
                    result["error"] = ("Memory Match panel did not open." if state == "absent"
                                       else "Memory Match Start button was not confirmed.")
                    if state == "start_unconfirmed":
                        self._mm_dismiss_start_panel(grid, start_btn)
                self._mm_retry_later()
                return result
            _tmpdir0 = self._mm_get("memory_match_screenshot_dir") or _mm_data_dir()
            try:
                os.makedirs(_tmpdir0, exist_ok=True)
            except Exception:
                pass
            # only the LATEST session's screenshots are kept —
            # wipe the previous session's captures before this one starts.
            _mm_purge_previous_session(_tmpdir0)
            _baseline = os.path.join(_tmpdir0, "grid_baseline.png")
            if not _capture_tile_screenshot(*grid, _baseline) or not self._mm_click(start_btn):
                result["error"] = "Could not safely start Memory Match."
                self._mm_dismiss_start_panel(grid, start_btn)
                self._mm_retry_later()
                return result
            protect_open_match = True
            # The panel needs time to load after Start: the tiles flip in
            # one by one. Fixed delay first, then the render probe.
            if not sleep_interruptible(MM_START_DELAY):
                result["error"] = "Cancelled"
                return result

            # 5b. The tiles flip in with an animation — never click before
            #     they are actually rendered (compared against the baseline).
            try:
                board_timeout = float(self._mm_get("memory_match_board_timeout", 20.0))
            except Exception:
                board_timeout = 20.0
            tiles_ready = self._mm_wait_for_tiles(grid, baseline_path=_baseline, timeout=board_timeout)
            if not tiles_ready and self._mm_input_rect() and self._mm_panel_state(grid, start_btn) == "active":
                tiles_ready = self._mm_wait_for_tiles(grid, baseline_path=_baseline, timeout=8.0)
            if not tiles_ready:
                result["error"] = "Memory Match board was not confirmed."
                if self.detection_running and self._mm_input_rect():
                    protect_open_match = not self._mm_dismiss_start_panel(grid, start_btn)
                self._mm_retry_later()
                return result
            self._mm_set("memory_match_last_played", datetime.now().isoformat())
            play_res = self._mm_play_grid(grid)
            result["matches"] = play_res.get("matches", 0)
            result["turns_used"] = play_res.get("turns_used", 0)
            finished = result["turns_used"] >= MM_MAX_TURNS or result["matches"] >= MM_MAX_TURNS
            result["ok"] = finished
            # Feed the persistent daily stats (mixin_extras).
            try:
                self._daily_bump("mm_pairs", int(result.get("matches", 0) or 0))
            except Exception:
                pass
            if not finished:
                result["error"] = "Memory Match did not finish."
                return result

            if self.detection_running and self._mm_input_rect():
                protect_open_match = not self._mm_close_finished_match(close_btn)
        except Exception as e:
            try:
                self.error_logging(e, "play_memory_match error")
            except Exception:
                pass
            result["error"] = str(e)
        finally:
            try:
                if protect_open_match:
                    self._mm_wait_for_match_end(grid, start_btn, close_btn, finished=finished)
            finally:
                self._mm_session_active = False
                self._mm_input_hwnd = None
                self._mm_input_frame = None
        return result

    def _mm_retry_later(self):
        self._mm_retry_at = time.monotonic() + 30 * 60

    def _mm_close_label_visible(self, close):
        from .calibration_detection import button_probe_region

        label = self._mm_read_controls(button_probe_region("memory_match_close_button", close))
        return any(re.fullmatch(r"[\W_]*(?:close|x)[\W_]*", line, re.I) for line in label.splitlines())

    def _mm_close_finished_match(self, close):
        return self._mm_close_label_visible(close) and self._mm_click(close)

    def _mm_remaining_chances(self, grid):
        x, y, w, h = grid
        stats = self._mm_read_controls((x - round(w * 0.34), y, round(w * 0.30), round(h * 0.39)))
        match = re.search(r"^\s*chances\s*:?\s*(\d{1,2})\s*/\s*10\b", stats, re.I | re.M)
        if match and 0 <= int(match[1]) <= MM_MAX_TURNS:
            return int(match[1])
        return None

    def _mm_wait_for_match_end(self, grid, start, close, *, finished=False):
        if not self.detection_running or getattr(self, "reconnecting_state", False):
            return
        self._mm_log("[MemoryMatch] Waiting for the open match to end before running other game actions.")
        clear_reads = 0
        while self.detection_running and not getattr(self, "reconnecting_state", False):
            if self._mm_input_rect():
                if finished and self._mm_close_finished_match(close):
                    return
                state = self._mm_panel_state(grid, start)
                if not finished and state == "finished" and self._mm_close_finished_match(close):
                    return
                clear_reads = clear_reads + 1 if state in {"absent", "cooldown", "ready", "start_unconfirmed"} else 0
                if clear_reads >= 3:
                    return
            else:
                clear_reads = 0
                if not win32gui.IsWindow(self._mm_input_hwnd):
                    return
            time.sleep(0.5)

    def _mm_log(self, message: str):
        try:
            self.append_log(message)
        except Exception:
            print(message)

    def _feature_walk_prelude(self, label: str) -> bool:
        """
        Shared deterministic prelude for every feature that walks to a place
        (Memory Match, Quest Board): activate the Roblox window, reset the
        character so the walk starts from spawn, close leftover UI and align
        the camera. Returns False when cancelled (macro stopped).
        """
        self._mm_log(f"[{label}] Activating Roblox...")
        if not self.detection_running or not self.activate_roblox_window() or not self._mm_sleep(0.6):
            return False
        ensure_english_layout_silent()
        if not self.is_roblox_focused() or not self._mm_sleep(0):
            return False
        self._mm_log(f"[{label}] Resetting character...")
        try:
            if keyboard is not None:
                # Extra settle between the reset keys: on low-FPS clients
                # the Esc menu / reset prompt renders late and a fast
                # R / Enter lands on nothing.
                keyboard.press_and_release('esc')
                if not self._mm_sleep(0.6) or not self.is_roblox_focused():
                    return False
                keyboard.press_and_release('r')
                if not self._mm_sleep(0.6) or not self.is_roblox_focused():
                    return False
                keyboard.press_and_release('enter')
        except Exception:
            pass
        if not self._mm_sleep(7) or not self.is_roblox_focused():
            return False
        # Close leftover UI and align the camera (blocking, no races)
        self._mm_prepare_camera_and_ui()
        return self._mm_sleep(0.5)

    def _mm_prepare_camera_and_ui(self):
        """
        Blocking UI/camera prelude shared by the Memory Match prelude:
        close the chat, toggle the collections screen open/closed to dismiss
        any stuck overlay, then right-drag the camera down (the angle the
        default walk was recorded with). Unlike align_camera() this runs
        synchronously so the walk never races the camera thread.
        """
        try:
            self.close_chat_if_open()
        except Exception:
            pass
        if not self._mm_sleep(0.2) or not self.is_roblox_focused():
            return
        collections_button = self.config.get("collections_button", [0, 0])
        exit_collections_button = self.config.get("exit_collections_button", [0, 0])
        rect = self._mm_input_rect() if getattr(self, "_mm_session_active", False) else get_client_rect_screen()
        if valid_client_point(collections_button, rect):
            try:
                autoit.mouse_click("left", int(collections_button[0]), int(collections_button[1]), 1, speed=3)
            except Exception:
                try:
                    self.Global_MouseClick(collections_button[0], collections_button[1])
                except Exception:
                    pass
            if not self._mm_sleep(0.3 + PREP_MOUSE_EXTRA_DELAY):
                return
        exit_valid = valid_client_point(exit_collections_button, rect)
        if exit_valid:
            try:
                autoit.mouse_click("left", int(exit_collections_button[0]), int(exit_collections_button[1]), 1, speed=3)
            except Exception:
                try:
                    self.Global_MouseClick(exit_collections_button[0], exit_collections_button[1])
                except Exception:
                    pass
            if not self._mm_sleep(0.3 + PREP_MOUSE_EXTRA_DELAY):
                return
        # Camera adjustment: press right mouse button and drag down 75 px
        start_x, start_y = map(int, exit_collections_button) if exit_valid else (500, 500)
        if not valid_client_point((start_x, start_y), rect) or not valid_client_point((start_x, start_y + 75), rect):
            return
        held = False
        try:
            autoit.mouse_move(start_x, start_y, speed=3)
            autoit.mouse_down("right")
            held = True
            if not self._mm_sleep(0.1):
                return
            autoit.mouse_move(start_x, start_y + 75, speed=3)
            self._mm_sleep(0.1)
        except Exception:
            pass
        finally:
            if held:
                autoit.mouse_up("right")

    def _mm_wait_for_tiles(self, grid, baseline_path: str | None = None, timeout: float = 8.0) -> bool:
        """
        After pressing Start the tiles flip in one by one. The tiles are
        IMAGES (no item text), so "tiles appeared" is detected by comparing
        the current grid screenshot against the pre-Start baseline: a large
        mean pixel difference means the board changed. Returns False when
        the wait timed out or the macro was stopped.
        """
        try:
            x0, y0, w, h = int(grid[0]), int(grid[1]), int(grid[2]), int(grid[3])
        except Exception:
            return False
        tmpdir = self._mm_get("memory_match_screenshot_dir") or _mm_data_dir()
        try:
            os.makedirs(tmpdir, exist_ok=True)
        except Exception:
            pass
        probe = os.path.join(tmpdir, "grid_probe.png")
        probe_prev = os.path.join(tmpdir, "grid_probe_prev.png")
        use_baseline = bool(baseline_path and os.path.exists(baseline_path))
        # Give the flip-in animation time to begin before the first probe.
        if not use_baseline or not self._mm_sleep(2.0):
            return False
        deadline = time.time() + min(30.0, max(1.0, timeout))
        while time.time() < deadline:
            if not getattr(self, "detection_running", False) or not self._mm_input_rect():
                return False
            try:
                if _capture_tile_screenshot(x0, y0, w, h, probe):
                    confirmed = False
                    if use_baseline:
                        changed = _grid_mean_abs_diff(probe, baseline_path) >= 8.0
                        if changed and os.path.exists(probe_prev):
                            # The game board is STATIC once rendered; a live
                            # world behind an unopened dialog keeps animating.
                            # Require both "changed vs baseline" and "stable
                            # across two frames" before declaring tiles ready.
                            stable = _grid_mean_abs_diff(probe, probe_prev) <= 4.0
                            confirmed = stable
                    else:
                        # No baseline: fall back to OCR — the quantity text,
                        # tab labels or any dialog text all count as "rendered".
                        text = _ocr_image(probe)
                        confirmed = len((text or "").strip()) >= 6
                    if confirmed:
                        return True
                    try:
                        os.replace(probe, probe_prev)
                    except Exception:
                        pass
            except Exception:
                pass
            if not self._mm_sleep(0.5):
                return False
        self._mm_log("[MemoryMatch] Board not confirmed before playing (is the game dialog open? Did the walk reach it?)")
        return False

    def _mm_sleep(self, seconds: float, slice_len: float = 0.05) -> bool:
        """Interruptible sleep — returns False if macro stopped."""
        end = time.monotonic() + max(0.0, seconds)
        while True:
            if not self.detection_running or getattr(self, "reconnecting_state", False):
                return False
            if getattr(self, "_mm_session_active", False) and not self._mm_input_rect():
                return False
            remaining = end - time.monotonic()
            if remaining <= 0:
                return True
            time.sleep(min(slice_len, remaining))

    # ---- grid logic ----
    def _mm_cell_centers(self, grid):
        """Return list of 20 (x, y) cell centers in row-major order (5 cols x 4 rows)."""
        x0, y0, w, h = int(grid[0]), int(grid[1]), int(grid[2]), int(grid[3])
        cols, rows = 5, 4
        # divide width into 5 equal columns, height into 4 equal rows
        col_w = w / cols
        row_h = h / rows
        centers = []
        for r in range(rows):
            for c in range(cols):
                cx = int(x0 + col_w * c + col_w / 2)
                cy = int(y0 + row_h * r + row_h / 2)
                centers.append((cx, cy, c, r))
        return centers

    def _mm_play_grid(self, grid, board_confirmed: bool = True) -> dict:
        """
        Play one Memory Match game using the calibrated grid ( rewrite).

        Game rules (Sol's RNG, per the Fandom wiki page "Memory Match" and the
        live board):
          - 5x4 grid = 20 covered tiles; 10 attempts; one attempt = 2 flipped
            tiles.
          - Same item AND same quantity -> both tiles stay revealed with a
            GREEN highlight (the pair is scored). Anything else -> both tiles
            flip back covered, and their content never changes: the same item
            stays on the same position, so every reveal is worth remembering.
          - An item type may appear as ONE pair (2 tiles) or TWO pairs
            (4 tiles) - never more.
          - After the 10th attempt the game reveals every remaining tile and
            shows the Close button (handled by play_memory_match).

        Player algorithm (memory-first, never blind):
          memory  : every revealed tile is remembered as (item art, quantity)
                    at its exact position for the whole session;
          attempt : 1) two unmatched known tiles of the same identity are collected
                       from memory - no exploration spent on it;
                    2) otherwise reveal the first unknown tile; if it matches
                       a remembered tile, that tile becomes the second flip
                       and the pair is banked immediately;
                    3) otherwise reveal a second unknown tile; a match with
                       the first tile banks a pair, a match with an older
                       tile stays in memory and is collected NEXT attempt;
          verdict : poll both cards after the second flip. Both green scores,
                    both covered ends the turn with the memories retained.
        """
        out = {"matches": 0, "turns_used": 0}
        if not board_confirmed:
            return out
        cells = self._mm_cell_centers(grid)

        # ---- identity settings ----
        def _cfg_float(key, default):
            try:
                return float(self._mm_get(key, default))
            except Exception:
                return default

        reveal_delay = MM_REVEAL_DELAY
        second_reveal_delay = MM_SECOND_REVEAL_DELAY
        # identity tolerance on the NEW descriptor scale (50*shape +
        # 1.5*color; same item ~4, different items 26+). The old
        # memory_match_icon_tolerance key belonged to the retired descriptor
        # scale and is intentionally no longer read.
        icon_tol = _cfg_float("memory_match_identity_tolerance", 12.0)
        center_tol = _cfg_float("memory_match_center_tolerance", 20.0)
        # dedicated tolerance for WHITE/GRAY items (mono descriptors).
        # Real-board calibration ( archive): the same desaturated
        # item in two cells compares at ~8.8, different items at 50+ — 24
        # sits ~2.7x above 'same' and ~2x below 'different'.
        mono_tol = _cfg_float("memory_match_mono_tolerance", 24.0)
        cover_diff_tol = _cfg_float("memory_match_cover_diff_tolerance", 6.0)
        qty_tol = _cfg_float("memory_match_qty_tolerance", 0.12)
        green_threshold = MM_GREEN_FRACTION
        global _MIN_ICON_PIXELS, _MIN_ART_PIXELS
        _MIN_ICON_PIXELS = max(8, int(_cfg_float("memory_match_min_icon_pixels", 40)))
        _MIN_ART_PIXELS = max(200, int(_cfg_float("memory_match_min_art_pixels", 2500)))

        tmpdir = self._mm_get("memory_match_screenshot_dir") or _mm_data_dir()
        try:
            os.makedirs(tmpdir, exist_ok=True)
        except Exception:
            pass

        x0, y0, w, h = int(grid[0]), int(grid[1]), int(grid[2]), int(grid[3])
        cols, rows = 5, 4
        col_w = w / cols
        row_h = h / rows
        crop_width = min(int(col_w) - 2 * int(self._mm_get("memory_match_cell_padding", 4)), 220)
        crop_height = min(int(row_h) - 2 * int(self._mm_get("memory_match_cell_padding", 4)), 140)
        # Park WELL outside the grid (the old 30px offset could still hover
        # a tile edge) and move there SMOOTHLY (speed 3, like the clicks).
        # Small screens: if the grid touches the left/top screen edge the
        # naive offset would park INSIDE the grid - fall back to the
        # opposite side so the cursor never hovers a tile.
        park_x = x0 - 60
        park_y = y0 - 45
        if park_x < 2:
            park_x = x0 + w + 40
        if park_y < 2:
            park_y = y0 + h + 40
        park_x = max(2, int(park_x))
        park_y = max(2, int(park_y))

        # Prefer the covered board after Start. The pre-Start capture is
        # only a fallback if the board cannot be sampled again.
        covered_crops: dict[tuple[int, int], Any] = {}
        baseline_path = os.path.join(tmpdir, "grid_baseline.png")
        if os.path.exists(baseline_path):
            try:
                from PIL import Image
                _pad0 = int(self._mm_get("memory_match_cell_padding", 4))
                _cw0 = max(50, min(int(col_w) - 2 * _pad0, 220))
                _ch0 = max(40, min(int(row_h) - 2 * _pad0, 140))
                base_img = Image.open(baseline_path)
                for _cx, _cy, _cc, _cr in cells:
                    _bx = int(_cx) - _cw0 // 2 - x0
                    _by = int(_cy) - _ch0 // 2 - y0
                    _crop = base_img.crop((_bx, _by, _bx + _cw0, _by + _ch0))
                    if (_tile_icon_descriptor(_crop) is None
                            and _tile_bgdiff_pixels(_crop) < _tile_bgdiff_reveal_threshold(_cw0, _ch0)):
                        covered_crops[(_cc, _cr)] = _crop
            except Exception:
                pass

        def _capture_cover_refs() -> bool:
            """Build the REAL per-cell covered references from the board
            itself (all tiles are covered right after Start).

            Two snapshots ~0.9s apart must agree per cell (the world behind
            the semi-transparent panel keeps animating; a stable pair of
            frames means the board is fully rendered and covered). On
            success refresh the covered reference for each card."""
            nonlocal cells, crop_width, crop_height
            try:
                snap_a = os.path.join(tmpdir, "cover_ref.png")
                snap_b = os.path.join(tmpdir, "cover_ref2.png")
                for _try in range(3):
                    if not _capture_tile_screenshot(x0, y0, w, h, snap_a):
                        return False
                    if not self._mm_sleep(0.9):
                        return False
                    if not _capture_tile_screenshot(x0, y0, w, h, snap_b):
                        return False
                    if _grid_mean_abs_diff(snap_a, snap_b) <= 6.0:
                        break
                    if not self._mm_sleep(1.0):
                        return False
                else:
                    self._mm_log(
                        "[MemoryMatch] Board never settled for the cover reference - "
                        "keeping the pre-Start baseline (verdicts may be unreliable).")
                    return False
                from PIL import Image
                grid_img = Image.open(snap_a)
                aligned = _covered_board_centers(grid_img, (x0, y0)) if len(cells) == 20 else None
                if aligned is not None:
                    cells, x_spacing, y_spacing = aligned
                    crop_width = min(crop_width, int(x_spacing * 0.84))
                    crop_height = min(crop_height, int(y_spacing * 0.78))
                _cwc, _chc = max(50, crop_width), max(40, crop_height)
                filled = 0
                for _cx, _cy, _cc, _cr in cells:
                    _bx = int(_cx) - _cwc // 2 - x0
                    _by = int(_cy) - _chc // 2 - y0
                    _crop = grid_img.crop((_bx, _by, _bx + _cwc, _by + _chc))
                    _ic = _tile_icon_descriptor(_crop)
                    if aligned is None and (_ic is not None or
                            _tile_bgdiff_pixels(_crop) >= _tile_bgdiff_reveal_threshold(_cwc, _chc)):
                        # REVEALED tile in the post-Start snapshot —
                        # the board was not fully covered (a pair was already
                        # solved before this session). Never use a revealed
                        # tile as its own covered reference: the cell would
                        # read "covered" forever and be re-clicked endlessly.
                        # the same guard now catches a revealed WHITE
                        # item (zero saturated px, large bg-diff silhouette).
                        covered_crops.pop((_cc, _cr), None)
                        continue
                    covered_crops[(_cc, _cr)] = _crop
                    filled += 1
                return filled >= len(cells) - 4
            except Exception:
                return False

        # Debug snapshots for post-run analysis (
        # nothing in the macro root - everything in the local appdata dir).
        def _mm_debug_snapshot(tag: str):
            try:
                dbg = os.path.join(tmpdir, "debug")
                os.makedirs(dbg, exist_ok=True)
                stamp = datetime.now().strftime("%H%M%S")
                _capture_tile_screenshot(x0, y0, w, h, os.path.join(dbg, f"{stamp}_{tag}_grid.png"))
                for _cx, _cy, _cc, _cr in cells:
                    _src = os.path.join(tmpdir, f"cell_{_cc}_{_cr}.png")
                    if os.path.exists(_src):
                        try:
                            shutil.copyfile(_src, os.path.join(dbg, f"{stamp}_{tag}_cell{_cc}{_cr}.png"))
                        except Exception:
                            pass
                _files = sorted(os.listdir(dbg))
                for _old in _files[:-120]:
                    try:
                        os.remove(os.path.join(dbg, _old))
                    except Exception:
                        pass
            except Exception:
                pass

        # ---- session state ----
        tile_state: dict[tuple[int, int], dict] = {}
        explored: set[tuple[int, int]] = set()
        matched: set[tuple[int, int]] = set()
        failed_pairs: set[frozenset] = set()

        def _click_cell(c, r):
            target = next((t for t in cells if t[2] == c and t[3] == r), None)
            if not target:
                return False
            try:
                return self._mm_click(target[:2])
            except Exception:
                return False

        def _park_mouse():
            try:
                if valid_client_point((park_x, park_y), self._mm_input_rect()):
                    autoit.mouse_move(int(park_x), int(park_y), 3)
            except Exception:
                pass

        def _capture_cell(c, r, retries: int = 3, retry_delay: float = 0.45, samples: int = 1) -> dict:
            """Screenshot a tile and read it (images only, no OCR, silent).

            Up to `retries` snapshots (~retry_delay apart) until the icon is
            recognized - a mid-flip frame spoils the first frame. With
            samples=2 a second snapshot is taken ~0.4s later and stored as
            the ALT identity sample (see _identity_distance). Returns a
            state dict; "readable" is False for covered or unreadable cells."""
            target = next((t for t in cells if t[2] == c and t[3] == r), None)
            path = os.path.join(tmpdir, f"cell_{c}_{r}.png")
            state = {"icon": None, "center": None, "qty_sig": None, "sig": None,
                     "alt_icon": None, "alt_center": None, "alt_qty_sig": None, "alt_sig": None,
                     "micon": None, "alt_micon": None,
                     "green": 0.0, "path": path, "readable": False, "covered": False,
                     "pos": (c, r)}
            if not target:
                return state
            cx, cy = int(target[0]), int(target[1])
            cw, ch = max(50, crop_width), max(40, crop_height)

            def _read_once(suffix: str) -> dict:
                read = {"icon": None, "center": None, "qty_sig": None, "sig": None,
                        "micon": None, "green": 0.0, "covered": False}
                img_path = path if not suffix else path.replace(".png", f"{suffix}.png")
                if not _capture_tile_screenshot(cx - cw // 2, cy - ch // 2, cw, ch, img_path):
                    return read
                try:
                    from PIL import Image
                    with Image.open(img_path) as screenshot:
                        tile_img = screenshot.convert("RGB")
                    read["sig"] = _tile_signature(tile_img)
                    read["center"] = _center_signature(tile_img)
                    # Primary identity signal: background-invariant icon
                    # descriptor (the panel background changes constantly,
                    # so raw pixel signatures never match between cells).
                    read["icon"] = _tile_icon_descriptor(tile_img)
                    # Quantity as an image: the bottom-strip mask is part
                    # of the tile identity (same art + same qty = pair).
                    read["qty_sig"] = _tile_qty_descriptor(tile_img)
                    arr = np.asarray(tile_img.convert("RGB")).astype(float)
                    _r, _g, _b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
                    read["green"] = float(((_g > 140) & (_g - _r > 60) & (_g - _b > 60)).sum() / arr.shape[0] / arr.shape[1])
                except Exception:
                    return {"icon": None, "center": None, "qty_sig": None, "sig": None,
                            "micon": None, "green": 0.0, "covered": False}
                ref_crop = covered_crops.get((c, r))
                if ref_crop is not None:
                    # The card-back star stays stable even when the grid
                    # calibration cuts off the bottom of the card.
                    box = (int(cw * 0.25), int(ch * 0.35), int(cw * 0.75), int(ch * 0.65))
                    current_center = np.asarray(tile_img.crop(box).convert("RGB"), dtype=np.int16)
                    covered_center = np.asarray(ref_crop.crop(box).convert("RGB"), dtype=np.int16)
                    cov = np.abs(current_center - covered_center).mean() <= cover_diff_tol
                else:
                    # No reference for this cell (it was already revealed at
                    # session start): fall back to the art-gate logic.
                    cov = (read["icon"] is None
                           and _tile_bgdiff_pixels(tile_img) < _tile_bgdiff_reveal_threshold(cw, ch))
                read["covered"] = cov
                if not cov:
                    # background-silhouette descriptor. Required for
                    # fully desaturated (white/gray) item art, which passes
                    # neither the saturation gate nor the dim-bar gate (the
                    # covered-reference diff above already proved the tile is
                    # NOT the covered card). Stored for COLORED tiles too, so
                    # a white item is never compared against a colored one
                    # through the weak center-signature fallback.
                    try:
                        read["micon"] = _tile_mono_descriptor(tile_img)
                    except Exception:
                        read["micon"] = None
                return read

            for attempt_no in range(1, retries + 1):
                read = _read_once("")
                for k in ("icon", "center", "qty_sig", "sig", "green", "covered", "micon"):
                    state[k] = read[k]
                state["readable"] = ((state["icon"] is not None or state["micon"] is not None)
                                     and not state["covered"])
                if state["readable"] or attempt_no == retries:
                    break
                if not self._mm_sleep(retry_delay):
                    break
            if samples >= 2 and state["readable"]:
                # Stability loop: a mid-reveal (flip/zoom animation) frame
                # yields a garbage identity. Two samples ~0.18 s apart that
                # AGREE mean the tile has settled; while they disagree, the
                # newer frame replaces the main one and sampling continues
                # (max 2 extra samples). A tile that flips back during the
                # loop ends up covered -> not readable -> never remembered.
                for _extra in range(2):
                    if not self._mm_sleep(0.18):
                        break
                    alt = _read_once("_alt")
                    same_icon = (alt["icon"] is not None and state["icon"] is not None
                                 and _icon_distance(state["icon"], alt["icon"]) <= icon_tol)
                    same_mono = (alt.get("micon") is not None and state.get("micon") is not None
                                 and _icon_distance(state["micon"], alt["micon"]) <= mono_tol)
                    unstable = not (same_icon or same_mono)
                    alt_green = float(alt.get("green") or 0.0)
                    if (alt_green >= green_threshold and state["readable"]
                            and float(state.get("green") or 0.0) < green_threshold):
                        # the game scored this tile's pair BETWEEN the
                        # two samples - the newer frame shows the green
                        # highlight, whose overlay destroys the art identity
                        # (open-vs-green icon distance ~90 on the real
                        # board). Keep the pre-score identity, adopt only the
                        # green verdict; the caller turns it into a scored
                        # pair instead of a phantom "already solved" tile.
                        state["green"] = alt_green
                        break
                    # The second tile can flip back between captures.
                    if alt["covered"] or (alt["icon"] is None and alt["micon"] is None):
                        break
                    for k in ("icon", "center", "qty_sig", "sig", "green", "covered", "micon"):
                        state["alt_" + k] = alt[k]
                    if not unstable:
                        break
                    for k in ("icon", "center", "qty_sig", "sig", "green", "covered", "micon"):
                        state[k] = alt[k]
                    state["readable"] = ((state["icon"] is not None or state["micon"] is not None)
                                         and not state["covered"])
                    if not state["readable"]:
                        break
            return state

        def _reveal_cell(c, r, second: bool = False) -> dict | None:
            delay = second_reveal_delay if second else reveal_delay
            if not _click_cell(c, r):
                return None
            _park_mouse()
            if not self._mm_sleep(delay):
                return None
            state = _capture_cell(c, r, retries=1 if second else 3, retry_delay=0.18,
                                  samples=1 if second else 2)
            state["pos"] = (c, r)
            if not second and not state["readable"] and state.get("covered"):
                if not _click_cell(c, r):
                    return None
                _park_mouse()
                if not self._mm_sleep(delay):
                    return None
                state = _capture_cell(c, r, samples=2)
                state["pos"] = (c, r)
            return state

        def _identity_distance(a, b):
            """Primary identity distance: the background-invariant icon
            descriptor when available on BOTH tiles, else the legacy center
            signature. Each tile may carry TWO samples (main + alt); the
            BEST (minimum) pairwise distance wins, so one noisy frame (a
            mid-flip artifact) no longer breaks a real match.
            Returns (distance, tolerance_used) or (None, None)."""
            best = None
            for ka in ("icon", "alt_icon"):
                for kb in ("icon", "alt_icon"):
                    va, vb = a.get(ka), b.get(kb)
                    if va is not None and vb is not None:
                        d = _icon_distance(va, vb)
                        if best is None or d < best:
                            best = d
            if best is not None:
                return best, icon_tol
            # white/gray items carry the background-silhouette
            # descriptor instead of the art descriptor; the two kinds are
            # never cross-compared (different mask semantics), so mono pairs
            # get their own tolerance.
            best_mono = None
            for ka in ("micon", "alt_micon"):
                for kb in ("micon", "alt_micon"):
                    va, vb = a.get(ka), b.get(kb)
                    if va is not None and vb is not None:
                        d = _icon_distance(va, vb)
                        if best_mono is None or d < best_mono:
                            best_mono = d
            if best_mono is not None:
                return best_mono, mono_tol
            for ka in ("center", "alt_center"):
                for kb in ("center", "alt_center"):
                    va, vb = a.get(ka), b.get(kb)
                    if va is not None and vb is not None:
                        d = _center_distance(va, vb)
                        if best is None or d < best:
                            best = d
            if best is not None:
                return best, center_tol
            return None, None

        def _tiles_same(a, b, *, require_quantity=False) -> bool:
            if not a or not b:
                return False
            d, tol_now = _identity_distance(a, b)
            if d is None or d > tol_now:
                return False
            best_q = None
            for ka in ("qty_sig", "alt_qty_sig"):
                for kb in ("qty_sig", "alt_qty_sig"):
                    va, vb = a.get(ka), b.get(kb)
                    if va is not None and vb is not None:
                        qd = _qty_mask_distance(va, vb)
                        if best_q is None or qd < best_q:
                            best_q = qd
            if best_q is None:
                return not require_quantity
            return best_q <= qty_tol

        def _remember(pos, state):
            if state["readable"] and state["green"] < green_threshold:
                tile_state[pos] = state

        def _partner_from_memory(state) -> tuple | None:
            """Best remembered match among the remaining cells."""
            if not state or not state.get("readable"):
                return None
            best_pos = None
            best_dist = 1e9
            for pos, st in tile_state.items():
                if pos in matched or pos == state.get("pos"):
                    continue
                if frozenset((pos, state.get("pos"))) in failed_pairs:
                    continue
                d, _tol = _identity_distance(state, st)
                if d is None:
                    continue
                if _tiles_same(state, st, require_quantity=True) and d < best_dist:
                    best_pos = pos
                    best_dist = d
            return best_pos

        def _pair_from_memory():
            """Two remembered, unmatched cells with the same item and quantity."""
            entries = [(pos, st) for pos, st in tile_state.items() if pos not in matched]
            for i in range(len(entries)):
                pos_a, st_a = entries[i]
                for j in range(i + 1, len(entries)):
                    pos_b, st_b = entries[j]
                    if frozenset((pos_a, pos_b)) in failed_pairs:
                        continue
                    if _tiles_same(st_a, st_b, require_quantity=True):
                        return (pos_a, pos_b)
            return None

        def _tile_green(state) -> bool:
            return state["green"] >= green_threshold

        def _tile_open(state) -> bool:
            return not state["covered"] and state["sig"] is not None

        def _await_pair_verdict(pos_a, pos_b, st_b):
            """Keep the first tile fixed until the second flip is resolved."""
            second_opened = _tile_open(st_b) and not _tile_green(st_b)
            deadline = time.monotonic() + MM_RESOLVE_TIMEOUT
            covered_polls = 0
            green_polls = 0
            retried = False
            while self.detection_running and time.monotonic() < deadline:
                st_a = _capture_cell(*pos_a, retries=1)
                st_b = _capture_cell(*pos_b, retries=1)
                if _tile_green(st_a) and _tile_green(st_b):
                    return "scored"
                if st_a["covered"] and st_b["covered"]:
                    return "failed"

                # Keep the reveal image if the next frame shows a card
                # already closing or the match highlight.
                if _tile_open(st_b) and not _tile_green(st_b):
                    second_opened = True
                    if pos_b not in tile_state:
                        _remember(pos_b, st_b)
                if _tile_green(st_b) and _tile_open(st_a) and not _tile_green(st_a):
                    green_polls += 1
                    if green_polls >= 2 and not second_opened:
                        return "already_matched"
                else:
                    green_polls = 0
                if not second_opened and _tile_open(st_a) and st_b["covered"]:
                    covered_polls += 1
                    if covered_polls >= 3 and not retried:
                        retried = True
                        retry = _reveal_cell(*pos_b, second=True)
                        if retry is None:
                            return "cancelled"
                        second_opened = _tile_open(retry) and not _tile_green(retry)
                        _remember(pos_b, retry)
                else:
                    covered_polls = 0
                if not self._mm_sleep(MM_RESOLVE_POLL_INTERVAL):
                    return "cancelled"
            if not self.detection_running:
                return "cancelled"
            if second_opened:
                return "unconfirmed"
            if covered_polls >= 3:
                return "missed"
            return "unknown"

        # The board is fully covered right now - build the REAL per-cell
        # covered references from the post-Start board (stability-verified).
        # This is the ground truth for every "covered" verdict in this
        # session; the pre-Start baseline stays only as a fallback.
        if not _capture_cover_refs():
            self._mm_log(
                "[MemoryMatch] Post-Start cover reference failed - relying on the "
                "pre-Start baseline (verdicts may be unreliable).")

        unreadable_streak = 0
        unreadable_limit = max(2, int(_cfg_float("memory_match_unreadable_limit", 4)))
        while self.detection_running and out["turns_used"] < MM_MAX_TURNS:
            pair = _pair_from_memory()
            available = [t[2:] for t in cells if t[2:] not in matched]
            unknown = [pos for pos in available if pos not in explored]
            if len(available) < 2 or (pair is None and not unknown):
                break

            pos_a = pair[0] if pair else unknown[0]
            st_a = _reveal_cell(*pos_a)
            if st_a is None:
                break
            explored.add(pos_a)
            if _tile_green(st_a):
                matched.add(pos_a)
                continue
            if not _tile_open(st_a):
                tile_state.pop(pos_a, None)
                unreadable_streak += 1
                if unreadable_streak >= unreadable_limit:
                    self._mm_log(f"[MemoryMatch] {unreadable_streak} cells did not open; check the grid calibration.")
                    break
                continue
            unreadable_streak = 0
            _remember(pos_a, st_a)

            # A remembered pair starts with both cards covered. During
            # exploration only this turn's first card is already open.
            partner = pair[1] if pair else _partner_from_memory(st_a)
            alternatives = unknown + [pos for pos in available if pos not in unknown]
            candidates = ([partner] if partner is not None else []) + [
                pos for pos in alternatives
                if pos != pos_a and pos != partner and frozenset((pos_a, pos)) not in failed_pairs
            ]
            for pos_b in candidates:
                st_b = _reveal_cell(*pos_b, second=True)
                if st_b is None:
                    return out
                _remember(pos_b, st_b)
                verdict = _await_pair_verdict(pos_a, pos_b, st_b)
                if verdict == "cancelled":
                    return out
                if verdict == "already_matched":
                    matched.add(pos_b)
                    continue
                if verdict in ("unconfirmed", "missed", "unknown"):
                    remaining = self._mm_remaining_chances(grid)
                    if remaining is not None and MM_MAX_TURNS - remaining > out["turns_used"]:
                        out["turns_used"] = MM_MAX_TURNS - remaining - 1
                    elif verdict == "missed":
                        continue
                    elif verdict == "unknown":
                        return out

                explored.add(pos_b)
                out["turns_used"] += 1
                turn = out["turns_used"]
                if verdict == "scored":
                    matched.update((pos_a, pos_b))
                    out["matches"] += 1
                else:
                    # An accepted flip still costs a turn when the
                    # animation or the score color cannot be read.
                    failed_pairs.add(frozenset((pos_a, pos_b)))
                self._mm_log(f"[MemoryMatch] Turn {turn}: {pos_a}+{pos_b} {verdict} "
                             f"({out['matches']} matched).")
                _mm_debug_snapshot(f"turn{turn}_{verdict}")
                break
            else:
                break
        return out

    # ---- periodic loop ----
    def memory_match_loop(self):
        """
        Background thread: runs while macro is active, checks every N minutes
        if Memory Match cooldown is ready, then plays one round.
        """
        try:
            while getattr(self, "detection_running", False):
                try:
                    if self._mm_get("enable_idle_mode", False) or not self.mm_is_enabled():
                        time.sleep(10)
                        continue
                    if time.monotonic() < getattr(self, "_mm_retry_at", 0):
                        time.sleep(10)
                        continue
                    if not self.mm_cooldown_ready():
                        # Log the cooldown state once per hour so silent
                        # waiting is visible in the logs.
                        if (datetime.now() - getattr(self, "_mm_last_cooldown_log", datetime.min)).total_seconds() >= 3600:
                            self._mm_last_cooldown_log = datetime.now()
                            ready_at = datetime.now() + timedelta(seconds=self.mm_seconds_until_ready())
                            self._mm_log(f"[MemoryMatch] On cooldown — next session ready at {ready_at.strftime('%H:%M')}.")
                        time.sleep(60)
                        continue
                    # Don't run if other exclusive features are active.
                    # _macro_busy_reason covers direct-run sequences (Eden,
                    # potion crafting, obby, BR/SC, merchant teleporter,
                    # auto-pop, auto-merchant, remote) AND other scheduler
                    # actions - all of which also drive the mouse.
                    if self._macro_busy_reason(for_queue=True):
                        time.sleep(10)
                        continue
                    # Don't run if fishing is exclusive (user disabled integration)
                    play_with_fishing = bool(self._mm_get("memory_match_play_on_fishing", True))
                    if (not play_with_fishing) and self._is_fishing_active():
                        time.sleep(60)
                        continue
                    # Schedule the play as a one-shot action so it goes through the
                    # action scheduler (similar to periodic quest claim) and doesn't
                    # block the main loop. One queued play at a time: the cooldown
                    # flag flips only at the END of a session, so without this guard
                    # the loop would re-enqueue a duplicate every poll.
                    if getattr(self, "_mm_play_pending", False):
                        time.sleep(5)
                        continue
                    self._mm_play_pending = True
                    try:
                        if not self._action_scheduler.enqueue_action(
                            self._mm_play_via_scheduler,
                            name="memory_match:play",
                            priority=4,
                        ):
                            self._mm_play_pending = False
                    except Exception:
                        self._mm_play_pending = False
                    # No separate check interval: the 12h cooldown (plus the
                    # ~30min retry for failed sessions) IS the schedule. The
                    # loop simply polls every minute until the cooldown ends.
                    slept = 0.0
                    while slept < 60 and getattr(self, "detection_running", False):
                        time.sleep(1)
                        slept += 1
                except Exception as e:
                    try:
                        self.error_logging(e, "memory_match_loop error")
                    except Exception:
                        pass
                    time.sleep(30)
        except Exception:
            pass

    def _mm_play_via_scheduler(self):
        """Wrapper that runs play_memory_match in scheduler context."""
        try:
            # Re-check the cooldown at EXECUTION time: by the time a queued
            # action gets its turn, a previous session may have already set
            # memory_match_last_played (queued duplicates, manual runs).
            if not self.mm_cooldown_ready() or time.monotonic() < getattr(self, "_mm_retry_at", 0):
                return
            # ...and re-check the busy flags: a direct-run sequence (Eden,
            # potion crafting, obby, merchant teleporter, auto-pop...) may
            # have started between the enqueue and this turn. We run INSIDE
            # a scheduled action, so exclude our own scheduler bit.
            if self._macro_busy_reason(include_scheduler=False):
                return
            # The board is opened with clicks in the game world; on the menu
            # or the loading screen that input goes nowhere.
            if not self._game_ready_for_actions():
                return
            res = self.play_memory_match()
            try:
                err = str(res.get("error") or "")
                if "already running" in err:
                    # A second session was rejected by the session guard -
                    # logging its zeros would only duplicate the real result.
                    return
                if err:
                    self.append_log(f"[MemoryMatch] {err}")
                else:
                    self.append_log(f"[MemoryMatch] Done: {res.get('matches')} pairs in {res.get('turns_used')} turns.")
            except Exception:
                pass
        except Exception as e:
            try:
                self.error_logging(e, "_mm_play_via_scheduler")
            except Exception:
                pass
        finally:
            self._mm_play_pending = False

    # ---- helpers used by integration points ----
    def _is_fishing_active(self) -> bool:
        try:
            return bool(self.is_fishing_mode_enabled())
        except Exception:
            return False
