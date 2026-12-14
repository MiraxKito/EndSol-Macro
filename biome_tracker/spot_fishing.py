"""Foreground-only controls for fishing without a route or a detector session."""

from __future__ import annotations

import time

from .calibration_detection import button_probe_region
from .coordinates import get_client_rect_screen, valid_client_point, valid_client_region
from .fishing import autoit, win32gui


POINTS = ("fishing_click_position", "fishing_close_button_pos",
          "fishing_detect_pixel", "fishing_midbar_sample_pos")
CALIBRATIONS = (*POINTS, "fishing_bar_region")


class SpotFishing:
    def __init__(self, tracker, stopped):
        self.tracker = tracker
        self.stopped = stopped
        self.account = tracker.config.get("roblox_username")
        self.hwnd = self.rect = None
        self.points = ()
        self.next_check = 0.0
        self.session_ready = False

    def status(self, text):
        self.tracker._spot_fishing_status = text

    def validate(self, cfg):
        """Pin the client and the two clickable points for the whole run."""
        t = self.tracker
        windows = t._find_roblox_hwnds()
        selected = t._preferred_main_hwnd(windows)
        if (not selected or selected not in windows
                or (len(windows) > 1 and not t.config.get("multiple_instances_enabled"))
                or (self.hwnd is not None and self.hwnd != selected)):
            self.status("Waiting for the selected Roblox window")
            return "selected Roblox window"
        rect = get_client_rect_screen(selected)
        if not rect or (self.rect is not None and self.rect != rect):
            self.status("Restore the Roblox window to its original position and size.")
            return "Roblox window"
        def invalid(key):
            self.status("Check the five fishing calibrations.")
            return key

        raw = t.config
        for key in CALIBRATIONS:
            valid = valid_client_region if key == "fishing_bar_region" else valid_client_point
            if not valid(raw.get(key), rect) or tuple(map(int, raw[key])) != cfg[key]:
                return invalid(key)
        cast, close, detect, sample = (cfg[key] for key in POINTS)
        if cast == close:
            return invalid("separate Fish and catch close points")
        if not valid_client_region(button_probe_region("fishing_click_position", cast), rect):
            return invalid("Fish button detection area")
        if self.points and self.points != (cast, close, detect, sample):
            return invalid("fishing points changed; restart fishing")
        x, y, w, h = cfg["fishing_bar_region"]
        if not (x <= sample[0] < x + w and y <= sample[1] < y + h):
            return invalid("Mid Bar Color Sample must be inside the upper Fishing Bar Region")
        self.hwnd, self.rect = selected, rect
        self.points = (cast, close, detect, sample)
        return ""

    def ready(self):
        # Don't enumerate processes or walk the log on every reel pixel.
        t = self.tracker
        if (self.stopped.is_set() or not t._spot_fishing_active or t.detection_running
                or t.config.get("fishing_on_spot") is not True
                or t.config.get("roblox_username") != self.account):
            self.stopped.set()
            return False
        if not self.hwnd or win32gui.GetForegroundWindow() != self.hwnd:
            self.next_check = 0.0
            self.status("Keep Roblox in focus.")
            return False
        now = time.monotonic()
        if now >= self.next_check:
            self.next_check = now + 0.5
            self.session_ready = False
            if (t._macro_busy_reason() or not t.is_in_game_now()
                    or get_client_rect_screen(self.hwnd) != self.rect):
                self.status("Waiting for the selected Roblox window")
            elif not valid_client_point(win32gui.GetCursorPos(), self.rect):
                self.status("Keep the cursor over Roblox.")
            elif any(win32gui.WindowFromPoint(p) != self.hwnd for p in self.points):
                self.status("Keep the fishing controls visible.")
            else:
                self.session_ready = True
        return self.session_ready

    def click(self, point):
        """Only target Fish and the catch X. Never activate or move a window."""
        if point not in self.points[:2]:
            return False

        def owned():
            cursor = win32gui.GetCursorPos()
            return (self.ready() and get_client_rect_screen(self.hwnd) == self.rect
                    and valid_client_point(cursor, self.rect)
                    and win32gui.WindowFromPoint(cursor) == self.hwnd
                    and win32gui.WindowFromPoint(point) == self.hwnd
                    and win32gui.GetForegroundWindow() == self.hwnd and not self.stopped.is_set())

        try:
            if not owned():
                self.next_check = 0.0
                return False
            if win32gui.GetCursorPos() != point:
                autoit.mouse_move(*point, speed=3)
            if not owned() or win32gui.GetCursorPos() != point:
                return False
            autoit.mouse_click("left", *point, speed=0)
            return True
        except Exception:
            self.next_check = 0.0
            self.status("Keep the fishing controls visible.")
            return False
