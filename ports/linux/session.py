"""The desktop tracker, with X11 windows and per-user Sober sessions."""
import atexit
import os
import stat
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from biome_tracker.core import BiomeTracker
from biome_tracker.multi_instance import _log_identity, identity_matches
from biome_tracker import base_support as shared

from . import ocr
from .inputs import autoit, win32gui
from .reconnect import Reconnect
from .x11 import NotReady, bind_client, display

WINDOWS_ONLY = {
    "multiple_instances_enabled": False,
    "auto_update_enabled": False,
    "webview_gpu_acceleration": False,
}


def session_logs():
    return Path.home() / ".var/app/org.vinegarhq.Sober/data/sober/sober_logs"


def snapshots(directory):
    """Key by inode. ctime on Linux also changes when a file is edited."""
    entries = {}
    try:
        root = Path(directory).absolute()
        if root.resolve() != root or root.stat().st_uid != os.getuid():
            return {}
        for path in root.iterdir():
            if path.suffix.lower() not in {".log", ".txt"} or "crash" in path.name.lower():
                continue
            try:
                info = path.lstat()
            except OSError:
                continue
            if (info.st_uid == os.getuid() and stat.S_ISREG(info.st_mode)
                    and info.st_nlink == 1):
                entries[(info.st_dev, info.st_ino)] = (info.st_mtime, str(path))
    except (OSError, RuntimeError):
        pass
    return entries


class LinuxTracker(Reconnect, BiomeTracker):
    def __init__(self):
        self._armed = False
        self._before_launch = set()
        self._expected_client = None
        super().__init__()
        self.logs_dir = str(session_logs())

    def load_config(self):
        return {**super().load_config(), **WINDOWS_ONLY}

    def register_shutdown_handler(self):
        atexit.register(self._on_exit_handler)
        atexit.register(autoit.release_all)

    def arm_services(self):
        if not self._armed:
            self._armed = True
            self._start_idle_monitor()
            self._remote_access_toggle()

    def _start_idle_monitor(self):
        if self._armed:
            return super()._start_idle_monitor()

    def _remote_access_toggle(self, *args, **kwargs):
        if self._armed:
            return super()._remote_access_toggle(*args, **kwargs)

    def _remote_take_all_screenshots(self):
        return False, "Linux supports one game window. Use /screenshot."

    @staticmethod
    def _system_idle_seconds():
        try:
            return display().idle_seconds()
        except Exception:
            return None

    def _client_log_files(self):
        try:
            opened = display().one().started
        except Exception:
            return []
        return [path for stamp, path in snapshots(self.logs_dir).values() if stamp >= opened - 1]

    def _account_matches(self, path, target=None):
        target = str(target or self._get_target_roblox_username() or "").strip().lower()
        if not target:
            return True
        uid, name = _log_identity(path)
        # Use the ID already resolved at Start. Never put a network lookup on the log reader.
        with shared._USERNAME_CHECK_LOCK:
            saved = shared._USERNAME_ID_CACHE.get(target)
        user_id = saved[0] if saved and 0 <= time.time() - saved[1] < shared._USERNAME_ID_TTL else ""
        return identity_matches(uid, name, user_id, target) is not False

    def _resolve_latest_log_file(self):
        path = super()._resolve_latest_log_file()
        if not self._account_matches(path):
            raise FileNotFoundError("The account in the game log does not match your EndSol username.")
        return path

    def get_log_created_since(self, since_ts, target_username=None):
        try:
            client = display().one()
            if client.started < since_ts - 1 or client.identity != self._expected_client:
                return None
            candidates = [(stamp, path) for key, (stamp, path) in snapshots(self.logs_dir).items()
                          if key not in self._before_launch and stamp >= since_ts]
            if candidates:
                _, latest = max(candidates)
                if self._account_matches(latest, target_username):
                    return latest
        except (OSError, NotReady):
            pass
        return None

    def preflight(self):
        client = display().one()
        spot = self.config.get("fishing_on_spot") is True
        if spot and not client.visible:
            raise NotReady("Restore the game before fishing in place.")
        if not client.visible and self.config.get("enable_idle_mode"):
            raise NotReady("Restore the game before starting Idle Mode.")
        if not self._client_log_files():
            raise NotReady("No current Sober log. Join Sol’s RNG and wait for the game to load.")
        self._resolve_latest_log_file()
        if spot or not self.config.get("enable_idle_mode"):
            if not spot and not autoit.layout_status()["ok"]:
                raise NotReady("Switch to an English keyboard layout before pressing Start.")
            if not ocr.status()["installed"]:
                raise NotReady("Install Tesseract with English language data first.")
        return client

    @contextmanager
    def spot_fishing_controls(self):
        # The normal detector also binds the game, but isn't started here.
        self._expected_client = self.preflight().identity
        bind_client(self._expected_client)
        autoit.enabled = True
        try:
            yield
        finally:
            autoit.enabled = False
            autoit.release_all()
            bind_client(None)
            self._expected_client = None

    def start_detection(self, *, expected_start=None):
        if getattr(self, "_spot_fishing_active", False) or self.config.get("fishing_on_spot") is True:
            return False
        if self.detection_running:
            return False
        if not getattr(self, "_offline_restart_allowed", False):
            try:
                self._expected_client = self.preflight().identity
            except Exception as error:
                self.append_log(f"[Start blocked] {error}")
                return False
        bind_client(self._expected_client)
        autoit.enabled = True
        self.config.update(WINDOWS_ONLY)
        try:
            return super().start_detection(expected_start=expected_start)
        finally:
            if not self.detection_running:
                autoit.enabled = False
                autoit.release_all()
                bind_client(None)

    def stop_detection(self):
        autoit.enabled = False
        autoit.release_all()
        try:
            return super().stop_detection()
        finally:
            if not self.detection_running:
                autoit.release_all()
                bind_client(None)

    def _game_ready_for_actions(self):
        if not super()._game_ready_for_actions():
            return False
        try:
            return self._expected_client == display().one().identity
        except Exception:
            return False

    def _find_roblox_hwnds(self):
        games = win32gui.game_windows()
        return [games[0]["hwnd"]] if len(games) == 1 else []

    def _focus_window_hwnd(self, hwnd, max_attempts=20, sleep_between=0.25):
        try:
            return display().activate(hwnd, max_attempts, sleep_between)
        except Exception:
            return False

    def ensure_roblox_window_state(self, reason=""):
        with self.__dict__.setdefault("_roblox_window_lock", threading.RLock()):
            try:
                client = display().one()
                if self.detection_running and self._expected_client != client.identity:
                    return False
                hwnd = client.handle
                if display().focused() != hwnd and not self._focus_window_hwnd(hwnd, 6, 0.1):
                    return False
                if not self.config.get("enable_idle_mode"):
                    if reason == "reconnect":
                        if not self._confirm_reconnect_window_mode(hwnd):
                            return False
                    else:
                        self._apply_roblox_window_mode(hwnd)
                return self._roblox_input_ready(hwnd)
            except NotReady:
                return False
            except Exception as error:
                self.error_logging(error, "Checking the X11 game window")
                return False

    def _roblox_input_ready(self, hwnd):
        try:
            game = display().guard()
            if game.handle != hwnd or (self.detection_running and self._expected_client != game.identity):
                return False
            return self.config.get("enable_idle_mode") or self._roblox_mode_matches(
                hwnd, "fullscreen" if self._auto_fullscreen_enabled() else "windowed")
        except Exception:
            return False

    def _roblox_mode_matches(self, hwnd, mode):
        return display().mode(hwnd) == mode and self._window_geometry_ready(hwnd)

    def _apply_roblox_window_mode(self, hwnd):
        mode = "fullscreen" if self._auto_fullscreen_enabled() else "windowed"
        if not self._roblox_mode_matches(hwnd, mode):
            display().set_mode(hwnd, mode)
            for _ in range(5):
                time.sleep(0.06)
                if self._roblox_mode_matches(hwnd, mode):
                    return

    def _perform_anti_afk_action_impl(self):
        if (self.detection_running and self.anti_afk_var.get() and not self.reconnecting_state
                and self._game_ready_for_actions() and self.activate_roblox_window()
                and self.detection_running):
            autoit.tap("space", 0.15)

    def terminate_roblox_processes(self):
        # The only close path is the verified, cancellable reconnect.
        return False

    def _available_update(self):
        return None

    def check_for_updates(self):
        return None

    def apply_startup_auto_update(self):
        return False

    def download_and_apply_update(self, *args, **kwargs):
        return False

    _download_exe_to_folder = download_and_apply_update
    _spawn_detached_exe = download_and_apply_update
    _download_and_stage_exe_update = download_and_apply_update
    maybe_self_rename_to_canonical_exe = download_and_apply_update
