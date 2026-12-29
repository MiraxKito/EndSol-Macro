from __future__ import annotations

# Keep above every biome_tracker import — base_support reads
# ENDSOL_MACRO_VERSION at import time (Discord webhook footers).
current_version = "v1.2.2"
import os as _os
_os.environ["ENDSOL_MACRO_VERSION"] = current_version
# The release this build belongs to. A fix release keeps the macro version
# but gets its own tag (e.g. "v1.1.3-fix" while the version stays "v1.1.3"),
# so the build has to know the tag to recognise that the newest release is
# the one it already is.
current_release_tag = "v1.2.2"
_os.environ["ENDSOL_RELEASE_TAG"] = current_release_tag

import sys

# Fields the Sol's Book aura LIST needs. The long wiki text (description,
# appearance, ability, lore) and the media gallery are delivered per entry
# by get_aura_detail — sending them with the list made the book page
# download and parse more than a megabyte of JSON on every visit.
AURA_LIST_FIELDS = frozenset({
    "name", "rarity", "rarity_name", "native_rarity", "color", "category",
    "flags", "limited", "luck_exempt", "is_exclusive", "obtainment_type",
    "exclusive_biomes", "obtainment", "availability", "display_name", "event_rolls",
    "rarity_is_potion", "exclusive_biome", "native_biome", "spawn_chance",
    "duration", "image_collection_url", "image_ingame_url", "video_url",
    "video_file", "video_kind", "music_url", "music_file", "fandom_page",
    "_fandom_title", "_metadata_source", "_metadata_quality",
})

import traceback
from copy import deepcopy
import json
import threading
from typing import Optional, Any
import ctypes
if sys.platform == "linux":
    if __name__ == "__main__":
        from ports.linux.desktop import main as start_linux
        raise SystemExit(start_linux())
    from ports.linux.inputs import win32gui, win32con, win32api, keyboard, pyautogui
else:
    import win32gui, win32con, win32api
    import keyboard
import webbrowser
import webview
import os
import re
import time
import psutil
import requests
from datetime import datetime, timezone
import logging
import shutil
import urllib.request
import urllib.parse
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import socket
import tempfile
import secrets
from pathlib import Path
from biome_tracker.config import APPDATA_BASE, normalize_webhook_join_restrictions, parse_webhook_urls
from biome_tracker.calibration_detection import button_probe_region, clip_probe_region, fish_probe_region
from biome_tracker.coordinates import (get_client_rect_screen, record_calibration,
                                       enable_dpi_awareness, preset_reference_rect,
                                       screenshot_region, valid_client_point, valid_client_region)
from biome_tracker import multi_instance
from biome_tracker.diagnostics import read_journal, read_session_tail, redact_log, support_preview, write_support_archive
from biome_tracker.jake_catalog import JAKE_CALIBRATIONS, JAKE_RECIPES, JAKE_WINDOWED_CALIBRATIONS

enable_dpi_awareness()

ORIGINAL_ABS_FILE = os.path.abspath(__file__)
def _gpu_acceleration_enabled() -> bool:
    """True if the WebView may use GPU compositing (config `webview_gpu_acceleration`).

    --disable-gpu (software rendering) is the old default for odd GPU
    drivers, but software-compositing a big DOM (Sol's Book lists, media)
    is a huge FPS cost — so GPU is opt-in now. Raw config read: this
    runs before the tracker exists, before the first window is created.
    """
    try:
        from biome_tracker.config import APPDATA_CONFIG, DEV_CONFIG
        for _path in (APPDATA_CONFIG, DEV_CONFIG):
            try:
                with open(_path, "r", encoding="utf-8") as _f:
                    _data = json.load(_f)
                if isinstance(_data, dict) and "webview_gpu_acceleration" in _data:
                    return bool(_data.get("webview_gpu_acceleration"))
            except Exception:
                continue
    except Exception:
        pass
    return False


def _wait_for_previous_instance(pid):
    for _ in range(90):
        try:
            psutil.Process(pid).wait(timeout=0.5)
            return
        except psutil.TimeoutExpired:
            continue
        except psutil.NoSuchProcess:
            return
        except psutil.Error:
            time.sleep(0.5)


if __name__ == "__main__" and sys.platform == "win32":
    _kernel = ctypes.windll.kernel32
    _kernel.CreateMutexW.restype = ctypes.c_void_p
    _mutex_name = "EndSolMacroSingleInstance"
    _mutex = _kernel.CreateMutexW(None, True, _mutex_name)
    if not _mutex:
        ctypes.windll.user32.MessageBoxW(0, "Could not check the EndSol instance lock. Close EndSol and try again.", "EndSol Macro", 0x30)
        raise SystemExit(1)
    if _kernel.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        try:
            _old_pid_arg = int(sys.argv[sys.argv.index("--endsol-old-pid") + 1])
        except (ValueError, IndexError):
            _old_pid_arg = 0

        _busy = True
        if _old_pid_arg > 0 and _old_pid_arg != os.getpid():
            _kernel.CloseHandle(ctypes.c_void_p(_mutex))
            _wait_for_previous_instance(_old_pid_arg)
            _mutex = _kernel.CreateMutexW(None, True, _mutex_name)
            _busy = not _mutex or _kernel.GetLastError() == 183
        if _busy:
            ctypes.windll.user32.MessageBoxW(0, "EndSol Macro is already running!\\n\\nPlease close the existing instance before opening a new one.", "EndSol Macro", 0x30)
            sys.exit(0)

if __name__ == "__main__" and sys.platform == "win32":
    try:
        from biome_tracker.local_reset import apply_pending_reset
        apply_pending_reset(APPDATA_BASE)
    except (OSError, ValueError) as error:
        ctypes.windll.user32.MessageBoxW(0, f"Could not reset EndSol local data: {error}", "EndSol Macro", 0x30)
        raise SystemExit(1)

_webview_args = os.environ.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "")
if __name__ == "__main__" and sys.platform == "win32" and not _gpu_acceleration_enabled() and "--disable-gpu" not in _webview_args.split():
    _webview_args = f"{_webview_args} --disable-gpu".strip()
    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = _webview_args
_webview_gpu_allowed = "--disable-gpu" not in _webview_args.split()

# paths crafting_files_do_not_open and macoroni logs go into appdata/local instead of next to the EXE (maybe)
APPDATA_BASE.mkdir(parents=True, exist_ok=True)
LOGS_DIR = APPDATA_BASE / "logs"
LOGS_DIR.mkdir(parents=True, exist_ok=True)
if __name__ == "__main__":
    os.chdir(APPDATA_BASE)

try:
    import numpy
    if sys.platform != 'linux':
        import pyautogui
except Exception as e:
    err_text = str(e)
    if "numpy" in err_text.lower() or "c-extension" in err_text.lower() or "dll" in err_text.lower():
        msg = (
            "EndSol Macro failed to load required components.\n\n"
            "This is because your computer is missing the standard 'Visual C++ Redistributable (x64)' (i think so).\n\n"
            "Please download and install it from Microsoft's official website and try open the macro again!\n\n"
            f"Error details: {err_text}"
        )
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, msg, "Missing Windows Component", 0x10 | 0x0)
        except Exception:
            pass
        sys.exit(1)
    else:
        raise


# The macro version is defined once, at the very top of this file, so a
# release only needs one edit. (current_version / ENDSOL_MACRO_VERSION are
# set before any biome_tracker import — do not move them back down)
from biome_tracker.config import GITHUB_RELEASES_API, GITHUB_RAW_BASE
UPDATE_LATEST_RELEASE_API_URL = GITHUB_RELEASES_API
DEVELOPER_NOTICE_FILE = "developer-notice-christmas-2026.dismissed"
os.environ["ENDSOL_UPDATE_API_URL"] = UPDATE_LATEST_RELEASE_API_URL
if __name__ == "__main__" and sys.platform == "win32":
    os.environ["WEBKIT_DISABLE_COMPOSITING_MODE"] = "1"

    _wv2_user_data_base = str(APPDATA_BASE / "WebView2UserData")
    try:
        _profile_root = Path(_wv2_user_data_base)
        if _profile_root.is_dir() and _profile_root.resolve().parent == APPDATA_BASE.resolve():
            for _profile in _profile_root.iterdir():
                if (re.fullmatch(r"Session_\d+(?:_\d+)?", _profile.name) and not _profile.is_symlink()
                        and _profile.is_dir() and _profile.resolve().parent == _profile_root.resolve()):
                    shutil.rmtree(_profile, ignore_errors=True)
    except Exception:
        pass

    _wv2_user_data = os.path.join(_wv2_user_data_base, f"Session_{int(time.time())}_{os.getpid()}")
    os.makedirs(_wv2_user_data, exist_ok=True)
    os.environ["WEBVIEW2_USER_DATA_FOLDER"] = _wv2_user_data

    try: psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    except Exception: pass

from biome_tracker.config import (
    sync_config,
    load_config,
    save_config,
    normalize_auto_pop_biomes,
)
from biome_tracker.panel_settings import commit_lock as _panel_commit_lock, merge_view_edit
from biome_tracker.core import BiomeTracker
from biome_tracker.defaults import detailed_log_enabled, normalize_panel_effect_quality, normalize_sol_book_cache_mb

def get_base_path(): return sys._MEIPASS if hasattr(sys, '_MEIPASS') else os.path.dirname(ORIGINAL_ABS_FILE)


def validate_calibration_values(values, allow_incomplete: bool = True):
    """Validate a calibration payload {key: [x, y] | [x, y, w, h]}.

    Returns (clean_dict, errors): invalid entries are dropped and reported in
    `errors`; with allow_incomplete=False an empty result is an error too.
    Used by the portable calibration profile save/load/import flows.
    """
    errors, clean = [], {}
    if not isinstance(values, dict):
        return {}, ["Calibration payload is not an object."]
    for key, value in values.items():
        if not isinstance(key, str) or not key:
            errors.append(f"Invalid key: {key!r}")
            continue
        if key == "_calibration_meta" and isinstance(value, dict):
            clean[key] = value
            continue
        if not isinstance(value, (list, tuple)) or len(value) not in (2, 4) or not all(
            isinstance(v, (int, float)) and not isinstance(v, bool) for v in value
        ):
            errors.append(f"{key}: expected [x, y] or [x, y, w, h] numbers")
            continue
        try:
            coords = [int(v) for v in value]
        except (ValueError, OverflowError):
            errors.append(f"{key}: invalid coordinates")
            continue
        if len(coords) == 2:
            if not (-20000 <= coords[0] <= 20000 and -20000 <= coords[1] <= 20000):
                errors.append(f"{key}: coordinates out of range")
                continue
        else:
            if coords != [0, 0, 0, 0] and (min(coords[0:2]) < -20000 or coords[2] <= 0 or coords[3] <= 0
                                            or coords[0] + coords[2] > 20000 or coords[1] + coords[3] > 20000):
                errors.append(f"{key}: invalid region size")
                continue
        clean[key] = coords
    if not allow_incomplete and not clean:
        errors.append("No valid calibration coordinates found.")
    return clean, errors

def _app_icon_path():
    candidates = [
        os.path.join(get_base_path(), "assets", "endsol-macro.ico"),
        os.path.join(os.path.dirname(ORIGINAL_ABS_FILE), "assets", "endsol-macro.ico"),
    ]
    return next((p for p in candidates if os.path.exists(p)), "")

def _apply_native_window_icon_when_ready(title: str):
    """Apply the same ICO to the native Windows window titlebar/taskbar."""
    if os.name != "nt":
        return
    icon_path = _app_icon_path()
    if not icon_path:
        return
    try:
        import win32con
        import win32gui
        import ctypes
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x00000010
        LR_DEFAULTSIZE = 0x00000040
        WM_SETICON = 0x0080
        ICON_SMALL, ICON_BIG = 0, 1
        hicon = ctypes.windll.user32.LoadImageW(
            0, icon_path, IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE
        )
        if not hicon:
            return
        for _ in range(100):
            hwnd = win32gui.FindWindow(None, title)
            if hwnd:
                win32gui.SendMessage(hwnd, WM_SETICON, ICON_BIG, hicon)
                win32gui.SendMessage(hwnd, WM_SETICON, ICON_SMALL, hicon)
                return
            time.sleep(0.1)
    except Exception as exc:
        print(f"[Icon] Could not apply native window icon: {exc}")

def _get_frontend_dist_dirs() -> list[str]:
    base = Path(get_base_path()).resolve()
    if getattr(sys, "frozen", False):
        candidates = [base / "dist", base / "frontend" / "dist", base / "lib" / "dist"]
    else:
        candidates = [base / "frontend" / "dist"]
    return [str(path) for path in candidates if path.is_dir() and path.resolve().is_relative_to(base)]


_FRONTEND_ENTRY_CACHE = None
_FRONTEND_ENTRY_LOCK = threading.Lock()
_FRONTEND_MISSING_HTML = """<!doctype html>
<html lang="en"><meta charset="utf-8"><title>EndSol Macro</title>
<style>body{background:#121822;color:#e3eaf5;font:16px system-ui;margin:0;padding:52px}
h1{font-size:27px;margin:0 0 15px}p{line-height:1.55;max-width:560px;color:#b9c9df}</style>
<h1>The EndSol panel is missing</h1>
<p>From source, run build_frontend.bat and open EndSol again.
If you installed the EXE, get a fresh copy from the EndSol GitHub release.</p>
</html>"""


def get_frontend_entry():
    global _FRONTEND_ENTRY_CACHE
    if _FRONTEND_ENTRY_CACHE is not None:
        return _FRONTEND_ENTRY_CACHE

    with _FRONTEND_ENTRY_LOCK:
        if _FRONTEND_ENTRY_CACHE is not None:
            return _FRONTEND_ENTRY_CACHE

        for dist_dir in _get_frontend_dist_dirs():
            try:
                directory = Path(dist_dir).resolve()
                index = (directory / "index.html").resolve()
                if not index.is_relative_to(directory) or not index.is_file():
                    continue
                html = index.read_text(encoding="utf-8")
                if not html.strip():
                    continue
                _FRONTEND_ENTRY_CACHE = {"html": html, "url": index.as_uri()}
                return _FRONTEND_ENTRY_CACHE
            except (OSError, UnicodeError) as error:
                print(f"Could not read the bundled panel: {error}")

        # The panel can call native actions. Never fetch an HTML fallback.
        if not getattr(sys, "frozen", False) and os.environ.get("ENDSOL_DEV_FRONTEND") == "1":
            _FRONTEND_ENTRY_CACHE = {"url": "http://127.0.0.1:5173"}
        else:
            _FRONTEND_ENTRY_CACHE = {"html": _FRONTEND_MISSING_HTML, "missing": True}
        return _FRONTEND_ENTRY_CACHE


def _read_cli_value(flag, default=""):
    try:
        if flag not in sys.argv: return default
        idx = sys.argv.index(flag)
        if idx + 1 >= len(sys.argv): return default
        return str(sys.argv[idx + 1]).strip()
    except Exception:
        return default


def _cfg_bool(cfg, key, default=False):
    try:
        if not isinstance(cfg, dict): return bool(default)
        val = cfg.get(key, default)
        if isinstance(val, str):
            val = val.strip().lower()
            return val in ("1", "true", "yes", "on")
        return bool(val)
    except Exception:
        return bool(default)

_LOG_LINE_STAMP_RE = re.compile(r"^\[\d{2}/\d{2}/\d{2} \d{2}:\d{2}:\d{2}\]")
_LOG_ROTATE_LIMIT = 10 * 1024 * 1024
_LOG_ROTATE_CHECK_BYTES = 256 * 1024
_LOG_ROTATE_LOCK = threading.Lock()
_LOG_WRITERS = []


def _rotate_macro_logs():
    """Roll macro_logs.txt to .bak once it passes the size limit.

    Windows refuses to rename a file with an open handle, so every writer is
    closed first and reopens on its next write.
    """
    with _LOG_ROTATE_LOCK:
        path = LOGS_DIR / "macro_logs.txt"
        try:
            if path.stat().st_size <= _LOG_ROTATE_LIMIT:
                return
        except OSError:
            return
        for writer in list(_LOG_WRITERS):
            writer._close_handle()
        backup = path.with_suffix(".txt.bak")
        try:
            if backup.exists():
                backup.unlink()
            path.rename(backup)
        except OSError:
            pass


class LoggerWriter:
    def __init__(self, filename="macro_logs.txt", original_stream=None):
        self.terminal = original_stream
        # All application stdout/stderr logs belong in the per-user logs dir,
        # never beside the source tree or executable.
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        self.filename = str(LOGS_DIR / Path(filename).name)
        self._fh = None
        self._pending = ""
        self._unchecked = 0
        self._in_traceback = False
        self._finished = False
        _LOG_WRITERS.append(self)
        # The handle stays open: reopening the log per printed line was an
        # open/close + AV scan on every line. _rotate_macro_logs closes it.

    def _handle(self):
        if self._finished:
            return None
        fh = self._fh
        try:
            if fh is not None and not fh.closed and _os.path.exists(self.filename):
                return fh
        except Exception:
            fh = None
        if fh is not None:
            try:
                fh.close()
            except Exception:
                pass
        try:
            self._fh = open(self.filename, "a", encoding="utf-8")
        except Exception:
            self._fh = None
        return self._fh

    def _close_handle(self):
        fh = self._fh
        self._fh = None
        if fh is not None:
            try:
                fh.flush()
                fh.close()
            except Exception:
                pass

    def _stamp(self, line):
        """Stamp log entries, keeping traceback frames attached to their header."""
        if not line.strip():
            self._in_traceback = False
            return line
        if _LOG_LINE_STAMP_RE.match(line):
            self._in_traceback = False
            return line
        if self._in_traceback and line[:1].isspace():
            return line
        self._in_traceback = line.startswith("Traceback (most recent call last):")
        return f"[{datetime.now().strftime('%d/%m/%y %H:%M:%S')}] {line}"

    def _write_complete(self, line):
        data = self._stamp(redact_log(line)) + "\n"
        # rotation closes handles from another thread, so the write and its
        # flush share the same lock
        with _LOG_ROTATE_LOCK:
            fh = self._handle()
            if fh is None:
                return
            try:
                fh.write(data)
                self._unchecked += len(data)
            except Exception:
                self._close_handle()
        if self._unchecked >= _LOG_ROTATE_CHECK_BYTES:
            self._unchecked = 0
            _rotate_macro_logs()

    def write(self, message):
        message = redact_log(message)
        if self.terminal is not None:
            try:
                self.terminal.write(message)
                self.terminal.flush()
            except UnicodeEncodeError:
                try:
                    self.terminal.write(message.encode("ascii", "replace").decode("ascii"))
                    self.terminal.flush()
                except Exception:
                    pass
            except Exception:
                pass
        try:
            if not message:
                return
            # print() calls write() twice (text, then "\n"); hold the tail
            # until the newline arrives so the whole line gets one stamp.
            self._pending += message
            if "\n" not in self._pending:
                return
            complete = self._pending.split("\n")
            self._pending = complete.pop()
            for line in complete:
                self._write_complete(line)
            with _LOG_ROTATE_LOCK:
                fh = self._handle()
                if fh is not None:
                    try:
                        fh.flush()
                    except Exception:
                        self._close_handle()
        except Exception:
            pass

    def flush(self):
        if self.terminal is not None:
            try:
                self.terminal.flush()
            except Exception:
                pass
        try:
            if self._pending:
                line, self._pending = self._pending, ""
                self._write_complete(line)
                with _LOG_ROTATE_LOCK:
                    fh = self._handle()
                    if fh is not None:
                        try:
                            fh.flush()
                        except Exception:
                            self._close_handle()
        except Exception:
            pass

def _finish_log_writers():
    for writer in tuple(_LOG_WRITERS):
        writer.flush()
        with _LOG_ROTATE_LOCK:
            writer._finished = True
            writer._close_handle()


sys.stdout = LoggerWriter("macro_logs.txt", sys.stdout)
sys.stderr = LoggerWriter("macro_logs.txt", sys.stderr)

import atexit as _atexit
_atexit.register(_finish_log_writers)

class Api:
    def __init__(self, tracker=None):
        self._tracker = tracker
        self._window = None
        self._calib_mgr = None
        self._pending_calibration_key = None
        self._pending_calibration_mode = None
        self._pending_calibration_bounds = None
        self._calibration_review = None
        self._support_snapshot = None

        # Readiness gate for the loading screen (set once the tracker and
        # config are actually up — see get_app_readiness).
        self._app_ready = threading.Event()
        self._app_stage = "Init"

        # fishing mode stuff
        self._fishing_stop_event = threading.Event()
        self._fishing_thread = None
        self._fishing_lock = threading.Lock()
        self._fishing_runtime_state = {
            "fish_caught_count": 0,
            "fish_caught_since_merchant": 0,
            "fish_caught_since_br_sc": 0,
            "merchant_requires_reset": False,
        }

        # rare biome pop up confirmation
        self._biome_confirm_evt = threading.Event()
        self._biome_confirm_result = None
        self.emergency_port = None

        # Sol's Book items/gauntlets: per-kind throttle state for the
        # background wiki refresh (items / gauntlets).
        self._sol_book_refresh_state = {}
        self._sol_book_refresh_lock = threading.Lock()

        try:
            self._enforce_media_cache_cap(purge_partials=True)
        except Exception:
            pass

    def set_window(self, window):
        self._window = window
        if self._calib_mgr is None:
            from biome_tracker.base_support import CalibrationManager
            self._calib_mgr = CalibrationManager()
        self._calib_mgr.set_refs(
            window=window,
            tracker=self._tracker,
            save_fn=save_config,
            emit_fn=self.emit_calibration_result
        )

    # ---- External MultipleRobloxInstances integration -------------------
    def open_profiles_view(self):
        from biome_tracker.open_profiles import view
        try:
            return {"success": True, "profiles": view(self._tracker)}
        except Exception as exc:
            return {"success": False, "error": str(exc), "profiles": []}

    def open_profile_config(self, account):
        from biome_tracker.open_profiles import profile_config
        try:
            return profile_config(self._tracker, account)
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    def open_profile_save_config(self, account, changes):
        from biome_tracker.open_profiles import save_profile_config
        try:
            return save_profile_config(self._tracker, account, changes)
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    def open_profile_delete(self, account):
        from biome_tracker.open_profiles import delete_profile
        try:
            delete_profile(self._tracker, account)
            return {"success": True}
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    def open_profile_preset(self, account, payload):
        from biome_tracker.open_profiles import apply_preset
        try:
            apply_preset(self._tracker,account,payload)
            return {"success":True}
        except Exception as exc:
            return {"success":False,"error":str(exc)}

    def open_profile_edit(self, account, task, value):
        from biome_tracker.open_profiles import edit
        try:
            edit(self._tracker,account,task,value)
            return {"success": True}
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    def open_profile_mark_calibration(self, account, key):
        from biome_tracker import open_profiles
        from biome_tracker.account_profiles import _POINT, _RECT
        from biome_tracker.coordinates import get_client_rect_screen

        try:
            if not self._calibration_editable() or not self._calib_mgr or not self._window:
                raise ValueError("Stop the cycle before marking a profile calibration.")
            if not isinstance(key, str) or key == "_calibration_reference_rect" or key not in _POINT | _RECT:
                raise ValueError("Unknown calibration.")
            store, window, name, _ = open_profiles._profile_target(self._tracker, account, for_edit=True)
            if not window:
                raise ValueError("Open the account's Roblox window before marking a calibration.")
            profile = store.ensure(name, account, self._tracker.config)
            rect = tuple(get_client_rect_screen(window["hwnd"]) or ())
            if not rect or list(rect) != profile.get("_calibration_reference_rect"):
                raise ValueError("Apply a calibration reference area matching this window first.")
            fields = ("identity", "hwnd", "pid", "birth", "source")
            binding = tuple(window.get(k) for k in fields)
            hwnd = window["hwnd"]
            finished = False
            cancelled_reason = "Calibration cancelled."

            def same_profile():
                if not self._calibration_editable():
                    return False
                _, current, _, _ = open_profiles._profile_target(self._tracker, account, for_edit=True)
                return (current is not None and tuple(current.get(k) for k in fields) == binding
                        and tuple(get_client_rect_screen(hwnd) or ()) == rect)

            def report(success, error=None):
                nonlocal finished
                if finished:
                    return
                finished = True
                data = {"user_id": account, "key": key, "success": success}
                if error:
                    data["error"] = str(error)
                try:
                    self._window.evaluate_js(
                        f"if(window.onProfileCalibrationResult) window.onProfileCalibrationResult({json.dumps(data)});"
                    )
                except Exception:
                    pass

            def prepare():
                nonlocal cancelled_reason
                try:
                    if same_profile():
                        win32gui.SetForegroundWindow(hwnd)
                        if win32gui.GetForegroundWindow() == hwnd and same_profile():
                            return True
                except Exception:
                    pass
                cancelled_reason = "Could not focus the selected Roblox window."
                return False

            def result(data):
                try:
                    if not same_profile():
                        raise ValueError("The selected Roblox window changed during calibration.")
                    if data.get("key") != key:
                        raise ValueError("Unknown calibration.")
                    open_profiles.save_profile_config(self._tracker, account, {key: data.get("value")})
                    report(True)
                except (ValueError, OSError, TypeError) as error:
                    report(False, error)

            self._calib_mgr.request_calibration(key, "region" if key in _RECT else "point", bounds=rect,
                prepare=prepare, on_result=result, on_cancel=lambda: report(False, cancelled_reason), config=profile)
            return {"success": True}
        except (ValueError, OSError, TypeError) as error:
            return {"success": False, "error": str(error)}

    def get_multi_instance_state(self):
        try:
            if multi_instance._open_profiles_mode(self._tracker):
                from biome_tracker.open_profiles import open_windows
                items=open_windows()
                return {"enabled":bool(self._tracker.config.get("multiple_instances_enabled")), "provider":"EndSol",
                        "windows":[{k:w.get(k) for k in ("hwnd","pid","title","visible")} for w in items],
                        "window_count":len(items),"main_pid":multi_instance.get_main_pid(),
                        "statistics_enabled":True,"capabilities":{}}
            return multi_instance.state()
        except Exception as exc:
            import traceback
            traceback.print_exc()
            return {"enabled": False, "windows": [], "instances": [],
                    "window_count": 0, "error": str(exc)}

    def account_activity_profile(self, user_id, changes=None):
        from biome_tracker import instance_launcher
        from biome_tracker.profile_activity import profile_view
        try:
            return profile_view(APPDATA_BASE, user_id, changes, instance_launcher._public_accounts())
        except (ValueError, OSError, RuntimeError) as exc:
            return {"success": False, "error": str(exc)}

    def check_account_window_binding(self, user_id):
        from biome_tracker.profile_binding import live_binding_status
        try:
            return {"status": live_binding_status(user_id)}
        except Exception:
            return {"status": "unavailable"}

    def multi_session_history(self):
        from biome_tracker.profile_activity import ActivityStore
        try:
            return {"success": True, **ActivityStore(APPDATA_BASE).view("main")}
        except (OSError, RuntimeError, ValueError) as exc:
            return {"success": False, "error": str(exc)}

    def set_multi_instance_enabled(self, enabled, expected_mode=None):
        if expected_mode is not None:
            current = "open_profiles" if multi_instance._open_profiles_mode(self._tracker) else "main_background"
            if expected_mode != current:
                return {"success":False,"error":"Wait for the selected mode to finish saving."}
        enabled = bool(enabled)
        print(f"[MultiInstance] set_multi_instance_enabled({enabled})", flush=True)
        # Safety: turning the mode OFF drops the cookie lock + singleton
        # watcher. With 2+ clients open that can close instances
        # unexpectedly, so the toggle is blocked while MORE THAN ONE Roblox
        # client is running. A single remaining client is fine: nothing
        # except that one window can be affected.
        if not enabled:
            try:
                # use the launcher's shared PID scan (contains-match on
                # the exe name) — the old startswith() check could miss
                # renamed/Bloxstrap clients and let the toggle through while
                # clients were running.
                from biome_tracker import instance_launcher as _il
                running = _il._roblox_pids()
                if len(running) > 1:
                    return {"success": False, "blocked": True,
                            "error": ("Cannot turn Multiple-Instances off while more than one Roblox "
                                      f"client is running ({len(running)} clients). Close all but one "
                                      "Roblox window first — turning the mode off with several "
                                      "clients could close instances unexpectedly.")}
            except Exception:
                pass
        try:
            cfg = self.get_config()
            if isinstance(cfg, dict):
                cfg["multiple_instances_enabled"] = enabled
                save_config(cfg)
            if self._tracker and isinstance(getattr(self._tracker, "config", None), dict):
                self._tracker.config["multiple_instances_enabled"] = enabled
                multi_instance.attach_tracker(self._tracker)
            # Just save the preference — the loops themselves start/stop with the
            # macro cycle (set_biome_detection / start_detection / stop_detection).
            multi_instance.set_enabled(enabled, self._tracker)
            try:
                log = getattr(self._tracker, "append_log", None)
                if callable(log):
                    log(f"[MultiInstance] Mode {'ENABLED' if enabled else 'DISABLED'} via UI toggle.")
            except Exception:
                pass
            # Live toggle while the macro is already running: start or stop the
            # secondary support immediately instead of waiting for a restart.
            try:
                if enabled and getattr(self._tracker, "detection_running", False):
                    multi_instance.start_idle_loop()
                elif not enabled:
                    multi_instance.stop_idle_loop()
            except Exception:
                pass
            return {"success": True, "enabled": enabled}
        except Exception as exc:
            import traceback
            traceback.print_exc()
            try:
                log = getattr(self._tracker, "append_log", None)
                if callable(log):
                    log(f"[MultiInstance] Toggle failed: {exc}")
            except Exception:
                pass
            return {"success": False, "error": str(exc)}

    def set_multi_instance_main(self, pid):
        """Select the MAIN Roblox window (0 = automatic). All full macro
        features (detector, fishing, actions) target this window; the other
        windows only get Anti-AFK jumps and log-based alerts."""
        try:
            if not self._tracker:
                return {"success": False, "error": "Tracker not available"}
            try:
                result = multi_instance.set_main_pid(pid, self._tracker)
            except Exception as exc:
                return {"success": False, "error": str(exc)}
            if result.get("success"):
                cfg = self.get_config()
                if isinstance(cfg, dict):
                    cfg["multi_instance_main_pid"] = int(result.get("main_pid", 0) or 0)
                    save_config(cfg)
            return result
        except Exception as exc:
            import traceback
            traceback.print_exc()
            return {"success": False, "error": str(exc)}

    def validate_roblox_username(self, username):
        """Live username check for the Webhook page: format + existence on
        Roblox (best-effort online lookup). Returns (ok, level, message)."""
        try:
            from biome_tracker.base_support import validate_roblox_username
            return validate_roblox_username(username, check_online=True)
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    def close_multi_instance(self, pid):
        """Close ONE Roblox client from the panel's process list (Close
        button on the instance row). The MAIN window is protected while the
        macro cycle is running — closing it mid-session would leave the
        detector without a target."""
        try:
            if not self._tracker:
                return {"success": False, "error": "Tracker not available"}
            try:
                pid = int(pid)
            except (TypeError, ValueError):
                return {"success": False, "error": "Invalid PID"}
            try:
                main_pid = multi_instance.get_main_pid()
            except Exception:
                main_pid = None
            if main_pid is not None and pid == int(main_pid):
                try:
                    cycle_running = bool(getattr(self._tracker, "detection_running", False))
                except Exception:
                    cycle_running = False
                if cycle_running:
                    return {"success": False, "blocked": True,
                            "error": ("This is the MAIN window and the macro is running. Stop the "
                                      "macro (or pick another main window) before closing it.")}
            else:
                # Multi-Instances mode OFF: the macro runs on its single
                # window — refuse to close the LAST Roblox client mid-cycle
                # (that would leave the detector without a target).
                try:
                    cycle_running = bool(getattr(self._tracker, "detection_running", False))
                    mi_enabled = bool((getattr(self._tracker, "config", {}) or {}).get("multiple_instances_enabled", False))
                    window_count = len(multi_instance.state().get("windows") or [])
                except Exception:
                    cycle_running, mi_enabled, window_count = False, False, 0
                if cycle_running and not mi_enabled and window_count <= 1:
                    return {"success": False, "blocked": True,
                            "error": ("The macro is running on this window. Stop the macro before "
                                      "closing the last Roblox client.")}
            controller=getattr(self._tracker,"_secondary_recovery",None)
            if controller is not None:
                controller.suppress(pid)
            result = multi_instance.close_instance(pid, self._tracker)
            return result
        except Exception as exc:
            import traceback
            traceback.print_exc()
            return {"success": False, "error": str(exc)}

    # ---- Built-in instance launcher ------------------------------------
    def launcher_get_state(self):
        try:
            from biome_tracker import instance_launcher
            instance_launcher.attach_tracker(self._tracker)
            # Belt-and-braces: when the Multiple-Instances preference is
            # ON but the locks were never armed this session (a failed or
            # not-yet-run startup restore left the Locks line on "watcher
            # not running yet"), arm them here. Opening the MI tab is exactly
            # when the Locks line is visible; ensure_locks() is idempotent.
            try:
                if (not multi_instance._open_profiles_mode(self._tracker)
                        and bool((getattr(self._tracker, "config", {}) or {}).get("multiple_instances_enabled", False))):
                    instance_launcher.ensure_locks()
            except Exception:
                pass
            return instance_launcher.get_state()
        except Exception as exc:
            return {"success": False, "error": str(exc), "accounts": []}

    def launcher_start_login(self):
        if getattr(self._tracker, "detection_running", False):
            return {"success": False, "error": "Stop the macro before adding an account."}
        try:
            from biome_tracker import instance_launcher
            instance_launcher.attach_tracker(self._tracker)
            return instance_launcher.start_login()
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    def launcher_cancel_login(self):
        try:
            from biome_tracker import instance_launcher
            return instance_launcher.cancel_login()
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    def launcher_remove_account(self, username):
        try:
            from biome_tracker import instance_launcher
            return instance_launcher.remove_account(username)
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    def launcher_set_own_server(self, username, enabled):
        # "Own Server": per-account toggle — when ON, launching this
        # account joins its OWN private server instead of the Webhook link.
        try:
            from biome_tracker import instance_launcher
            instance_launcher.attach_tracker(self._tracker)
            return instance_launcher.set_own_server(username, bool(enabled))
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    def launcher_launch_account(self, username):
        try:
            from biome_tracker import instance_launcher
            return instance_launcher.launch_configured_account(self._tracker, username)
        except Exception as exc:
            import traceback
            traceback.print_exc()
            return {"success": False, "error": str(exc)}

    def reset_stats(self):
        """Reset user statistics: biomes, merchants, auras, session time."""
        cfg = self.get_config()
        if not isinstance(cfg, dict):
            return {"success": False, "error": "Config is not loaded"}
        for key in ("biome_counts", "merchant_counts", "aura_counts", "merchants_found"):
            cfg[key] = {}
        for key in ("total_fish_caught", "total_auras_detected", "total_biomes_found",
                    "jester_exchange_count"):
            cfg[key] = 0
        cfg["session_time"] = "0:00:00"
        # Reset the live tracker state too, otherwise the next periodic save
        # resurrects the old counters (save_config writes tracker objects).
        t = self._tracker
        if t:
            if isinstance(getattr(t, "biome_counts", None), dict):
                t.biome_counts.clear()
            if isinstance(getattr(t, "merchant_counts", None), dict):
                t.merchant_counts.clear()
            t.saved_session = 0
        try:
            save_config(cfg)
        except Exception as e:
            return {"success": False, "error": str(e)}
        self._emit_stats_update()
        print("[Stats] User statistics reset via panel.", flush=True)
        return {"success": True}

    def get_config(self):
        t = self._tracker
        if t and isinstance(getattr(t, 'config', None), dict) and t.config:
            return t.config
        return load_config()

    def get_jake_recipes(self):
        return JAKE_RECIPES

    def get_biome_data(self):
        return {name: entry["color"] for name, entry in self.get_biome_catalog().items()}

    def get_biome_catalog(self):
        from biome_tracker.base_support import biome_display_name, get_biome_category

        result = {}
        for name, entry in self.get_full_biome_data().items():
            color = str(entry.get("color") or "")
            if color.startswith("0x"):
                color = "#" + color[2:]
            result[name] = {
                "category": entry.get("category") or get_biome_category(name),
                "display_name": entry.get("display_name") or biome_display_name(name),
                "color": color,
            }
        return result

    def get_full_biome_data(self):
        from biome_tracker.book_catalog import biome_catalog_rows
        data = getattr(self._tracker, "biome_data", None) or self._sol_book_bundled("biomes")
        return biome_catalog_rows(data, self._book_auras())

    def get_data_source_status(self):
        if self._tracker:
            return {
                "biome": getattr(self._tracker, "_biome_source_status", {"source": "unknown", "reachable": False, "error": "Not loaded"}),
                "aura": getattr(self._tracker, "_aura_source_status", {"source": "unknown", "reachable": False, "error": "Not loaded"}),
            }
        return {"biome": {"source": "unknown", "reachable": False, "error": "Tracker unavailable"}, "aura": {"source": "unknown", "reachable": False, "error": "Tracker unavailable"}}

    def get_biome_source_status(self):
        return self.get_data_source_status()["biome"]

    def get_aura_detail(self, aura_name):
        if self._tracker and hasattr(self._tracker, "load_fandom_aura_detail"):
            return self._tracker.load_fandom_aura_detail(aura_name)
        rows = self._book_auras()
        name = str(aura_name).strip()
        if name in rows:
            return rows[name]
        return next((row for row in rows.values() if isinstance(row, dict)
                     and row.get("_fandom_title") == name.replace("_", " ")), {"error": "Aura not found"})

    def get_biome_detail(self, biome_name):
        """Fandom gallery + music for a biome (same pipeline as aura media)."""
        if self._tracker and hasattr(self._tracker, "load_fandom_biome_detail"):
            from biome_tracker.book_catalog import biome_catalog_rows
            detail = self._tracker.load_fandom_biome_detail(biome_name)
            if not isinstance(detail, dict) or "native_auras" not in detail:
                return detail
            name = str(biome_name)
            return biome_catalog_rows({name: detail}, self._book_auras())[name]
        return self.get_full_biome_data().get(str(biome_name), {"error": "Biome not found"})

    # ── Media cache & download (Sol's Book) ─────────────────────────────
    # Root cause of videos/music failing inside the WebView: Fandom's CDN
    # (Cloudflare) 403-challenges media requests that carry no Referer —
    # and a file:// page cannot send one for <video>/<audio>. Python CAN
    # pass with browser-like headers (verified: 206 for .mp4), so media is
    # fetched here into a local cache and played back as a local file.
    _MEDIA_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                 "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36 Edg/128.0.0.0")
    _MEDIA_IMAGE_EXTS = frozenset({".gif", ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".svg", ".avif"})
    _media_image_locks = tuple(threading.RLock() for _ in range(32))
    _media_player_locks = tuple(threading.RLock() for _ in range(32))
    _media_image_slots = threading.BoundedSemaphore(3)
    _media_player_slots = threading.BoundedSemaphore(2)
    _media_cache_lock = threading.Lock()
    _media_cdn_lock = threading.Lock()
    _media_cdn_state = {"next": 0.0, "retry": 0.0}

    def _media_cache_cap_bytes(self):
        return normalize_sol_book_cache_mb(self.get_config().get("sol_book_media_cache_mb")) * 1024 ** 2

    def _media_file_lock(self, url):
        locks = self._media_image_locks if self._media_ext(url) in self._MEDIA_IMAGE_EXTS else self._media_player_locks
        return locks[int(self._media_cache_key(url)[:4], 16) % len(locks)]

    def _media_cache_dir(self):
        d = Path(str(APPDATA_BASE)) / "media_cache"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @staticmethod
    def _media_ext(url: str) -> str:
        try:
            raw = urllib.parse.unquote(str(url))
            # Matches "Name.mp4/revision/latest", "Name.ogg?cb=", "Name.mp3".
            m = re.search(r"(\.(?:mp4|webm|mov|ogv|ogg|oga|mp3|wav|gif|jpg|jpeg|png|webp|bmp|svg|avif))(?:/revision|[?#]|$)", raw, re.I)
            return m.group(1).lower() if m else ".bin"
        except Exception:
            return ".bin"

    def _media_local_path(self, url: str):
        import hashlib
        key = hashlib.sha1(url.encode("utf-8")).hexdigest()
        return self._media_cache_dir() / (key + self._media_ext(url))

    @staticmethod
    def _media_file_ready(path):
        try:
            with path.open("rb") as f:
                header = f.read(32).lstrip().lower()
            return bool(header) and not header.startswith((b"<!doctype html", b"<html"))
        except OSError:
            return False

    @staticmethod
    def _media_cache_key(url: str) -> str:
        import hashlib
        return hashlib.sha1(str(url).encode("utf-8")).hexdigest()

    def _media_source_path(self, url: str) -> Path:
        """Sidecar that remembers the direct CDN link of a cached file.

        The cache is keyed by the url the wiki handed us, but the download
        needs the resolved CDN link. Remembering it means the file is found
        even when the wiki cannot be reached, and that a file that was
        trimmed from the cache can be fetched again without a wiki request.
        """
        return self._media_cache_dir() / (self._media_cache_key(url) + ".src")

    def _media_source_url(self, url: str) -> str:
        """The direct link of a media file: the remembered one, or a fresh
        resolution through the wiki."""
        saved = ""
        try:
            sidecar = self._media_source_path(url)
            if sidecar.exists():
                saved = sidecar.read_text(encoding="utf-8").strip()
        except Exception:
            saved = ""
        if not self._media_allowed(saved) or "Special:FilePath/" in saved:
            saved = self._resolve_media_url(url)
            if saved != url:
                try:
                    self._media_source_path(url).write_text(saved, encoding="utf-8")
                except OSError:
                    pass
        # One-time migration: files that were downloaded while the cache was
        # keyed by the RESOLVED link live under that name. Move them over
        # instead of downloading them a second time. The remembered link is
        # enough for this - the migration does not need the wiki.
        try:
            old = self._media_local_path(saved)
            new = self._media_local_path(url)
            if old.exists() and old.stat().st_size > 0 and not new.exists():
                os.replace(str(old), str(new))
        except Exception:
            pass
        return saved

    def _resolve_media_url(self, url: str) -> str:
        """Resolve Special:FilePath links to the direct CDN URL.

        The wiki-host redirect itself is Cloudflare-challenged for
        python-requests, but api.php imageinfo is not — the resolved
        static.wikia URL downloads fine with browser headers (verified 206).
        """
        if "Special:FilePath/" not in url:
            return url
        try:
            name = urllib.parse.unquote(url.split("Special:FilePath/", 1)[1].split("?")[0])
            params = {"action": "query", "titles": "File:" + name.replace("_", " "),
                      "prop": "imageinfo", "iiprop": "url", "redirects": 1,
                      "format": "json", "formatversion": "2"}
            from biome_tracker.base_support import fandom_get
            resp = fandom_get("https://sol-rng.fandom.com/api.php?" + urllib.parse.urlencode(params), timeout=20, allow_redirects=False)
            if resp is not None and resp.ok:
                data = resp.json()
                for p in ((data or {}).get("query") or {}).get("pages") or []:
                    ii = (p.get("imageinfo") or [{}])[0]
                    if self._media_allowed(ii.get("url")):
                        return str(ii["url"])
        except Exception as e:
            try:
                print(f"[MediaCache] Resolve failed, using original URL: {e}")
            except Exception:
                pass
        return url

    @staticmethod
    def _media_allowed(url):
        from biome_tracker.book_catalog import media_url_allowed
        return media_url_allowed(url)

    def _fetch_media_to(self, url: str, dest: Path) -> dict:
        image = dest.suffix in self._MEDIA_IMAGE_EXTS
        if not self._media_allowed(url):
            return {"success": False, "error": "Not a Fandom media URL"}
        parts = urllib.parse.urlsplit(url)
        cdn = (parts.hostname or "").endswith(".wikia.nocookie.net")
        preview = "/scale-to-width-down/" in parts.path
        if image and dest.suffix == ".gif" and cdn:
            query = dict(urllib.parse.parse_qsl(parts.query))
            query["format"] = "original"
            url = urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(query)))
        headers = {
            "User-Agent": self._MEDIA_UA,
            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8" if image else "*/*",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": "https://sol-rng.fandom.com/",
            "Sec-Fetch-Dest": "image" if image else ("video" if dest.suffix in {".mp4", ".mov", ".webm", ".ogv"} else "audio"),
            "Sec-Fetch-Mode": "no-cors",
            "Sec-Fetch-Site": "cross-site",
        }
        from biome_tracker.base_support import fandom_get, safe_get
        cap = self._media_cache_cap_bytes()
        limit_error = "File exceeds the Sol's Book cache limit"
        tmp = dest.with_suffix(dest.suffix + ".part")
        resp = None
        try:
            for hop in range(4):
                cdn = urllib.parse.urlsplit(url).hostname == "static.wikia.nocookie.net"
                if cdn:
                    with self._media_cdn_lock:
                        now = time.monotonic()
                        if self._media_cdn_state["retry"] > now:
                            return {"success": False, "error": "Fandom's media server is rate-limiting requests"}
                        time.sleep(max(0.0, self._media_cdn_state["next"] - now))
                        self._media_cdn_state["next"] = time.monotonic() + 0.4
                fetch = safe_get if cdn else fandom_get
                resp = fetch(url, timeout=(6, 9 if preview else 18 if image else 45),
                             retries=int(cdn and not preview), stream=True, headers=headers,
                             allow_redirects=False)
                if resp is None:
                    break
                if cdn and resp.status_code == 429:
                    try:
                        wait = max(5.0, min(60.0, float(resp.headers.get("Retry-After") or 15)))
                    except (TypeError, ValueError):
                        wait = 15.0
                    with self._media_cdn_lock:
                        self._media_cdn_state["retry"] = time.monotonic() + wait
                    return {"success": False, "error": "Fandom's media server is rate-limiting requests"}
                if resp.status_code not in (301, 302, 303, 307, 308):
                    break
                location = resp.headers.get("Location")
                target = urllib.parse.urljoin(url, location) if location else ""
                if hop >= 3 or not self._media_allowed(target):
                    return {"success": False, "error": "Invalid Fandom media redirect"}
                resp.close()
                resp = None
                url = target
            if resp is None:
                return {"success": False, "error": "Could not connect to the Fandom media server"}
            if resp.status_code not in (200, 206):
                return {"success": False, "error": f"Fandom media server returned HTTP {resp.status_code}"}
            mime = (resp.headers.get("Content-Type") or "").split(";", 1)[0].lower()
            accepted = ("image/",) if image else ("audio/", "video/", "application/ogg")
            if mime == "image/svg+xml" or (mime and mime != "application/octet-stream" and not mime.startswith(accepted)):
                return {"success": False, "error": "Fandom did not return a media file"}
            try:
                total = int(resp.headers.get("Content-Length") or 0)
            except (TypeError, ValueError):
                total = 0
            if total > cap:
                return {"success": False, "error": limit_error}
            if resp.status_code == 206 and resp.headers.get("Content-Range") != f"bytes 0-{total - 1}/{total}":
                return {"success": False, "error": "Fandom returned an incomplete media file"}
            got = 0
            with tmp.open("wb") as f:
                for chunk in resp.iter_content(chunk_size=128 * 1024):
                    if not chunk:
                        continue
                    if not got and chunk.lstrip().startswith(b"<"):
                        return {"success": False, "error": "Fandom returned a document instead of media"}
                    got += len(chunk)
                    if got > cap:
                        return {"success": False, "error": limit_error}
                    f.write(chunk)
            if not got or (total and not resp.headers.get("Content-Encoding") and got != total):
                return {"success": False, "error": "Fandom returned an incomplete media file"}
            os.replace(tmp, dest)
            return {"success": True, "size": got}
        except (OSError, requests.RequestException) as e:
            return {"success": False, "error": f"Could not download media: {e}"}
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            if resp is not None:
                resp.close()

    def _enforce_media_cache_cap(self, *, purge_partials=False, keep=None):
        cap = self._media_cache_cap_bytes()
        with self._media_cache_lock:
            directory = self._media_cache_dir()
            entries = {}
            for path in directory.iterdir():
                try:
                    if path.suffix == ".part":
                        if purge_partials:
                            path.unlink()
                        continue
                    stem = re.sub(r"_t[0-9]+$", "", path.stem)
                    if not re.fullmatch(r"[a-f0-9]{40}", stem) or not path.is_file():
                        continue
                    stat = path.stat()
                    entries.setdefault(stem, []).append((path, stat.st_size, stat.st_mtime))
                except OSError:
                    continue
            total = sum(size for files in entries.values() for _, size, _ in files)
            for stem, files in sorted(entries.items(), key=lambda e: max(f[2] for f in e[1])):
                if total <= cap:
                    break
                if stem == keep:
                    continue
                for path, size, _ in files:
                    try:
                        path.unlink()
                        total -= size
                    except OSError:
                        pass

    def _media_local_url(self, path) -> str:
        """A URL the UI can actually load. file:// resources are blocked from
        an http:// page (Browser/Safe mode), so cached media is served from
        the local HTTP route whenever the emergency server is up; file:// is
        only the last-resort fallback."""
        try:
            name = os.path.basename(str(path))
            port = getattr(self, "emergency_port", None)
            if port:
                return f"http://127.0.0.1:{port}/media/{urllib.parse.quote(name)}"
        except Exception:
            pass
        return Path(str(path)).as_uri()

    def ensure_media_cached(self, url):
        url = str(url or "").strip()
        try:
            if not self._media_allowed(url):
                return {"success": False, "error": "Not a Fandom media URL"}
            dest = self._media_local_path(url)
            with self._media_file_lock(url):
                if not self._media_file_ready(dest):
                    slots = self._media_image_slots if dest.suffix in self._MEDIA_IMAGE_EXTS else self._media_player_slots
                    with slots:
                        source = self._media_source_url(url)
                        if not self._media_file_ready(dest):
                            result = self._fetch_media_to(source, dest)
                            if not result["success"]:
                                return result
                            self._enforce_media_cache_cap(keep=dest.stem)
                            cached = False
                        else:
                            cached = True
                else:
                    cached = True
                size = dest.stat().st_size
                os.utime(dest)
                return {"success": True, "cached": cached, "size": size,
                        "path": str(dest), "local_url": self._media_local_url(dest)}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def _media_thumbnail_source(self, url, dest, max_dim):
        with self._media_image_slots:
            source = urllib.parse.urlsplit(self._media_source_url(url))
            if (source.hostname or "") != "static.wikia.nocookie.net":
                return False
            path = source.path.split("/revision/", 1)[0]
            preview = source._replace(path=f"{path}/revision/latest/scale-to-width-down/{max_dim}")
            return self._fetch_media_to(urllib.parse.urlunsplit(preview), dest)["success"]

    def ensure_media_thumbnail(self, url, max_dim=288):
        url = str(url or "").strip()
        if not self._media_allowed(url):
            return {"success": False, "error": "Not a Fandom media URL"}
        if self._media_ext(url) not in {".gif", ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".avif"}:
            return self.ensure_media_cached(url)
        base = {}
        try:
            max_dim = max(64, min(int(max_dim or 288), 1024))
        except (TypeError, ValueError):
            max_dim = 288
        try:
            src = self._media_local_path(url)
            thumb = src.with_name(src.stem + f"_t{max_dim}.png")
            with self._media_file_lock(url):
                if not thumb.is_file() or not thumb.stat().st_size:
                    from PIL import Image
                    tmp = thumb.with_name(thumb.name + ".part")
                    try:
                        with tempfile.TemporaryDirectory(prefix="endsol-preview-") as work:
                            preview = Path(work) / "preview.webp"
                            if self._media_file_ready(src):
                                preview = src
                            elif not self._media_thumbnail_source(url, preview, max_dim):
                                base = self.ensure_media_cached(url)
                                if not base.get("success"):
                                    return base
                                preview = src
                            with Image.open(preview) as im:
                                if im.width * im.height > 32_000_000:
                                    return {"success": False, "error": "Image too large to preview"}
                                im.draft("RGB", (max_dim, max_dim))
                                frame = im.convert("RGBA")
                                frame.thumbnail((max_dim, max_dim), Image.LANCZOS)
                                frame.save(tmp, "PNG")
                        # Keep room for the parent even at the minimum cache size.
                        if src.exists() and src.stat().st_size + tmp.stat().st_size > self._media_cache_cap_bytes():
                            return base
                        os.replace(tmp, thumb)
                        self._enforce_media_cache_cap(keep=src.stem)
                    finally:
                        tmp.unlink(missing_ok=True)
                else:
                    os.utime(thumb)
                return {"success": True, "cached": True, "path": str(thumb),
                        "static_preview": True, "local_url": self._media_local_url(thumb), "full_url": self._media_local_url(src)}
        except Exception as e:
            return base if base.get("success") else {"success": False, "error": str(e)}

    def ensure_media_preview(self, url, max_dim=288):
        """Backward-compatible alias — some UI builds call the preview name."""
        return self.ensure_media_thumbnail(url, max_dim=max_dim)

    def download_media(self, url, filename=""):
        """Save a Fandom media file via a Save-As dialog (works where the
        WebView's built-in cross-origin download button silently does nothing)."""
        url = str(url or "").strip()
        try:
            if not self._media_allowed(url):
                return {"success": False, "error": "Not a Fandom media URL"}

            # Resolve the source file (cache first, then CDN).
            cached = self.ensure_media_cached(url)
            src = None
            if cached.get("success") and cached.get("path"):
                src = Path(cached["path"])
            if src is None or not src.exists():
                return {"success": False, "error": cached.get("error") or "Could not fetch the media file"}

            ext = src.suffix or self._media_ext(url)
            suggested = re.sub(r"[^\w\-. ()\[\]]+", "_", str(filename or "").strip()) or ("media" + ext)
            if not suggested.lower().endswith(ext):
                suggested += ext

            import tkinter as tk
            from tkinter import filedialog
            root = tk.Tk()
            root.withdraw()
            try:
                root.attributes("-topmost", True)
            except Exception:
                pass
            try:
                chosen = filedialog.asksaveasfilename(
                    title="Save media file",
                    defaultextension=ext,
                    initialfile=suggested,
                    filetypes=[("Media file", "*" + ext), ("All files", "*.*")],
                )
            finally:
                root.destroy()
            if not chosen:
                return {"success": False, "cancelled": True, "error": "Save cancelled"}
            shutil.copyfile(str(src), chosen)
            return {"success": True, "path": chosen}
        except Exception as e:
            return {"success": False, "error": str(e)}


    def run_memory_match_now(self):
        """Manual Memory Match run for testing — ignores the 12h cooldown."""
        tracker = self._tracker
        if not tracker:
            return {"ok": False, "error": "Tracker not available"}
        if not getattr(tracker, "detection_running", False):
            return {"ok": False, "error": "Start the macro first"}
        if not tracker.mm_is_enabled():
            return {"ok": False, "error": "Enable Memory Match first"}
        if getattr(tracker, "_mm_session_active", False) or getattr(tracker, "_mm_play_pending", False):
            return {"ok": False, "error": "A Memory Match session is already running or queued"}
        tracker._mm_play_pending = True

        def _run():
            try:
                res = tracker.play_memory_match()
                try:
                    tracker.append_log(f"[MemoryMatch] Manual run finished: {res}")
                except Exception:
                    pass
            except Exception as e:
                try:
                    tracker.error_logging(e, "manual memory match run")
                except Exception:
                    pass
            finally:
                tracker._mm_play_pending = False

        tracker._action_scheduler.enqueue_action(_run, name="memory_match:manual", priority=4)
        return {"ok": True}

    def get_full_item_data(self):
        """Items dataset for Sol's Book: verified offline snapshot first,
        then the live-refreshed cache; triggers a background wiki refresh
        when the auto-update setting is on and the cache is stale."""
        data = self._sol_book_cached("items") or self._sol_book_bundled("items")
        if "Pole Light Catalyst" not in data:
            seasonal = self._sol_book_bundled("items").get("Pole Light Catalyst")
            if seasonal:
                data = {**data, "Pole Light Catalyst": seasonal}
        self._maybe_refresh_sol_book("items")
        from biome_tracker.book_catalog import catalog_rows
        return catalog_rows("items", data)

    def get_full_gauntlet_data(self):
        """Gauntlets dataset for Sol's Book (same rules as items)."""
        data = self._sol_book_cached("gauntlets") or self._sol_book_bundled("gauntlets")
        self._maybe_refresh_sol_book("gauntlets")
        return data

    def get_full_npc_data(self):
        """NPC dataset for Sol's Book.

        The bundled/cached records are cleaned through the same block parser
        the live refresh uses, so the panel never renders raw wikitext
        ("|-|New=", File: gallery lines, Category:NPC)."""
        bundled = self._sol_book_bundled("npcs") or {}
        cached = self._sol_book_cached("npcs") or {}
        data = {**bundled, **cached}
        try:
            from biome_tracker import sol_book_data as _sbd
            if isinstance(data, dict) and isinstance(bundled, dict):
                for name, rec in data.items():
                    if isinstance(rec, dict) and not rec.get("_portrait_verified"):
                        src = bundled.get(name) or {}
                        if isinstance(src, dict) and _sbd.is_npc_portrait(src.get("image_url")):
                            rec["image_url"] = src["image_url"]
        except Exception:
            pass
        try:
            from biome_tracker import sol_book_data as _sbd
            data = _sbd.clean_npc_dataset(data)
        except Exception:
            pass
        self._maybe_refresh_sol_book("npcs")
        return data

    def get_full_achievement_data(self):
        """Achievements dataset for Sol's Book (same rules as items)."""
        data = self._sol_book_cached("achievements") or self._sol_book_bundled("achievements")
        self._maybe_refresh_sol_book("achievements")
        return data

    # ── Sol's Book items/gauntlets: offline snapshot + live refresh ─────
    # The offline snapshots (biome_tracker/items_fandom.json,
    # biome_tracker/gauntlets_fandom.json) are the verified source of truth.
    # The wiki pipeline (biome_tracker/sol_book_data.py) refreshes a cache
    # copy in the background; a failed or rejected refresh NEVER touches the
    # offline files, and error responses are never cached.
    _SOL_BOOK_REFRESH_INTERVAL = 12 * 3600  # s between wiki refreshes

    def _sol_book_bundled(self, kind):
        import sys as _sys
        base = _sys._MEIPASS if hasattr(_sys, "_MEIPASS") else os.path.dirname(os.path.abspath(__file__))
        path = os.path.join(base, "biome_tracker", f"{kind}_fandom.json")
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and data:
                return data
        except Exception:
            pass
        return {}

    def _sol_book_cached(self, kind):
        try:
            cache_dir = APPDATA_BASE / "cache"
            # Dataset format gate: a cache written by an older parser build
            # (no chest drop tables, pre-fix aura fields) must never shadow
            # the verified bundled snapshot. The marker file records the
            # SOL_BOOK_DATA_VERSION that produced the cache.
            marker = cache_dir / f"{kind}_fandom.json.ver"
            try:
                from biome_tracker import sol_book_data as _sbd_ver
                expected_ver = str(_sbd_ver.SOL_BOOK_DATA_VERSION)
            except Exception:
                expected_ver = ""
            if expected_ver:
                try:
                    if marker.read_text(encoding="utf-8").strip() != expected_ver:
                        return {}
                except Exception:
                    return {}  # no marker -> unknown provenance -> bundled data
            path = cache_dir / f"{kind}_fandom.json"
            if path.is_file():
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data and self._sol_book_records_valid(data, kind):
                    return data
        except Exception:
            pass
        return {}

    def _sol_book_records_valid(self, data, kind):
        try:
            from biome_tracker import sol_book_data as _sbd
        except Exception:
            return False
        try:
            ok, _reason = _sbd.validate_records(data, kind, seed_count=len(self._sol_book_bundled(kind)))
        except Exception:
            return False
        return ok

    def _maybe_refresh_sol_book(self, kind):
        try:
            cfg = self.get_config()
            if isinstance(cfg, dict) and cfg.get("auto_update_biome_aura_data") is False:
                return
            now = time.time()
            if now - self._sol_book_refresh_state.get(kind, 0.0) < self._SOL_BOOK_REFRESH_INTERVAL:
                return
            cache_path = APPDATA_BASE / "cache" / f"{kind}_fandom.json"
            try:
                mtime = cache_path.stat().st_mtime if cache_path.is_file() else 0
            except Exception:
                mtime = 0
            if now - mtime < self._SOL_BOOK_REFRESH_INTERVAL and self._sol_book_cached(kind):
                return
            with self._sol_book_refresh_lock:
                if now - self._sol_book_refresh_state.get(kind, 0.0) < self._SOL_BOOK_REFRESH_INTERVAL:
                    return
                self._sol_book_refresh_state[kind] = now
            try:
                threading.Thread(target=self._refresh_sol_book_task, args=(kind,), daemon=True).start()
            except RuntimeError:
                self._sol_book_refresh_state.pop(kind, None)
        except Exception:
            pass

    def _refresh_sol_book_task(self, kind):
        try:
            from biome_tracker import sol_book_data as _sbd

            def _log(msg):
                try:
                    print(msg, flush=True)
                except Exception:
                    pass

            current = self._sol_book_cached(kind) or self._sol_book_bundled(kind)
            dropped = []
            if kind == "items":
                fresh, dropped = _sbd.refresh_items(current=current, progress=_log)
            elif kind == "achievements":
                fresh = _sbd.refresh_achievements(current=current, progress=_log)
            elif kind == "npcs":
                fresh = _sbd.refresh_npcs(current=current, progress=_log)
            else:
                fresh = _sbd.refresh_gauntlets(current=current, progress=_log)
            if not _sbd.validate_records(fresh, kind, seed_count=len(current))[0]:
                _log(f"[SolBook] {kind}: wiki unavailable or refresh rejected — offline dataset kept")
                self._sol_book_refresh_state[kind] = time.time() - self._SOL_BOOK_REFRESH_INTERVAL + 300
                return
            cache_dir = APPDATA_BASE / "cache"
            cache_dir.mkdir(parents=True, exist_ok=True)
            tmp = cache_dir / f"{kind}_fandom.json.tmp"
            tmp.write_text(json.dumps(fresh, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(str(tmp), str(cache_dir / f"{kind}_fandom.json"))
            # Stamp the dataset version so _sol_book_cached accepts this cache.
            try:
                from biome_tracker import sol_book_data as _sbd
                (cache_dir / f"{kind}_fandom.json.ver").write_text(
                    str(_sbd.SOL_BOOK_DATA_VERSION), encoding="utf-8"
                )
            except Exception:
                pass
            _log(
                f"[SolBook] {kind}: refreshed from Fandom ({len(fresh)} records"
                + (f", dropped: {', '.join(dropped)}" if dropped else "")
                + ")"
            )
        except Exception as e:
            # allow a retry on the next Sol's Book open
            try:
                self._sol_book_refresh_state[kind] = time.time() - self._SOL_BOOK_REFRESH_INTERVAL + 300
            except Exception:
                pass
            print(f"[SolBook] {kind} refresh failed: {e}", flush=True)

    def get_item_detail(self, item_name):
        """Live wiki detail for one item (analog of get_aura_detail)."""
        try:
            from biome_tracker import sol_book_data as _sbd
        except Exception:
            return {"error": "sol_book_data unavailable"}
        current = (self.get_full_item_data() or {}).get(str(item_name)) or {}
        if not current:
            return {"error": "Entry not found"}
        if self.get_config().get("auto_update_biome_aura_data") is False:
            return current
        return _sbd.load_item_detail(item_name, current=current)

    def get_gauntlet_detail(self, gauntlet_name):
        """Live wiki detail for one gauntlet/lantern/talisman."""
        try:
            from biome_tracker import sol_book_data as _sbd
        except Exception:
            return {"error": "sol_book_data unavailable"}
        current = (self.get_full_gauntlet_data() or {}).get(str(gauntlet_name)) or {}
        if not current:
            return {"error": "Entry not found"}
        if self.get_config().get("auto_update_biome_aura_data") is False:
            return current
        return _sbd.load_gauntlet_detail(gauntlet_name, current=current)

    def _book_auras(self):
        data = getattr(self._tracker, "auras_data", None)
        if isinstance(data, dict) and data:
            return data
        # The panel may be up before the tracker. Never put a wiki request on this path.
        return self._sol_book_bundled("auras")

    def get_aura_names(self):
        from biome_tracker.book_catalog import aura_display_name
        return [aura_display_name(name, row) for name, row in self._book_auras().items()
                if isinstance(row, dict)]

    def get_full_aura_data(self):
        from biome_tracker.book_catalog import catalog_rows
        return catalog_rows("auras", self._book_auras(), AURA_LIST_FIELDS)

    def open_appdata(self):
        try:
            os.startfile(str(APPDATA_BASE))
            return {"success": True}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def get_developer_notice_seen(self):
        return (APPDATA_BASE / DEVELOPER_NOTICE_FILE).is_file()

    def dismiss_developer_notice(self):
        try:
            APPDATA_BASE.mkdir(parents=True, exist_ok=True)
            (APPDATA_BASE / DEVELOPER_NOTICE_FILE).touch()
            return True
        except OSError:
            return False

    # ── Sol's Sim (sandbox) ───────────────────────────────────────────
    # The simulator keeps its stats + settings in its own file so a reset
    # or a broken save can never touch the macro's real config.json.
    def sim_load_save(self):
        try:
            path = APPDATA_BASE / "sim_save.json"
            if not path.exists():
                return {"success": True, "data": {}}
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return {"success": True, "data": data if isinstance(data, dict) else {}}
        except Exception as e:
            return {"success": False, "error": str(e), "data": {}}

    def sim_save_state(self, data):
        try:
            path = APPDATA_BASE / "sim_save.json"
            tmp = path.with_name("sim_save.json.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data if isinstance(data, dict) else {}, f, ensure_ascii=False)
            os.replace(tmp, path)
            return {"success": True}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def sim_notify_discord(self, webhook_url, title, description, color=5814783):
        """Sandbox drop alert: plain embed, allowed_mentions is EMPTY so it
        can never ping anyone (sim drops are not real game drops)."""
        if getattr(getattr(self, "_tracker", None), "_spot_fishing_active", False) is True:
            return {"success": False, "error": "Discord is paused while fishing in place."}
        try:
            from biome_tracker.base_support import safe_post
            from biome_tracker.config import is_discord_webhook_url
            from biome_tracker.mixin_webhook import corner_webhook_title, webhook_enabled
            url = str(webhook_url or "").strip()
            if not is_discord_webhook_url(url):
                return {"success": False, "error": "Invalid Discord webhook URL"}
            if not webhook_enabled(self.get_config(), url):
                return {"success": False, "error": "Webhook is disabled"}
            payload = {
                "username": "EndSol Sim",
                "content": "",
                "allowed_mentions": {"parse": []},
                "embeds": [{
                    "title": corner_webhook_title(str(title)[:256], max_length=256),
                    "description": str(description)[:2000],
                    "color": int(color),
                    "footer": {"text": "Sol's Sim — sandbox drop (not from the real game)"},
                }],
            }
            r = safe_post(url, json=payload, timeout=10)
            if r is None:
                return {"success": False, "error": "Webhook delivery was not confirmed"}
            return {"success": r.status_code in (200, 204), "status": r.status_code}
        except Exception as e:
            return {"success": False, "error": str(e)}

    # ── Extras: schedule, profiles, logs ───────────────────────────────
    def get_feature_schedule(self):
        try:
            if not self._tracker:
                return {"success": False, "error": "Tracker not available"}
            return {"success": True, **self._tracker.feature_schedule()}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def _merge_config_with_defaults(self, cfg):
        """Fill old profile keys without applying a calibration preset."""
        if not isinstance(cfg, dict):
            return {}
        from biome_tracker.config import _backfill_and_normalize
        return _backfill_and_normalize(deepcopy(cfg))

    _LOCAL_ACCESS_KEYS = ("remote_bot_token", "remote_allowed_user_id", "remote_access_enabled")

    def _replace_settings(self, data, source):
        """Only explicit profile changes replace the full configuration."""
        from biome_tracker.config import replace_config
        from biome_tracker.defaults import DEFAULT_CONFIG

        tracker = self._tracker
        if not tracker or not isinstance(getattr(tracker, "config", None), dict):
            raise RuntimeError("Macro core is not running yet.")
        if not isinstance(data, dict) or not DEFAULT_CONFIG.keys() & data.keys():
            raise ValueError("This file has no EndSol settings.")
        with tracker.lock, _panel_commit_lock:
            worker = getattr(self, "_fishing_thread", None)
            if (tracker.detection_running or getattr(tracker, "_offline_watch_active", False)
                    or getattr(tracker, "_panel_start_ticket", None) is not None
                    or getattr(tracker, "_remote_restart_pending", None) is not None
                    or (worker and worker.is_alive())
                    or getattr(tracker, "reconnecting_state", False)
                    or getattr(tracker, "_is_recording", False)
                    or getattr(tracker, "_fishing_busy", False)):
                raise RuntimeError("Stop the macro before loading or resetting settings.")
            # A downloaded file must not redirect reports or grant remote control.
            protected = set(self._LOCAL_ACCESS_KEYS)
            if source != "profile":
                protected.update(self._RESET_PRESERVED_KEYS)
            if source == "import":
                protected.update({"biome_pings", "user_id", "aura_user_id", "eden_user_id",
                                  "mari_user_id", "jester_user_id", "rin_user_id",
                                  "custom_theme_data", "selected_theme"})
            if source == "reset":
                protected.discard("remote_access_enabled")
            protected.add("last_applied_release")
            incoming = dict(data)
            for key in protected:
                incoming[key] = deepcopy(tracker.config.get(key, DEFAULT_CONFIG.get(key, "")))
            fresh = self._merge_config_with_defaults(incoming)
            for key in ("biome_counts", "merchant_counts", "biome_notifier"):
                if not isinstance(fresh.setdefault(key, {}), dict):
                    raise ValueError(f"Invalid settings for {key}.")
            for biome in getattr(tracker, "biome_data", {}):
                fresh["biome_counts"].setdefault(biome, 0)
                if biome != "NORMAL":
                    fresh["biome_notifier"].setdefault(biome, "Message")
            for merchant in ("Mari", "Jester", "Rin"):
                fresh["merchant_counts"].setdefault(merchant, 0)
            urls = parse_webhook_urls(fresh.get("webhook_urls"))
            seconds = tracker.parse_session_time(fresh.get("session_time", "0:00:00"))
            try:
                window = datetime.fromisoformat(fresh.get("session_window_start", ""))
            except (TypeError, ValueError):
                window = None

            backup = replace_config(fresh, backup=source == "reset")
            # ConfigVars refer to this dict. Keep its identity and update counters too,
            # otherwise the next checkpoint writes the previous profile's stats back.
            tracker.config.update(fresh)
            for key in tracker.config.keys() - fresh.keys():
                del tracker.config[key]
            tracker.biome_counts = fresh["biome_counts"]
            tracker.merchant_counts = fresh["merchant_counts"]
            tracker.saved_session = seconds
            tracker.current_session = 0
            tracker.start_time = None
            tracker.session_window_start = window
            tracker.webhook_urls = urls
            tracker._active_webhook_channel_lookup_urls = []
            tracker._active_webhook_channel_mentions = []
            tracker._latest_log_cache = None
            tracker._in_game_state_cache = None
            tracker._client_state_scan = None
            tracker._client_state_cache = None
            self._fishing_runtime_state = {}
            tracker._log_username_state_map = {}
            tracker._log_username_scan_pos = {}
        if source == "reset" and getattr(tracker, "remote_worker_running", False):
            tracker.stop_remote_bot()
        self._emit_config_update()
        return fresh, backup

    def _profiles_dir(self):
        d = APPDATA_BASE / "profiles"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def list_config_profiles(self):
        try:
            names = sorted(p.stem for p in self._profiles_dir().glob("*.json"))
            return {"success": True, "profiles": names}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def save_config_profile(self, name):
        try:
            from biome_tracker.config import _write_config
            safe = re.sub(r"[^\w\-. ]+", "_", str(name or "").strip())[:60]
            if not safe:
                return {"success": False, "error": "Profile name is empty"}
            with _panel_commit_lock:
                cfg = deepcopy(self.get_config())
            if not isinstance(cfg, dict) or not cfg:
                return {"success": False, "error": "Config is not available"}
            for key in self._LOCAL_ACCESS_KEYS:
                cfg.pop(key, None)
            payload = {
                "format": "EndSolMacroProfile",
                "version": 1,
                "saved_at": datetime.now(timezone.utc).isoformat(),
                "config": cfg,
            }
            path = self._profiles_dir() / (safe + ".json")
            _write_config(path, payload, keep_last_good=False)
            return {"success": True, "name": safe, "path": str(path)}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def delete_config_profile(self, name):
        try:
            safe = re.sub(r"[^\w\-. ]+", "_", str(name or "").strip())[:60]
            path = self._profiles_dir() / (safe + ".json")
            if path.exists():
                path.unlink()
                return {"success": True, "name": safe}
            return {"success": False, "error": f"Profile '{safe}' not found"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def load_config_profile(self, name):
        try:
            safe = re.sub(r"[^\w\-. ]+", "_", str(name or "").strip())[:60]
            path = self._profiles_dir() / (safe + ".json")
            if not path.exists():
                return {"success": False, "error": f"Profile '{safe}' not found"}
            payload = json.loads(path.read_text(encoding="utf-8"))
            cfg = payload.get("config") if isinstance(payload, dict) else None
            if not isinstance(cfg, dict):
                return {"success": False, "error": "This is not an EndSol profile file."}
            cfg, _ = self._replace_settings(cfg, "profile")
            return {"success": True, "name": safe, "count": len(cfg)}
        except json.JSONDecodeError:
            return {"success": False, "error": "Invalid profile JSON file."}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def clear_logs(self):
        """Archive and truncate the macro and error logs."""
        try:
            import shutil as _shutil
            logs_dir = APPDATA_BASE / "logs"
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            cleared = []
            for name in ("macro_logs.txt", "error_logs.txt"):
                log_file = logs_dir / name
                if log_file.exists():
                    try:
                        _shutil.copyfile(str(log_file), str(logs_dir / f"{log_file.stem}_{stamp}{log_file.suffix}"))
                    except Exception:
                        pass
                    log_file.write_text("", encoding="utf-8")
                    cleared.append(name)
            return {"success": True, "cleared": cleared}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def save_config(self, config_data):
        # Older callers supply a complete snapshot.
        return self._commit_panel_settings(config_data, None)

    def save_config_patch(self, changes, before=None):
        if not isinstance(changes, dict) or not isinstance(before, (dict, type(None))):
            raise ValueError("Invalid settings edit.")
        return self._commit_panel_settings(changes, before or {})

    def _commit_panel_settings(self, changes, before):
        with _panel_commit_lock:
            current = dict(self.get_config())
            changes = changes if isinstance(changes, dict) else {}
            if "fishing_on_spot" in changes:
                mode = changes["fishing_on_spot"]
                if not isinstance(mode, bool):
                    raise ValueError("Choose on or off.")
                if mode != bool(current.get("fishing_on_spot")) and self.get_macro_status() != "STOPPED":
                    raise RuntimeError("Stop the macro before changing fishing modes.")
            cfg = dict(current)
            for key, value in changes.items():
                cfg[key] = value if before is None else merge_view_edit(current.get(key), before.get(key, {}), value)
            protected = {"biome_counts", "merchant_counts", "session_time", "session_window_start", "macro_last_start",
                         "_calibration_meta", "_calibration_source", "_calibration_reference_rect", "_calibration_runtime_rect",
                         "calibration_preset_mode", "calibration_preset_resolution", "calibration_preset_scale"}
            protected.update(self._calibration_payload())
            for key in protected:
                if key in current:
                    cfg[key] = current[key]
                else:
                    cfg.pop(key, None)
            from biome_tracker.defaults import normalize_game_load_seconds, normalize_crafting_settings, normalize_panel_sound_volume
            old_cap = normalize_sol_book_cache_mb(current.get("sol_book_media_cache_mb"))
            cfg["sol_book_media_cache_mb"] = normalize_sol_book_cache_mb(cfg.get("sol_book_media_cache_mb"))
            cfg["panel_effect_quality"] = normalize_panel_effect_quality(cfg.get("panel_effect_quality"))
            cfg["panel_sounds_enabled"] = cfg.get("panel_sounds_enabled", True) is True
            cfg["panel_sound_volume"] = normalize_panel_sound_volume(cfg.get("panel_sound_volume"))
            cfg["reconnect_game_wait_seconds"] = normalize_game_load_seconds(cfg.get("reconnect_game_wait_seconds"))
            normalize_crafting_settings(cfg)
            if "webhook_url" in changes or "webhook_urls" in changes:
                urls = parse_webhook_urls(changes.get("webhook_url", changes.get("webhook_urls")))
                cfg["webhook_url"] = cfg["webhook_urls"] = urls
            for key in ("webhook_rare_join_only_urls", "webhook_disabled_urls"):
                if key in changes:
                    cfg[key] = normalize_webhook_join_restrictions(cfg[key])
            if "auto_pop_biomes" in changes or before is None:
                biomes = getattr(self._tracker, "biome_data", None)
                cfg["auto_pop_biomes"] = normalize_auto_pop_biomes(cfg, biome_names=list(biomes) if isinstance(biomes, dict) else [])
            updates = {k: v for k, v in cfg.items() if k not in protected and
                       (k not in current or current[k] != v or (before is None and k in changes))}
            if not updates:
                return {"success": True}
            refresh_webhooks = any(cfg.get(k) != current.get(k) for k in (
                "webhook_url", "webhook_urls", "webhook_disabled_urls", "webhook_rare_join_only_urls"))
            fishing_changed = any(cfg.get(k) != current.get(k) for k in ("enable_idle_mode", "fishing_mode"))
            potion_turned_on = bool(cfg.get("enable_potion_crafting") and not current.get("enable_potion_crafting"))
            anti_afk_started = bool(cfg.get("anti_afk") and not current.get("anti_afk"))
            if save_config(updates) is False:
                raise OSError("Could not write EndSol settings. Check free disk space and folder permissions.")
            if updates.get("custom_theme_data"):
                # The profile is authoritative; keep its merged palette as a local fallback.
                result = self.save_theme_file(updates["custom_theme_data"])
                if not result.get("success"):
                    print("[Theme] Could not update themes/endsol-theme.json", flush=True)
            if self._tracker:
                if not isinstance(getattr(self._tracker, "config", None), dict):
                    self._tracker.config = {}
                self._tracker.config.update(updates)
                if refresh_webhooks:
                    self._tracker.webhook_urls = list(cfg.get("webhook_url") or cfg.get("webhook_urls") or [])

        # Keep network probes and worker start/stop outside the settings transaction.
        if self._tracker:
            if (getattr(self._tracker, "remote_worker_running", False)
                    and any(current.get(key) != cfg.get(key) for key in
                            ("remote_access_enabled", "remote_bot_token", "remote_allowed_user_id"))):
                self._tracker.stop_remote_bot()
            if refresh_webhooks:
                try:
                    self._tracker.refresh_active_webhook_channels(force=True)
                except Exception:
                    pass
            if self._tracker.detection_running:
                if fishing_changed:
                    if self._is_fishing_mode_enabled():
                        self._start_fishing_worker()
                    else:
                        self._stop_fishing_worker()
                        try: self._tracker.start_potion_crafting()
                        except Exception: pass
                elif potion_turned_on and not self._is_fishing_mode_enabled():
                    try: self._tracker.start_potion_crafting()
                    except Exception: pass
                if anti_afk_started:
                    try:
                        threading.Thread(target=self._tracker.perform_anti_afk_action, daemon=True).start()
                    except Exception:
                        pass
        if cfg["sol_book_media_cache_mb"] < old_cap:
            self._enforce_media_cache_cap()
        return {"success": True}

    def import_config(self):
        try:
            if not self._window:
                return {"success": False, "error": "Window not available"}

            result = self._window.create_file_dialog(
                webview.FileDialog.OPEN, allow_multiple=False,
                file_types=("JSON Files (*.json)",),
            )
            if not result:
                return {"success": False, "error": "No file selected"}

            path = result[0] if isinstance(result, (list, tuple)) else result
            with open(path, "r", encoding="utf-8-sig") as f:
                imported = json.loads(f.read())
            if not isinstance(imported, dict):
                return {"success": False, "error": "Invalid config file: must be a JSON object"}

            if imported.get("format") == "EndSolMacroProfile":
                imported = imported.get("config")
            imported, _ = self._replace_settings(imported, "import")
            return {"success": True, "config": imported}
        except json.JSONDecodeError:
            return {"success": False, "error": "Invalid JSON file"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def close_window(self):
        if self._tracker:
            with self._tracker.lock:
                token = getattr(self, "_scheduled_app_handoff", None)
                if token:
                    from biome_tracker.app_restart import take_handoff
                    take_handoff(APPDATA_BASE, token)
                    self._scheduled_app_handoff = None
            self._tracker._spot_fishing_closing = True
            ticket = getattr(self._tracker, "_remote_idle_ticket", None)
            if ticket is not None:
                ticket.set()
        self._stop_fishing_worker()
        if self._window:
            try:
                self._window.destroy()
            except Exception:
                pass
        
        def delayed_exit():
            # Normal window teardown flushes the last report (up to 3s).
            # Only cut off a GUI process that failed to exit on its own.
            time.sleep(5)
            os._exit(0)
        threading.Thread(target=delayed_exit, daemon=True).start()
        return {"success": True}

    def minimize_window(self):
        if self._window:
            self._window.minimize()

    def toggle_maximize_window(self):
        if self._window:
            self._window.toggle_fullscreen()

    def set_always_on_top(self, enabled: bool):
        if self._window:
            try:
                hwnd = None
                if hasattr(self._window.gui, 'hwnd'):
                     hwnd = self._window.gui.hwnd
                else:
                     hwnd = win32gui.FindWindow(None, self._window.title)
                     
                if hwnd:
                     flag = win32con.HWND_TOPMOST if enabled else win32con.HWND_NOTOPMOST
                     win32gui.SetWindowPos(hwnd, flag, 0, 0, 0, 0,
                                           win32con.SWP_NOMOVE | win32con.SWP_NOSIZE)
            except Exception as e:
                print(f"Failed to set always on top via win32gui: {e}")
                self._window.on_top = enabled

    def open_url(self, url: str):
        webbrowser.open(url)

    def get_macro_status(self):
        # The watcher keeps detection_running set to preserve the same run and cooldowns.
        if getattr(self._tracker, "is_offline_waiting", lambda: False)() is True:
            return "OFFLINE"
        if (getattr(self._tracker, "detection_running", False)
                and (isinstance(getattr(self._tracker, "_reconnect_wait", None), tuple)
                     or getattr(self._tracker, "_reconnect_in_progress", False) is True)):
            return "REJOIN_WAIT"
        if (getattr(self._tracker, "detection_running", False)
                or getattr(self._tracker, "_spot_fishing_active", False)):
            return "RUNNING"
        if getattr(self._tracker, "_panel_start_ticket", None) is not None:
            return "STARTING"
        return "STOPPED"

    def get_network_status(self, force: bool = False):
        """Cheap connectivity snapshot for the header pill.

        Cached for a few seconds inside base_support, so polling from the
        panel never turns into a stream of requests."""
        try:
            from biome_tracker.base_support import quick_network_status
            return quick_network_status(force=bool(force))
        except Exception:
            return {"online": False, "latency_ms": None, "host": "", "checked_at": 0, "cached": False}

    def get_app_readiness(self):
        """Backend readiness for the loading gate.

        The panel must not accept input until the tracker exists and the
        config is loaded; the old frontend guessed this from the update
        banner, which appears much later than the backend is usable."""
        ready = bool(getattr(self, "_app_ready", None) and self._app_ready.is_set())
        tracker = self._tracker
        has_config = bool(tracker is not None and isinstance(getattr(tracker, "config", None), dict) and tracker.config)
        return {
            "ready": bool(ready and has_config),
            "stage": getattr(self, "_app_stage", "Init"),
            "tracker": tracker is not None,
            "config": has_config,
            "version": current_version,
            "webview_gpu_allowed": _webview_gpu_allowed,
        }

    def mark_app_ready(self, stage: str = "Ready"):
        self._app_stage = stage
        try:
            self._app_ready.set()
        except Exception:
            pass


    def get_macro_version(self):
        return current_release_tag

    def _setup_emergency_server(self):
        import secrets

        panel_token = secrets.token_urlsafe(32)

        class SafeModeHandler(BaseHTTPRequestHandler):
            api = self

            def _host_ok(self):
                # DNS-rebinding defense: only accept requests addressed to the
                # loopback port we are listening on.
                host = (self.headers.get("Host") or "").strip().lower()
                return host in ("127.0.0.1:%d" % self.server.server_port,
                                "localhost:%d" % self.server.server_port)

            def do_GET(self):
                if not self._host_ok():
                    self.send_response(403)
                    self.end_headers()
                    return
                if self.path == "/health":
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b"OK")
                elif self.path.startswith("/media/"):
                    # Cached Fandom media (the Sol's Book gallery/player).
                    # file:// URLs are blocked from an http:// page — that is
                    # exactly why every GIF failed to load in Browser/Safe
                    # mode while the API itself worked fine.
                    raw_name = self.path.split("?")[0][len("/media/"):]
                    base_name = os.path.basename(urllib.parse.unquote(raw_name).replace("\\", "/"))
                    media_root = os.path.realpath(self.api._media_cache_dir())
                    full = os.path.realpath(os.path.join(media_root, base_name))
                    if (not re.fullmatch(r"[a-f0-9]{40}(?:_t\d+)?\.(?:gif|png|jpe?g|webp|bmp|avif|mp4|webm|mov|ogv|ogg|oga|mp3|wav)", base_name)
                            or raw_name != base_name or not full.startswith(media_root + os.sep)
                            or not os.path.isfile(full)):
                        self.send_response(404)
                        self.end_headers()
                        return
                    ext = os.path.splitext(base_name)[1].lower()
                    ctype = {
                        ".gif": "image/gif", ".png": "image/png", ".jpg": "image/jpeg",
                        ".jpeg": "image/jpeg", ".webp": "image/webp", ".bmp": "image/bmp",
                        ".avif": "image/avif", ".mp4": "video/mp4", ".webm": "video/webm",
                        ".mov": "video/quicktime", ".ogv": "video/ogg", ".ogg": "audio/ogg",
                        ".oga": "audio/ogg", ".mp3": "audio/mpeg", ".wav": "audio/wav",
                    }.get(ext, "application/octet-stream")
                    size = os.path.getsize(full)
                    start, end = 0, size - 1
                    range_header = self.headers.get("Range")
                    if range_header:
                        match = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header.strip())
                        if not match or not any(match.groups()) or not size:
                            self.send_response(416)
                            self.send_header("Content-Range", f"bytes */{size}")
                            self.end_headers()
                            return
                        first, last = match.groups()
                        if first:
                            start = int(first)
                            end = min(int(last), size - 1) if last else size - 1
                        else:
                            suffix = int(last)
                            start = max(0, size - suffix)
                        if start >= size or start > end:
                            self.send_response(416)
                            self.send_header("Content-Range", f"bytes */{size}")
                            self.end_headers()
                            return
                    self.send_response(206 if range_header else 200)
                    self.send_header("Content-type", ctype)
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.send_header("Content-Security-Policy", "default-src 'none'; sandbox")
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Length", str(max(0, end - start + 1)))
                    if range_header:
                        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                    self.send_header("Cache-Control", "max-age=31536000, immutable")
                    self.end_headers()
                    try:
                        with open(full, "rb") as f:
                            f.seek(start)
                            remaining = end - start + 1
                            while remaining > 0:
                                chunk = f.read(min(remaining, 64 * 1024))
                                if not chunk:
                                    break
                                self.wfile.write(chunk)
                                remaining -= len(chunk)
                    except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                        pass
                else:
                    # Serve files from any valid dist directory
                    file_path = self.path.split('?')[0].lstrip('/')
                    if not file_path or file_path == 'index.html':
                        file_path = 'index.html'
                    # Path-traversal guard: normalize and stay inside dist dirs.
                    safe_rel = os.path.normpath(file_path.replace("\\", "/").replace("/", os.sep))
                    if safe_rel.startswith("..") or os.path.isabs(safe_rel):
                        self.send_response(404)
                        self.end_headers()
                        return
                    file_path = safe_rel

                    found_full_path = None
                    for dist_dir in _get_frontend_dist_dirs():
                        base = os.path.realpath(dist_dir)
                        full_path = os.path.realpath(os.path.join(base, file_path))
                        if not (full_path == base or full_path.startswith(base + os.sep)):
                            continue
                        if os.path.isfile(full_path):
                            found_full_path = full_path
                            break
                    
                    if found_full_path:
                        self.send_response(200)
                        if file_path.endswith('.js'): self.send_header('Content-type', 'application/javascript')
                        elif file_path.endswith('.css'): self.send_header('Content-type', 'text/css')
                        elif file_path.endswith('.html'): self.send_header('Content-type', 'text/html')
                        self.end_headers()
                        with open(found_full_path, 'rb') as f:
                            self.wfile.write(f.read())
                    else:
                        self.send_response(404)
                        self.end_headers()

            # Methods that must never be reachable over plain HTTP (local
            # failsafe API): they download/execute files, wipe settings,
            # import arbitrary files, spam webhooks or manage Roblox accounts.
            _API_HTTP_DENY = {
                "apply_update", "import_config", "import_calibration_file",
                "import_theme_file", "reset_config_to_defaults", "close_window",
                "request_local_reset", "cancel_local_reset",
                "test_webhook", "sim_notify_discord", "dismiss_developer_notice",
                "set_remote_access", "restart_remote_bot",
                "start_remote_bot", "stop_remote_bot",
                "launcher_start_login", "launcher_launch_account",
                "launcher_remove_account", "launcher_cancel_login",
                "launcher_set_own_server",
                "preview_support_report", "save_support_report",
            }

            def do_POST(self):
                host = (self.headers.get("Host") or "").strip().lower()
                origin = self.headers.get("Origin")
                token = self.headers.get("X-EndSol-Panel") or ""
                if (not self._host_ok()
                        or (origin is not None and origin != f"http://{host}")
                        or not token.isascii()
                        or not secrets.compare_digest(token, panel_token)):
                    self.send_error(403)
                    return

                if not self.path.startswith("/api/"):
                    self.send_error(404)
                    return
                method_name = self.path[len("/api/"):]
                if (not re.fullmatch(r"[a-z][a-z0-9_]*", method_name, re.ASCII)
                        or method_name in self._API_HTTP_DENY):
                    self.send_error(403)
                    return
                method = getattr(self.api, method_name, None)
                if not callable(method):
                    self.send_error(404)
                    return
                if self.headers.get_content_type() != "application/json" or self.headers.get("Transfer-Encoding"):
                    self.send_error(415)
                    return
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 0 < size <= 2 * 1024 * 1024:
                        self.send_error(413)
                        return
                    args = json.loads(self.rfile.read(size))
                except (ValueError, UnicodeError):
                    self.send_error(400)
                    return
                if not isinstance(args, (list, dict)):
                    self.send_error(400)
                    return
                try:
                    result = method(*args) if isinstance(args, list) else method(**args)
                    data = json.dumps(result).encode("utf-8")
                except Exception as error:
                    print(f"[Browser panel] {method_name} failed: {type(error).__name__}")
                    self.send_error(500)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

            def do_OPTIONS(self):
                # No CORS headers on purpose: the failsafe UI is same-origin
                # (served by this very server), cross-origin pages must be
                # blocked (they used to get Access-Control-Allow-Origin: *).
                self.send_response(403)
                self.end_headers()

            def log_message(self, format, *args): pass

        class PanelServer(ThreadingHTTPServer):
            def handle_error(self, request, client_address):
                error = sys.exc_info()[1]
                if not isinstance(error, (BrokenPipeError, ConnectionAbortedError, ConnectionResetError)):
                    super().handle_error(request, client_address)

        try:
            server = PanelServer(("127.0.0.1", 0), SafeModeHandler)
        except OSError as e:
            print(f"Browser mode server failed: {e}")
            return
        self.emergency_port = server.server_port
        self._emergency_panel_token = panel_token
        print(f"Browser mode running on http://127.0.0.1:{self.emergency_port}")
        threading.Thread(target=server.serve_forever, daemon=True).start()

    def _setup_emergency_hotkey(self):
        def trigger():
            token = getattr(self, "_emergency_panel_token", "")
            if not token:
                return
            print("Emergency UI Triggered! Hiding main window...")
            if hasattr(self, '_window') and self._window:
                try:
                    self._window.hide()
                    print("Main window hidden.")
                except Exception as e:
                    print(f"Note: Could not hide window: {e}")

            url = f"http://127.0.0.1:{self.emergency_port}/index.html?safe_mode=1#panel={token}"
            webbrowser.open(url)
            print("Emergency UI opened in browser.")

        # The ``keyboard`` package installs a global low-level hook. Even with
        # one hotkey that hook can add latency to key-down/key-up delivery on
        # some systems. Use the Windows message-based hotkey API instead; it
        # does not intercept or suppress ordinary keyboard input.
        if os.name != "nt":
            return
        def _native_hotkey_loop():
            try:
                from ctypes import wintypes
                MOD_CONTROL = 0x0002
                MOD_SHIFT = 0x0004
                VK_F10 = 0x79
                HOTKEY_ID = 0x454E44
                user32 = ctypes.windll.user32
                if not user32.RegisterHotKey(None, HOTKEY_ID, MOD_CONTROL | MOD_SHIFT, VK_F10):
                    print("[Hotkey] Native emergency hotkey registration failed; no global keyboard hook installed.")
                    return
                msg = wintypes.MSG()
                try:
                    while True:
                        result = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                        if result <= 0:
                            break
                        if msg.message == 0x0312 and msg.wParam == HOTKEY_ID:
                            trigger()
                finally:
                    user32.UnregisterHotKey(None, HOTKEY_ID)
            except Exception as e:
                print(f"[Hotkey] Native emergency hotkey unavailable: {e}")
        threading.Thread(target=_native_hotkey_loop, name="NativeEmergencyHotkey", daemon=True).start()

    def get_active_modules(self):
        if not self._tracker: return {}
        t = self._tracker
        cfg = t.config
        
        if cfg.get("fishing_on_spot") is True or getattr(t, "_spot_fishing_active", False):
            active = bool(getattr(t, "_spot_fishing_active", False))
            return {
                "modules": {"Fish in place": {"active": active, "enabled": True}},
                "spot_status": getattr(t, "_spot_fishing_status", "") if active else "",
                "incompatibilities": [],
                "rejoin_in_seconds": None,
            }
        modules = {}
        status = self.get_macro_status()
        offline = status == "OFFLINE"
        waiting = status == "REJOIN_WAIT"
        det = t.detection_running and not offline and not waiting
        idle = _cfg_bool(cfg, "enable_idle_mode")
        scheduled = det and not idle
        fishing_active = det and self._is_fishing_mode_enabled()
        fishing = _cfg_bool(cfg, "fishing_mode")
        auto_rejoin = _cfg_bool(cfg, "auto_reconnect")
        merchant_limbo = _cfg_bool(cfg, "merchant_teleporter") and _cfg_bool(cfg, "auto_merchant_in_limbo")
        from biome_tracker.rejoin_schedule import schedule_key, valid_rejoin_destination
        timed_rejoin = schedule_key(cfg) is not None
        rejoin_ready = timed_rejoin and valid_rejoin_destination(cfg.get("private_server_link"))
        clock = getattr(t, "_rejoin_schedule", None)
        remaining = clock.remaining(cfg) if clock and scheduled and rejoin_ready else None
        can_shop = _cfg_bool(cfg, "merchant_teleporter") or (
            fishing and _cfg_bool(cfg, "fishing_use_merchant_every_x_fish"))
        exchange = can_shop and _cfg_bool(cfg, "enable_jester_exchange")
        pop_entries = cfg.get("auto_pop_biomes")
        auto_pop = isinstance(pop_entries, dict) and any(
            name != "NORMAL" and isinstance(entry, dict) and entry.get("enabled")
            and t._build_auto_pop_buffs_to_use(entry.get("buffs"), entry.get("order"))
            for name, entry in pop_entries.items()
        )
        webhooks_enabled = bool(t.get_webhook_list())
        
        categories = {
            "Core Features": {
                "Biome Detection": {"active": det, "enabled": True},
                "Aura Detection": {"active": det and _cfg_bool(cfg, "enable_aura_detection"), "enabled": _cfg_bool(cfg, "enable_aura_detection")},
                "Macro Idle Mode": {"active": det and idle, "enabled": idle},
                "Anti-AFK": {"active": det and _cfg_bool(cfg, "anti_afk", True), "enabled": _cfg_bool(cfg, "anti_afk", True)},
                "Auto Reconnect": {"active": det and auto_rejoin, "enabled": auto_rejoin},
                "Scheduled Rejoin": {"active": scheduled and rejoin_ready, "enabled": timed_rejoin},
                "OCR Failsafe": {"active": det and _cfg_bool(cfg, "enable_ocr_failsafe"), "enabled": _cfg_bool(cfg, "enable_ocr_failsafe")},
                "Remote Control (Discord)": {"active": bool(getattr(t, "_remote_bot_running", False)), "enabled": _cfg_bool(cfg, "remote_access_enabled")},
                "Discord Webhooks": {"active": det and webhooks_enabled, "enabled": webhooks_enabled},
                "Auto Start on Idle": {"active": det and _cfg_bool(cfg, "auto_start_on_idle"), "enabled": _cfg_bool(cfg, "auto_start_on_idle")},
                "Auto Roll In Biome": {"active": scheduled and _cfg_bool(cfg, "auto_roll_biome_enabled"), "enabled": _cfg_bool(cfg, "auto_roll_biome_enabled")},
                "Rare Biome Confirmation Popup": {"active": scheduled and _cfg_bool(cfg, "rare_biome_confirmation_popup"), "enabled": _cfg_bool(cfg, "rare_biome_confirmation_popup")},
            },
            "Fishing": {
                "Fishing Mode": {"active": fishing_active, "enabled": _cfg_bool(cfg, "fishing_mode")},
                "Fishing Selling": {"active": fishing_active and _cfg_bool(cfg, "fishing_enable_selling"), "enabled": fishing and _cfg_bool(cfg, "fishing_enable_selling")},
                "Fishing Failsafe (rejoin)": {"active": fishing_active and auto_rejoin and _cfg_bool(cfg, "fishing_failsafe_rejoin"), "enabled": fishing and auto_rejoin and _cfg_bool(cfg, "fishing_failsafe_rejoin")},
                # Consolidated: merchant runs (plain + OCR) and BR/SC biome-item
                # sequences are sub-options of the fishing loop, not standalone
                # modules - they previously flooded the module list.
                "Fishing Merchant / Biome Items": {
                    "active": fishing_active and (
                        _cfg_bool(cfg, "fishing_use_merchant_every_x_fish")
                        or _cfg_bool(cfg, "fishing_use_merchant_ocr_every_x_fish")
                        or _cfg_bool(cfg, "fishing_use_br_sc_every_x_fish")
                    ),
                    "enabled": _cfg_bool(cfg, "fishing_mode") and (
                        _cfg_bool(cfg, "fishing_use_merchant_every_x_fish")
                        or _cfg_bool(cfg, "fishing_use_merchant_ocr_every_x_fish")
                        or _cfg_bool(cfg, "fishing_use_br_sc_every_x_fish")
                    ),
                },
            },
            "Multi-Instances": {
                "Multi-Instances Mode": {"active": det and _cfg_bool(cfg, "multiple_instances_enabled"), "enabled": _cfg_bool(cfg, "multiple_instances_enabled")},
                "Secondary Anti-AFK": {"active": det and _cfg_bool(cfg, "multiple_instances_enabled"), "enabled": _cfg_bool(cfg, "multiple_instances_enabled")},
                "Instance Alerts": {"active": det and _cfg_bool(cfg, "multiple_instances_enabled") and _cfg_bool(cfg, "multi_instance_alerts"), "enabled": _cfg_bool(cfg, "multiple_instances_enabled") and _cfg_bool(cfg, "multi_instance_alerts")},
                "Main Window Pin": {"active": _cfg_bool(cfg, "multiple_instances_enabled") and bool(cfg.get("multi_instance_main_pid", 0)), "enabled": _cfg_bool(cfg, "multiple_instances_enabled")},
            },
            "Mini-Games & Quests": {
                "Memory Match": {"active": scheduled and _cfg_bool(cfg, "memory_match_enabled"), "enabled": _cfg_bool(cfg, "memory_match_enabled")},
                "Quest Board": {"active": scheduled and _cfg_bool(cfg, "quest_board_enabled"), "enabled": _cfg_bool(cfg, "quest_board_enabled")},
                "Daily Check-In": {"active": scheduled and _cfg_bool(cfg, "collect_daily_event_checkin"), "enabled": _cfg_bool(cfg, "collect_daily_event_checkin")},
            },
            "Pathing & Movement": {
                "Eden Path": {"active": bool(getattr(t, "_eden_running", False)), "enabled": _cfg_bool(cfg, "go_to_eden_spawn")},
                "Eden Detection": {"active": det and _cfg_bool(cfg, "eden_detection"), "enabled": _cfg_bool(cfg, "eden_detection")},
                "Auto Eden Contract": {"active": bool(getattr(t, "_eden_running", False)) and _cfg_bool(cfg, "auto_eden_contract"), "enabled": _cfg_bool(cfg, "auto_eden_contract")},
                "Basic Obby": {"active": bool(getattr(t, "_obby_running", False)), "enabled": _cfg_bool(cfg, "enable_obby_path") or _cfg_bool(cfg, "enable_auto_obby")},
                "Reset on Rare Biomes": {"active": det and _cfg_bool(cfg, "reset_on_rare"), "enabled": _cfg_bool(cfg, "reset_on_rare")},
                "Teleport Back to Limbo": {"active": det and _cfg_bool(cfg, "teleport_back_to_limbo"), "enabled": _cfg_bool(cfg, "teleport_back_to_limbo")},
                "Auto Roblox Fullscreen": {"active": scheduled and _cfg_bool(cfg, "auto_roblox_fullscreen"), "enabled": _cfg_bool(cfg, "auto_roblox_fullscreen")},
                "Auto Chat Close": {"active": det and _cfg_bool(cfg, "auto_chat_close"), "enabled": _cfg_bool(cfg, "auto_chat_close")},
            },
            "Item Usage & Buffs": {
                "Auto Pop Buff": {"active": auto_pop and bool(getattr(t, "auto_pop_state", False)), "enabled": auto_pop},
                "Biome Randomizer": {"active": bool(getattr(t, "_br_sc_running", False)) and _cfg_bool(cfg, "biome_randomizer"), "enabled": _cfg_bool(cfg, "biome_randomizer")},
                "Strange Controller": {"active": bool(getattr(t, "_br_sc_running", False)) and _cfg_bool(cfg, "strange_controller"), "enabled": _cfg_bool(cfg, "strange_controller")},
                "Biome Selector": {"active": bool(getattr(t, "_bs_running", False)), "enabled": _cfg_bool(cfg, "fishing_use_bs_every_x_fish" if fishing else "biome_selector")},
                "Float Aura": {"active": det and _cfg_bool(cfg, "use_float_aura"), "enabled": _cfg_bool(cfg, "use_float_aura")},
            },
            "Merchants & Economy": {
                "Auto Merchant": {"active": bool(getattr(t, "on_auto_merchant_state", False)), "enabled": _cfg_bool(cfg, "merchant_teleporter")},
                "Merchant OCR": {"active": det and _cfg_bool(cfg, "merchant_ocr"), "enabled": _cfg_bool(cfg, "merchant_ocr")},
                "Auto Merchant in Limbo": {"active": scheduled and merchant_limbo and not fishing_active, "enabled": merchant_limbo},
                "Jester Exchange": {"active": exchange and bool(getattr(t, "_jester_exchange_running", False)), "enabled": exchange},
                "Daily Quests": {"active": det and _cfg_bool(cfg, "auto_claim_daily_quests"), "enabled": _cfg_bool(cfg, "auto_claim_daily_quests")},
            },
            "Crafting": {
                "Potion Crafting": {"active": bool(getattr(t, "_potion_thread_active", False)), "enabled": _cfg_bool(cfg, "enable_potion_crafting")},
                "Auto Jake Craft": {"active": bool(getattr(t, "_jake_crafting", False)), "enabled": _cfg_bool(cfg, "enable_jake_craft")},
                "Potion Switching": {"active": scheduled and not fishing_active and _cfg_bool(cfg, "enable_potion_switching") and _cfg_bool(cfg, "enable_potion_crafting"), "enabled": _cfg_bool(cfg, "enable_potion_crafting") and _cfg_bool(cfg, "enable_potion_switching")},
            },
            "Recording & Screenshots": {
                "Aura Recording": {"active": det and _cfg_bool(cfg, "enable_aura_record"), "enabled": _cfg_bool(cfg, "enable_aura_record")},
                "Aura Screenshot": {"active": det and not fishing_active and webhooks_enabled
                                   and _cfg_bool(cfg, "enable_aura_detection") and _cfg_bool(cfg, "aura_detection_screenshot"),
                                   "enabled": _cfg_bool(cfg, "aura_detection_screenshot")},
                "Rare Biome Recording": {"active": det and _cfg_bool(cfg, "record_rare_biome"), "enabled": _cfg_bool(cfg, "record_rare_biome")},
                "Rare Biome Screenshot": {"active": det and _cfg_bool(cfg, "rare_biome_screenshot"), "enabled": _cfg_bool(cfg, "rare_biome_screenshot")},
                "Periodic Aura Screenshot": {"active": det and _cfg_bool(cfg, "periodical_aura_screenshot"), "enabled": _cfg_bool(cfg, "periodical_aura_screenshot")},
                "Periodic Inventory Screenshot": {"active": det and _cfg_bool(cfg, "periodical_inventory_screenshot"), "enabled": _cfg_bool(cfg, "periodical_inventory_screenshot")},
            }
        }
        
        for cat_name, cat_modules in categories.items():
            for mod_name, mod_data in cat_modules.items():
                modules[mod_name] = mod_data
                
        incompatibilities = []
        if idle:
            incompatibilities.append("Idle Mode pauses scheduled game actions until you turn it off.")
        if timed_rejoin and not rejoin_ready:
            incompatibilities.append("Scheduled Rejoin needs a valid Roblox private server link.")

        if _cfg_bool(cfg, "multiple_instances_enabled"):
            incompatibilities.extend([
                "Multiple-Instances mode: all full features (detector, fishing, actions) run on the selected MAIN window only.",
                "Secondary windows receive Anti-AFK jumps (only in free windows of the main cycle) and log-based alerts.",
            ])
        
        if _cfg_bool(cfg, "go_to_eden_spawn") and _cfg_bool(cfg, "fishing_mode"):
            incompatibilities.append("Conflict: Both Eden Path and Fishing Mode are enabled. Fishing will take priority unless blocked.")

        if _cfg_bool(cfg, "enable_potion_crafting") and _cfg_bool(cfg, "fishing_mode"):
            incompatibilities.append("Fishing takes priority over Potion Crafting while Fishing Mode is active.")
        if (_cfg_bool(cfg, "enable_jake_craft") and cfg.get("jake_craft_mode") == "full"
                and (_cfg_bool(cfg, "fishing_mode") or (
                    _cfg_bool(cfg, "enable_potion_crafting") and cfg.get("potion_occupancy") != "partial"))):
            incompatibilities.append("Full busy Jake Craft waits for Fishing Mode and full-time Potion Crafting.")

        return {
            "modules": modules,
            "rejoin_in_seconds": remaining,
            "offline_waiting": offline,
            "rejoin_waiting": waiting,
            "rejoin_player_verified": waiting and bool(getattr(t, "_reconnect_bound_player", None)),
            "incompatibilities": incompatibilities
        }

    def get_runtime_diagnostics(self):
        """Return read-only runtime checks for troubleshooting without changing macro state."""
        t = self._tracker
        cfg = getattr(t, "config", {}) if t else {}
        roblox_processes = []
        try:
            from biome_tracker.base_support import is_roblox_process
            for proc in psutil.process_iter(["pid", "name", "exe"]):
                if is_roblox_process(proc.info):
                    roblox_processes.append({"pid": int(proc.info["pid"]), "name": str(proc.info.get("name") or "")})
        except Exception:
            pass
        log_file = None
        try:
            selected = t.get_latest_log_file() if t else None
            if selected:
                latest = Path(selected)
                stat = latest.stat()
                log_file = {"name": latest.name, "size": stat.st_size, "modified": datetime.fromtimestamp(stat.st_mtime).isoformat()}
        except Exception:
            pass
        rect = None
        try:
            rect = self._calibration_client_rect()
        except Exception:
            pass
        reference = cfg.get("_calibration_reference_rect") or cfg.get("_calibration_runtime_rect")
        return {
            "roblox": {"processes": roblox_processes, "window_found": bool(rect), "client_rect": list(rect) if rect else None},
            "macro": {"running": bool(getattr(t, "detection_running", False) or getattr(t, "_spot_fishing_active", False) is True),
                      "idle_mode": bool(cfg.get("enable_idle_mode") and cfg.get("fishing_on_spot") is not True)},
            "logs": {"directory": str(getattr(t, "logs_dir", "")) if t else "", "latest": log_file},
            "calibration": {"reference_rect": reference, "mismatch": getattr(t, "_calibration_mismatch", None)},
        }

    def get_daily_activity_history(self):
        tracker = self._tracker
        if sys.platform != "win32" or not tracker:
            return {"days": []}
        return {"days": tracker.daily_activity_history()}

    def collect_daily_event_now(self):
        """Manual Daily Rewards claim (test button). Runs via the action scheduler."""
        import time as _time

        tracker = getattr(self, "_tracker", None)
        if tracker is None:
            return {"success": False, "reason": "Macro core is not running yet."}
        if not getattr(tracker, "_action_scheduler", None):
            return {"success": False, "reason": "Action scheduler is not initialized."}
        result_box = {"result": None}

        def _wrapped():
            try:
                result_box["result"] = tracker._claim_daily_event_checkin(manual=True)
            except Exception as exc:
                result_box["result"] = {"success": False, "reason": f"Claim error: {exc}"}

        try:
            tracker._action_scheduler.enqueue_action(
                _wrapped, name="daily_event_checkin_manual", priority=3
            )
        except Exception as exc:
            return {"success": False, "reason": f"Could not enqueue the claim: {exc}"}

        deadline = _time.time() + 45
        while _time.time() < deadline and result_box["result"] is None:
            _time.sleep(0.25)
        return result_box["result"] or {
            "success": False,
            "reason": "Timed out waiting for the claim action (is Roblox running and focused?).",
        }

    def set_remote_access(self, enabled):
        """Start/stop the remote Discord bot from the React panel."""
        if enabled and getattr(self._tracker, "_spot_fishing_active", False):
            return {"success": False, "reason": "Discord is paused while fishing in place."}
        tracker = getattr(self, "_tracker", None)
        if tracker is None or not isinstance(getattr(tracker, "config", None), dict):
            return {"success": False, "reason": "Macro core is not running yet."}
        try:
            if not isinstance(enabled, bool):
                return {"success": False, "reason": "Choose on or off."}
            if tracker.config.get("remote_access_enabled") is not enabled:
                self.save_config_patch({"remote_access_enabled": enabled})
            if enabled:
                return tracker.start_remote_bot()
            tracker.stop_remote_bot()
            return {"success": True, "running": False}
        except Exception as exc:
            return {"success": False, "reason": f"Remote access could not be changed ({type(exc).__name__})."}

    def get_remote_bot_status(self):
        """Live Discord-bot status for the Remote Access page."""
        tracker = getattr(self, "_tracker", None)
        if tracker is None or not hasattr(tracker, "get_remote_bot_status"):
            return {"running": False, "enabled": False, "core": False}
        try:
            status = tracker.get_remote_bot_status()
            status["core"] = True
            return status
        except Exception:
            return {"running": False, "enabled": False, "core": True}

    def restart_remote_bot(self):
        """Force-restart the Discord bot (fresh gateway session)."""
        if getattr(self._tracker, "_spot_fishing_active", False):
            return {"success": False, "reason": "Discord is paused while fishing in place."}
        tracker = getattr(self, "_tracker", None)
        if tracker is None or not hasattr(tracker, "restart_remote_bot"):
            return {"success": False, "reason": "Macro core is not running yet."}
        try:
            return tracker.restart_remote_bot()
        except Exception as exc:
            return {"success": False, "reason": f"Restart failed ({type(exc).__name__})."}

    def reset_daily_event_claim(self):
        """Clear the stored claim date so the next 00:00 UTC reset re-collects."""
        tracker = getattr(self, "_tracker", None)
        if tracker is None or not isinstance(getattr(tracker, "config", None), dict):
            return {"success": False, "reason": "Macro core is not running yet."}
        try:
            tracker.config["daily_event_claimed_date"] = ""
            tracker.save_config()
            self._emit_config_update()
            return {
                "success": True,
                "claimed_date": "",
                "message": "Claim date reset — the macro will collect again at the next daily reset (00:00 UTC).",
            }
        except Exception as exc:
            return {"success": False, "reason": f"Reset failed: {exc}"}

    # Keep connection data and the link restrictions attached to its webhooks.
    _RESET_PRESERVED_KEYS = ("webhook_url", "webhook_urls", "webhook_rare_join_only_urls", "webhook_disabled_urls", "multi_instance_webhook_url",
                             "remote_bot_token", "remote_allowed_user_id")

    def reset_config_to_defaults(self):
        """Reset the ACTIVE config to app defaults.

        Keep one backup and replace the active config before reloading it.
        """
        tracker = getattr(self, "_tracker", None)
        if tracker is None or not isinstance(getattr(tracker, "config", None), dict):
            return {"success": False, "reason": "Macro core is not running yet."}
        try:
            from biome_tracker.defaults import get_default_config
            _, backup = self._replace_settings(get_default_config(), "reset")
            return {
                "success": True,
                "backup": backup,
                "message": ("All settings were reset to defaults."
                            + (f" Previous config saved as {backup}" if backup else "")),
            }
        except Exception as exc:
            return {"success": False, "error": str(exc), "reason": f"Reset failed: {exc}"}

    def get_local_reset_status(self):
        try:
            from biome_tracker.local_reset import reset_pending
            return {"success": True, "pending": reset_pending(APPDATA_BASE)}
        except (OSError, ValueError) as exc:
            return {"success": False, "error": str(exc)}

    def request_local_reset(self, confirm=False):
        if confirm is not True:
            return {"success": False, "error": "Confirm the full local data reset first."}
        tracker = self._tracker
        if not tracker:
            return {"success": False, "error": "Macro core is not running yet."}
        with tracker.lock, _panel_commit_lock:
            blocker = tracker._remote_stopped_blocker()
            if blocker or getattr(tracker, "_remote_idle_ticket", None) is not None or getattr(tracker, "_remote_app_restart_ticket", None) is not None:
                return {"success": False, "error": blocker or "EndSol is busy. Try again when it is idle."}
            try:
                from biome_tracker.local_reset import request_reset
                request_reset(APPDATA_BASE)
                return {"success": True, "pending": True}
            except (OSError, ValueError) as exc:
                return {"success": False, "error": str(exc)}

    def cancel_local_reset(self):
        try:
            from biome_tracker.local_reset import cancel_reset
            cancel_reset(APPDATA_BASE)
            return {"success": True, "pending": False}
        except (OSError, ValueError) as exc:
            return {"success": False, "error": str(exc)}

    def get_macro_logs(self, max_lines=50):
        try:
            return {"lines": read_session_tail(LOGS_DIR / "macro_logs.txt", max_lines)}
        except FileNotFoundError:
            return {"lines": []}
        except OSError:
            return {"lines": ["[Could not read the session log.]"]}

    def get_macro_journal(self, cursor=None, query="", module="", level=""):
        if (not all(isinstance(value, str) for value in (query, module, level)) or
                (cursor is not None and (not isinstance(cursor, list) or len(cursor) != 2 or
                 not isinstance(cursor[0], str) or type(cursor[1]) is not int))):
            return {"error": "Invalid journal filter."}
        try:
            return read_journal(LOGS_DIR / "macro_logs.txt", cursor, query=query, module=module, level=level)
        except OSError:
            return {"error": "Could not read the session log."}

    def preview_support_report(self):
        if sys.platform != "win32" or not self._window:
            return {"error": "Support export is unavailable."}
        runtime = self.get_runtime_diagnostics()
        rect = runtime["roblox"]["client_rect"]
        try:
            preview = support_preview(
                LOGS_DIR / "macro_logs.txt", version=current_version,
                running=runtime["macro"]["running"], idle=runtime["macro"]["idle_mode"],
                client_size=rect[2:] if rect else None, windows_build=sys.getwindowsversion().build,
            )
        except OSError:
            return {"error": "Could not read the session log."}
        token = secrets.token_urlsafe(24)
        self._support_snapshot = (token, time.monotonic(), preview)
        return {"token": token, **preview}

    def save_support_report(self, token):
        snapshot = self._support_snapshot
        if (sys.platform != "win32" or not self._window or not snapshot or
                token != snapshot[0] or time.monotonic() - snapshot[1] > 600):
            return {"error": "Refresh the report preview before saving."}
        try:
            result = self._window.create_file_dialog(
                webview.FileDialog.SAVE, save_filename="EndSol-support.zip", file_types=("ZIP archive (*.zip)",),
            )
            if not result:
                return {"cancelled": True}
            path = Path(result[0] if isinstance(result, (list, tuple)) else result)
            if path.suffix.casefold() != ".zip":
                return {"error": "Choose a ZIP file."}
            write_support_archive(path, snapshot[2])
            return {"success": True}
        except (OSError, ValueError):
            return {"error": "Could not save the support report."}

    def _current_roblox_log(self):
        from biome_tracker import multi_instance

        tracker = self._tracker
        directory = multi_instance._roblox_logs_dir()
        if sys.platform != "win32" or not directory or not tracker:
            return None
        since = getattr(tracker, "_reconnect_launcher_started_at", None)
        if getattr(tracker, "_join_pending", False) and not since:
            return None
        selected = tracker.get_log_created_since(since) if since else tracker.get_latest_log_file()
        selected = tracker._verified_player_log(selected, since, refresh=True)
        if not selected:
            return None
        path = Path(selected)
        if ("_player_" not in path.name.casefold() or not multi_instance._is_client_log_name(path.name)
                or ":" in path.name or path.parent != Path(directory) or path.is_symlink()
                or not path.is_file() or path.resolve(strict=True) != path or path.stat().st_nlink != 1):
            return None
        return path

    def open_current_roblox_log(self):
        try:
            path = self._current_roblox_log()
            if path is None:
                return {"success": False, "unavailable": True}
            os.startfile(str(path))
            return {"success": True}
        except (OSError, ValueError, RuntimeError):
            return {"success": False}

    def open_macro_log(self):
        path = LOGS_DIR / "macro_logs.txt"
        try:
            if not hasattr(os, "startfile") or not path.is_file() or path.is_symlink():
                return {"success": False}
            os.startfile(str(path))
            return {"success": True}
        except OSError:
            return {"success": False}

    def _is_fishing_mode_enabled(self):
        cfg = getattr(self._tracker, "config", None) if self._tracker else None
        if not isinstance(cfg, dict): return False
        if cfg.get("enable_idle_mode", False): return False
        return bool(cfg.get("fishing_mode", False))

    def _fishing_can_run(self):
        t = self._tracker
        if not t or not getattr(t, "detection_running", False): return False
        if not self._is_fishing_mode_enabled(): return False
        if getattr(t, "_app_restart_committed", False) is True: return False
        # Rejoining pauses the route, not the catch count or sale threshold.
        if getattr(t, "reconnecting_state", False):
            return False

        # Never fish from the loading screen / main menu: clicks there start
        # nothing and the no-minigame failsafe then kills a client that was
        # still loading (26.10.2026 02:38).
        try:
            if not t.is_in_game_now():
                if not self._fishing_runtime_state.get("waiting_in_game"):
                    self._fishing_runtime_state["waiting_in_game"] = True
                    try:
                        t.append_log(
                            "[FishingMode] Waiting for the client to reach the game before fishing.")
                    except Exception:
                        pass
                return False
            self._fishing_runtime_state["waiting_in_game"] = False
        except Exception:
            return False

        if t._macro_busy_reason(include_scheduler=False):
            return False

        scheduler = getattr(t, "_action_scheduler", None)
        if scheduler and scheduler._action_active.is_set():
            return False
        if getattr(t, "_fishing_panel_pending", None):
            now = time.monotonic()
            if now < getattr(t, "_fishing_ui_poll_at", 0):
                return False
            t._fishing_ui_poll_at = now + 1
            if not t._fishing_panel_clear():
                return False
            t._fishing_ui_poll_at = 0
        return True

    def _fishing_config_provider(self):
        t = self._tracker
        if t and isinstance(getattr(t, "config", None), dict):
            return dict(t.config)
        return load_config()

    def _run_fishing_window(self, *, after_sale=False):
        from biome_tracker.fishing import fishing_cycle_pending
        if fishing_cycle_pending(getattr(self, "_fishing_runtime_state", None)):
            return False
        tracker = self._tracker
        scheduler = getattr(tracker, "_action_scheduler", None)
        if not scheduler:
            return False
        if not after_sale and not scheduler.actions_pending():
            return None
        if after_sale and self._fishing_can_run() and not scheduler.biome_action_pending():
            tracker._queue_due_custom_paths(fishing=True)
        return bool(scheduler.run_fishing_window(
            lambda: (self._fishing_can_run() and not self._fishing_recovery_pending()
                     and tracker._fishing_panel_clear()), after_sale=after_sale,
        ))

    def _run_fishing_pre_cast(self):
        scheduler = getattr(self._tracker, "_action_scheduler", None)
        if scheduler and scheduler.actions_pending():
            return self._run_fishing_window()
        return None

    def _fishing_recovery_pending(self):
        return bool(getattr(self._tracker, "_app_restart_requested", False)
                    or getattr(self._tracker, "_fishing_rejoin_requested", False)
                    or getattr(self._tracker, "_scheduled_rejoin_requested", False)
                    or getattr(self._tracker, "_remote_rejoin_requested", False))

    def _invalid_fishing_calibration(self, cfg):
        tracker = self._tracker
        hwnd = tracker._preferred_main_hwnd(tracker._find_roblox_hwnds())
        rect = get_client_rect_screen(hwnd) if hwnd else None
        if not rect:
            return "Roblox client"
        if not valid_client_region(cfg.get("fishing_bar_region"), rect):
            return "fishing_bar_region"
        area = cfg.get("fishing_start_button_region")
        point = cfg.get("fishing_click_position")
        if area not in (None, [], [0, 0, 0, 0]) and (not valid_client_point(point, rect)
                or not valid_client_region(fish_probe_region(point, cfg), rect)):
            return "fishing_start_button_region"
        points = ["fishing_click_position", "fishing_close_button_pos", "fishing_detect_pixel", "fishing_midbar_sample_pos",
                  "collections_button", "exit_collections_button"]
        if cfg.get("fishing_enable_selling"):
            points += ["fishing_flarg_dialogue_box", "fishing_shop_close_button",
                       "fishing_shop_first_fish", "fishing_confirm_sell_all_button"]
            points += ["fishing_shop_open_button", "fishing_shop_sell_tab", "fishing_shop_sell_all_button"]
        if cfg.get("fishing_equip_aura_before_movement") and cfg.get("fishing_movement_aura_name"):
            points += ["aura_menu", "aura_search_bar", "first_aura_slot_pos", "equip_aura_button",
                       "inventory_close_button"]
        return next((key for key in points if not valid_client_point(cfg.get(key), rect)), "")

    def _fishing_cast_button_visible(self, point):
        tracker = self._tracker
        session = tracker._input_session_key()
        if not session:
            return False
        hwnd, _, _, rect = session
        region = fish_probe_region(point, tracker.config)
        def owned():
            return (tracker._input_session_key() == session
                    and win32gui.WindowFromPoint(tuple(point)) == hwnd)
        try:
            if not valid_client_region(region, rect) or not owned():
                return False
            return self._fish_label(region) and owned()
        except (ValueError, OSError):
            return False

    def _fish_label(self, region):
        from biome_tracker.fish_label import read_fish
        image = screenshot_region(region)
        if image is None or image.size != tuple(region[2:]):
            raise OSError("Fish caption capture is incomplete")
        return read_fish(image, region, self._tracker.extract_text_winocr)

    def _fishing_route_state(self, point, close):
        tracker = self._tracker
        session = tracker._input_session_key()
        if not session:
            return "interrupted"
        hwnd, _, _, rect = session
        probe = fish_probe_region(point, tracker.config)
        if not valid_client_region(probe, rect):
            return "blocked"

        def owned():
            return (session == tracker._input_session_key()
                    and win32gui.WindowFromPoint(tuple(point)) == hwnd)

        try:
            if not owned() or getattr(tracker, "_fishing_panel_pending", None):
                return "blocked"
            visible = self._fish_label(probe)
            if not owned():
                return "interrupted"
            return "ready" if visible else "missing"
        except (ValueError, OSError):
            return "blocked"

    def _fishing_sell_confirmation_visible(self, point):
        from PIL import Image
        from biome_tracker.captain_sale import capture_plan, inspect_sale
        from biome_tracker.fishing import SaleProbe

        tracker = self._tracker
        if not tracker:
            return SaleProbe(False, "no tracker")
        hwnd = tracker._preferred_main_hwnd(tracker._find_roblox_hwnds())
        if not hwnd or win32gui.GetForegroundWindow() != hwnd:
            return SaleProbe(False, "target not focused")
        rect = get_client_rect_screen(hwnd)
        cfg = tracker.config
        if not valid_client_point(point, rect):
            return SaleProbe(False, "point outside client")
        session = tracker._input_session_key()
        if not session:
            return SaleProbe(False, "target not focused")

        def owned():
            try:
                return (win32gui.GetForegroundWindow() == hwnd and get_client_rect_screen(hwnd) == rect
                        and win32gui.WindowFromPoint(tuple(point)) == hwnd
                        and tracker._input_session_key() == session)
            except Exception:
                return False

        if not owned():
            return SaleProbe(False, "target obscured")
        region, scale = capture_plan(point, rect)
        try:
            raw = screenshot_region(region)
            if raw is None or raw.size != tuple(region[2:]):
                return SaleProbe(False, "incomplete capture")
            matched, reason = inspect_sale(raw, region, scale, point)
        except (OSError, ValueError):
            return SaleProbe(False, "capture unavailable")
        if not owned():
            return SaleProbe(False, "focus or client geometry changed")

        preview = None
        if not matched and detailed_log_enabled(cfg, "fish_sales"):
            # Keep just a coarse mask of the calibrated button, never the surrounding UI.
            x,y = point
            left,top,w,h = rect
            if left+w*.20 < x-35 and x+35 < left+w*.80 and top+h*.20 < y-12 and y+12 < top+h*.85:
                import numpy as np
                px,py = x-region[0],y-region[1]
                crop = raw.crop((px-35,py-12,px+35,py+12)).convert("RGB")
                r,g,b = np.asarray(crop,dtype=np.int16).transpose(2,0,1)
                mask = ((g-r>=24)&(g-b>=24)&(g>=80)).astype(np.uint8)*255
                preview = Image.fromarray(mask).resize((24,10), Image.Resampling.BOX)
        return SaleProbe(matched, reason, preview)

    def _on_fishing_failsafe_timeout(self):
        tracker = self._tracker
        if (not tracker or not tracker.detection_running or not self._is_fishing_mode_enabled()
                or not tracker.config.get("auto_reconnect") or not tracker.config.get("fishing_failsafe_rejoin")
                or tracker.reconnecting_state or getattr(tracker, "_reconnect_in_progress", False)
                or getattr(tracker, "_offline_watch_active", False) or self._fishing_recovery_pending()
                or getattr(tracker, "_pending_fishing_failsafe_rejoin", False)):
            return

        # The failsafe only reopens the client when it is actually inside the
        # game. Outside it (loading, menu, dropped session) there is nothing
        # to recover from - killing the client would just interrupt loading.
        try:
            if not tracker.is_in_game_now(force=True):
                tracker.append_log(
                    "[FishingMode] Failsafe reached outside the game - waiting instead of rejoining.")
                return
        except Exception:
            return

        biome = tracker.current_biome
        if tracker._is_rare_biome(biome):
            tracker._pending_fishing_failsafe_rejoin = True
            try:
                tracker.append_log(f"[FishingMode] Failsafe timed out during {biome}; delaying rejoin.")
                threading.Thread(
                    target=tracker.send_webhook_status,
                    args=(f"Fishing failsafe timed out during {biome}. Rejoin delayed until biome ends.",),
                    kwargs={"color": 0xffcc00}, daemon=True,
                ).start()
            except Exception: pass
            return

        tracker._fishing_rejoin_requested = True
        tracker.append_log("[FishingMode] Requested rejoin after two missed fishing routes.")

    def _fishing_item_window(self, action):
        t = self._tracker
        scheduler = getattr(t, "_action_scheduler", None)
        lock = scheduler._action_lock if scheduler else threading.RLock()
        generation = getattr(t, "_detection_gen", None)
        recovery = getattr(t, "_reconnect_generation", None)
        stop = getattr(self, "_fishing_stop_event", None)

        def active():
            return (t.detection_running and not t.reconnecting_state
                    and (not stop or not stop.is_set()) and t.is_fishing_mode_enabled()
                    and getattr(t, "_detection_gen", None) == generation
                    and getattr(t, "_reconnect_generation", None) == recovery
                    and not self._fishing_recovery_pending())

        if not lock.acquire(blocking=False):
            t._log_item_postponed("Fishing", "input is busy")
            return False
        try:
            if not active():
                return False
            busy = t._macro_busy_reason()
            if (busy or not t._game_ready_for_actions() or getattr(t, "_fishing_panel_pending", None)
                    or getattr(t, "_fishing_input_owner", None) is not None):
                t._log_item_postponed("Fishing", busy or "waiting for the game window or previous action")
                return False
            previous = getattr(t, "_fishing_busy", False)
            t._fishing_busy = True
            t._fishing_input_owner = threading.get_ident()
            t._fishing_input_active = active
            try:
                return action(t)
            finally:
                t._fishing_input_active = None
                del t._fishing_input_owner
                t._fishing_busy = previous
        finally:
            lock.release()

    def _run_fishing_br_sc_sequence(self):
        def run(t):
            pending = self._fishing_runtime_state.setdefault("br_sc_submitted", set())
            t._fishing_br_sc_override = True
            try:
                use_bs = t.config.get("fishing_use_bs_every_x_fish") is True
                use_br_sc = not use_bs or t.config.get("fishing_use_br_sc_every_x_fish") is True
                items = (("strange controller", "last_sc_time"), ("biome randomizer", "last_br_time")) if use_br_sc else ()
                finished = True
                for item, timer in items:
                    if use_bs and pending:
                        from biome_tracker.biome_selector import at_selected_biome
                        if at_selected_biome(t.config, getattr(t, "current_biome", None), True):
                            pending.clear()
                            return True
                    if item in pending:
                        continue
                    if (not t._fishing_item_allowed() or t._biome_action_pending()
                            or getattr(t, "_fishing_panel_pending", None)):
                        t._log_item_postponed("BR/SC", "biome, handoff or inventory still active")
                        finished = False
                        break
                    if not t._use_br_sc_impl(item):
                        # A missing controller need not block a separately verified randomizer.
                        if (getattr(t, "_unconfirmed_inventory_item", None) == item
                                and not getattr(t, "_fishing_panel_pending", None)):
                            continue
                        finished = False
                        break
                    pending.add(item)
                    setattr(t, timer, datetime.now())
                if use_bs and finished and not getattr(t, "_fishing_panel_pending", None):
                    result = t._use_bs_impl()
                    # A submitted selection is the final item in this catch window.
                    if result.submitted:
                        pending.clear()
                        return True
                if items and all(item in pending for item, _ in items):
                    pending.clear()
                    return True
                return False
            finally:
                t._fishing_br_sc_override = False

        return bool(self._tracker and self._fishing_item_window(run))

    def _run_fishing_merchant_sequence(self):
        self._fishing_runtime_state["merchant_requires_reset"] = False

        def run(t):
            t._fishing_br_sc_override = True
            t._last_merchant_sequence_ran = t._last_merchant_sequence_requires_reset = False
            t._last_merchant_visit_completed = False
            try:
                t._merchant_teleporter_impl()
                if t._last_merchant_sequence_ran:
                    t.last_mt_time = datetime.now()
                    self._fishing_runtime_state["merchant_visit_confirmed"] = t._last_merchant_visit_completed
                return bool(t._last_merchant_sequence_ran)
            finally:
                self._fishing_runtime_state["merchant_requires_reset"] = t._last_merchant_sequence_requires_reset
                t._fishing_br_sc_override = False

        return bool(self._tracker and self._fishing_item_window(run))

    def _start_fishing_worker(self, *, retry_ticket=None) -> None:
        tracker = self._tracker
        if not tracker:
            return
        with self._fishing_lock:
            generation = getattr(tracker, "_detection_gen", None)

            def same_run():
                return (tracker is self._tracker and tracker.detection_running
                        and getattr(tracker, "_detection_gen", None) == generation)

            if retry_ticket is not None and (retry_ticket is not getattr(self, "_fishing_retry_ticket", None)
                    or not same_run() or not self._is_fishing_mode_enabled()):
                return
            previous = self._fishing_thread
            if previous and previous.is_alive():
                if not self._fishing_stop_event.is_set() and getattr(self, "_fishing_gen", generation) == generation:
                    return
                # F2 can outpace a route's cleanup. F1 must neither start a
                # competing loop nor silently forget to restart this one.
                self._fishing_stop_event.set()
                pending = self._fishing_retry_ticket = object()

                def resume_after_cleanup():
                    previous.join(timeout=20)
                    if pending is not self._fishing_retry_ticket or not same_run():
                        return
                    if previous.is_alive():
                        tracker.append_log("[FishingMode] Previous route is still stopping. Please restart fishing.")
                        return
                    self._start_fishing_worker(retry_ticket=pending)

                threading.Thread(target=resume_after_cleanup, name="FishingCleanup", daemon=True).start()
                return
            self._fishing_retry_ticket = None
            if getattr(self, "_fishing_gen", None) != generation:
                # A new macro run starts from its own route, not a stale result.
                for key in ("fishing_pending_cast", "fishing_pending_result", "fishing_sale_pending", "fishing_recover_route",
                            "sale_progress", "sale_retry_at", "merchant_ocr_retry_at"):
                    self._fishing_runtime_state.pop(key, None)
            self._fishing_gen = generation
            self._fishing_stop_event.clear()
            self._fishing_runtime_state["fishing_first_route_started"] = False

            def _run_fishing():
                from biome_tracker.fishing import run_fishing_loop
                scheduler = tracker._action_scheduler

                def game_focused():
                    return tracker.is_roblox_focused() and tracker.is_in_game_now()

                while same_run() and not self._fishing_stop_event.is_set():
                    if (getattr(tracker, "reconnecting_state", False) is True
                            or getattr(tracker, "_reconnect_in_progress", False) is True
                            or getattr(tracker, "_offline_watch_active", False) is True):
                        if self._fishing_stop_event.wait(0.1):
                            return
                        continue
                    handoff = run_fishing_loop(
                        stop_event=self._fishing_stop_event,
                        session_running_cb=same_run,
                        can_run_cb=self._fishing_can_run,
                        config_provider=self._fishing_config_provider,
                        log_prefix="[FishingMode]",
                        print_start_stop=True,
                        on_failsafe_timeout=self._on_fishing_failsafe_timeout,
                        run_br_sc_sequence_cb=self._run_fishing_br_sc_sequence,
                        run_merchant_sequence_cb=self._run_fishing_merchant_sequence,
                        activate_roblox_cb=self._tracker.activate_roblox_window,
                        close_chat_fn=self._tracker.close_chat_if_open,
                        open_aura_storage_cb=tracker._open_aura_storage,
                        runtime_state=self._fishing_runtime_state,
                        on_catch_cb=lambda: tracker._daily_bump("fish"),
                        set_fishing_busy_cb=scheduler.set_fishing_busy,
                        on_f2_pressed_cb=lambda: (self.set_biome_detection(False), self._emit_shortcut("STOP")),
                        merchant_ocr_check_cb=lambda: self._tracker._scheduled_merchant_ocr_check(fishing=True),
                        run_safe_window_cb=self._run_fishing_window,
                        input_session_cb=getattr(tracker, "_input_session_key", None),
                        run_pre_cast_cb=self._run_fishing_pre_cast,
                        run_post_sale_cb=lambda: self._run_fishing_window(after_sale=True),
                        invalid_calibration_cb=self._invalid_fishing_calibration,
                        cast_button_visible_cb=self._fishing_cast_button_visible,
                        route_state_cb=self._fishing_route_state,
                        sell_confirmation_visible_cb=self._fishing_sell_confirmation_visible,
                        sale_diagnostic_dir=LOGS_DIR / "fishing-sales",
                        visual_confirmation=True,
                        is_game_focused_cb=tracker.is_roblox_focused,
                        cleanup_focused_cb=game_focused,
                        biome_pending_cb=scheduler.biome_action_pending,
                        recovery_pending_cb=self._fishing_recovery_pending,
                        reconnect_epoch_cb=lambda: getattr(tracker, "_reconnect_generation", 0),
                        ui_clear_cb=getattr(tracker, "_fishing_panel_clear", None),
                    )
                    if not handoff:
                        return
                    while same_run() and (
                        scheduler.biome_action_pending() or scheduler._action_active.is_set()
                        or self._fishing_recovery_pending()
                    ):
                        if self._fishing_stop_event.wait(0.05):
                            return

            def supervise():
                delay = 3
                while same_run() and not self._fishing_stop_event.is_set() and self._is_fishing_mode_enabled():
                    try:
                        _run_fishing()
                        return
                    except Exception as error:
                        from biome_tracker.fishing import fishing_cycle_pending
                        active = same_run() and not self._fishing_stop_event.is_set() and self._is_fishing_mode_enabled()
                        tracker._action_scheduler.set_fishing_busy(active and fishing_cycle_pending(self._fishing_runtime_state))
                        if not active:
                            return
                        tracker.error_logging(error, "Fishing worker")
                        tracker.append_log(f"[FishingMode] Fishing was interrupted. Retrying in {delay} seconds.")
                        if self._fishing_stop_event.wait(delay):
                            return
                        delay = min(30, delay * 2)

            self._fishing_thread = threading.Thread(target=supervise, name="FishingWorker", daemon=True)
            self._fishing_thread.start()

    def _stop_fishing_worker(self, *, generation=None) -> None:
        with self._fishing_lock:
            if generation is not None and generation != getattr(self._tracker, "_detection_gen", None):
                return
            self._fishing_retry_ticket = None
            self._fishing_stop_event.set()
            t = self._fishing_thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=1.0)
        with self._fishing_lock:
            if self._fishing_thread is t and (not t or not t.is_alive()):
                self._fishing_thread = None

    def _run_spot_fishing(self, ticket):
        """Use the start thread for one casting loop. Detection stays stopped."""
        from contextlib import nullcontext
        from biome_tracker.fishing import run_fishing_loop
        from biome_tracker.spot_fishing import SpotFishing

        tracker = self._tracker
        with tracker.lock, self._fishing_lock:
            if (tracker._panel_start_ticket is not ticket or tracker.detection_running
                    or getattr(tracker, "_offline_watch_active", False)
                    or getattr(tracker, "_spot_fishing_active", False)
                    or getattr(tracker, "_spot_fishing_closing", False)
                    or tracker.config.get("fishing_on_spot") is not True):
                return
            if self._fishing_thread and self._fishing_thread.is_alive():
                tracker.append_log("[Fishing] The previous run is stopping. Try Start again.")
                return
            stopped = self._fishing_stop_event = threading.Event()
            tracker._spot_fishing_stop = stopped
            tracker._spot_fishing_status = "Waiting for Fish"
            tracker._spot_fishing_active = True
            tracker._panel_start_ticket = None
            self._fishing_thread = threading.current_thread()
            resume_remote = bool(getattr(tracker, "remote_worker_running", False))
        try:
            self._emit_macro_status()
            if resume_remote:
                tracker.stop_remote_bot()
            if stopped.is_set():
                return
            # X11 binds its input adapter to one Sober identity per run.
            context = getattr(tracker, "spot_fishing_controls", nullcontext)
            with context():
                run_fishing_loop(
                    stop_event=stopped, spot=SpotFishing(tracker, stopped),
                    config_provider=self._fishing_config_provider,
                    cast_button_visible_cb=self._fishing_cast_button_visible,
                    log_prefix="[Fish in place]",
                )
        finally:
            stopped.set()
            with tracker.lock, self._fishing_lock:
                self._fishing_thread = None
                tracker._spot_fishing_stop = None
                tracker._spot_fishing_active = False
                tracker._spot_fishing_status = ""
            if (resume_remote and tracker.config.get("remote_access_enabled") is True
                    and not getattr(tracker, "_spot_fishing_closing", False)):
                tracker.start_remote_bot()

    def _start_detection_with_fishing(self, ticket):
        tracker = self._tracker
        try:
            if tracker._panel_start_ticket is not ticket:
                return
            if tracker.config.get("fishing_on_spot") is True:
                self._run_spot_fishing(ticket)
                return
            if tracker.start_detection(expected_start=ticket) is False:
                return
            if tracker._panel_start_ticket is not ticket or not tracker.detection_running:
                return
            if self._is_fishing_mode_enabled():
                self._start_fishing_worker()
            else:
                tracker.start_potion_crafting()
        except Exception as exc:
            tracker.error_logging(exc, "Starting macro")
        finally:
            with tracker.lock:
                if tracker._panel_start_ticket is ticket:
                    tracker._panel_start_ticket = None
            self._emit_macro_status()

    def _scheduled_app_tick(self, timer):
        from biome_tracker.app_restart import save_handoff, spawn, take_handoff
        t = self._tracker
        run = getattr(t, "_journal_run_id", "") if getattr(t, "detection_running", False) else None
        if getattr(t, "_app_restart_committed", False) is True:
            return False
        if not timer.due(run, t.config):
            t._app_restart_requested = False
            return False
        def blocked():
            return (not t.detection_running or run != t._journal_run_id or not timer.due(run, t.config)
                    or getattr(t, "_spot_fishing_closing", False) or getattr(t, "_activity_app_exiting", False)
                    or any(getattr(t, k, False) for k in ("_join_pending", "reconnecting_state",
                        "_offline_watch_active", "_fishing_rejoin_requested", "_remote_rejoin_requested",
                        "_scheduled_rejoin_requested", "_is_recording", "_panel_start_ticket", "_remote_idle_ticket"))
                    or t._is_rare_biome(getattr(t, "current_biome", "")))
        if blocked():
            t._app_restart_requested = False
            return False
        t._app_restart_requested = True
        scheduler = getattr(t, "_action_scheduler", None)
        lock = getattr(scheduler, "_action_lock", None)
        if not lock or not lock.acquire(blocking=False):
            return False
        token = None
        try:
            with t.lock:
                if blocked() or getattr(t, "_fishing_busy", False) or t._macro_busy_reason():
                    return False
                token = save_handoff(APPDATA_BASE, self._fishing_runtime_state)
                self._scheduled_app_handoff = token
                spawn(token, ORIGINAL_ABS_FILE)
                t._app_restart_committed = True
            t.append_log("[Scheduled App Restart] Restarting EndSol. Roblox stays open.")
        except (OSError, ValueError) as err:
            if token:
                take_handoff(APPDATA_BASE, token)
            self._scheduled_app_handoff = None
            t._app_restart_requested = False
            t.append_log(f"[Scheduled App Restart] Could not start the new panel: {err}. Keeping this session.")
            timer.backoff()
            return False
        finally:
            lock.release()
        self._stop_fishing_worker()
        self._window.destroy()
        return True

    def _arm_scheduled_app_restart(self):
        from biome_tracker.app_restart import RestartTimer, take_handoff, hours
        t = self._tracker
        if not t or not self._window or getattr(self, "_app_restart_monitor", False):
            return
        self._app_restart_monitor = True
        token = _read_cli_value("--endsol-scheduled-relaunch", "")
        state = take_handoff(APPDATA_BASE, token) if token else None
        if state is not None and hours(t.config):
            self._fishing_runtime_state.update(state)
            t.append_log("[Scheduled App Restart] Resuming the active cycle.")
            self.set_biome_detection(True)
        def monitor():
            timer = RestartTimer()
            while self._tracker is t and not getattr(t, "_spot_fishing_closing", False):
                try:
                    if self._scheduled_app_tick(timer):
                        return
                except Exception as exc:
                    t._app_restart_requested = False
                    t.error_logging(exc, "Scheduled App Restart")
                    timer.backoff()
                time.sleep(1)
        threading.Thread(target=monitor, name="ScheduledAppRestart", daemon=True).start()

    def _restart_app_from_remote(self, authorized):
        tracker = self._tracker
        if sys.platform != "win32" or not tracker or self._window is None:
            return False, "Restart is only available in the Windows desktop app."
        ticket = threading.Event()
        with tracker.lock:
            if not authorized():
                return False, "The remote session changed."
            if getattr(tracker, "_remote_app_restart_ticket", None) is not None:
                return False, "An app restart is already pending."
            if getattr(tracker, "_remote_idle_ticket", None) is not None:
                return False, "Wait until the current Remote action is finished."
            reason = tracker._remote_stopped_blocker()
            if reason:
                return False, reason
            tracker._remote_app_restart_ticket = ticket

        def relaunch():
            launched = False
            try:
                if (ticket.is_set() or not authorized() or self._tracker is not tracker
                        or tracker._remote_stopped_blocker()):
                    tracker.append_log("[Remote] App restart cancelled.")
                    return
                args = ["--endsol-old-pid", str(os.getpid()), "--endsol-remote-relaunch"]
                if getattr(sys, "frozen", False):
                    launched = tracker._spawn_detached_exe(sys.executable, args)
                else:
                    import subprocess
                    subprocess.Popen([sys.executable, ORIGINAL_ABS_FILE, *args],
                                     cwd=str(Path(ORIGINAL_ABS_FILE).parent), close_fds=True,
                                     creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS)
                    launched = True
                if not launched:
                    tracker.append_log("[Remote] EndSol could not restart. The current window was left open.")
                    return
                tracker.append_log("[Remote] Restarting EndSol. Roblox was left open.")
                self.close_window()
            except Exception as exc:
                tracker.error_logging(exc, "Remote app restart")
            finally:
                if not launched:
                    with tracker.lock:
                        if getattr(tracker, "_remote_app_restart_ticket", None) is ticket:
                            tracker._remote_app_restart_ticket = None

        # Give Discord a moment to return the receipt before the gateway closes.
        worker = threading.Timer(3.0, relaunch)
        worker.name = "RemoteAppRestart"
        worker.daemon = True
        try:
            worker.start()
        except RuntimeError:
            with tracker.lock:
                if getattr(tracker, "_remote_app_restart_ticket", None) is ticket:
                    tracker._remote_app_restart_ticket = None
            return False, "EndSol could not schedule the restart."
        return True, "EndSol will try to reopen in a few seconds. Roblox stays open. Use /status after the bot reconnects."

    def _restart_macro_from_remote(self):
        tracker = self._tracker
        owner = tracker.config.get("remote_allowed_user_id")
        session = getattr(tracker, "_remote_stop_event", None)
        stopped_worker = self._fishing_thread
        result = self.set_biome_detection(False)
        if isinstance(result, dict) and result.get("success") is False:
            return result
        if tracker.detection_running:
            return False, "The macro did not stop; a second instance was not started."
        pending = object()
        tracker._remote_restart_pending = pending

        def start_again():
            try:
                if stopped_worker and stopped_worker.is_alive():
                    stopped_worker.join(timeout=20)
                    if stopped_worker.is_alive():
                        tracker.append_log("[Remote] Restart cancelled: the last fishing action has not stopped.")
                        return
                if (tracker is self._tracker and session is not None and not session.is_set()
                        and session is tracker._remote_stop_event and tracker.config.get("remote_access_enabled") is True
                        and owner and owner == tracker.config.get("remote_allowed_user_id")
                        and tracker._remote_restart_pending is pending and not tracker.detection_running):
                    self.set_biome_detection(True)
            finally:
                if tracker._remote_restart_pending is pending:
                    tracker._remote_restart_pending = None

        threading.Thread(target=start_again, name="RemoteMacroRestart", daemon=True).start()
        return True, "Restart requested. Use /status to check the result."

    def set_biome_detection(self, enabled):
        if not self._tracker: return
        if enabled:
            from biome_tracker.local_reset import reset_pending
            try:
                if reset_pending(APPDATA_BASE):
                    return {"success": False, "error": "A full local reset is scheduled. Cancel it or reopen EndSol first."}
            except (OSError, ValueError) as error:
                return {"success": False, "error": str(error)}

        if enabled and getattr(self._tracker, "_spot_fishing_active", False):
            return {"success": True, "pending": True}
        if enabled and getattr(self._tracker, "_is_recording", False) and getattr(self._tracker, "_custom_recording", False):
            self._emit_macro_status()
            return {"success": False, "error": "Stop recording before starting the macro."}
        if not enabled:
            with self._tracker.lock:
                token = getattr(self, "_scheduled_app_handoff", None)
                if token:
                    from biome_tracker.app_restart import take_handoff
                    take_handoff(APPDATA_BASE, token)
                    self._scheduled_app_handoff = None
            stop_generation = getattr(self._tracker, "_detection_gen", None)
            with self._tracker.lock:
                self._tracker._panel_start_ticket = None
                self._tracker._remote_restart_pending = None
                for flag in ("_remote_idle_ticket", "_remote_app_restart_ticket"):
                    ticket = getattr(self._tracker, flag, None)
                    if ticket is not None:
                        ticket.set()
                # The start thread may have claimed its ticket just before F2.
                spot_stop = getattr(self._tracker, "_spot_fishing_stop", None)
                if spot_stop is not None:
                    spot_stop.set()
            if spot_stop is not None:
                self._stop_fishing_worker()
                self._emit_macro_status()
                return {"success": True}
            # Stop must also release an offline wait: detection is already
            # suspended in that state, so the old detection_running gate never
            # let the user end the wait.
            try:
                if self._tracker.is_offline_waiting():
                    self._tracker.cancel_offline_wait()
                    # The watcher may already be in its rejoin phase, where
                    # detection is running again; Stop must end that too.
                    try:
                        if getattr(self._tracker, "detection_running", False):
                            self._tracker.stop_detection()
                    except Exception:
                        pass
                    self._emit_macro_status()
                    return {"success": True, "offline_cancelled": True}
            except Exception:
                pass
        if enabled:
            try:
                if self._tracker.is_offline_waiting():
                    self._tracker.append_log(
                        "[Offline] Start ignored - the macro is already waiting for the internet. "
                        "Press Stop to cancel the wait.")
                    self._emit_macro_status()
                    return {"success": True, "offline": True}
            except Exception:
                pass
        if enabled and not self._tracker.detection_running:
            tracker = self._tracker
            with tracker.lock, _panel_commit_lock:
                if (getattr(tracker, "_remote_idle_ticket", None) is not None
                        or getattr(tracker, "_remote_app_restart_ticket", None) is not None):
                    return {"success": False, "error": "A Remote action is in progress. Wait for it to finish."}
                if (tracker.detection_running or getattr(tracker, "_spot_fishing_active", False)
                        or getattr(tracker, "_panel_start_ticket", None) is not None):
                    return {"success": True, "pending": True}
                ticket = tracker._panel_start_ticket = object()
                username = tracker.config.get("roblox_username", "")
                spot_only = tracker.config.get("fishing_on_spot") is True
            # The configured player username gates log reading, stats and
            # multi-instance resolution — refuse to start without a valid one.
            try:
                from biome_tracker.base_support import validate_roblox_username
                if spot_only:
                    ok, level, message = validate_roblox_username(username, check_online=False)
                else:
                    ok, level, message = validate_roblox_username(username, timeout=2.0)
            except Exception:
                ok, level, message = False, "error", "Could not check the Roblox username. Try again."
            preflight = getattr(self, "_start_preflight", None)
            if ok and callable(preflight) and tracker._panel_start_ticket is ticket:
                try:
                    error = preflight()
                except Exception:
                    error = "Could not verify the Roblox window and controls."
                if error:
                    ok, message = False, str(error)
            with tracker.lock:
                if tracker._panel_start_ticket is not ticket:
                    return {"success": False, "cancelled": True}
                if tracker is not self._tracker or tracker.config.get("roblox_username", "") != username:
                    ok, message = False, "The Roblox account changed. Press Start again."
                if spot_only != (tracker.config.get("fishing_on_spot") is True):
                    ok, message = False, "The mode changed. Press Start again."
                if getattr(tracker, "_is_recording", False) and (spot_only or getattr(tracker, "_custom_recording", False)):
                    ok, message = False, "Stop recording before starting the macro."
                if not ok:
                    tracker._panel_start_ticket = None
            if not ok or level == "warn":
                try:
                    tracker.append_log(f"[{'Start' if ok else 'Start blocked'}] {message}")
                except Exception:
                    pass
            if not ok:
                self._emit_macro_status()
                return {"success": False, "blocked": True, "error": message}
            try:
                threading.Thread(target=self._start_detection_with_fishing, args=(ticket,),
                                 name="StartMacro", daemon=True).start()
            except Exception:
                with tracker.lock:
                    if tracker._panel_start_ticket is ticket:
                        tracker._panel_start_ticket = None
                return {"success": False, "error": "Could not start the macro. Try again."}
            return {"success": True, "starting": True}
        multi_enabled = bool(self._tracker.config.get("multiple_instances_enabled", False))
        if multi_enabled:
            # Multi-instance mode: the FULL detector runs on the selected main
            # window (fishing, quests, memory match, merchant...); secondary
            # windows get ordered Anti-AFK + the log-based alert monitor.
            print(f"[MultiInstance] set_biome_detection({enabled}) - multi-instance mode active", flush=True)
            if enabled:
                if not self._tracker.detection_running:
                    return {"success": False, "cancelled": True}
                multi_instance.set_enabled(True, self._tracker)
                # start_detection also starts the secondary loop; call it here
                # too for the hot-toggle path when detection was already running.
                multi_instance.start_idle_loop()
                if self._is_fishing_mode_enabled():
                    self._start_fishing_worker()
                else:
                    self._stop_fishing_worker()
                    # Mirror the non-multi branch: potion crafting runs only
                    # while fishing is off (it used to never start here).
                    try: self._tracker.start_potion_crafting()
                    except Exception: pass
            else:
                multi_instance.stop_idle_loop()
                self._tracker.stop_detection()
                self._stop_fishing_worker(generation=stop_generation)
            self._emit_macro_status()
            return
        if enabled:
            if not self._tracker.detection_running:
                return {"success": False, "cancelled": True}
            if self._is_fishing_mode_enabled():
                self._start_fishing_worker()
            else:
                self._stop_fishing_worker()
                try: self._tracker.start_potion_crafting()
                except Exception: pass
        else:
            self._tracker.stop_detection()
            self._stop_fishing_worker(generation=stop_generation)
        self._emit_macro_status()

    # --- frontend event emitters (JS bridge) ---

    def _safe_eval_js(self, js_code):
        if not self._window: return
        try:
            self._window.evaluate_js(js_code)
        except Exception: pass

    def _emit_macro_status(self):
        self._safe_eval_js(f'if(window.onMacroStatus) window.onMacroStatus("{self.get_macro_status()}");')

    def _emit_config_update(self):
        self._safe_eval_js('if(window.onConfigUpdated) window.onConfigUpdated();')

    def _emit_stats_update(self):
        self._safe_eval_js('if(window.onStatsUpdated) window.onStatsUpdated();')

    def _emit_biome_update(self, biome):
        self._safe_eval_js(f'if(window.onBiomeUpdate) window.onBiomeUpdate({json.dumps(biome)});')

    def _emit_shortcut(self, key):
        self._safe_eval_js(f'if(window.onShortcutEvent) window.onShortcutEvent("{key}");')

    def _emit_update_available(self, version, url):
        self._safe_eval_js(f'if(window.onUpdateAvailable) window.onUpdateAvailable({json.dumps(version)}, {json.dumps(url)});')

    def _emit_update_status(self, status):
        self._safe_eval_js(f'if(window.onUpdateStatus) window.onUpdateStatus({json.dumps(status)});')

    def _emit_fishing_failsafe_warning(self, msg):
        self._safe_eval_js(f"if(window.onFishingFailsafeWarning) window.onFishingFailsafeWarning({json.dumps(str(msg))});")

    def _request_biome_confirm(self, biome: str):
        self._biome_confirm_evt.clear()
        self._biome_confirm_result = None
        popup_window = None
        try:
            print(f"[BiomeConfirm] Spawning independent popup for biome: {biome}")
            url = get_frontend_entry().get("url")
            if not url:
                return None
            popup_w, popup_h = 480, 400
            try:
                screen_w = win32api.GetSystemMetrics(0)
                screen_h = win32api.GetSystemMetrics(1)
                popup_x = (screen_w - popup_w) // 2
                popup_y = (screen_h - popup_h) // 2
            except Exception:
                popup_x, popup_y = 300, 200

            win_kwargs = {
                "title": f"\u26a0\ufe0f Rare Biome Detected \u2014 {biome} \u26a0\ufe0f",
                "js_api": self,
                "width": popup_w,
                "height": popup_h,
                "x": popup_x,
                "y": popup_y,
                "resizable": False,
            }

            from urllib.parse import quote as _urlquote
            win_kwargs["url"] = f'{url}#window=biome_confirm&biome={_urlquote(str(biome), safe="")}'

            popup_window = webview.create_window(**win_kwargs)
            threading.Thread(target=_apply_native_window_icon_when_ready, args=(win_kwargs["title"],), daemon=True).start()

            try:
                def _flash():
                    time.sleep(1.0)
                    try:
                        hwnd = win32gui.FindWindow(None, f"⚠️ Rare Biome Detected \u2014 {biome} ⚠️")
                        if hwnd:
                            win32gui.FlashWindowEx(hwnd, win32con.FLASHW_ALL | win32con.FLASHW_TIMERNOFG, 5, 0)
                    except Exception:
                        pass
                threading.Thread(target=_flash, daemon=True).start()
            except Exception:
                pass

        except Exception as e:
            print(f"[BiomeConfirm] Failed to create popup window: {e}")
            return None

        responded = self._biome_confirm_evt.wait(timeout=10)

        # Close the popup window
        try:
            if popup_window:
                popup_window.destroy()
        except Exception:
            pass

        if not responded:
            return None
        return self._biome_confirm_result

    def confirm_biome_response(self, confirmed: bool):
        self._biome_confirm_result = bool(confirmed)
        self._biome_confirm_evt.set()

    def apply_update(self, download_url: str, version: str = ""):
        if self._tracker:
            def _do_update():
                try:
                    self._emit_update_status("downloading")
                    self._tracker.download_and_apply_update(download_url, version=version)
                except Exception as e:
                    self._emit_update_status("failed")
            threading.Thread(target=_do_update, daemon=True).start()
            return True
        return False

    def check_for_updates(self):
        # Both the frontend (on pywebviewready) and the backend init thread
        # request a startup check - only one GitHub query per 10s window.
        now = time.time()
        if now - getattr(self, "_last_update_check_ts", 0.0) < 10.0:
            return True
        self._last_update_check_ts = now

        def _do_check():
            # The tracker is created by the background-init thread, which can
            # still be running when the frontend asks for an update check.
            # Wait for it instead of silently returning False — the old race
            # swallowed the whole startup update notification.
            deadline = time.time() + 90.0
            while self._tracker is None and time.time() < deadline:
                time.sleep(0.5)
            tracker = self._tracker
            if not tracker:
                return
            try:
                tracker.check_for_updates()
            except Exception as e:
                print(f"Update check failed: {e}")

        threading.Thread(target=_do_check, daemon=True).start()
        return True

    def get_update_available(self):
        if not self._tracker:
            return None
        try:
            return self._tracker._available_update()
        except Exception as e:
            print(f"Direct update query failed: {e}")
            return None

    def get_auto_pop_items(self):
        cfg = self.get_config()
        items = []
        if isinstance(cfg, dict):
            direct = cfg.get("custom_auto_pop_buffs", cfg.get("custom_auto_pop_items", []))
            if isinstance(direct, list):
                items.extend(x for x in direct if isinstance(x, str) and x.strip())
            # Recover items created by older builds that stored them only in
            # biome loadouts. This makes existing Shifter entries visible again.
            auto_map = cfg.get("auto_pop_biomes", {})
            if isinstance(auto_map, dict):
                for entry in auto_map.values():
                    if not isinstance(entry, dict):
                        continue
                    buffs = entry.get("buffs", {})
                    if isinstance(buffs, dict):
                        items.extend(x for x in buffs if isinstance(x, str) and x.strip())
        builtin = {"Fortune Potion I", "Fortune Potion II", "Fortune Potion III", "Godlike Potion", "Haste Potion I", "Haste Potion II", "Haste Potion III", "Heavenly Potion", "Lucky Potion", "Oblivion Potion", "Potion of bound", "Rune of Everything", "Speed Potion", "Stella's Candle", "Strange Potion I", "Strange Potion II", "Transcendent Potion", "Warp Potion", "Xyz Potion"}
        items = list(dict.fromkeys(x for x in items if x not in builtin))
        return {"items": items, "custom": items}

    def add_auto_pop_item(self, name):
        name = str(name or "").strip()
        cfg = dict(self.get_config())
        items = list(cfg.get("custom_auto_pop_buffs") or [])
        if not isinstance(items, list): items = []
        if name and name not in items: items.append(name)
        cfg["custom_auto_pop_buffs"] = items
        self.save_config_patch({"custom_auto_pop_buffs": items})
        self._emit_config_update()
        return {"success": True, "items": items, "custom": items}

    def remove_auto_pop_item(self, name):
        name = str(name or "").strip()
        cfg = dict(self.get_config())
        items = cfg.get("custom_auto_pop_buffs", [])
        items = [x for x in items if x != name] if isinstance(items, list) else []
        cfg["custom_auto_pop_buffs"] = items
        # Remove the custom item from every biome loadout too, without touching
        # built-in items or the rest of the user's configuration.
        from copy import deepcopy
        before = cfg.get("auto_pop_biomes", {})
        auto_map = deepcopy(before)
        if isinstance(auto_map, dict):
            for entry in auto_map.values():
                if isinstance(entry, dict) and isinstance(entry.get("buffs"), dict):
                    entry["buffs"].pop(name, None)
        self.save_config_patch({"custom_auto_pop_buffs": items, "auto_pop_biomes": auto_map}, {"auto_pop_biomes": before})
        self._emit_config_update()
        return {"success": True, "items": items, "custom": items}

    def get_rare_biome_custom(self):
        cfg = self.get_config()
        base = getattr(self._tracker, "RARE_BIOME_CUSTOM", {}) if self._tracker else {}
        if not isinstance(base, dict) or not base:
            try:
                from biome_tracker.mixin_webhook import WebhookMixin
                base = WebhookMixin.RARE_BIOME_CUSTOM
            except Exception:
                base = {}
        result = dict(base) if isinstance(base, dict) else {}
        overrides = cfg.get("custom_rare_biome_overrides", {}) if isinstance(cfg, dict) else {}
        if isinstance(overrides, dict):
            for name, value in overrides.items():
                if isinstance(value, dict) and isinstance(result.get(name), dict):
                    result[name] = {**result[name], **value}
                elif isinstance(value, dict):
                    result[name] = value
        return result

    def send_webhook(self, *args, **kwargs):
        if getattr(self._tracker, "_spot_fishing_active", False):
            return False
        if self._tracker and hasattr(self._tracker, "send_webhook"):
            return self._tracker.send_webhook(*args, **kwargs)
        return False

    def preview_biome_webhook(self, biome, event_type, custom_title=None,
                              custom_description=None, color_override=None, webhook_index=0):
        """Preview an unsent draft using the same rules as biome detection."""
        import json as _json
        if not self._tracker or not hasattr(self._tracker, "build_biome_webhook_description"):
            return _json.dumps({"error": "tracker not ready"})
        try:
            from biome_tracker.base_support import admin_biomes, canonical_biome_name, rare_biomes
            from biome_tracker.mixin_webhook import WEBHOOK_SPECIAL_MESSAGE_BIOMES
            biome = canonical_biome_name(biome)
            start = event_type == "start"
            notifier = self._tracker.config.get("biome_notifier")
            if not isinstance(notifier, dict):
                notifier = {}
            always_ping = biome in {"GLITCHED", "DREAMSPACE", "CYBERSPACE"}
            meta = self._tracker.biome_data.get(biome) or {}
            default = "Message" if biome in rare_biomes or meta.get("category") == "rare" else "None"
            message_type = notifier.get(biome, default)
            if start and always_ping:
                message_type = "Ping"
            elif start and biome in admin_biomes:
                message_type = "Message"
            enabled = (str(message_type).casefold() != "none" or always_ping or
                       (start and biome in WEBHOOK_SPECIAL_MESSAGE_BIOMES))
            urls = self._tracker.get_webhook_list()
            index = webhook_index if isinstance(webhook_index, int) and 0 <= webhook_index < len(urls) else 0
            built = self._tracker.build_biome_webhook_description(
                biome, "start" if start else "end",
                message_type if enabled else "Test",
                custom_title=custom_title,
                custom_desc=custom_description,
                color_override=color_override,
                webhook_url=urls[index] if urls else None,
            )
            return _json.dumps({**built, "notifications_enabled": enabled})
        except Exception as e:
            return _json.dumps({"error": str(e)})

    def preview_aura_webhook(self, aura_name):
        """Build the exact aura embed for the customization preview.

        Uses the same builder as the real send path, so the preview matches
        Discord output 1:1.
        """
        import json as _json
        if not self._tracker or not hasattr(self._tracker, "build_aura_webhook_description"):
            return _json.dumps({"error": "tracker not ready"})
        try:
            built = self._tracker.build_aura_webhook_description(aura_name, None, "")
            return _json.dumps({
                "title": built.get("title", ""),
                "description": built.get("description", ""),
                "color": int(built.get("color", 0xffffff)),
                "content": "",
            })
        except Exception as e:
            return _json.dumps({"error": str(e)})

    def toggle_idle_monitor(self, enabled):
        # Keep the setting synchronized; the existing lifecycle loop owns the
        # actual auto-start behavior and remains the single source of truth.
        if self._tracker:
            self._tracker.config["auto_start_on_idle"] = bool(enabled)
            self._tracker.save_config()
            if hasattr(self._tracker, "_start_idle_monitor"):
                self._tracker._start_idle_monitor()
        return {"success": True, "enabled": bool(enabled)}

    def export_theme(self):
        # The config is the source of truth. The standalone file is retained
        # as an offline/import compatibility fallback, but must not override a
        # newer theme saved from Panel Customization.
        try:
            cfg = self.get_config()
            saved_theme = cfg.get("custom_theme_data") if isinstance(cfg, dict) else None
            if isinstance(saved_theme, dict) and saved_theme:
                return json.dumps(saved_theme, ensure_ascii=False)
        except Exception:
            pass
        try:
            themes_dir = APPDATA_BASE / "themes"
            theme_path = themes_dir / "endsol-theme.json"
            if theme_path.exists():
                return theme_path.read_text(encoding="utf-8")
        except Exception:
            pass
        return json.dumps({}, ensure_ascii=False)

    @staticmethod
    def _checked_theme(theme_json):
        theme = json.loads(theme_json) if isinstance(theme_json, str) else theme_json
        if not isinstance(theme, dict):
            raise ValueError("Invalid theme JSON file")
        tables = {"variables", "custom_labels", "custom_icons"}
        fields = {"theme_name", "custom_css", "raw_custom_css", "raw_font_url",
                  "font_family", "font_weight", "font_style", "custom_macro_title",
                  "custom_macro_version", "bg_type", "custom_bg_url", "grad1", "grad2", "grad3"}
        clean = {}
        for key, value in theme.items():
            if key in tables:
                if not isinstance(value, dict) or not all(
                    isinstance(k, str) and isinstance(v, str) and k not in {"__proto__", "constructor", "prototype"}
                    and (key != "variables" or k.startswith("--")) for k, v in value.items()
                ):
                    raise ValueError("Invalid theme JSON file")
                clean[key] = value
            elif key in fields:
                if not isinstance(value, str):
                    raise ValueError("Invalid theme JSON file")
                clean[key] = value
        if not clean or len(json.dumps(clean, ensure_ascii=False).encode("utf-8")) > 2_000_000:
            raise ValueError("Invalid theme JSON file")
        return clean

    def import_theme(self, theme_json):
        """Apply an explicitly supplied theme. Picking a file only previews it."""
        try:
            theme = self._checked_theme(theme_json)
            saved = self.save_config_patch({"custom_theme_data": theme, "selected_theme": "custom"},
                                           {"custom_theme_data": self.get_config().get("custom_theme_data") or {}})
            if not saved or not saved.get("success"):
                return {"success": False, "error": "Failed to save theme"}
            return {"success": True, "theme": theme}
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    def save_theme_file(self, theme_json):
        """Export without switching presets or saving the profile a second time."""
        from tempfile import NamedTemporaryFile
        tmp = None
        try:
            theme = self._checked_theme(theme_json)
            themes_dir = APPDATA_BASE / "themes"
            themes_dir.mkdir(parents=True, exist_ok=True)
            theme_path = themes_dir / "endsol-theme.json"
            content = json.dumps(theme, indent=2, ensure_ascii=False) + "\n"
            if len(content.encode("utf-8")) > 2_000_000:
                return {"success": False, "error": "Theme file is too large."}
            with NamedTemporaryFile("wb", dir=themes_dir, delete=False) as handle:
                tmp = Path(handle.name)
                handle.write(content.encode("utf-8"))
            tmp.replace(theme_path)
            return {"success": True, "path": str(theme_path)}
        except Exception as exc:
            return {"success": False, "error": str(exc)}
        finally:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass

    def import_theme_file(self):
        """Open a theme from the user's local EndSolMacro/themes folder."""
        try:
            themes_dir = APPDATA_BASE / "themes"
            themes_dir.mkdir(parents=True, exist_ok=True)
            if not self._window:
                return {"success": False, "error": "Window not available"}
            result = self._window.create_file_dialog(
                webview.FileDialog.OPEN,
                directory=str(themes_dir),
                allow_multiple=False,
                file_types=("Theme JSON (*.json)",),
            )
            if not result:
                return {"success": False, "error": "No theme selected"}
            path = result[0] if isinstance(result, (list, tuple)) else result
            with open(path, "rb") as f:
                raw = f.read(2_000_001)
            if len(raw) > 2_000_000:
                return {"success": False, "error": "Theme file is too large."}
            return {"success": True, "theme": self._checked_theme(raw.decode("utf-8-sig"))}
        except (ValueError, RecursionError):
            return {"success": False, "error": "Invalid theme JSON file"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def send_webhook_status(self, status: str, color: int):
        if getattr(self._tracker, "_spot_fishing_active", False):
            return {"success": False, "sent": 0, "total": 0, "error": "Discord is paused while fishing in place."}
        if self._tracker and hasattr(self._tracker, 'send_webhook_status'):
            return self._tracker.send_webhook_status(status, color)
        return {"success": False, "sent": 0, "total": 0}

    def check_winocr_status(self):
        # Availability check must stay fast; importing the Windows OCR bridge
        # can block while Windows initializes its language component.
        try:
            import importlib.util
            import importlib.metadata
            if importlib.util.find_spec("winocr") is None:
                return {"installed": False, "version": None}
            try:
                version = importlib.metadata.version("winocr")
            except Exception:
                version = "unknown"
            return {"installed": True, "version": version}
        except Exception as e:
            return {"installed": False, "version": None, "error": str(e)}

    def test_webhook(self, url):
        """Send a real Discord webhook test and return structured diagnostics."""
        if getattr(self._tracker, "_spot_fishing_active", False):
            return {"success": False, "error": "Discord is paused while fishing in place."}
        from biome_tracker.config import is_discord_webhook_url
        value = str(url or "").strip()
        if not is_discord_webhook_url(value):
            return {"success": False, "error": "Invalid Discord webhook URL"}
        try:
            from biome_tracker.base_support import safe_post
            response = safe_post(value, json={"content": "EndSol Macro webhook test"}, timeout=10)
            if response is None:
                return {"success": False, "error": "Network request failed"}
            if 200 <= response.status_code < 300:
                return {"success": True, "status": response.status_code}
            return {"success": False, "status": response.status_code, "error": "Discord rejected the webhook"}
        except Exception as exc:
            return {"success": False, "error": str(exc)}

    def get_recorder_status(self):
        return getattr(self._tracker, "_is_recording", False) if self._tracker else False

    def start_macro_recording(self, custom: bool = False):
        if self._tracker:
            if getattr(self._tracker, "_spot_fishing_active", False):
                return {"ok": False, "error": "Stop fishing in place first."}
            if custom and self._tracker.detection_running:
                return {"ok": False, "error": "Stop the macro before recording a custom function."}
            if self._tracker.start_recording_path(custom=custom) is False:
                return {"ok": False, "error": "Open the Roblox client before recording."}
            return {"ok": True}
        return {"ok": False, "error": "No tracker"}

    def start_macro_recording_potion(self, name: str):
        if getattr(self._tracker, "_spot_fishing_active", False):
            return {"ok": False, "error": "Stop fishing in place first."}
        clean_name = os.path.splitext(os.path.basename(str(name or "").strip()))[0]
        if not clean_name:
            return {"ok": False, "error": "Potion name is required"}
        if self._tracker:
            self._tracker.start_recording_path()
            self._active_potion_recording_name = clean_name
            return {"ok": True, "name": clean_name}
        return {"ok": False, "error": "No tracker"}

    def stop_macro_recording(self):
        if self._tracker: return self._tracker.stop_recording_path("obby", save_dir="paths")
        return "No tracker"

    def stop_macro_recording_potion(self, name: str):
        if self._tracker:
            return self._tracker.stop_recording_path(name, save_dir="crafting_files_do_not_open")
        return "No tracker"

    def _get_frontend_url(self):
        res = get_frontend_entry()
        return (res or {}).get("url", "")

    def _open_recorder(self, mode: str = "obby"):
        url = get_frontend_entry().get("url")
        if not url:
            return {"ok": False, "error": "The EndSol panel is missing."}
        query = "window=recorder"
        if mode == "potion":
            query += "&mode=potion"
        elif mode == "custom":
            query += "&mode=custom"
        if mode == "potion":
            title = "Potion Recorder"
        elif mode == "custom":
            title = "Custom Path Recorder"
        else:
            title = "Obby Recorder"

        win_kwargs = {
            "title": title,
            "js_api": self,
            "width": 380,
            "height": 320,
            "resizable": True,
            "on_top": True,
        }

        win_kwargs["url"] = f'{url}#{query}'

        webview.create_window(**win_kwargs)
        threading.Thread(target=_apply_native_window_icon_when_ready, args=(win_kwargs["title"],), daemon=True).start()

    def open_recorder_window(self):
        self._open_recorder("obby")

    def open_recorder_window_custom(self):
        """Recorder for the Custom Paths tab: keeps events in memory instead
        of overwriting the default Obby path file."""
        self._open_recorder("custom")

    def open_recorder_window_potion(self):
        self._open_recorder("potion")

    def stop_macro_recording_custom(self):
        """Stop a Custom Paths recording WITHOUT writing paths/obby.json.
        The events stay in memory until save_recording_as_custom_path is called."""
        if self._tracker:
            res = self._tracker.stop_recording_path("", save_dir="", save=False)
            events = getattr(self._tracker, "_recorded_events", []) or []
            return {"ok": res == "OK", "events": len(events), "message": res}
        return {"ok": False, "error": "No tracker"}

    def list_potion_files(self):
        try:
            rec_dir = "crafting_files_do_not_open"
            if os.path.isdir(rec_dir):
                return sorted([f for f in os.listdir(rec_dir) if f.lower().endswith(".json")])
        except Exception:
            pass
        return []

    def check_obby_path_exists(self):
        try:
            obby_file = os.path.join(os.getcwd(), "paths", "obby.json")
            if not os.path.isfile(obby_file):
                return False
            with open(obby_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            return bool(data)
        except Exception:
            return False

    def replay_recording(self):
        if getattr(self._tracker, "_spot_fishing_active", False):
            return "Stop fishing in place first."
        if self._tracker:
            return self._tracker.replay_path_recording("obby", save_dir="paths")
        return "No tracker"

    def replay_potion_recording(self, name: str):
        if getattr(self._tracker, "_spot_fishing_active", False):
            return "Stop fishing in place first."
        if self._tracker:
            return self._tracker.replay_path_recording(name, save_dir="crafting_files_do_not_open")
        return "No tracker"

    def check_potion_auto_state(self):
        """live readout of the crafting Auto button state."""
        if not self._tracker:
            return {"ok": False, "error": "No tracker"}
        region = self._tracker.config.get("potion_auto_state_region") or []
        rgb = None
        if valid_client_region(region, self._calibration_client_rect()):
            rgb = self._tracker._potion_region_mean_rgb(region)
        state = self._tracker._potion_auto_state() if rgb is not None else None
        return {"ok": True, "state": state, "color": rgb}

    def _test_recording_keybind(self, attr):
        tracker = self._tracker
        if not tracker or getattr(tracker, "_spot_fishing_active", False) is True:
            return

        def test_record():
            try:
                keys = [key.strip().lower() for key in getattr(tracker, attr).get().split("+") if key.strip()]
                if not keys:
                    return
                keys = [("ctrl" if key == "control" else key) for key in keys]
                time.sleep(2)
                if self._tracker is not tracker or getattr(tracker, "_spot_fishing_active", False) is True:
                    return
                aura = attr == "aura_record_keybind_var"
                target = (tracker._aura_record_foreground() if aura else
                          tracker._preferred_main_hwnd(tracker._find_roblox_hwnds()))
                if not target or win32gui.GetForegroundWindow() != target:
                    window = "a Roblox window" if aura else "the main Roblox window"
                    tracker.append_log(f"[Controls] Keybind test skipped. Focus {window} and try again.")
                    return
                pyautogui.hotkey(*keys)
            except Exception as error:
                print(f"Keybind test failed: {error}")

        threading.Thread(target=test_record, daemon=True).start()

    def test_aura_keybind(self):
        self._test_recording_keybind("aura_record_keybind_var")

    def test_biome_keybind(self):
        self._test_recording_keybind("rarest_biome_keybind_var")

    def align_camera(self):
        if getattr(self._tracker, "_spot_fishing_active", False):
            return {"success": False, "error": "Stop fishing in place first."}
        if self._tracker:
            return self._tracker.align_camera()
        return {"success": False, "error": "The macro is still loading."}

    def emit_calibration_result(self, data):
        if not isinstance(data, dict):
            return
        if self._tracker and self._pending_calibration_key:
            if self._pending_calibration_bounds and (
                    not self._calibration_editable()
                    or self._calibration_client_rect() != self._pending_calibration_bounds):
                return
            try:
                key = data.get("key") or self._pending_calibration_key
                if key != self._pending_calibration_key:
                    return
                fields = ("x", "y", "w", "h") if self._pending_calibration_mode == "region" else ("x", "y")
                value = data.get("value")
                if not isinstance(value, (list, tuple)):
                    value = [data.get(field) for field in fields]
                clean, errors = validate_calibration_values({key: value})
                if errors or len(value) != len(fields):
                    return
                if not key.startswith("egg_click_failsafe_"):
                    changes = {}
                    with _panel_commit_lock:
                        self._record_workbench_point(changes, key, clean[key])
                        if save_config(changes) is False:
                            raise OSError("Could not write the calibration.")
                        self._tracker.config.update(changes)
                    self._emit_config_update()
            except Exception as e:
                print(f"[Calibration] Failed to persist result: {e}")
                return
        if self._window:
            js_data = json.dumps(data)
            self._window.evaluate_js(
                f"if(window.onCalibrationResult) window.onCalibrationResult({js_data});"
                f"if(window.onCalibrationResultMisc) window.onCalibrationResultMisc({js_data});"
            )

    def get_client_rect(self):
        """The Roblox client area on screen — the anchor every calibration
        value is measured against."""
        try:
            rect = self._calibration_client_rect()
            return {"success": True, "client_rect": list(rect) if rect else None}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def _calibration_editable(self):
        return bool(self._tracker and self.get_macro_status() == "STOPPED"
                    and not getattr(self._tracker, "_is_recording", False)
                    and not getattr(self._tracker, "_spot_fishing_active", False))

    def get_calibration_workbench(self):
        from biome_tracker.coordinates import valid_client_point, valid_client_region

        cfg = self.get_config() or {}
        rect = self._calibration_client_rect()
        reference = cfg.get("_calibration_reference_rect")
        monitor, scale, mode = None, None, None
        if rect and sys.platform == "win32":
            try:
                import ctypes
                import win32api
                tracker = self._tracker
                hwnd = tracker._preferred_main_hwnd(tracker._find_roblox_hwnds())
                if hwnd and get_client_rect_screen(hwnd) == rect:
                    handle = win32api.MonitorFromWindow(hwnd, 2)
                    info = win32api.GetMonitorInfo(handle)
                    monitor = [item[0] for item in win32api.EnumDisplayMonitors()].index(handle) + 1
                    dpi = ctypes.windll.user32.GetDpiForWindow(hwnd)
                    if dpi:
                        scale = f"{round(dpi / 96 * 100)}%"
                    left, top, right, bottom = info["Monitor"]
                    mode = "Fullscreen" if tuple(rect) == (left, top, right-left, bottom-top) else "Windowed"
            except Exception:
                pass
        values = self._calibration_payload()
        raw_meta = cfg.get("_calibration_meta")
        meta = raw_meta if isinstance(raw_meta, dict) else {}
        sources = {}
        states = {}
        for key, value in values.items():
            entry = meta.get(key)
            kind = entry.get("source") if isinstance(entry, dict) else None
            if kind not in {"manual", "preset", "imported"}:
                kind = "preset" if cfg.get("_calibration_source") == "preset" else "unknown"
            sources[key] = kind
            if not any(value):
                states[key] = "unset"
            elif not rect:
                states[key] = "saved"
            else:
                check = valid_client_point if len(value) == 2 else valid_client_region
                states[key] = "inside" if check(value, rect) else "outside"
        geometry_known = bool(isinstance(reference, (list, tuple)) and len(reference) == 4 and not meta.get("_mixed"))
        return {
            "rect": list(rect) if rect else None,
            "reference": list(reference) if geometry_known else None,
            "monitor": monitor, "scale": scale, "mode": mode,
            "preset": {"resolution": cfg.get("calibration_preset_resolution"), "scale": cfg.get("calibration_preset_scale"),
                       "mode": cfg.get("calibration_preset_mode"), "source": cfg.get("_calibration_source")},
            "match": ("unknown" if not rect or not geometry_known else
                      "different" if tuple(reference) != tuple(rect) or
                      (cfg.get("_calibration_source") == "preset" and (
                          (scale and cfg.get("calibration_preset_scale") not in (None, "", scale))
                          or (mode and cfg.get("calibration_preset_mode") not in (None, "", mode)))) else "same"),
            "states": states, "sources": sources, "editable": self._calibration_editable(),
        }

    def check_calibrated_button(self, key):
        from biome_tracker.calibration_preview import preview_calibration
        from biome_tracker.coordinates import capture_roblox_client

        if key not in {"fishing_click_position", "fishing_confirm_sell_all_button"}:
            return {"status": "invalid"}
        if not self._calibration_editable():
            return {"status": "running"}
        tracker = self._tracker
        hwnd = tracker._preferred_main_hwnd(tracker._find_roblox_hwnds())
        rect = get_client_rect_screen(hwnd) if hwnd else None
        if not rect:
            return {"status": "unavailable"}
        point = self._calibration_payload().get(key)
        config = self.get_config() or {}
        fish_area = config.get("fishing_start_button_region")
        frame = None

        def capture(region):
            nonlocal frame
            if (not self._calibration_editable() or hwnd != tracker._preferred_main_hwnd(tracker._find_roblox_hwnds())
                    or get_client_rect_screen(hwnd) != rect):
                return None
            if frame is None:
                frame = capture_roblox_client(hwnd)
            if frame is None or tuple(frame.size) != tuple(rect[2:]):
                return None
            x, y, w, h = region
            left, top = rect[:2]
            return frame.crop((x-left, y-top, x-left+w, y-top+h))

        result = preview_calibration(key, point, rect, capture, config=config, ocr=tracker.extract_text_winocr)
        if (not self._calibration_editable() or hwnd != tracker._preferred_main_hwnd(tracker._find_roblox_hwnds())
                or get_client_rect_screen(hwnd) != rect or self._calibration_payload().get(key) != point
                or (self.get_config() or {}).get("fishing_start_button_region") != fish_area):
            return {"status": "unavailable"}
        return result

    @staticmethod
    def _calibration_profile_name(value):
        return re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", str(value or "")).strip(" .")[:80].rstrip(" .")

    def save_named_calibration(self, name, keys=None):
        if not self._calibration_editable():
            return {"success": False, "reason": "running"}
        name = self._calibration_profile_name(name)
        if not name or name.startswith("_") or re.match(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", name, re.I):
            return {"success": False, "reason": "name"}
        return self.save_calibration(name, allow_replace=False, keys=keys)

    def review_calibration_change(self, kind, value=None):
        self._calibration_review = None
        if not self._calibration_editable():
            return {"success": False, "reason": "running"}
        if kind not in {"preset", "import", "saved", "undo"}:
            return {"success": False, "reason": "invalid"}
        try:
            if kind == "preset":
                profile = value
            elif kind == "import":
                if not self._window:
                    return {"success": False, "reason": "unavailable"}
                result = self._window.create_file_dialog(webview.FileDialog.OPEN, directory=str(self._calibrations_dir()),
                                                          allow_multiple=False, file_types=("Calibration JSON (*.json)",))
                if not result:
                    return {"success": False, "reason": "cancelled"}
                path = Path(result[0] if isinstance(result, (list, tuple)) else result)
            else:
                name = "_backup_latest" if kind == "undo" else self._calibration_profile_name(value)
                if not name or (kind == "saved" and name.startswith("_")):
                    return {"success": False, "reason": "name"}
                path = self._calibrations_dir() / f"{name}.json"
            if kind != "preset":
                if not path.is_file() or path.stat().st_size > 256 * 1024:
                    return {"success": False, "reason": "invalid"}
                profile = json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(profile, dict):
                return {"success": False, "reason": "invalid"}
            if profile.get("format") not in (None, "EndSolMacroCalibration") or profile.get("version") not in (None, 1, 2):
                return {"success": False, "reason": "invalid"}
            current = self._calibration_payload()
            values, errors = self._validated_calibration_profile(profile, "preset" if kind == "preset" else "custom")
            if errors or not values:
                return {"success": False, "reason": "invalid", "validation_errors": errors[:5]}
            if not self._calibration_editable():
                return {"success": False, "reason": "running"}
            token = secrets.token_urlsafe(16)
            window = self.get_calibration_workbench()
            self._calibration_review = (token, kind, profile, current, window["rect"])
            live = window["rect"]
            ref = preset_reference_rect(profile)
            mismatch = bool(live and ref and (
                tuple(live) != tuple(ref)
                or (window.get("scale") and profile.get("scale") and window["scale"] != profile["scale"])
                or (window.get("mode") and profile.get("mode") and window["mode"] != profile["mode"])))
            return {"success": True, "token": token, "kind": kind, "provided": len(values),
                    "changed": [k for k, v in values.items() if current.get(k) != v],
                    "untouched": len(current.keys() - values.keys()),
                    "outside": [k for k, v in values.items() if live and any(v) and
                                not (valid_client_point(v, live) if len(v) == 2 else valid_client_region(v, live))],
                    "match": "unknown" if not live or not ref else ("different" if mismatch else "same"),
                    "client_rect": list(ref) if ref else None,
                    "mode": profile.get("mode"), "scale": profile.get("scale")}
        except (ValueError, OSError, TypeError):
            return {"success": False, "reason": "invalid"}

    def confirm_calibration_change(self, token):
        review = self._calibration_review
        if not self._calibration_editable():
            return {"success": False, "reason": "running"}
        live = self._calibration_client_rect()
        if (not review or token != review[0] or review[3] != self._calibration_payload()
                or review[4] != (list(live) if live else None)):
            return {"success": False, "reason": "stale"}
        self._calibration_review = None
        _, kind, profile, _, _ = review
        return self._apply_calibration_values(profile, "preset" if kind == "preset" else "custom")

    def create_calibration_window(self, key="unknown", window_type="point"):
        if not self._calibration_editable():
            return {"success": False, "reason": "running"}
        self._pending_calibration_key = key
        self._pending_calibration_mode = window_type
        if not self._calib_mgr:
            return {"success": False, "reason": "unavailable"}
        bounds = self._calibration_client_rect() if key in self._calibration_payload() else None
        if key in self._calibration_payload() and not bounds:
            return {"success": False, "reason": "window"}
        self._pending_calibration_bounds = bounds
        self._calib_mgr.request_calibration(config_key=key, window_type=window_type, bounds=bounds)
        return {"success": True}

    def take_calibration_screenshot(self):
        if getattr(self._tracker, "_spot_fishing_active", False):
            raise RuntimeError("Stop fishing in place first.")
        image = pyautogui.screenshot()
        out_dir = APPDATA_BASE / "images"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"calibration_{int(time.time() * 1000)}.png"
        image.save(path)
        return [str(path), int(image.width), int(image.height)]

    def _calibrations_dir(self):
        path = APPDATA_BASE / "Calibrations"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _calibration_payload(self):
        from biome_tracker.defaults import DEFAULT_CONFIG
        cfg = self.get_config() if callable(getattr(self, "get_config", None)) else (self._tracker.config if self._tracker else {})
        if not isinstance(cfg, dict):
            return {}
        payload = {}
        for key, default in DEFAULT_CONFIG.items():
            if key.startswith("_") or key.startswith("calibration_preset_"):
                continue
            if (isinstance(default, (list, tuple)) and len(default) in (2, 4)
                    and all(type(v) in (int, float) for v in default)):
                value = cfg.get(key)
                if (isinstance(value, (list, tuple)) and len(value) == len(default)
                        and all(type(v) in (int, float) for v in value)):
                    payload[key] = list(value)
                else:
                    payload[key] = [0] * len(default)
        return payload

    def _calibration_client_rect(self):
        tracker = self._tracker
        if tracker:
            hwnd = tracker._preferred_main_hwnd(tracker._find_roblox_hwnds())
            return get_client_rect_screen(hwnd) if hwnd else None
        return get_client_rect_screen()

    def _record_workbench_point(self, changes, key, value):
        cfg = self.get_config() or {}
        rect = self._calibration_client_rect()
        record_calibration(changes, key, value, rect)
        stored = cfg.get("_calibration_reference_rect")
        raw_meta = cfg.get("_calibration_meta")
        meta = dict(raw_meta) if isinstance(raw_meta, dict) else {}
        if not rect or tuple(stored or ()) != tuple(rect):
            meta["_mixed"] = True
        if cfg.get("_calibration_source") == "preset":
            for k in self._calibration_payload():
                meta.setdefault(k, {"source": "preset"})
        meta[key] = {"source": "manual", "client_rect": list(rect) if rect else None}
        changes["_calibration_meta"] = meta

    def save_calibration_value(self, key, value):
        allowed = self._calibration_payload() if self._tracker else {}
        if not isinstance(key, str) or key.startswith("_") or key not in allowed:
            return {"success": False, "error": "Unknown calibration."}
        clean, errors = validate_calibration_values({key: value})
        if errors:
            return {"success": False, "error": errors[0]}
        if len(clean[key]) != len(allowed[key]):
            return {"success": False, "error": "A point and a region are not interchangeable."}
        changes = {}
        with _panel_commit_lock:
            self._record_workbench_point(changes, key, clean[key])
            if save_config(changes) is False:
                return {"success": False, "error": "Could not write the calibration."}
            self._tracker.config.update(changes)
        return {"success": True}

    def list_calibrations(self):
        """List portable profiles with their target display metadata.

        Files copied into %LOCALAPPDATA%/EndSolMacro/Calibrations are
        automatically discoverable; malformed or incomplete profiles remain
        visible with an invalid status instead of being silently hidden.
        """
        try:
            profiles = []
            for path in sorted(self._calibrations_dir().glob("*.json"), key=lambda item: item.name.lower()):
                item = {"name": path.stem, "resolution": "", "scale": "", "mode": "", "valid": False, "error": ""}
                try:
                    payload = json.loads(path.read_text(encoding="utf-8"))
                    values = payload.get("calibrations", {}) if isinstance(payload, dict) else {}
                    _valid, errors = validate_calibration_values(values, allow_incomplete=False)
                    item.update({
                        "resolution": payload.get("resolution", "") if isinstance(payload, dict) else "",
                        "scale": payload.get("scale", "") if isinstance(payload, dict) else "",
                        "mode": payload.get("mode", "") if isinstance(payload, dict) else "",
                        "valid": not errors and bool(_valid),
                        "error": "; ".join(errors[:3]),
                    })
                except Exception as exc:
                    item["error"] = str(exc)
                profiles.append(item)
            return {"success": True, "files": [item["name"] for item in profiles], "profiles": profiles}
        except Exception as e:
            return {"success": False, "error": str(e), "files": [], "profiles": []}

    # ── Custom Paths API ──────────────────────────────────────────────

    def list_custom_paths(self):
        try:
            from biome_tracker.custom_path_manager import list_custom_paths, FEATURE_LABELS
            paths = list_custom_paths()
            return {"success": True, "paths": paths, "features": FEATURE_LABELS}
        except Exception as e:
            return {"success": False, "error": str(e), "paths": [], "features": {}}

    def get_custom_path(self, path_id: str):
        try:
            from biome_tracker.custom_path_manager import get_custom_path
            data = get_custom_path(path_id)
            if data is None:
                return {"success": False, "error": "Path not found"}
            return {"success": True, "data": data}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def save_custom_path(self, path_id: str, events: list, feature: str = "", label: str = "", speed_multiplier: float = 1.0):
        try:
            from biome_tracker.custom_path_manager import save_custom_path, get_custom_path
            existing_meta = (get_custom_path(path_id) or {}).get("meta", {})
            # Preserve the original walk-speed stamp when editing an existing
            # path; stamp the current mode only for new paths.
            recorded_nonvip = existing_meta.get("recorded_nonvip", None)
            if recorded_nonvip is None:
                recorded_nonvip = self.get_config().get("non_vip_movement_path", False)
            ok = save_custom_path(
                path_id, events, feature, label, speed_multiplier,
                recorded_nonvip=recorded_nonvip,
                created=existing_meta.get("created", ""),
            )
            return {"success": ok}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def delete_custom_path(self, path_id: str):
        try:
            from biome_tracker.custom_path_manager import delete_custom_path
            ok = delete_custom_path(path_id)
            return {"success": ok}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def assign_custom_path(self, path_id: str, feature: str):
        try:
            from biome_tracker.custom_path_manager import FEATURE_LABELS, normalize_feature_name, update_path_meta
            feature = normalize_feature_name(feature)
            if feature and feature not in FEATURE_LABELS:
                return {"success": False, "error": "Unknown feature"}
            return update_path_meta(path_id, feature=feature)
        except Exception as e:
            return {"success": False, "error": str(e)}

    def custom_paths_set_enabled(self, path_id: str, enabled: bool):
        try:
            from biome_tracker.custom_path_manager import update_path_meta
            return update_path_meta(path_id, enabled=bool(enabled))
        except Exception as e:
            return {"success": False, "error": str(e)}

    def custom_paths_set_trigger(self, path_id: str, enabled: bool = False,
                                 interval_min: float = 0.0, biome: str = "",
                                 during_fishing: bool = False, order: int = 0):
        try:
            from biome_tracker.custom_path_manager import set_path_trigger
            return set_path_trigger(path_id, enabled, interval_min, biome, during_fishing, order)
        except Exception as e:
            return {"success": False, "error": str(e)}

    def custom_paths_run_now(self, path_id: str):
        try:
            from biome_tracker.custom_path_manager import get_custom_path
            data = get_custom_path(path_id, refit=False)
            if not data or not data["events"]:
                return {"success": False, "error": "Recording not found or empty"}
            if not (data.get("meta") or {}).get("enabled", True):
                return {"success": False, "error": "Enable the recording before running it."}
            tracker = self._tracker
            sched = getattr(tracker, "_action_scheduler", None)
            if not sched or not tracker.detection_running:
                return {"success": False, "error": "Start the macro first."}
            fishing = self._is_fishing_mode_enabled()
            if fishing and not self._fishing_config_provider().get("fishing_enable_selling", False):
                return {"success": False, "error": "Enable fish selling to run a recording after the sale."}
            sched.enqueue_action(
                lambda: tracker._run_custom_path(path_id),
                name=f"custom_path_manual:{path_id}", priority=8, coalesce=True)
            return {"success": True, "after_sale": fishing}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def save_recording_as_custom_path(self, name: str, feature: str = "", include_mouse: bool = False):
        try:
            from biome_tracker.custom_path_manager import save_recording_as_custom
            events = getattr(self._tracker, "_recorded_events", [])
            if not events:
                return {"success": False, "error": "No recording data available. Record a path in the Recorder first (do not close the panel in between)."}
            if not include_mouse:
                # Movement paths only need the keyboard: WASD, Space, E, etc.
                events = [ev for ev in events if not str(ev.get("type", "")).startswith("mouse")]
            if not events:
                return {"success": False, "error": "Recording contains only mouse actions — nothing to save for a walk path."}
            rect = getattr(self._tracker, "_record_client_rect", None)
            path_id = save_recording_as_custom(
                events, name, feature,
                recorded_nonvip=getattr(self._tracker, "_record_nonvip", None),
                client_rect=list(rect) if rect else None,
            )
            return {"success": True, "path_id": path_id}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def _calibration_saved_geometry(self, cfg, values):
        meta = cfg.get("_calibration_meta")
        meta = meta if isinstance(meta, dict) else {}
        rect = cfg.get("_calibration_reference_rect") or cfg.get("_calibration_runtime_rect")
        resolution = scale = mode = ""
        if cfg.get("_calibration_source") == "preset" and not meta.get("_mixed"):
            resolution = cfg.get("calibration_preset_resolution", "")
            scale = cfg.get("calibration_preset_scale", "")
            mode = cfg.get("calibration_preset_mode", "")
        elif meta.get("_mixed"):
            rect = None
        marked = [meta.get(key) for key, value in values.items() if any(value)]
        known = [tuple(item.get("client_rect") or ()) for item in marked if isinstance(item, dict)]
        if marked and len(known) == len(marked) and len(known[0]) == 4 and len(set(known)) == 1:
            rect = known[0]
            current = self.get_calibration_workbench()
            if current["rect"] == list(rect):
                scale, mode = current.get("scale") or "", current.get("mode") or ""
        return {"resolution": resolution, "scale": scale, "mode": mode,
                "client_rect": list(rect) if rect else None}

    def save_calibration(self, name: str, *, allow_replace=True, keys=None):
        try:
            from biome_tracker.config import _write_config

            clean = self._calibration_profile_name(name)
            if not clean:
                return {"success": False, "error": "Enter a calibration name."}
            path = self._calibrations_dir() / f"{clean}.json"
            if not allow_replace and path.exists():
                return {"success": False, "reason": "exists"}
            cfg = self.get_config()
            values = self._calibration_payload()
            if keys is not None:
                if not isinstance(keys, list) or not keys or any(not isinstance(key, str) or key not in values for key in keys):
                    return {"success": False, "reason": "invalid"}
                values = {key: values[key] for key in keys}
            payload = {
                "name": clean,
                "format": "EndSolMacroCalibration",
                "version": 2,
                "saved_at": datetime.now(timezone.utc).isoformat(),
                **self._calibration_saved_geometry(cfg, values),
                "calibrations": values,
            }
            _write_config(path, payload, keep_last_good=False)
            return {"success": True, "name": clean, "path": str(path)}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def backup_current_calibration(self):
        return self.save_calibration("_backup_latest")

    def load_calibration(self, name: str):
        try:
            clean = re.sub(r"[^A-Za-z0-9 _.-]+", "_", str(name or "")).strip(" .")[:80]
            path = self._calibrations_dir() / f"{clean}.json"
            if not path.exists():
                return {"success": False, "error": "Calibration file not found."}
            payload = json.loads(path.read_text(encoding="utf-8"))
            values = payload.get("calibrations", {}) if isinstance(payload, dict) else {}
            valid, errors = validate_calibration_values(values, allow_incomplete=False)
            if errors:
                return {"success": False, "error": "Invalid calibration profile.", "validation_errors": errors}
            if not valid:
                return {"success": False, "error": "No calibration coordinates found."}
            return {"success": True, "name": clean, "calibrations": valid, "resolution": payload.get("resolution", ""), "scale": payload.get("scale", ""), "mode": payload.get("mode", "")}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def export_calibration_file(self, name: str = ""):
        try:
            if not self._window: return {"success": False, "error": "Window not available"}
            clean = re.sub(r"[^A-Za-z0-9 _.-]+", "_", str(name or "")).strip(" .")[:80]
            save_filename = f"{clean}.json" if clean else "EndSol-calibration.json"
            result = self._window.create_file_dialog(webview.FileDialog.SAVE, directory=str(self._calibrations_dir()), save_filename=save_filename, file_types=("Calibration JSON (*.json)",))
            if not result: return {"success": False, "error": "Export cancelled"}
            path = result[0] if isinstance(result, (list, tuple)) else result
            payload = self._calibration_payload()
            cfg = self.get_config()
            meta = {
                "format": "EndSolMacroCalibration",
                "version": 2,
                "saved_at": datetime.now(timezone.utc).isoformat(),
                **self._calibration_saved_geometry(cfg, payload),
                "calibrations": payload,
            }
            Path(path).write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
            return {"success": True, "path": str(path), "count": len(payload),
                    "resolution": meta["resolution"], "scale": meta["scale"], "mode": meta["mode"]}
        except Exception as e: return {"success": False, "error": str(e)}

    def import_calibration_file(self):
        try:
            if not self._window: return {"success": False, "error": "Window not available"}
            result = self._window.create_file_dialog(webview.FileDialog.OPEN, directory=str(self._calibrations_dir()), allow_multiple=False, file_types=("Calibration JSON (*.json)",))
            if not result: return {"success": False, "error": "Import cancelled"}
            path = result[0] if isinstance(result, (list, tuple)) else result
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
            values = payload.get("calibrations") if isinstance(payload, dict) else None
            if not isinstance(values, dict): return {"success": False, "error": "This is not an EndSol calibration file."}
            result = self._apply_calibration_values(payload, "custom")
            return {**result, "path": str(path), "resolution": payload.get("resolution", ""),
                    "scale": payload.get("scale", ""), "mode": payload.get("mode", "")}
        except json.JSONDecodeError: return {"success": False, "error": "Invalid calibration JSON file."}
        except Exception as e: return {"success": False, "error": str(e)}

    def _validated_calibration_profile(self, profile, source):
        valid, errors = validate_calibration_values(profile.get("calibrations"), allow_incomplete=False)
        valid.pop("_calibration_meta", None)
        allowed = self._calibration_payload()
        for key, coords in valid.items():
            if key not in allowed or len(coords) != len(allowed[key]):
                errors.append(f"{key}: unknown calibration or wrong number of coordinates")
        if source == "preset" and not errors and profile.get("resolution") == "1920x1080" and profile.get("scale") == "100%":
            mode = str(profile.get("mode", "")).casefold()
            reference = preset_reference_rect(profile)
            defaults = (JAKE_CALIBRATIONS if mode == "fullscreen" and reference == (0, 0, 1920, 1080) else
                        JAKE_WINDOWED_CALIBRATIONS if mode == "windowed" and reference == (0, 23, 1920, 1017) else {})
            for key, point in defaults.items():
                valid.setdefault(key, list(point))
        return valid, errors

    def _apply_calibration_values(self, profile, source):
        if not isinstance(profile, dict):
            return {"success": False, "error": "Invalid calibration profile."}
        valid, errors = self._validated_calibration_profile(profile, source)
        if errors or not valid:
            return {"success": False, "error": "Invalid calibration coordinates.", "validation_errors": errors}
        current = dict(self.get_config())
        reference = preset_reference_rect(profile)
        raw_meta = current.get("_calibration_meta", {})
        meta = dict(raw_meta) if isinstance(raw_meta, dict) else {}
        for key in valid:
            meta[key] = {"source": "preset" if source == "preset" else "imported"}
        partial = bool(set(self._calibration_payload()) - valid.keys())
        if partial and tuple(reference or ()) != tuple(current.get("_calibration_reference_rect") or ()):
            meta["_mixed"] = True
        elif not partial:
            meta.pop("_mixed", None)
        changes = {
            **valid,
            "_calibration_meta": meta,
            "_calibration_reference_rect": list(reference) if reference else None,
            "_calibration_runtime_rect": None,
            "_calibration_source": source,
            "calibration_preset_resolution": str(profile.get("resolution") or ""),
            "calibration_preset_scale": str(profile.get("scale") or ""),
            "calibration_preset_mode": str(profile.get("mode") or ""),
        }
        backup = self.backup_current_calibration() if any(current.get(k) != v for k, v in changes.items()) else {}
        if backup.get("success") is False:
            return backup
        with _panel_commit_lock:
            if save_config(changes) is False:
                return {"success": False, "error": "Could not write the calibration preset."}
            if self._tracker:
                self._tracker.config.update(changes)
        return {"success": True, "count": len(valid), "backup": backup.get("name")}

    def apply_calibration_preset(self, preset: dict):
        try:
            return self._apply_calibration_values(preset, "preset")
        except Exception as error:
            return {"success": False, "error": str(error)}

    def display_calibration_overview(self, fields, hint, filtered=False):
        if not self._tracker or not self._calib_mgr:
            return {"success": False, "reason": "unavailable"}
        if self.get_macro_status() != "STOPPED" or getattr(self._tracker, "_is_recording", False):
            return {"success": False, "reason": "running"}

        descriptions = {}
        if isinstance(fields, list):
            for field in fields[:200]:
                if isinstance(field, dict) and isinstance(field.get("key"), str):
                    descriptions[field["key"]] = field
        items = []
        for key, value in self._calibration_payload().items():
            if filtered is True and key not in descriptions:
                continue
            if not any(value) or (len(value) == 4 and min(value[2:]) <= 0):
                continue
            field = descriptions.get(key, {})
            color = field.get("color")
            items.append({
                "value": value,
                "label": str(field.get("label") or key.replace("_", " ").capitalize())[:160],
                "color": color if isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color) else "#d7dce5",
            })
        if not items:
            return {"success": False, "reason": "empty"}
        self._calib_mgr.request_overview(items, str(hint)[:200])
        return {"success": True}

    def display_all_fishing_calibrations_on_screen(self, duration_ms: int = 3000):
        if getattr(self._tracker, "_spot_fishing_active", False):
            return False
        try:
            cfg = self.get_config() if callable(getattr(self, "get_config", None)) else {}
            if not isinstance(cfg, dict):
                cfg = {}

            items = [
                {"key": "fishing_detect_pixel", "label": "Fishing Detect Pixel", "value": cfg.get("fishing_detect_pixel", [1176, 836])},
                {"key": "fishing_click_position", "label": "Start Fishing Button", "value": cfg.get("fishing_click_position", [862, 843])},
                {"key": "fishing_midbar_sample_pos", "label": "Mid Bar Sample Position", "value": cfg.get("fishing_midbar_sample_pos", [955, 767])},
                {"key": "fishing_close_button_pos", "label": "Fishing Close Button", "value": cfg.get("fishing_close_button_pos", [1113, 342])},
                {"key": "fishing_bar_region", "label": "Fishing Bar Region", "value": cfg.get("fishing_bar_region", [757, 762, 405, 21])},
                {"key": "fishing_flarg_dialogue_box", "label": "Captain Flarg Dialogue Box", "value": cfg.get("fishing_flarg_dialogue_box", [1046, 782])},
                {"key": "fishing_shop_open_button", "label": "Open Fishing Shop", "value": cfg.get("fishing_shop_open_button", [616, 938])},
                {"key": "fishing_shop_sell_tab", "label": "Fishing Shop Sell Tab", "value": cfg.get("fishing_shop_sell_tab", [1285, 312])},
                {"key": "fishing_shop_close_button", "label": "Close Fishing Shop", "value": cfg.get("fishing_shop_close_button", [1458, 269])},
                {"key": "fishing_shop_first_fish", "label": "First Fish In Shop", "value": cfg.get("fishing_shop_first_fish", [827, 404])},
                {"key": "fishing_shop_sell_all_button", "label": "Sell All Button", "value": cfg.get("fishing_shop_sell_all_button", [662, 799])},
                {"key": "fishing_confirm_sell_all_button", "label": "Confirm Sell All Button", "value": cfg.get("fishing_confirm_sell_all_button", [800, 619])},
            ]
            if cfg.get("fishing_on_spot") is True:
                from biome_tracker.spot_fishing import CALIBRATIONS
                items = [item for item in items if item["key"] in CALIBRATIONS]
            self._calib_mgr.request_display_many(items=items, duration_ms=duration_ms)
            return True
        except Exception:
            return False


def _panel_owns_keyboard(api):
    # React commits the current field before Start. A second native F1 can
    # get ahead of that save and use the old account, server or calibration.
    try:
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd or not getattr(api, "_window", None):
            return False
        native = getattr(api._window, "native", None)
        if native is not None and hasattr(native, "Handle"):
            return int(native.Handle.ToInt64()) == hwnd
        import win32process
        return win32process.GetWindowThreadProcessId(hwnd)[1] == os.getpid()
    except Exception:
        return False


def _native_macro_shortcut(api, start):
    tracker = api._tracker
    if not tracker:
        return
    if start:
        if (tracker.detection_running or getattr(tracker, "_spot_fishing_active", False)
                or getattr(tracker, "_panel_start_ticket", None) is not None):
            return
    elif not (tracker.detection_running or getattr(tracker, "_offline_watch_active", False)
              or getattr(tracker, "_spot_fishing_active", False)
              or getattr(tracker, "_panel_start_ticket", None) is not None
              or getattr(tracker, "_remote_restart_pending", None) is not None
              or getattr(tracker, "_remote_idle_ticket", None) is not None
              or getattr(tracker, "_remote_app_restart_ticket", None) is not None):
        return
    result = api.set_biome_detection(start)
    if isinstance(result, dict) and (result.get("success") is False or result.get("offline") or result.get("pending")):
        return
    api._emit_shortcut("START" if start else "STOP")


def _watch_macro_hotkeys(api, stopped):
    user32 = ctypes.windll.user32
    f1_was = f2_was = False
    while not stopped.is_set():
        try:
            f1 = bool(user32.GetAsyncKeyState(0x70) & 0x8000)
            f2 = bool(user32.GetAsyncKeyState(0x71) & 0x8000)
            pressed = (f2 and not f2_was) or (f1 and not f1_was and not f2)
            f1_was, f2_was = f1, f2
            if pressed and api._tracker is not None and not _panel_owns_keyboard(api):
                threading.Thread(target=_native_macro_shortcut, args=(api, not f2), daemon=True).start()
        except Exception:
            pass
        stopped.wait(0.05)


def launch_app(api_class, tracker=None):
    tracker = tracker or BiomeTracker()
    api = api_class(tracker)
    tracker.on_stats_update = api._emit_stats_update
    tracker.on_biome_update = api._emit_biome_update
    tracker.on_update_available = api._emit_update_available
    tracker.on_update_status = api._emit_update_status
    tracker.on_biome_confirm_request = api._request_biome_confirm
    tracker.on_status_change = lambda status: api._emit_macro_status()

    # apply the persisted Multiple-Instances mode at startup. The
    # launcher locks (cookie lock + singleton watcher) follow the MODE, not
    # the macro cycle — but set_enabled(True) only ran on the UI toggle or
    # on F1/detection start, so a fresh app run with the toggle already ON
    # showed "singleton watcher not running yet" and the cookie lock was not
    # held until the first Launch.
    try:
        if bool((getattr(tracker, "config", {}) or {}).get("multiple_instances_enabled", False)):
            multi_instance.attach_tracker(tracker)
            multi_instance.set_enabled(True, tracker)
    except Exception:
        pass

    fe = get_frontend_entry()
    win_args = {
        "title": f"EndSol Macro {current_version}",
        "js_api": api,
        "width": 985, "height": 550,
        "min_size": (550, 500),
        "resizable": True, "frameless": False
    }
    # Use the file URL so Vite's relative JS/CSS/assets resolve correctly.
    # Inline HTML uses about:blank as its base and causes a black window.
    if fe and "url" in fe: win_args["url"] = fe["url"]
    elif fe and "html" in fe: win_args["html"] = fe["html"]
    else: win_args["html"] = _FRONTEND_MISSING_HTML

    window = webview.create_window(**win_args)
    threading.Thread(target=_apply_native_window_icon_when_ready, args=(win_args["title"],), daemon=True).start()
    api.set_window(window)

    # Safety: warn before the panel closes while Roblox instances run —
    # closing the panel stops the singleton watcher, and running clients
    # could then close each other. Cancelable via the pywebview closing
    # event; silently skipped on builds without it.
    try:
        def _guard_panel_close():
            try:
                import psutil as _psutil
                running = sum(1 for p in _psutil.process_iter(["name"])
                              if (p.info.get("name") or "").lower().startswith("robloxplayerbeta"))
            except Exception:
                return None
            if not running:
                return None
            try:
                import ctypes
                answer = ctypes.windll.user32.MessageBoxW(
                    0,
                    f"{running} Roblox client(s) are still running.\n\n"
                    "Closing the EndSol panel stops the singleton watcher — "
                    "running instances may close each other unexpectedly.\n\n"
                    "Close the panel anyway?",
                    "EndSol Macro", 0x04 | 0x30)  # MB_YESNO | MB_ICONWARNING
                return None if answer == 6 else False  # 6 = IDYES; else cancel
            except Exception:
                return False  # no dialog available — stay on the safe side
        window.events.closing += _guard_panel_close
    except Exception:
        pass

    _hotkey_stop = threading.Event()
    threading.Thread(target=_watch_macro_hotkeys, args=(api, _hotkey_stop), name="HotkeyPoll", daemon=True).start()

    class _WvLog(logging.Handler):
        def emit(self, record):
            try: tracker.append_log(f"[pywebview] {record.getMessage()}")
            except Exception: pass
    logging.getLogger("pywebview").addHandler(_WvLog())

    # try edgechromium first, fall back to whatever else is available
    try:
        tracker.append_log("Starting pywebview (edgechromium)")
        webview.start(debug=False, gui="edgechromium", private_mode=False)
    except Exception as e:
        print(f"[Webview] edgechromium failed: {e}")
        tracker.append_log(f"edgechromium failed: {e}, retrying default...")
        try: webview.start(debug=False, private_mode=False)
        except Exception as e2:
            print(f"[Webview] Default backend also failed: {e2}")
            tracker.append_log(f"Default backend also failed: {e2}")

    _hotkey_stop.set()
    return tracker

def stop_app(tracker):
    if tracker:
        tracker._activity_app_exiting = True
        tracker._spot_fishing_closing = True
        spot_stop = getattr(tracker, "_spot_fishing_stop", None)
        if spot_stop is not None:
            spot_stop.set()
    if tracker and getattr(tracker, "detection_running", False):
        tracker.stop_detection()

    # F2 never waits for Discord. On exit, give the last session summary
    # a chance to leave before Python tears down the sender.
    deadline = time.monotonic() + 5.0
    pending = getattr(tracker, "_status_stop_pending", None)
    if isinstance(pending, threading.Event):
        pending.wait(max(0.0, deadline - time.monotonic()))
    for attr in ("_activity_exit_sender", "_status_sender"):
        sender = getattr(tracker, attr, None)
        if sender is not None and sender is not threading.current_thread() and sender.is_alive():
            sender.join(timeout=max(0.0, deadline - time.monotonic()))

def main():
    fe = get_frontend_entry()
    if fe.get("missing"):
        webview.create_window(title=f"EndSol Macro {current_version}", html=fe["html"], width=640, height=360)
        webview.start()
        return
    load_config()
    
    tracker = None
    api = Api(tracker=None)
    api._setup_emergency_server()
    api._setup_emergency_hotkey()
    try:
        win_args = {
            "title": f"EndSol Macro {current_version}",
            "js_api": api,
            "width": 985, "height": 550,
            "min_size": (550, 500),
            "resizable": True, "frameless": False,
        }
        # Use the file URL so relative assets resolve in the fallback window.
        if "url" in fe:
            win_args["url"] = fe["url"]
        else: win_args["html"] = fe["html"]

        window = webview.create_window(**win_args)
        threading.Thread(target=_apply_native_window_icon_when_ready, args=(win_args["title"],), daemon=True).start()
        api._window = window

        def _background_init():
            nonlocal tracker
            try:
                from biome_tracker.core import BiomeTracker
                tracker = BiomeTracker()
                canonical = _read_cli_value("--endsol-target", "EndSolMacro.exe")
                old_pid_raw = _read_cli_value("--endsol-old-pid", "")
                try: old_pid = int(old_pid_raw) if old_pid_raw else None
                except Exception: old_pid = None

                if "--endsol-finalize-update" in sys.argv and old_pid:
                    if tracker.maybe_self_rename_to_canonical_exe(canonical, old_pid=old_pid):
                        window.destroy()
                        return
                elif (not any(a in sys.argv for a in ("--endsol-remote-relaunch", "--endsol-scheduled-relaunch")) and getattr(sys, "frozen", False) and old_pid
                      and os.path.basename(sys.executable).lower() == "endsolmacro.exe"):
                    tracker._mark_release_applied(current_release_tag)

                if (not any(a in sys.argv for a in ("--endsol-remote-relaunch", "--endsol-scheduled-relaunch"))
                        and _cfg_bool(getattr(tracker, "config", {}), "auto_update_enabled", False)):
                    if tracker.apply_startup_auto_update():
                        window.destroy()
                        return

                api._tracker = tracker
                # Restore multi-instance preference at startup so the UI
                # toggle reflects the persisted config (not the in-memory
                # flag, which resets to False on every app relaunch).
                try:
                    if bool((getattr(tracker, "config", {}) or {}).get("multiple_instances_enabled", False)):
                        import biome_tracker.multi_instance as _mi
                        _mi.attach_tracker(tracker)
                        _mi.set_enabled(True, tracker)
                        # the success line was diagnostic noise — failures
                        # still print with a traceback below.
                except Exception as _mi_exc:
                    # this used to fail silently, which left the Locks
                    # line stuck on "watcher not running yet" with the toggle
                    # ON.
                    print(f"[MultiInstance] Startup restore failed: {_mi_exc}", flush=True)
                    traceback.print_exc()
                tracker.on_stats_update = api._emit_stats_update
                tracker.on_biome_update = api._emit_biome_update
                tracker.on_update_available = api._emit_update_available
                tracker.on_update_status = api._emit_update_status
                tracker.on_biome_confirm_request = api._request_biome_confirm
                tracker.on_status_change = lambda status: api._emit_macro_status()
                tracker.on_remote_start = lambda: api.set_biome_detection(True)
                tracker.on_remote_stop = lambda: api.set_biome_detection(False)
                tracker.on_remote_restart = api._restart_macro_from_remote
                tracker.on_remote_restart_app = api._restart_app_from_remote
                tracker.on_remote_idle_ready = lambda: not (api._fishing_thread and api._fishing_thread.is_alive())

                def save_remote_patch(changes):
                    result = api.save_config_patch(changes)
                    if result.get("success"):
                        api._emit_config_update()
                    return result

                tracker.on_remote_save_config = tracker.on_remote_save_patch = save_remote_patch
                tracker.remote_aura_names = api.get_aura_names
                api.set_window(window)
                api._emit_config_update()

                # The panel keeps its loading overlay until this flips; it no
                # longer waits for the update banner (which only appears when
                # GitHub answers, so offline launches used to hang there).
                api.mark_app_ready("Ready")
                api._arm_scheduled_app_restart()

                # Warm the Roblox username cache before the first Start, so that
                # click does not pay a 2-second API round-trip on a slow line
                # (the gate itself is checking the cache first).
                def _warm_username_check():
                    try:
                        from biome_tracker.base_support import validate_roblox_username
                        validate_roblox_username(
                            (getattr(tracker, "config", {}) or {}).get("roblox_username", ""),
                            timeout=2.0,
                        )
                    except Exception:
                        pass

                threading.Thread(
                    target=_warm_username_check, name="WarmUsernameCheck", daemon=True
                ).start()

                # Panel version customization must never go stale: when the
                # app version changes (auto-update), reset the sidebar version
                # override so it follows the live version again.
                try:
                    custom = tracker.config.get("custom_theme_data")
                    if isinstance(custom, dict):
                        saved_v = str(custom.get("custom_macro_version") or "").strip()
                        if saved_v and saved_v.lstrip("vV") != str(current_version).lstrip("vV"):
                            custom["custom_macro_version"] = ""
                            tracker.config["custom_theme_data"] = custom
                            save_config(tracker.config)
                            api._emit_config_update()
                            print(f"[Panel] Custom version '{saved_v}' reset to default (app is {current_version})")
                except Exception as _ver_exc:
                    print(f"Custom version reset failed: {_ver_exc}")

                # Always check GitHub releases once the tracker is up: with
                # Auto-Update OFF the user still gets the update notice on the
                # Notice page (with Auto-Update ON the startup updater already
                # handled or failed above, and the notice is the fallback).
                api.check_for_updates()

            except Exception as exc:
                print(f"Background init error: {exc}")
                traceback.print_exc()

        _hotkey_stop = threading.Event()
        threading.Thread(target=_watch_macro_hotkeys, args=(api, _hotkey_stop), name="HotkeyPoll", daemon=True).start()

        class _WvLog(logging.Handler):
            def emit(self, record):
                try:
                    if tracker: tracker.append_log(f"[pywebview] {record.getMessage()}")
                except Exception: pass
        logging.getLogger("pywebview").addHandler(_WvLog())

        try:
            webview.start(func=_background_init, debug=False, gui="edgechromium", private_mode=False)
        except Exception as e:
            print(f"[Webview] edgechromium failed: {e}")
            try: webview.start(func=_background_init, debug=False, private_mode=False)
            except Exception as e2:
                print(f"[Webview] Default backend also failed: {e2}")

        return 0

    except KeyboardInterrupt:
        print("Exited (Ctrl+C)")
        return 130
    except Exception as exc:
        print(f"Fatal error: {exc}")
        traceback.print_exc()
        return 1
    finally:
        try: stop_app(tracker)
        except Exception: pass
        try: sync_config()
        except Exception: pass
        try: _hotkey_stop.set()
        except Exception: pass


if __name__ == "__main__":
    raise SystemExit(main())
