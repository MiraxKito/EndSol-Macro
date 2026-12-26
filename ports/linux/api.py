"""Platform hooks for the same frontend API used by the Windows build."""
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from main import Api, APPDATA_BASE, LOGS_DIR

from . import ocr
from .inputs import autoit, win32gui
from .panel import MEDIA
from .session import WINDOWS_ONLY
from .x11 import display, problem


def open_local(path):
    if not path.exists() or path.resolve() != path or not path.is_relative_to(APPDATA_BASE):
        return {"success": False, "error": "The requested local file is unavailable."}
    from gi.repository import Gio
    try:
        return {"success": bool(Gio.AppInfo.launch_default_for_uri(path.as_uri(), None))}
    except Exception:
        return {"success": False, "error": "Set a default application for this file first."}


class LinuxApi(Api):
    def set_window(self, window):
        self._window = window
        if not problem():
            super().set_window(window)

    def set_always_on_top(self, enabled):
        if self._window:
            self._window.on_top = bool(enabled)

    def close_window(self):
        token = getattr(self, "_scheduled_app_handoff", None)
        if token:
            from biome_tracker.app_restart import take_handoff
            take_handoff(APPDATA_BASE, token)
        self._tracker._spot_fishing_closing = True
        self._stop_fishing_worker()
        if self._window:
            self._window.destroy()
        return {"success": True}

    def open_url(self, url):
        try:
            target = urlsplit(str(url))
            if target.scheme == "https" and target.hostname and not target.username and not target.password:
                from gi.repository import Gio
                return bool(Gio.AppInfo.launch_default_for_uri(str(url), None))
        except Exception:
            pass
        return False

    def open_appdata(self):
        return open_local(APPDATA_BASE)

    def open_macro_log(self):
        return open_local(LOGS_DIR / "macro_logs.txt")

    def _media_local_url(self, path):
        target = Path(path)
        if target.parent != self._media_cache_dir() or not MEDIA.fullmatch(target.name):
            raise ValueError("Invalid cached media name.")
        return self._panel_origin + "media/" + target.name

    def _commit_panel_settings(self, changes, before):
        safe = dict(changes) if isinstance(changes, dict) else {}
        for key in WINDOWS_ONLY:
            safe.pop(key, None)
        return super()._commit_panel_settings(safe, before)

    def _merge_config_with_defaults(self, cfg):
        return {**super()._merge_config_with_defaults(cfg), **WINDOWS_ONLY}

    def check_winocr_status(self):
        return ocr.status()

    def get_runtime_diagnostics(self):
        t = self._tracker
        config = t.config
        latest = None
        events = 0
        try:
            path = Path(t._resolve_latest_log_file())
            info = path.stat()
            latest = dict(name=path.name, size=info.st_size,
                          modified=datetime.fromtimestamp(info.st_mtime).isoformat())
            with path.open("rb") as f:
                # The small diagnostics panel should not reread a full night of logs.
                f.seek(max(0, info.st_size - 256 * 1024))
                events = sum(b"Player added:" in line or b"Player removed:" in line for line in f)
        except OSError:
            pass
        games = win32gui.game_windows()
        rect = win32gui.client_rect()
        return {
            "roblox": {"processes": [dict(pid=g["pid"], name=g["title"]) for g in games],
                       "window_found": bool(rect), "client_rect": list(rect) if rect else None},
            "macro": {"running": self.get_macro_status() == "RUNNING",
                      "idle_mode": bool(config.get("enable_idle_mode") and config.get("fishing_on_spot") is not True)},
            "logs": {"directory": t.logs_dir, "latest": latest, "player_events": events},
            "calibration": {"reference_rect": config.get("_calibration_reference_rect")
                            or config.get("_calibration_runtime_rect"),
                            "mismatch": getattr(t, "_calibration_mismatch", None)},
            "desktop": {"session": "linux", "error": problem(), "ocr": ocr.status()},
        }

    def _start_preflight(self):
        try:
            self._tracker.preflight()
        except Exception as error:
            return str(error)
        return None

    def set_biome_detection(self, enabled):
        if not enabled:
            autoit.enabled = False
            autoit.release_all()
        return super().set_biome_detection(enabled)

    def _manual(self, action, *args):
        if getattr(self._tracker, "_spot_fishing_active", False):
            return {"success": False, "ok": False, "error": "Stop fishing in place first."}
        try:
            display().one()
            autoit.enabled = True
            return action(*args)
        except Exception as error:
            return {"success": False, "ok": False, "error": str(error)}

    def align_camera(self):
        return self._manual(super().align_camera)

    def replay_recording(self):
        return self._manual(super().replay_recording)

    def replay_potion_recording(self, name):
        return self._manual(super().replay_potion_recording, name)

    def test_aura_keybind(self):
        return self._manual(super().test_aura_keybind)

    def test_biome_keybind(self):
        return self._manual(super().test_biome_keybind)

    def start_macro_recording(self, custom=False):
        return self._manual(super().start_macro_recording, custom)

    def start_macro_recording_potion(self, name):
        return self._manual(super().start_macro_recording_potion, name)

    def create_calibration_window(self, key="unknown", window_type="point"):
        if not self._calib_mgr:
            reason = problem() or "An X11 desktop is required for the calibration overlay."
            return {"success": False, "error": reason}
        return super().create_calibration_window(key, window_type)

    def take_calibration_screenshot(self):
        if getattr(self._tracker, "_spot_fishing_active", False):
            raise RuntimeError("Stop fishing in place first.")
        if not self._tracker.activate_roblox_window():
            raise RuntimeError("Restore the game before capturing a calibration frame.")
        return super().take_calibration_screenshot()

    def get_multi_instance_state(self):
        return {"enabled": False, "window_count": 0, "windows": [], "instances": []}

    def _unsupported(self, *args, **kwargs):
        return {"success": False, "enabled": False, "accounts": [],
                "error": "This feature uses the Windows launcher. Open one game in Sober."}

    account_activity_profile = check_account_window_binding = multi_session_history = _unsupported
    set_multi_instance_enabled = set_multi_instance_main = close_multi_instance = _unsupported
    launcher_get_state = launcher_start_login = launcher_cancel_login = _unsupported
    launcher_remove_account = launcher_set_own_server = launcher_launch_account = _unsupported

    def apply_update(self, download_url=None, version=""):
        return {"success": False, "error": "Download the Linux archive from the Releases page."}

    def check_for_updates(self):
        return False

    def get_update_available(self):
        return None
