"""Keyboard input for a focused Roblox text field."""
import time

import sys
if sys.platform == "linux":
    from ports.linux.inputs import win32api, win32gui
else:
    import win32api
    import win32gui


def select_field_text(send, ready):
    """Send Ctrl+A only while the original client owns focus and Ctrl is down."""
    hwnd = win32gui.GetForegroundWindow()

    def focused():
        return bool(hwnd and ready() and win32gui.GetForegroundWindow() == hwnd)

    def pressed(vk):
        return bool(win32api.GetAsyncKeyState(vk) & 0x8000)

    if not focused():
        return False
    # A click can reach the game a frame before its text box takes focus.
    time.sleep(0.15)
    modifiers = (0x10, 0x11, 0x12, 0x5B, 0x5C)
    if not focused() or any(pressed(vk) for vk in (*modifiers, 0x41)):
        return False

    try:
        send("{CTRLDOWN}")
        time.sleep(0.10)
        if not focused() or not pressed(0x11):
            return False
        try:
            send("{a down}")
            time.sleep(0.08)
        finally:
            send("{a up}")
        time.sleep(0.05)
    finally:
        send("{CTRLUP}")

    time.sleep(0.05)
    return focused() and not any(pressed(vk) for vk in modifiers)
