"""Start the EndSol desktop panel with the user's own Linux session."""
import argparse
import contextlib
import importlib
import json
import os
import sys
import tempfile
import threading
from pathlib import Path
from urllib.request import build_opener, ProxyHandler

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "frontend/dist"


def workspace():
    xdg = Path(os.environ.get("XDG_CONFIG_HOME") or "")
    if not xdg.is_absolute():
        xdg = Path.home() / ".config"
    xdg = xdg.resolve()
    local = xdg / "EndSolMacro"
    local.mkdir(parents=True, mode=0o700, exist_ok=True)
    if local.is_symlink() or local.stat().st_uid != os.getuid() or local.stat().st_mode & 0o077:
        raise PermissionError(f"Only your user should have access to {local}. Use directory mode 700.")
    # Shared paths derive from this prefix. Never consult a Windows profile or the working directory.
    os.environ["LOCALAPPDATA"] = str(xdg)
    return local


@contextlib.contextmanager
def singleton(local):
    import fcntl
    descriptor = os.open(local / ".desktop.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_NB | fcntl.LOCK_EX)
        except BlockingIOError:
            raise RuntimeError("EndSol is already running for this user.") from None
        yield
    finally:
        os.close(descriptor)


@contextlib.contextmanager
def open_workspace(local):
    from biome_tracker.local_reset import apply_pending_reset
    with singleton(local):
        apply_pending_reset(local, keep_desktop_lock=True)
        yield


def doctor():
    checks = {"Panel bundle": (BUNDLE / "index.html").is_file()}
    for module in ("gi", "webview", "tkinter", "ttkbootstrap", "cv2", "numpy", "PIL.ImageTk",
                   "requests", "psutil", "Xlib.ext.res", "Xlib.ext.xtest", "mss", "discord"):
        try:
            importlib.import_module(module)
            checks[module] = True
        except Exception as error:
            checks[module] = str(error)
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("WebKit2", "4.1")
        from gi.repository import Gtk, WebKit2
        checks["GTK + WebKit"] = bool(Gtk and WebKit2)
    except Exception as error:
        checks["GTK + WebKit"] = str(error)
    if checks.get("PIL.ImageTk") is True and checks.get("psutil") is True:
        from . import ocr
        from .x11 import display, problem
        checks["Tesseract (English)"] = ocr.status()["installed"]
        checks["X11"] = problem() or True
        if checks["X11"] is True:
            try:
                display().one()
                checks["Game"] = True
            except Exception as error:
                checks["Game"] = str(error)
    try:
        from .reconnect import handler
        checks["Rejoin handler"] = bool(handler())
    except Exception as error:
        checks["Rejoin handler"] = str(error)
    for name, result in checks.items():
        state = "OK" if result is True else result or "missing"
        print(f"{name}: {state}")
    return 0 if all(value is True for value in checks.values()) else 1


def offline_check():
    """Exercise the packaged client with an empty, temporary profile and no network calls."""
    from unittest.mock import patch
    with tempfile.TemporaryDirectory(prefix="endsol-check-") as work:
        os.environ.update(HOME=work, XDG_CONFIG_HOME=work)
        cwd = Path.cwd()
        try:
            local = workspace()
            from biome_tracker.local_reset import request_reset, reset_pending
            probe = local / "reset-probe.txt"
            probe.write_text("temporary check", encoding="utf-8")
            request_reset(local)
            with open_workspace(local):
                if probe.exists() or reset_pending(local) or not (local / "config.json").is_file():
                    raise RuntimeError("Local data reset check failed.")
            os.chdir(local)
            import main as shared
            from .api import LinuxApi
            from .panel import serve
            from .session import LinuxTracker
            with patch.object(LinuxTracker, "_background_wiki_refresh", lambda self: None), \
                 patch.object(LinuxApi, "_maybe_refresh_sol_book", lambda self, *a, **k: None), \
                 patch("requests.sessions.Session.request", side_effect=OSError("Offline check")):
                tracker = LinuxTracker()
                api = LinuxApi(tracker)
                with serve(BUNDLE, api._media_cache_dir()) as origin:
                    api._panel_origin = origin
                    client = build_opener(ProxyHandler({}))
                    with client.open(origin + "index.html?desktop=linux", timeout=5) as response:
                        if b'id="root"' not in response.read():
                            raise RuntimeError("Panel bundle is incomplete.")
                    counts = {name: len(getattr(api, f"get_full_{name}_data")()) for name in
                              ("aura", "biome", "item", "gauntlet", "achievement", "npc")}
                    if not all(counts.values()):
                        raise RuntimeError(f"Missing Sol’s Book data: {counts}")
                    if (not api.sim_save_state({"check": 119})["success"]
                            or api.sim_load_save().get("data") != {"check": 119}):
                        raise RuntimeError("Sol’s Sim save check failed.")
                    if api.apply_update("https://example.invalid/EndSolMacro.exe")["success"]:
                        raise RuntimeError("Unexpected Windows updater.")
                    print(json.dumps({"version": shared.current_version, "offline": "ok", "catalog": counts}))
        finally:
            os.chdir(cwd)
    return 0


def connect(api, tracker):
    tracker.on_stats_update = api._emit_stats_update
    tracker.on_biome_update = api._emit_biome_update
    tracker.on_biome_confirm_request = api._request_biome_confirm
    tracker.on_status_change = lambda status: api._emit_macro_status()
    tracker.on_remote_start = lambda: api.set_biome_detection(True)
    tracker.on_remote_stop = lambda: api.set_biome_detection(False)
    tracker.on_remote_restart = api._restart_macro_from_remote
    tracker.on_remote_save_config = api.save_config_patch
    tracker.on_remote_save_patch = api.save_config_patch


def run():
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("WebKit2", "4.1")
    import webview
    import main as shared
    from .api import LinuxApi
    from .inputs import autoit
    from .panel import restrict_navigation, serve
    from .recorder import shortcuts
    from .session import LinuxTracker
    from .x11 import problem

    shared.load_config()
    tracker = LinuxTracker()
    api = LinuxApi(tracker)
    connect(api, tracker)
    stop = threading.Event()
    try:
        with serve(BUNDLE, api._media_cache_dir()) as origin:
            api._panel_origin = origin
            url = origin + "index.html?desktop=linux"
            shared._FRONTEND_ENTRY_CACHE = {"url": url}
            window = webview.create_window(f"EndSol Macro {shared.current_version}", url=url,
                                           js_api=api, width=985, height=550, min_size=(550, 500),
                                           background_color="#09090b")
            api._window = window

            def ready():
                api.set_window(window)
                issue = problem()
                if issue:
                    tracker.append_log("[Linux] " + issue)
                else:
                    threading.Thread(target=shortcuts, args=(api, stop), daemon=True,
                                     name="GameShortcuts").start()
                api.mark_app_ready("Ready")
                api._arm_scheduled_app_restart()
                tracker.arm_services()
                api._emit_config_update()

            with restrict_navigation(url):
                webview.start(func=ready, gui="gtk", debug=False, private_mode=True)
    finally:
        stop.set()
        tracker._spot_fishing_closing = True
        autoit.enabled = False
        autoit.release_all()
        tracker._stop_idle_monitor()
        tracker.cancel_offline_wait()
        api._stop_fishing_worker()
        try:
            shared.stop_app(tracker)
        finally:
            tracker.stop_remote_bot()
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--doctor", action="store_true", help="Check desktop prerequisites without starting a game.")
    mode.add_argument("--check", action="store_true", help="Verify packaged data and panel using a temporary profile.")
    parser.add_argument("--endsol-old-pid", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--endsol-scheduled-relaunch", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if sys.platform != "linux" or sys.version_info < (3, 10):
        parser.error("Use Linux with Python 3.10 or later.")
    os.umask(0o077)
    if args.doctor:
        return doctor()
    if args.check:
        try:
            return offline_check()
        except (ImportError, OSError, RuntimeError, ValueError) as error:
            print(f"Offline check failed: {error}. Run ./endsol --doctor for details.", file=sys.stderr)
            return 1
    if os.getuid() == 0:
        parser.error("Run EndSol as your regular desktop user, not root.")
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        parser.error("Open a desktop session, or use --check to verify this package offline.")
    if not (BUNDLE / "index.html").is_file():
        parser.error("Missing desktop frontend. Run npm --prefix frontend run build.")
    try:
        local = workspace()
        if args.endsol_scheduled_relaunch and args.endsol_old_pid and args.endsol_old_pid != os.getpid():
            import psutil
            try:
                psutil.Process(args.endsol_old_pid).wait(timeout=45)
            except psutil.NoSuchProcess:
                pass
            except psutil.Error as error:
                raise RuntimeError("The previous EndSol session did not finish.") from error
        with open_workspace(local):
            os.chdir(local)
            return run()
    except (RuntimeError, ValueError, ImportError, OSError) as error:
        print(f"Cannot open EndSol: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
