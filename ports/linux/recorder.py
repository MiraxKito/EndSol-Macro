"""Foreground route recording and the two desktop shortcuts."""
import os
import threading
import time
from types import SimpleNamespace

from .inputs import autoit, is_down, key_name, keycode, mouse
from .x11 import display

# Record movement, not the contents of chat or text fields.
ROUTE_KEYS = ("w", "a", "s", "d", "q", "z", "e", "f", "r", "space", "shift",
              "up", "down", "left", "right", "esc", "enter", "tab")
BUTTONS = ((256, "left"), (512, "middle"), (1024, "right"))


class Recorder:
    def __init__(self):
        self.lock = threading.Lock()
        self.listeners = {}
        self.thread = None

    def watch(self, kind, callback):
        target = display().one()
        with self.lock:
            self.listeners[kind] = callback
            if not self.thread or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._sample, args=(target,), daemon=True,
                                               name="RouteRecorder")
                self.thread.start()

    def unregister(self, kind, callback):
        with self.lock:
            if self.listeners.get(kind) == callback:
                self.listeners.pop(kind, None)

    def _sample(self, target):
        previous = set()
        mask = 0
        pos = None
        codes = {keycode(key_name(k)): k for k in ROUTE_KEYS}
        while True:
            with self.lock:
                if not self.listeners:
                    self.thread = None
                    return
                listeners = self.listeners.copy()
            keys = set()
            buttons = 0
            point = None
            try:
                screen = display()
                if screen.focused() == target.handle and screen.client(target.handle) == target:
                    raw = screen.d.query_keymap()
                    pointer = screen.root.query_pointer()
                    if screen.focused() == target.handle:
                        keys = {code for code in codes if is_down(raw, code)}
                        point = (pointer.root_x, pointer.root_y)
                        if target.contains(point):
                            buttons = pointer.mask
                        else:
                            point = None
            except Exception:
                pass
            now = time.time()
            for code in sorted(previous ^ keys):
                down = code in keys
                if down and codes[code] == "esc" and "escape" in listeners:
                    listeners["escape"]()
                if "key" in listeners:
                    listeners["key"](SimpleNamespace(time=now, name=codes[code], scan_code=code,
                                                     event_type="down" if down else "up"))
            send = listeners.get("pointer")
            if send:
                if point and point != pos:
                    send(mouse.MoveEvent(time=now, x=point[0], y=point[1]))
                for bit, name in BUTTONS:
                    if (mask ^ buttons) & bit:
                        send(mouse.ButtonEvent(time=now, button=name,
                                               event_type="down" if buttons & bit else "up"))
                for bit, delta in ((2048, 1), (4096, -1)):
                    if buttons & bit and not mask & bit:
                        send(mouse.WheelEvent(time=now, delta=delta))
            previous, mask, pos = keys, buttons, point
            time.sleep(0.01)


recorder = Recorder()


def shortcuts(api, stop):
    def handle(enabled):
        if not enabled:
            autoit.release_all()
        result = api.set_biome_detection(enabled)
        if not isinstance(result, dict) or result.get("success", True):
            api._emit_shortcut("START" if enabled else "STOP")

    previous = set()
    codes = {keycode("F1"): True, keycode("F2"): False}
    try:
        while not stop.wait(0.05):
            autoit.verify_holds()
            keys = display().d.query_keymap()
            current = {enabled for code, enabled in codes.items() if is_down(keys, code)}
            pressed = current - previous
            if pressed:
                enabled = False not in current
                # The panel waits for pending edits to finish before starting.
                try:
                    active = display().focused()
                    in_panel = bool(active and display().owner(active) == os.getpid())
                except Exception:
                    in_panel = enabled
                if not in_panel and (not enabled or api.get_macro_status() == "STOPPED"):
                    threading.Thread(target=handle, args=(enabled,), daemon=True).start()
            previous = current
    finally:
        autoit.release_all()
