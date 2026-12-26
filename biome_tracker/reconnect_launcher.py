"""State checks and bounded recovery for normal Roblox launcher handoffs."""
from collections import namedtuple
import os
from pathlib import Path
from .windows_process import in_runtime_session

LaunchState = namedtuple("LaunchState", "visible_launchers launcher_processes hidden_players visible_players",
                         defaults=(frozenset(),))
STRAPS = {"bloxstrap": "bloxstrap", "corestrap": "corestrap", "fishstrap": "fishstrap",
          "froststrap": "froststrap"}
WRAPPERS = frozenset((*STRAPS, "robloxplayerlauncher"))
PLAYER = frozenset({"robloxplayerbeta", "windows10universal"})

def observe_launch_state(psutil, win32gui, win32process):
    launchers, players, visible = set(), set(), set()
    for proc in psutil.process_iter(["pid", "name"]):
        name = str(proc.info.get("name") or "").casefold().removesuffix(".exe")
        if name in WRAPPERS | PLAYER and not in_runtime_session(proc.info["pid"]):
            continue
        if name in WRAPPERS:
            launchers.add((proc.info["pid"], name))
        if name in PLAYER:
            players.add(proc.info["pid"])
    launcher_pids = {pid for pid, _ in launchers}
    visible_launchers = set()

    def visit(hwnd, _):
        try:
            if win32gui.IsWindowVisible(hwnd):
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                visible.add(pid)
                if pid in launcher_pids:
                    visible_launchers.add(pid)
        except Exception:
            pass
        return True

    win32gui.EnumWindows(visit, None)
    return LaunchState(visible_launchers, launchers, players - visible, players & visible)

def owned_hidden_player(psutil, pids, *, log_created_at, older_than):
    """Match one hidden player to the old client log, not to a launcher."""
    try:
        owner = str(psutil.Process().username() or "").strip().casefold()
        if not owner:
            return None
        owned = []
        for pid in pids:
            proc = psutil.Process(pid)
            if str(proc.username() or "").strip().casefold() != owner:
                continue
            if proc.name().casefold().removesuffix(".exe") not in PLAYER or not proc.is_running():
                continue
            owned.append((pid, proc.create_time()))
        if len(owned) != 1:
            return None
        pid, born = owned[0]
        if born <= older_than and abs(born - log_created_at) <= 20:
            return pid, born
    except Exception:
        pass
    return None


def _launch_logs(wrapper_name, born, root):
    root = Path(root or os.environ.get("LOCALAPPDATA", ""))
    folders = {wrapper_name}
    if wrapper_name in ("corestrap", "bloxstrap"):
        folders.update(("corestrap", "bloxstrap"))
    return [p for folder in folders for p in (root / folder / "Logs").glob("*.log")
            if p.name.casefold().split("_", 1)[0] in folders and abs(p.stat().st_ctime - born) <= 5]


def _launch_log_tail(path):
    with path.open("rb") as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - 262144))
        return f.read().decode("utf-8", errors="replace").casefold()


def _logged_player_error(wrapper_name, born, player_pid, root=None):
    """Match the error to the player PID in this wrapper's own launch log."""
    if not player_pid or wrapper_name not in STRAPS:
        return False
    try:
        for path in _launch_logs(wrapper_name, born, root):
            tail = _launch_log_tail(path)
            start = tail.rfind(f"[bootstrapper::startroblox] started roblox (pid {player_pid})")
            if start >= 0 and "[bootstrapper::startroblox] unable to identify log file" in tail[start:]:
                return True
    except OSError:
        pass
    return False


def _single_player_launch_tail(wrapper_name, born, root):
    try:
        matching = []
        for path in _launch_logs(wrapper_name, born, root):
            with path.open("rb") as f:
                head = f.read(32768).decode("utf-8", errors="replace").casefold()
            if ("[launchhandler::launchroblox] opening bootstrapper (player)" in head
                    or "[launchhandler::processlaunchargs] opening bootstrapper (player)" in head):
                matching.append(path)
        # Without a Player PID, two concurrent Player launches are ambiguous.
        return _launch_log_tail(matching[0]) if len(matching) == 1 else ""
    except OSError:
        return ""


def _logged_fatal_exception(wrapper_name, born, root=None):
    """The big exception window has a different log signature from a slow Player."""
    return "[app::finalizeexceptionhandling]" in _single_player_launch_tail(wrapper_name, born, root)


def _logged_prestart_connection_error(wrapper_name, born, root=None):
    tail = _single_player_launch_tail(wrapper_name, born, root)
    return ("[bootstrapper::handleconnectionerror] connectivity check failed" in tail
            and "[bootstrapper::startroblox]" not in tail
            and "[app::finalizeexceptionhandling]" not in tail)


def handle_launch_windows(psutil, gui, wp, con, *, since, baseline, active,
                          launch_link, phase, player_pid=None, seen=None):
    """Handle only observed windows of the dispatched Player launch, never a tray process."""
    if since is None or baseline is None or not launch_link or not active():
        return 0
    owner = str(psutil.Process().username() or "").strip().casefold()
    if not owner:
        return 0
    seen = set() if seen is None else seen
    touched = []
    def visit(hwnd, _):
        try:
            if not active() or not gui.IsWindowVisible(hwnd):
                return True
            title = gui.GetWindowText(hwnd).strip().casefold()
            connectivity = title in ("connectivity error", "\u043e\u0448\u0438\u0431\u043a\u0430 \u043f\u043e\u0434\u043a\u043b\u044e\u0447\u0435\u043d\u0438\u044f")
            fatal_title = title in ("corestrap exception", "bloxstrap exception",
                                    "\u043e\u0448\u0438\u0431\u043a\u0430 corestrap", "\u043e\u0448\u0438\u0431\u043a\u0430 bloxstrap")
            if phase.startswith("fatal") and not fatal_title:
                return True
            if phase == "blocked_connection" and not connectivity:
                return True
            if not (connectivity or fatal_title or title in STRAPS or title == "roblox player launcher"
                    or title.startswith("roblox (")):
                return True
            _, pid = wp.GetWindowThreadProcessId(hwnd)
            proc = psutil.Process(pid)
            name = proc.name().casefold().removesuffix(".exe")
            born = proc.create_time()
            key = (hwnd, pid, born, "ready" if phase == "player_error" else phase)
            if (name not in WRAPPERS or (pid, name) in baseline or born < since
                    or proc.username().strip().casefold() != owner or key in seen):
                return True
            args = [str(x) for x in proc.cmdline()[1:]]
            if any("studio" in a.casefold() or a.casefold() in
                   ("-watcher", "-settings", "-menu", "-preferences", "-backgroundupdater",
                    "-uninstall", "-install") for a in args):
                return True
            if launch_link not in args:
                return True
            product = STRAPS.get(name)
            cls = gui.GetClassName(hwnd).casefold()
            modal = cls == "#32770" or cls.startswith("hwndwrapper[")
            progress = title == (f"roblox ({product})" if product else "roblox player launcher")
            progress |= name == "corestrap" and title == "roblox (bloxstrap)"
            fatal = (fatal_title and name in ("corestrap", "bloxstrap")
                     and cls.startswith("hwndwrapper[") and _logged_fatal_exception(name, born))
            if phase == "fatal_probe" and fatal:
                touched.append(hwnd)
                return True
            if fatal and phase in ("fatal_close", "ready", "timeout"):
                msg, param = con.WM_CLOSE, 0
            elif connectivity and modal and name in ("corestrap", "bloxstrap"):
                if phase == "blocked_connection":
                    # Confirm the pre-Player modal, not a notification left over
                    # from a live (but not yet visible) client.
                    if (not cls.startswith("hwndwrapper[")
                            or not _logged_prestart_connection_error(name, born)
                            or any(c.is_running() and c.name().casefold().removesuffix(".exe") in PLAYER
                                   for c in proc.children(recursive=False))):
                        return True
                elif phase != "ready":
                    return True
                msg, param = con.WM_CLOSE, 0
            elif phase in ("ready", "player_error") and title == product and modal and player_pid and (
                    psutil.Process(player_pid).ppid() == pid and _logged_player_error(name, born, player_pid)):
                msg, param = con.WM_CLOSE, 0
            elif phase == "timeout" and progress:
                # The launcher's Cancel path can kill the Player it spawned.
                # A child still booting without a window must be spared too.
                if any(c.is_running() and c.name().casefold().removesuffix(".exe") in PLAYER
                       for c in proc.children(recursive=False)):
                    return True
                msg, param = con.WM_CLOSE, 0
            else:
                return True
            if (not active() or not gui.IsWindowVisible(hwnd) or wp.GetWindowThreadProcessId(hwnd)[1] != pid
                    or psutil.Process(pid).create_time() != born):
                return True
            gui.PostMessage(hwnd, msg, param, 0)
            seen.add(key)
            touched.append(hwnd)
        except Exception:
            pass
        return True
    gui.EnumWindows(visit, None)
    return len(touched)
