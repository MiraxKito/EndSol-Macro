"""DPI-aware physical screen coordinates for Roblox."""
from __future__ import annotations

import ctypes
import os
import sys
from typing import Any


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
    if sys.platform == "linux":
        from ports.linux.inputs import win32gui
        return win32gui.client_rect(hwnd)
    if os.name != "nt":
        return None
    try:
        import win32gui
        if hwnd is None:
            hwnds = _roblox_hwnds()
            hwnd = hwnds[0] if hwnds else None
        if not hwnd or win32gui.IsIconic(hwnd):
            return None
        left, top, right, bottom = win32gui.GetClientRect(hwnd)
        origin_x, origin_y = win32gui.ClientToScreen(hwnd, (0, 0))
        width, height = int(right - left), int(bottom - top)
        if width <= 0 or height <= 0 or minimized_window_origin(origin_x, origin_y):
            return None
        return int(origin_x), int(origin_y), width, height
    except Exception:
        return None


def minimized_window_origin(x, y) -> bool:
    return isinstance(x, (int, float)) and isinstance(y, (int, float)) and x <= -30000 and y <= -30000


def _valid_rect(rect: tuple[int, int, int, int] | None) -> bool:
    return bool(rect and rect[2] > 0 and rect[3] > 0)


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
    if sys.platform == "linux":
        from ports.linux.inputs import pyautogui
        return pyautogui.screenshot(region=region)
    import pyautogui

    x, y, width, height = map(int, region)
    screen_width, screen_height = pyautogui.size()
    if os.name == "nt" and (x < 0 or y < 0 or x + width > screen_width or y + height > screen_height):
        from PIL import ImageGrab

        return ImageGrab.grab(bbox=(x, y, x + width, y + height), all_screens=True)
    return pyautogui.screenshot(region=(x, y, width, height))


def record_calibration(config, key, value, rect=None):
    config[key] = list(map(int, value))
    config["_calibration_source"] = "custom"
    if _valid_rect(rect):
        config["_calibration_reference_rect"] = list(rect)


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
    if str(preset.get("mode") or "").strip().casefold() == "fullscreen":
        return rect_from_resolution(preset.get("resolution", ""))
    return None


def capture_roblox_client(hwnd):
    """Capture only the known client HWND; never fall back to desktop pixels."""
    if sys.platform == "linux" and hwnd:
        from ports.linux.inputs import win32gui
        return win32gui.capture_client(hwnd)
    if not hwnd or os.name != "nt":
        return None
    try:
        import win32gui
        import win32process
        from .base_support import roblox_top_windows
        from .multi_instance import capture_window_image

        def identity():
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if not any(w["hwnd"] == hwnd and w["pid"] == pid for w in roblox_top_windows()):
                return None
            client = get_client_rect_screen(hwnd)
            if not client or not win32gui.IsWindowVisible(hwnd):
                return None
            return pid, tuple(win32gui.GetWindowRect(hwnd)), client

        before = identity()
        if not before:
            return None
        image = capture_window_image(hwnd)
        if image is None or before != identity():
            return None
        _, (left, top, right, bottom), (x, y, width, height) = before
        if image.size != (right - left, bottom - top) or x < left or y < top or x + width > right or y + height > bottom:
            return None
        return image.crop((x - left, y - top, x + width - left, y + height - top))
    except Exception:
        return None
