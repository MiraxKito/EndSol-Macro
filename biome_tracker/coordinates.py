"""Windows DPI-aware coordinate mapping for Roblox client-relative calibration.

Calibration values are stored as normalized coordinates inside the Roblox client
area. Runtime pixel coordinates are derived from the current client rectangle,
so moving between DPI scales, resolutions, windowed mode, and fullscreen does
not require rewriting user settings.
"""
from __future__ import annotations

import ctypes
import os
from pathlib import Path
from typing import Any

CALIBRATION_META_KEY = "_calibration_meta"


def enable_dpi_awareness() -> None:
    """Make screen APIs report physical pixels consistently on Windows."""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _roblox_hwnds() -> list[int]:
    try:
        import win32gui
        from .base_support import roblox_top_windows
        result = [int(w["hwnd"]) for w in roblox_top_windows()]
        # In multi-instance mode the first enumerated window is not stable.
        # Prefer the foreground Roblox client, then keep the remaining windows
        # as fallback candidates for legacy single-client flows.
        try:
            foreground = int(win32gui.GetForegroundWindow() or 0)
            if foreground in result:
                result.remove(foreground)
                result.insert(0, foreground)
        except Exception:
            pass
        return result
    except Exception:
        return []


def get_client_rect_screen(hwnd: int | None = None) -> tuple[int, int, int, int] | None:
    """Return Roblox client area as screen x, y, width, height."""
    if os.name != "nt":
        return None
    try:
        import win32gui
        if hwnd is None:
            hwnds = _roblox_hwnds()
            hwnd = hwnds[0] if hwnds else None
        if not hwnd:
            return None
        left, top, right, bottom = win32gui.GetClientRect(hwnd)
        origin_x, origin_y = win32gui.ClientToScreen(hwnd, (0, 0))
        width = max(1, int(right - left))
        height = max(1, int(bottom - top))
        return int(origin_x), int(origin_y), width, height
    except Exception:
        return None


def _valid_rect(rect: tuple[int, int, int, int] | None) -> bool:
    return bool(rect and rect[2] > 0 and rect[3] > 0)


def is_unset_calibration(value) -> bool:
    return isinstance(value, (list, tuple)) and len(value) in (2, 4) and all(part == 0 for part in value)


def valid_client_point(point, rect) -> bool:
    if not rect or not isinstance(point, (list, tuple)) or len(point) != 2:
        return False
    try:
        x, y = map(int, point)
        left, top, width, height = rect
        return (x, y) != (0, 0) and left <= x < left + width and top <= y < top + height
    except (TypeError, ValueError, OverflowError):
        return False


def valid_client_region(region, rect, *, minimum=(1, 1)) -> bool:
    if not rect:
        return False
    try:
        x, y, width, height = map(int, region)
        left, top, client_width, client_height = rect
        return (width >= minimum[0] and height >= minimum[1]
                and left <= x and x + width <= left + client_width
                and top <= y and y + height <= top + client_height)
    except (TypeError, ValueError, OverflowError):
        return False


def screenshot_region(region):
    import pyautogui

    x, y, width, height = map(int, region)
    screen_width, screen_height = pyautogui.size()
    if os.name == "nt" and (x < 0 or y < 0 or x + width > screen_width or y + height > screen_height):
        from PIL import ImageGrab

        return ImageGrab.grab(bbox=(x, y, x + width, y + height), all_screens=True)
    return pyautogui.screenshot(region=(x, y, width, height))


def capture_calibration(value: list[int] | tuple[int, ...], rect: tuple[int, int, int, int] | None = None) -> dict[str, Any] | None:
    """Convert physical screen coordinates into client-relative normalized data."""
    rect = rect or get_client_rect_screen()
    if len(value) == 2:
        valid = valid_client_point(value, rect)
    elif len(value) == 4:
        valid = valid_client_region(value, rect)
    else:
        return None
    if not valid:
        return None
    x0, y0, width, height = rect
    x, y = float(value[0]), float(value[1])
    meta: dict[str, Any] = {
        "space": "roblox_client_normalized",
        "x": max(0.0, min(1.0, (x - x0) / width)),
        "y": max(0.0, min(1.0, (y - y0) / height)),
    }
    if len(value) >= 4:
        meta["w"] = max(0.0, min(1.0, float(value[2]) / width))
        meta["h"] = max(0.0, min(1.0, float(value[3]) / height))
    return meta


def resolve_calibration(meta: dict[str, Any], rect: tuple[int, int, int, int] | None = None) -> list[int] | None:
    """Convert normalized client-relative calibration into physical screen pixels."""
    rect = rect or get_client_rect_screen()
    if not _valid_rect(rect) or not isinstance(meta, dict):
        return None
    if meta.get("space") != "roblox_client_normalized":
        return None
    x0, y0, width, height = rect
    try:
        x = round(x0 + float(meta["x"]) * width)
        y = round(y0 + float(meta["y"]) * height)
        if "w" in meta and "h" in meta:
            return [x, y, max(1, round(float(meta["w"]) * width)), max(1, round(float(meta["h"]) * height))]
        return [x, y]
    except (TypeError, ValueError, KeyError):
        return None


def apply_calibrations(config: dict[str, Any], rect: tuple[int, int, int, int] | None = None) -> dict[str, Any]:
    """Update only runtime coordinate values; calibration metadata remains authoritative."""
    if not isinstance(config, dict):
        return config
    meta_map = config.get(CALIBRATION_META_KEY)
    if not isinstance(meta_map, dict):
        return config
    rect = rect or get_client_rect_screen()
    for key, meta in list(meta_map.items()):
        if is_unset_calibration(config.get(key)):
            continue
        resolved = resolve_calibration(meta, rect)
        if resolved is not None:
            config[key] = resolved
    config["_calibration_runtime_rect"] = list(rect) if _valid_rect(rect) else None
    return config


def record_calibration(config: dict[str, Any], key: str, value: list[int] | tuple[int, ...], rect: tuple[int, int, int, int] | None = None) -> None:
    """Persist normalized calibration metadata without discarding legacy values."""
    meta = capture_calibration(value, rect)
    meta_map = config.setdefault(CALIBRATION_META_KEY, {})
    if isinstance(meta_map, dict):
        if meta is None:
            meta_map.pop(str(key), None)
        else:
            meta_map[str(key)] = meta
    config[str(key)] = list(map(int, value))
    apply_calibrations(config, rect)


def rect_from_resolution(resolution: str) -> tuple[int, int, int, int] | None:
    """Client rectangle of a preset that only knows its resolution.

    A fullscreen client starts at the top left, so that is the guess. A preset
    made in a window has its own client_rect and never needs this.
    """
    text = str(resolution or "").strip().lower().replace(" ", "")
    if not text:
        return None
    if "x" not in text:
        return None
    width, _, height = text.partition("x")
    try:
        w = int(float(width))
        h = int(float(height))
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    return (0, 0, w, h)


def preset_reference_rect(preset: dict[str, Any]) -> tuple[int, int, int, int] | None:
    """The client rectangle a shared calibration/preset was made on."""
    if not isinstance(preset, dict):
        return None
    raw = preset.get("client_rect")
    if isinstance(raw, (list, tuple)) and len(raw) >= 4:
        try:
            x = int(raw[0]); y = int(raw[1]); w = int(raw[2]); h = int(raw[3])
        except (TypeError, ValueError):
            x = y = w = h = 0
        if w > 0 and h > 0:
            return (x, y, w, h)
    return rect_from_resolution(preset.get("resolution", ""))


def normalize_calibration_values(
    values: dict[str, Any],
    reference: tuple[int, int, int, int] | None,
    current: tuple[int, int, int, int] | None = None,
) -> tuple[dict[str, Any], dict[str, list[int]]]:
    """Normalize coordinates captured on `reference`.

    Returns the metadata and the coordinates projected onto the current
    client rectangle, so a calibration from another resolution still lands
    on the right spot.
    """
    meta_map: dict[str, Any] = {}
    projected: dict[str, list[int]] = {}
    if not isinstance(values, dict) or not reference:
        return meta_map, projected
    cur = current or get_client_rect_screen()
    for key, value in values.items():
        if not isinstance(key, str) or not key:
            continue
        if not isinstance(value, (list, tuple)) or len(value) not in (2, 4):
            continue
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value):
            continue
        meta = capture_calibration(list(value), reference)
        if meta is None:
            continue
        meta_map[key] = meta
        resolved = resolve_calibration(meta, cur)
        if resolved is not None:
            projected[key] = resolved
    return meta_map, projected

_RUNTIME_CONFIG: dict[str, Any] | None = None
_RUNTIME_RECT_CACHE: tuple[int, int, int, int] | None = None
_RUNTIME_RECT_CACHE_AT = 0.0
_RUNTIME_VALUE_CACHE: dict[tuple[tuple[int, ...], bool, tuple[int, int, int, int] | None], Any] = {}


def set_runtime_config(config: dict[str, Any] | None) -> None:
    global _RUNTIME_CONFIG, _RUNTIME_RECT_CACHE, _RUNTIME_RECT_CACHE_AT, _RUNTIME_VALUE_CACHE
    _RUNTIME_CONFIG = config if isinstance(config, dict) else None
    _RUNTIME_RECT_CACHE = None
    _RUNTIME_RECT_CACHE_AT = 0.0
    _RUNTIME_VALUE_CACHE = {}


def _cached_runtime_rect() -> tuple[int, int, int, int] | None:
    """Avoid enumerating processes/windows on every fishing pixel/click poll."""
    global _RUNTIME_RECT_CACHE, _RUNTIME_RECT_CACHE_AT, _RUNTIME_VALUE_CACHE
    import time as _time
    now = _time.monotonic()
    if now - _RUNTIME_RECT_CACHE_AT >= 0.25:
        new_rect = get_client_rect_screen()
        if new_rect != _RUNTIME_RECT_CACHE:
            _RUNTIME_VALUE_CACHE = {}
        _RUNTIME_RECT_CACHE = new_rect
        _RUNTIME_RECT_CACHE_AT = now
    return _RUNTIME_RECT_CACHE


def _runtime_value(value: Any, region: bool = False) -> Any:
    cfg = _RUNTIME_CONFIG
    if not cfg:
        return value
    try:
        key_value = tuple(int(v) for v in value)
        if is_unset_calibration(key_value):
            return value
        rect = _cached_runtime_rect()
        cache_key = (key_value, bool(region), rect)
        if cache_key in _RUNTIME_VALUE_CACHE:
            return _RUNTIME_VALUE_CACHE[cache_key]
        meta_map = cfg.get(CALIBRATION_META_KEY, {})
        if not isinstance(meta_map, dict): return value
        for key, meta in meta_map.items():
            current = cfg.get(key)
            if isinstance(current, (list, tuple)) and len(current) >= (4 if region else 2):
                if all(int(current[i]) == int(value[i]) for i in range(4 if region else 2)):
                    resolved = resolve_calibration(meta, rect)
                    if resolved is not None:
                        result = tuple(resolved) if region else (resolved[0], resolved[1])
                        _RUNTIME_VALUE_CACHE[cache_key] = result
                        return result
        _RUNTIME_VALUE_CACHE[cache_key] = value
    except Exception:
        pass
    return value

def runtime_point(value: Any) -> Any:
    """Resolve a saved point against the current Roblox client rectangle."""
    try:
        return _runtime_value(tuple(value), region=False) if isinstance(value, (list, tuple)) else value
    except Exception:
        return value


def runtime_region(value: Any) -> Any:
    """Resolve a saved screen region against the current Roblox client rectangle."""
    try:
        return _runtime_value(tuple(value), region=True) if isinstance(value, (list, tuple)) else value
    except Exception:
        return value


def install_input_wrappers() -> None:
    """Route legacy direct AutoIt/PyAutoGUI calls through the same mapper."""
    try:
        import autoit
        if not getattr(autoit, "_endsol_calibrated", False):
            original_click = autoit.mouse_click
            def mouse_click(button, x, y, *args, **kwargs):
                px, py = runtime_point((x, y))
                return original_click(button, px, py, *args, **kwargs)
            # Do not wrap mouse_move: recorded camera/path playback uses
            # absolute event coordinates and must preserve the recording.
            autoit.mouse_click = mouse_click
            autoit._endsol_calibrated = True
    except Exception:
        pass
    try:
        import pyautogui
        if not getattr(pyautogui, "_endsol_calibrated", False):
            original_screenshot = pyautogui.screenshot
            def screenshot(*args, **kwargs):
                region = kwargs.get("region")
                if region is not None:
                    kwargs["region"] = _runtime_value(tuple(region), region=True)
                return original_screenshot(*args, **kwargs)
            pyautogui.screenshot = screenshot
            pyautogui._endsol_calibrated = True
    except Exception:
        pass
