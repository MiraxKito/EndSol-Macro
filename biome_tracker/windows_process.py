"""Reject foreign Windows processes before controlling a client."""

import ctypes
import os
import sys
from ctypes import wintypes


def scopes_windows_sessions():
    return sys.platform == "win32"


def process_session(pid=None):
    if not scopes_windows_sessions():
        return None
    target = os.getpid() if pid is None else pid
    if type(target) is not int or not 1 <= target <= 0xFFFFFFFF:
        return None
    result = wintypes.DWORD()
    try:
        query = ctypes.WinDLL("kernel32", use_last_error=True).ProcessIdToSessionId
        query.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
        query.restype = wintypes.BOOL
        return result.value if query(target, ctypes.byref(result)) else None
    except (AttributeError, OSError):
        return None


def in_runtime_session(pid):
    if not scopes_windows_sessions():
        return True
    if type(pid) is not int or pid <= 0:
        return False
    current = process_session()
    return bool(current and process_session(pid) == current)
