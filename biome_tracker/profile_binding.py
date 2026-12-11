"""Read-only live binding check. Deliberately has no input, launch or focus operation."""

from __future__ import annotations

from collections import Counter
import math
import os


def binding_status(uid, windows, evidence, *, owner, born, visible, minimized, foreground):
    handles = Counter(w.get("hwnd") for w in windows)
    pids = Counter(w.get("pid") for w in windows)
    seen = []
    uncertain = False
    for w in windows:
        pid, hwnd = w.get("pid"), w.get("hwnd")
        proof = evidence.get(pid)
        if proof is None or proof[0] != uid:
            continue
        if type(pid) is not int or type(hwnd) is not int or min(pid, hwnd) < 1:
            uncertain = True
            continue
        try:
            if not math.isfinite(proof[1]) or proof[1] <= 0 or born(pid) != proof[1]:
                continue  # process exited / PID is now someone else's
            if handles[hwnd] != 1 or pids[pid] != 1 or owner(hwnd) != pid:
                uncertain = True
                continue
            if not visible(hwnd):
                continue
            is_minimized, focused = bool(minimized(hwnd)), foreground() == hwnd
            if owner(hwnd) != pid or born(pid) != proof[1]:
                uncertain = True
                continue
            seen.append("minimized" if is_minimized else ("foreground" if focused else "background"))
        except (OSError, ValueError, RuntimeError):
            uncertain = True
    if uncertain or len(seen) > 1:
        return "ambiguous"
    return seen[0] if seen else "unconfirmed"


def live_binding_status(user_id):
    from . import instance_launcher
    uid = str(user_id)
    accounts = instance_launcher._public_accounts()
    if len([a for a in accounts if str(a.get("userid")) == uid]) != 1:
        return "unlinked"
    if os.name != "nt":
        return "unavailable"
    import win32gui, win32process, psutil
    from .multi_instance import _windows
    # The snapshot contains IDs and start times only, not log paths or sessions.
    evidence = instance_launcher.profile_binding_evidence()

    def birth(pid):
        try:
            return psutil.Process(pid).create_time()
        except psutil.Error as exc:
            raise OSError("Player unavailable") from exc

    def owner(hwnd):
        if not win32gui.IsWindow(hwnd):
            return 0
        return win32process.GetWindowThreadProcessId(hwnd)[1]

    return binding_status(uid, _windows(), evidence, owner=owner, born=birth,
                          visible=win32gui.IsWindowVisible, minimized=win32gui.IsIconic,
                          foreground=win32gui.GetForegroundWindow)
