"""Window ownership, focus and client-only capture on a local X11 display."""
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import psutil
from PIL import Image


_bound_client = None


def bind_client(identity):
    global _bound_client
    _bound_client = identity


class NotReady(RuntimeError):
    pass


def desktop_error():
    if os.environ.get("WAYLAND_DISPLAY") or os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
        return "Wayland session. Open EndSol in an X11 session for live game controls."
    if not re.fullmatch(r"(?:unix)?:\d+(?:\.\d+)?", os.environ.get("DISPLAY", "")):
        return "Live controls require a local X11 display."
    return ""


def process_alive(identity):
    if not identity:
        return False
    _, pid, started = identity
    try:
        process = psutil.Process(pid)
        return process.create_time() == started and process.is_running() and process.status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False
    except (OSError, psutil.Error):
        return True  # Wait if we can't tell. Don't launch a duplicate.


def game_process(pid):
    try:
        process = psutil.Process(pid)
        if process.uids().real != os.getuid() or not process.is_running():
            return None
        name = process.name().casefold()
        if name not in ("sober", "robloxplayerbeta", "robloxplayerbet"):
            return None
        if name == "sober":
            # The sandbox can report a namespace PID in _NET_WM_PID.
            meta = Path(f"/proc/{pid}/root/.flatpak-info")
            if meta.is_file() and "name=org.vinegarhq.Sober" not in meta.read_text().splitlines():
                return None
        exe = Path(process.exe()).name.lower()
        if exe not in ("sober", "robloxplayerbeta", "robloxplayerbeta.exe"):
            return None
        return process.create_time()
    except (OSError, UnicodeError, psutil.Error):
        return None


@dataclass(frozen=True)
class Client:
    handle: int
    pid: int
    started: float
    rect: tuple
    visible: bool

    @property
    def identity(self):
        return self.handle, self.pid, self.started

    def contains(self, point):
        x, y, w, h = self.rect
        return x <= point[0] < x + w and y <= point[1] < y + h


class Display:
    def __init__(self):
        reason = desktop_error()
        if reason:
            raise NotReady(reason)
        from Xlib import display
        self.d = display.Display()
        self.root = self.d.screen().root
        self.atoms = {}
        if not self.d.has_extension("XTEST") or not self.d.has_extension("X-Resource"):
            raise NotReady("Live controls require XTEST and X-Resource 1.2.")
        ver = self.d.res_query_version()
        if (ver.server_major, ver.server_minor) < (1, 2):
            raise NotReady("The X server cannot verify window owners. X-Resource 1.2 is required.")
        if not self.property(self.root, "_NET_SUPPORTING_WM_CHECK"):
            raise NotReady("Start an X11 window manager with EWMH support.")

    def atom(self, name):
        if name not in self.atoms:
            self.atoms[name] = self.d.intern_atom(name)
        return self.atoms[name]

    def property(self, window, name):
        value = window.get_full_property(self.atom(name), 0)
        return list(value.value) if value is not None else []

    def window(self, hwnd):
        return self.d.create_resource_object("window", int(hwnd))

    def owner(self, hwnd):
        from Xlib.ext import res
        requests = [{"client": int(hwnd), "mask": res.LocalClientPIDMask}]
        result = self.d.res_query_client_ids(requests)
        for record in result.ids:
            if record.spec.mask & res.LocalClientPIDMask and len(record.value) == 1:
                return record.value[0]
        return 0

    def focused(self):
        from Xlib import X
        active = self.property(self.root, "_NET_ACTIVE_WINDOW")
        if not active or not active[0]:
            return 0
        focus = self.d.get_input_focus().focus
        for _ in range(10):
            if focus in (X.NONE, X.PointerRoot, self.root):
                break
            if focus.id == active[0]:
                return focus.id
            focus = focus.query_tree().parent
        return 0

    def client(self, hwnd):
        from Xlib import X
        win = self.window(hwnd)
        cls = {str(s).lower() for s in win.get_wm_class() or ()}
        if not cls.intersection({"sober", "org.vinegarhq.sober", "roblox", "robloxplayerbeta", "robloxplayerbeta.exe"}):
            return None
        types = self.property(win, "_NET_WM_WINDOW_TYPE")
        if types and self.atom("_NET_WM_WINDOW_TYPE_NORMAL") not in types:
            return None
        if win.get_wm_transient_for():
            return None
        pid = self.owner(hwnd)
        started = game_process(pid) if pid else None
        if not started:
            return None
        g = win.get_geometry()
        pos = self.root.translate_coords(win, 0, 0)
        rect = (pos.x, pos.y, g.width, g.height)
        if g.width < 160 or g.height < 90:
            return None
        return Client(int(hwnd), pid, started, rect, win.get_attributes().map_state == X.IsViewable)

    def games(self):
        from Xlib import error
        matches = []
        for handle in self.property(self.root, "_NET_CLIENT_LIST"):
            try:
                client = self.client(handle)
                if client:
                    matches.append(client)
            except error.XError:
                continue  # Window closed while reading its properties.
        return matches

    def one(self):
        matches = self.games()
        if len(matches) != 1:
            raise NotReady("Open one game window." if not matches else "More than one game window is open.")
        return matches[0]

    def guard(self, expected=None, point=None):
        active = self.focused()
        if expected is not None and active != expected.handle:
            raise NotReady("The game lost focus.")
        current = self.client(active) if active else None
        if not current or not current.visible or (expected is not None and current != expected):
            raise NotReady("The game lost focus or its window changed.")
        if (_bound_client is not None and current.identity != _bound_client) or current != self.one():
            raise NotReady("The active game window changed.")
        if point is not None:
            if not current.contains(point) or self.window_at(point) != current.handle:
                raise NotReady("The calibrated point is covered or outside the game.")
        return current

    def window_at(self, point):
        x, y = map(int, point)
        handles = set(self.property(self.root, "_NET_CLIENT_LIST"))
        node = self.root
        for _ in range(10):
            child = node.translate_coords(self.root, x, y).child
            if not child:
                return 0
            if child.id in handles:
                return child.id
            node = child
        return 0

    def send(self, hwnd, kind, *data):
        from Xlib import X, protocol
        event = protocol.event.ClientMessage(window=self.window(hwnd), client_type=self.atom(kind),
                                            data=(32, list(data) + [0] * (5 - len(data))))
        self.root.send_event(event, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
        self.d.flush()

    def activate(self, hwnd, attempts=5, interval=0.1):
        target = self.one()
        if target.handle != hwnd or (_bound_client is not None and target.identity != _bound_client):
            return False
        for i in range(max(1, attempts)):
            if self.focused() == hwnd and self.one().identity == target.identity:
                return True
            if not i:
                self.send(hwnd, "_NET_ACTIVE_WINDOW", 2, 0)
            time.sleep(interval)
        return self.focused() == hwnd and self.one().identity == target.identity

    def mode(self, hwnd):
        states = self.property(self.window(hwnd), "_NET_WM_STATE")
        if self.atom("_NET_WM_STATE_FULLSCREEN") in states:
            return "fullscreen"
        if all(self.atom("_NET_WM_STATE_MAXIMIZED_" + dim) in states for dim in ("VERT", "HORZ")):
            return "windowed"
        return "normal"

    def set_mode(self, hwnd, mode):
        if self.guard().handle != hwnd:
            raise NotReady("The game lost focus.")
        self.send(hwnd, "_NET_WM_STATE", int(mode == "fullscreen"),
                  self.atom("_NET_WM_STATE_FULLSCREEN"), 0, 2)
        if mode == "windowed":
            self.send(hwnd, "_NET_WM_STATE", 1, self.atom("_NET_WM_STATE_MAXIMIZED_VERT"),
                      self.atom("_NET_WM_STATE_MAXIMIZED_HORZ"), 2)

    def close_game(self, expected):
        if expected != self.one():
            raise NotReady("The game window changed. No close request sent.")
        self.send(expected.handle, "_NET_CLOSE_WINDOW", 0, 2)

    def capture(self, region=None, hwnd=None):
        from Xlib import X
        current = self.guard()
        if hwnd is not None and hwnd != current.handle:
            raise NotReady("The requested game no longer has focus.")
        x, y, w, h = map(int, region if region is not None else current.rect)
        if w <= 0 or h <= 0 or not current.contains((x, y)) or not current.contains((x+w-1, y+h-1)):
            raise NotReady("The capture region is outside the game.")
        # Read the client drawable, not the root: popups from other apps must not enter Discord.
        channel = self.window(current.handle)
        pixels = channel.get_image(x-current.rect[0], y-current.rect[1], w, h, X.ZPixmap, 0xffffffff)
        self.guard(current)
        if not pixels or pixels.depth not in (24, 32) or len(pixels.data) != w*h*4:
            raise NotReady("The game did not return a 24/32-bit frame.")
        return Image.frombytes("RGB", (w, h), pixels.data, "raw", "BGRX")

    def idle_seconds(self):
        return self.root.screensaver_query_info().idle / 1000.0


_local = threading.local()


def display():
    if not hasattr(_local, "connection"):
        _local.connection = Display()
    return _local.connection


def problem():
    try:
        display()
    except Exception as error:
        return str(error)
    return ""
