"""Small adapters for the key and mouse calls used by the desktop tracker."""
import re
import threading
import time
from types import SimpleNamespace

from .x11 import NotReady, display

ALIASES = {
    "ctrl": "Control_L", "left ctrl": "Control_L", "right ctrl": "Control_R",
    "shift": "Shift_L", "left shift": "Shift_L", "right shift": "Shift_R",
    "alt": "Alt_L", "left alt": "Alt_L", "right alt": "Alt_R",
    "return": "Return", "enter": "Return", "esc": "Escape", "escape": "Escape",
    "backspace": "BackSpace", "del": "Delete", "delete": "Delete",
    "home": "Home", "end": "End",
    "space": "space", "tab": "Tab", "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    **{f"f{i}": f"F{i}" for i in range(1, 13)},
}
BUTTONS = {"left": 1, "middle": 2, "right": 3}
VK = {0x10: ("Shift_L", "Shift_R"), 0x11: ("Control_L", "Control_R"), 0x12: ("Alt_L", "Alt_R"),
      0x5B: ("Super_L",), 0x5C: ("Super_R",), 0x41: ("a",)}
TOKEN = re.compile(r"\{([a-z0-9_]+)(?: (up|down))?\}", re.I)


def key_name(key):
    key = str(key).lower().removeprefix("key.")
    if len(key) == 1 and key.isascii() and key.isprintable():
        return key
    if key not in ALIASES:
        raise ValueError(f"Unknown action key: {key}")
    return ALIASES[key]


def keycode(name):
    from Xlib import XK
    symbol = ord(name) if len(name) == 1 else XK.string_to_keysym(name)
    code = display().d.keysym_to_keycode(symbol) if symbol else 0
    if not code:
        raise NotReady(f"Your input layout has no {name} key.")
    return code


def is_down(keys, code):
    return bool(keys[code >> 3] & (1 << (code & 7)))


def _pointer():
    p = display().root.query_pointer()
    return int(p.root_x), int(p.root_y)


class Windows:
    @staticmethod
    def GetForegroundWindow():
        try:
            return display().focused()
        except Exception:
            return 0

    @staticmethod
    def game_windows():
        try:
            return [dict(hwnd=g.handle, pid=g.pid, title="Sober", rect=g.rect) for g in display().games()]
        except Exception:
            return []

    @staticmethod
    def client_rect(hwnd=None):
        try:
            current = display().one()
            if current.visible and (hwnd is None or hwnd == current.handle):
                return current.rect
        except Exception:
            pass
        return None

    @staticmethod
    def capture_client(hwnd):
        try:
            return display().capture(hwnd=hwnd)
        except Exception:
            return None

    @staticmethod
    def GetAsyncKeyState(vk):
        pressed = display().d.query_keymap()
        return 0x8000 if any(is_down(pressed, keycode(name)) for name in VK[vk]) else 0

    @staticmethod
    def IsWindow(hwnd):
        return bool(hwnd and any(g["hwnd"] == hwnd for g in Windows.game_windows()))

    @staticmethod
    def WindowFromPoint(point):
        return display().window_at(point)

    @staticmethod
    def GetSystemMetrics(axis):
        return GuiInput.size()[axis]

    @staticmethod
    def GetWindowThreadProcessId(hwnd):
        return (0, display().owner(hwnd))

    GetCursorPos = staticmethod(_pointer)


class Controls:
    def __init__(self):
        self.lock = threading.RLock()
        self.held = {}
        self.enabled = True

    def _emit(self, kind, code=0, **kwargs):
        server = display().d
        server.xtest_fake_input(kind, code, **kwargs)
        server.sync()

    def _down(self, button, code, expected=None, point=None):
        from Xlib import X
        with self.lock:
            if not self.enabled:
                raise NotReady("Input has stopped.")
            if expected is None and self.held:
                expected = next(iter(self.held.values()))
            current = display().guard(expected, point=point)
            if (button, code) in self.held:
                return
            mask = display().root.query_pointer().mask
            if (mask & (8 | 64) or
                    (mask & 4 and (False, keycode("Control_L")) not in self.held and
                     (False, keycode("Control_R")) not in self.held) or
                    (mask & 1 and (False, keycode("Shift_L")) not in self.held and
                     (False, keycode("Shift_R")) not in self.held)):
                raise NotReady("Release Shift, Ctrl, Alt and Super before continuing.")
            if not button and is_down(display().d.query_keymap(), code):
                raise NotReady("Release the keyboard before continuing.")
            self.held[button, code] = current
            try:
                self._emit(X.ButtonPress if button else X.KeyPress, code)
            except Exception:
                self.release_all()
                raise

    def _up(self, button, code):
        from Xlib import X
        with self.lock:
            if (button, code) in self.held:
                self._emit(X.ButtonRelease if button else X.KeyRelease, code)
                del self.held[button, code]

    def release_all(self):
        with self.lock:
            for button, code in tuple(self.held):
                try:
                    self._up(button, code)
                except Exception:
                    self.held.pop((button, code), None)

    def verify_holds(self):
        with self.lock:
            if self.held:
                try:
                    display().guard(next(iter(self.held.values())))
                except Exception:
                    self.release_all()

    def key_down(self, key):
        self._down(False, keycode(key_name(key)))

    def key_up(self, key):
        self._up(False, keycode(key_name(key)))

    def tap(self, key, hold=0.075):
        self.key_down(key)
        try:
            time.sleep(hold)
        finally:
            self.key_up(key)

    def hotkey(self, *keys):
        names = [key_name(k) for k in keys]
        if (len(names) > 4 or any(n in ("Alt_L", "Alt_R", "Tab", "Delete") for n in names)
                or any(n.startswith("F") for n in names) and any(n.startswith("Control") for n in names)):
            raise ValueError("This shortcut is reserved by the desktop.")
        codes = [keycode(n) for n in names]
        active = []
        try:
            for code in codes:
                self._down(False, code)
                active.append(code)
                time.sleep(0.04)
        finally:
            for code in reversed(active):
                self._up(False, code)

    @staticmethod
    def layout_status():
        try:
            screen = display()
            group = (screen.root.query_pointer().mask >> 13) & 3
            latin = all(screen.d.keycode_to_keysym(keycode(k), 2*group) == ord(k) for k in "wasde")
            return dict(ok=latin, already_english=latin, english_available=latin,
                        error=None if latin else "Select a Latin keyboard layout first.")
        except Exception as error:
            return dict(ok=False, already_english=False, english_available=False, error=str(error))

    def type_text(self, text):
        screen = display()
        target = screen.guard()
        modifiers = screen.root.query_pointer().mask
        if modifiers & (1 | 4 | 8 | 64):
            raise NotReady("Release Shift, Ctrl, Alt and Super before text input.")
        group = (modifiers >> 13) & 3
        caps = bool(modifiers & 2)
        sequence = []
        for char in text:
            if not char.isascii() or not char.isprintable():
                raise NotReady("Use a printable English game label.")
            code = keycode(char)
            choices = [screen.d.keycode_to_keysym(code, group * 2 + i) for i in (0, 1)]
            if ord(char) not in choices:
                raise NotReady("Select an English keyboard layout for item names.")
            sequence.append((code, bool(choices.index(ord(char))) ^ (caps and char.isalpha())))
        shift = keycode("Shift_L")
        for code, shifted in sequence:
            if shifted:
                self._down(False, shift, target)
            try:
                self._down(False, code, target)
                try:
                    time.sleep(0.025)
                finally:
                    self._up(False, code)
            finally:
                if shifted:
                    self._up(False, shift)
            time.sleep(0.012)

    def send(self, value, raw=0):
        text = str(value)
        if raw:
            return self.type_text(text)
        modifier = re.fullmatch(r"\{(CTRL|SHIFT)(DOWN|UP)\}", text, re.I)
        if modifier:
            key, direction = modifier.groups()
            return (self.key_down if direction.upper() == "DOWN" else self.key_up)(key.lower())
        match = TOKEN.fullmatch(text)
        if not match:
            return self.tap(text) if len(text) == 1 else self.type_text(text)
        action = {"up": self.key_up, "down": self.key_down, "": self.tap}
        return action[(match[2] or "").lower()](match[1])

    mouse_get_pos = staticmethod(_pointer)

    def mouse_move(self, x, y, speed=3):
        from Xlib import X
        end = int(x), int(y)
        target = display().guard(point=end)
        sx, sy = _pointer()
        if (sx, sy) == end:
            return target
        count = min(16, 1 + 3 * max(0, int(speed)))
        for i in range(1, count+1):
            with self.lock:
                if not self.enabled:
                    raise NotReady("Input has stopped.")
                display().guard(target)
                u = i/count
                u = u*u*(3-2*u)
                self._emit(X.MotionNotify, x=round(sx + (end[0]-sx)*u), y=round(sy + (end[1]-sy)*u))
            if i < count:
                time.sleep(0.006)
        return target

    def mouse_down(self, button="left"):
        self._down(True, BUTTONS[button], point=_pointer())

    def mouse_up(self, button="left"):
        self._up(True, BUTTONS[button])

    def mouse_click(self, button, x, y, clicks=1, speed=3):
        end = int(x), int(y)
        target = self.mouse_move(*end, speed=speed)
        for _ in range(max(1, min(10, int(clicks)))):
            if _pointer() != end:
                raise NotReady("The pointer moved before the click.")
            self._down(True, BUTTONS[button], target, point=end)
            try:
                time.sleep(0.05)
            finally:
                self.mouse_up(button)
            time.sleep(0.025)

    def mouse_wheel(self, direction, clicks):
        code = 4 if direction == "up" else 5
        target = display().guard()
        for _ in range(min(120, abs(int(clicks)))):
            self._down(True, code, target, point=_pointer())
            self._up(True, code)


autoit = Controls()


class GuiInput:
    press = autoit.tap
    keyDown = autoit.key_down
    keyUp = autoit.key_up
    hotkey = autoit.hotkey

    @staticmethod
    def size():
        screen = display().d.screen()
        return screen.width_in_pixels, screen.height_in_pixels

    @staticmethod
    def screenshot(region=None):
        return display().capture(region=region)


class Keyboard:
    press = autoit.key_down
    release = autoit.key_up
    press_and_release = autoit.tap
    layout_status = staticmethod(autoit.layout_status)

    @staticmethod
    def hook(callback):
        from .recorder import recorder
        recorder.watch("key", callback)

    @staticmethod
    def unhook(callback):
        from .recorder import recorder
        recorder.unregister("key", callback)

    @staticmethod
    def add_hotkey(key, callback):
        from .recorder import recorder
        if key != "esc":
            raise ValueError("Only Escape is used to cancel playback.")
        recorder.watch("escape", callback)

    @staticmethod
    def remove_hotkey(callback):
        from .recorder import recorder
        recorder.unregister("escape", callback)


class Mouse:
    class MoveEvent(SimpleNamespace):
        pass

    class ButtonEvent(SimpleNamespace):
        pass

    class WheelEvent(SimpleNamespace):
        pass

    @staticmethod
    def wheel(delta):
        return autoit.mouse_wheel("up" if delta > 0 else "down", abs(delta))

    @staticmethod
    def hook(callback):
        from .recorder import recorder
        recorder.watch("pointer", callback)

    @staticmethod
    def unhook(callback):
        from .recorder import recorder
        recorder.unregister("pointer", callback)


pyautogui = GuiInput()
keyboard = Keyboard()
mouse = Mouse()
win32gui = win32api = win32process = Windows()
# Window management is done by LinuxTracker, not Windows compatibility calls.
win32con = gw = None
