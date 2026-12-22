"""Keyboard input for a focused Roblox text field."""
import time

import sys
if sys.platform == "linux":
    from ports.linux.inputs import win32api, win32gui
else:
    import win32api
    import win32gui


def replace_field_text(send, type_text, text, ready, *, before_clear=None, before_type=None, on_abort=None):
    """Replace a focused single-line Roblox field without typing a select-all key."""
    hwnd = win32gui.GetForegroundWindow()

    def focused():
        return bool(hwnd and ready() and win32gui.GetForegroundWindow() == hwnd)

    def abort(reason):
        if on_abort:
            on_abort(reason)
        return False

    def pressed(*keys):
        return any(win32api.GetAsyncKeyState(key) & 0x8000 for key in keys)

    other_modifiers = (0x11, 0x12, 0x5B, 0x5C)
    modifiers = (0x10, *other_modifiers, 0x41)
    if not focused():
        return abort("field lost focus or action cancelled")

    # A printable key in the selection chord can leak into Roblox's search box.
    time.sleep(0.15)
    if not focused():
        return abort("field lost focus or action cancelled")
    if pressed(*modifiers):
        return abort("keyboard modifier or A still down")
    send("{END}")
    time.sleep(0.05)
    if not focused():
        return abort("field lost focus or action cancelled")
    if pressed(*modifiers):
        return abort("keyboard modifier or A still down")

    try:
        # AutoIt uses dedicated modifier tokens, not the ordinary key-down syntax.
        send("{SHIFTDOWN}")
        time.sleep(0.08)
        if not focused():
            return abort("field lost focus during selection")
        if not pressed(0x10) or pressed(*other_modifiers, 0x41):
            return abort("Shift selection was not confirmed")
        send("{HOME}")
        time.sleep(0.05)
    finally:
        send("{SHIFTUP}")

    time.sleep(0.05)
    if not focused() or (before_clear is not None and not before_clear()):
        return abort("field lost focus or action cancelled")
    if not focused():
        return abort("field lost focus or action cancelled")
    if pressed(*modifiers):
        return abort("keyboard modifier or A still down")
    send("{BACKSPACE}")
    time.sleep(0.05)
    if not focused() or (before_type is not None and not before_type()):
        return abort("field lost focus or action cancelled")
    if not focused():
        return abort("field lost focus or action cancelled")
    if pressed(*modifiers):
        return abort("keyboard modifier or A still down")
    if text and type_text(text) is False:
        return abort("text input interrupted")
    return focused() or abort("field lost focus after typing")
