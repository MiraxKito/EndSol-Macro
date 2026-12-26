"""Scheduled relaunch for an active macro cycle. No Roblox processes are touched."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

COUNTERS = ("fish_caught_count", "fish_caught_since_merchant", "fish_caught_since_merchant_ocr",
            "fish_caught_since_br_sc")


def hours(config):
    if config.get("scheduled_app_restart_enabled") is not True:
        return None
    h = config.get("scheduled_app_restart_hours", 6)
    return h if type(h) is int and 1 <= h <= 168 else None


class RestartTimer:
    def __init__(self, clock=time.monotonic):
        self.clock, self.key, self.deadline = clock, None, 0

    def due(self, run, config):
        h = hours(config)
        key = (run, h) if run and h else None
        if key != self.key:
            self.key = key
            self.deadline = self.clock() + h * 3600 if key else 0
        return bool(key and self.clock() >= self.deadline)

    def backoff(self):
        self.deadline = self.clock() + 300


def _counter_copy(state):
    return {k: state[k] for k in COUNTERS if type(state.get(k)) is int and 0 <= state[k] <= 2**53}


def save_handoff(directory, state):
    token = uuid.uuid4().hex
    path = Path(directory) / (".restart-" + token)
    with path.open("x", encoding="utf-8") as f:
        json.dump({"at": time.time(), "counts": _counter_copy(state)}, f)
    return token


def take_handoff(directory, token):
    if not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{32}", token):
        return None
    path = Path(directory) / (".restart-" + token)
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 2048:
            return None
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
        path.unlink()
        if 0 <= time.time()-data["at"] <= 120 and isinstance(data["counts"], dict):
            return _counter_copy(data["counts"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def spawn(token, entry):
    flags = ["--endsol-old-pid", str(os.getpid()), "--endsol-scheduled-relaunch", token]
    env = os.environ.copy()
    cwd = str(Path(entry).parent)
    if sys.platform == "win32":
        cmd = [sys.executable]
        if getattr(sys, "frozen", False):
            env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        else:
            cmd.append(str(entry))
        options = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS}
    elif sys.platform == "linux":
        image = env.get("APPIMAGE")
        cmd = [image] if image and Path(image).is_absolute() and Path(image).is_file() else [
            sys.executable, "-B", "-m", "ports.linux.desktop"]
        if image and cmd[0] == image:
            cwd = str(Path(image).parent)
        options = {"start_new_session": True}
    else:
        raise OSError("Unsupported desktop.")
    subprocess.Popen([*cmd, *flags], cwd=cwd, env=env, close_fds=True, **options)
