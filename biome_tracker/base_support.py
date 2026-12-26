import traceback
from ctypes import wintypes
import socket
from tkinter import messagebox, filedialog, simpledialog
import tkinter as tk
from PIL import Image, ImageTk
from datetime import datetime, timedelta, timezone
import ttkbootstrap as ttk
import logging
import shutil, glob
import atexit
import difflib
import itertools
import zipfile, subprocess, tempfile
import json, requests, time, os, threading, re, webbrowser, random, psutil, \
    locale, ctypes, queue, sys, hashlib, asyncio

if sys.platform == "linux":
    from ports.linux.inputs import (keyboard, mouse, autoit, pyautogui, win32gui, win32process,
                                    win32con, win32api, gw)
    from ports.linux import ocr as winocr
else:
    import keyboard, mouse, autoit, pyautogui, win32gui, win32process, win32con, win32api, winocr
    import pygetwindow as gw
kb = keyboard

current_ver = os.environ.get("ENDSOL_MACRO_VERSION", "v1.2.1")

# Extra pause after a mouse action in the preparation sequences (character
# reset, camera, menu tabs). The game UI needs a moment to react - clicking
# too fast leaves a panel half open and the next click lands on it.
PREP_MOUSE_EXTRA_DELAY = 0.5
current_version = current_ver

# The release this build belongs to. A fix release is published under its
# own tag ("v1.1.3-fix") while the macro version stays "v1.1.3" — without
# the tag the update check compares the release tag with the macro version,
# they never match and the "update available" prompt shows up on the very
# build that IS the update. The build carries its own tag, so it can tell
# that the newest release is the one it already is.
current_release_tag = os.environ.get("ENDSOL_RELEASE_TAG", "v1.2.1")

rare_biomes = ["GLITCHED", "DREAMSPACE", "CYBERSPACE", "SINGULARITY", "THE RADIANT FOREST"]
admin_biomes = ["THE HYPERSPACE REALM", "赤い満月", "THE NULL'S EXISTENCE", "THE CITADEL OF ORDERS"]
special_message_biomes = set(rare_biomes + admin_biomes)

# Red Full Moon / Crimson Moon. The client RPC and the wiki page use the
# Japanese name, while guides and players call it Red Moon or Crimson Moon.
# Everything is stored under the wiki key (configs and stats already use it),
# but incoming names are canonicalized so the same biome never gets counted
# twice under two spellings.
CRIMSON_MOON_KEY = "赤い満月"
CONCERT_NAMES = {
    "うっせぇわ": "Usseewa",
    "唱": "Show",
    "ビバリウム": "Vivarium",
    "踊": "Odo",
    "MONSTRUO": "Monstruo",
}
BIOME_ALIASES = {
    "赤い満月": CRIMSON_MOON_KEY,
    "RED FULL MOON": CRIMSON_MOON_KEY,
    "THE RED FULL MOON": CRIMSON_MOON_KEY,
    "RED MOON": CRIMSON_MOON_KEY,
    "THE RED MOON": CRIMSON_MOON_KEY,
    "CRIMSON MOON": CRIMSON_MOON_KEY,
    "THE CRIMSON MOON": CRIMSON_MOON_KEY,
    "CRIMSON FULL MOON": CRIMSON_MOON_KEY,
    "REDFULLMOON": CRIMSON_MOON_KEY,
    "REDMOON": CRIMSON_MOON_KEY,
    "CRIMSONMOON": CRIMSON_MOON_KEY,
    "CRIMSONFULLMOON": CRIMSON_MOON_KEY,
    "TIME": "TIME",
    "DAYTIME": "DAYTIME",
    "NIGHTTIME": "NIGHTTIME",
    "LIMBO": "THE LIMBO",
    "THELIMBO": "THE LIMBO",
    "モンストロ": "MONSTRUO",
    "モンストロ (MONSTRUO)": "MONSTRUO",
    "MONSTRUO (モンストロ)": "MONSTRUO",
    **{name.upper(): key for key, name in CONCERT_NAMES.items()},
    **{f"{key} ({name.upper()})": key for key, name in CONCERT_NAMES.items()},
}
BIOME_DISPLAY_NAMES = {
    CRIMSON_MOON_KEY: "Crimson Moon (Red Full Moon)",
    **CONCERT_NAMES,
}

# Day/night phases are world states, not biomes: they must not reach stats,
# webhooks or biome automations.
NON_BIOME_STATES = {"DAYTIME", "NIGHTTIME"}
NON_BIOME_DIMENSIONS = {"LIMBO", "THE LIMBO"}


def canonical_biome_name(name) -> str:
    """One storage key for every spelling of the same biome."""
    raw = str(name or "").strip()
    if not raw:
        return ""
    key = re.sub(r"\s+", " ", raw).upper()
    if key in BIOME_ALIASES:
        return BIOME_ALIASES[key]
    compact = re.sub(r"[^0-9A-Z\u3040-\u30FF\u4E00-\u9FFF]+", "", key)
    return BIOME_ALIASES.get(compact, key)


def biome_display_name(name) -> str:
    """Human-readable label (the admin biome gets a clear English name)."""
    canonical = canonical_biome_name(name)
    return BIOME_DISPLAY_NAMES.get(canonical, canonical)

def biome_label_from_presence(line: str) -> str:
    match = re.search(r'"largeImage"\s*:\s*\{[^}]*"hoverText"\s*:\s*("(?:[^"\\]|\\.)+")', line)
    if not match:
        return ""
    try:
        return json.loads(match[1])
    except ValueError:
        return ""

# Canonical Roblox client executables + a tolerant client check: multi-instance
# launchers commonly start secondary clients from a RENAMED copy of
# RobloxPlayerBeta.exe, and a name-only filter made those windows invisible
# to window detection ( only one of two running
# accounts was detected). The tolerant check also accepts any process whose
# exe name or full path contains 'roblox', excluding non-client helpers.
ROBLOX_EXE_NAMES = {"robloxplayerbeta.exe", "windows10universal.exe"}
ROBLOX_NONCLIENT_HINTS = ("crashhandler", "launcher", "studio", "installer", "bootstrapper",
                          "multiplerobloxinstances", "multipleinstances")


def is_roblox_process(info: dict) -> bool:
    """True when a process is a Roblox CLIENT (window finding / presence).

    Matches the canonical executable names, plus renamed client copies:
    multi-instance launchers start secondary clients from a renamed
    RobloxPlayerBeta.exe, which must still be detected. A process counts as
    a client when its exe lives in a Roblox 'Versions' folder (where the
    game client always lives) or its name carries a roblox client marker —
    launcher/helper processes (MultipleRobloxInstances.exe, crash handler,
    Studio) are excluded so their windows never enter the instance list
    ( the launcher window was listed as an
    instance and even stole a client's log mapping)."""
    info = info or {}
    name = str(info.get("name") or "").casefold()
    exe = str(info.get("exe") or "").casefold()
    if name in ROBLOX_EXE_NAMES:
        return True
    image = os.path.basename(exe)
    if any(hint in name or hint in image for hint in ROBLOX_NONCLIENT_HINTS):
        return False
    if name.removesuffix(".exe") in {"bloxstrap", "corestrap", "fishstrap", "froststrap"}:
        return False
    if exe:
        if re.search(r"roblox[^\\/]*[\\/]versions[\\/]", exe):
            return True
    if not name and not exe:
        return False
    if "roblox" in name and any(m in name for m in ("player", "client", "universal")):
        return True
    return False


# Visible-top-level Roblox window scan, cached for ~1s. Windows are
# enumerated FIRST and only the few unique window PIDs are classified
# (name + exe per PID). Never exe-query the whole process table per poll:
# that made the whole app lag.
_WINDOW_SCAN_LOCK = threading.Lock()
_WINDOW_SCAN_CACHE: dict = {"windows": None, "at": 0.0}
_WINDOW_SCAN_TTL = 1.0


def roblox_top_windows() -> list[dict]:
    """Visible top-level Roblox CLIENT windows: [{hwnd, pid, title, rect, exe,
    proc_name}], sorted by HWND, cached for ~1 second."""
    now = time.time()
    with _WINDOW_SCAN_LOCK:
        cached = _WINDOW_SCAN_CACHE.get("windows")
        if cached is not None and now - float(_WINDOW_SCAN_CACHE.get("at") or 0.0) < _WINDOW_SCAN_TTL:
            return [dict(w) for w in cached]
    if sys.platform == "linux":
        return win32gui.game_windows()
    if os.name != "nt":
        return []
    out: list[dict] = []
    try:
        import win32con
        import win32gui
        import win32process
        by_pid: dict[int, list[dict]] = {}

        def visit(hwnd: int, _param: object) -> bool:
            try:
                if not win32gui.IsWindowVisible(hwnd) or not win32gui.IsWindow(hwnd):
                    return True
                exstyle = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
                if exstyle & win32con.WS_EX_TOOLWINDOW:
                    return True
                _tid, pid = win32process.GetWindowThreadProcessId(hwnd)
                left, top, right, bottom = win32gui.GetWindowRect(hwnd)
                by_pid.setdefault(int(pid), []).append({
                    "hwnd": int(hwnd), "pid": int(pid),
                    "title": win32gui.GetWindowText(hwnd) or "",
                    "rect": [left, top, right, bottom],
                })
            except Exception:
                pass
            return True

        win32gui.EnumWindows(visit, None)
        for pid, wins in by_pid.items():
            try:
                proc = psutil.Process(pid)
                name = str(proc.name() or "")
            except (psutil.Error, OSError):
                continue
            try:
                exe = str(proc.exe() or "")
            except (psutil.AccessDenied, OSError):
                exe = ""
            except psutil.Error:
                continue
            if not is_roblox_process({"name": name, "exe": exe}):
                continue
            for w in wins:
                w["exe"] = exe or name
                w["proc_name"] = name
            out.extend(wins)
        out.sort(key=lambda w: (w["hwnd"], w["pid"]))
    except Exception:
        return []
    with _WINDOW_SCAN_LOCK:
        _WINDOW_SCAN_CACHE["windows"] = [dict(w) for w in out]
        _WINDOW_SCAN_CACHE["at"] = time.time()
    return [dict(w) for w in out]


# ── Discord webhook helpers ────────────────────────────────
def discord_timestamp() -> str:
    """
    Build an ISO-8601 timestamp string Discord will accept.

    Discord requires strict ISO-8601 with 'T' separator and explicit timezone.
    Returning a naive datetime string (which is what `str(datetime)` produces)
    causes Discord to reject the embed with HTTP 400.
    """
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")


def discord_color(value) -> int:
    """
    Normalize a color value to a 0-0xFFFFFF integer for Discord.

    Accepts:
      - int                  -> returned as-is
      - "0xRRGGBB"           -> parsed
      - "#RRGGBB" / "RRGGBB" -> parsed
    Returns 0xffffff on anything unparseable so Discord never gets a 400.
    """
    if isinstance(value, int):
        return value & 0xFFFFFF
    if not isinstance(value, str):
        return 0xFFFFFF
    s = value.strip().lstrip("#")
    if s.lower().startswith("0x"):
        s = s[2:]
    try:
        return int(s, 16) & 0xFFFFFF
    except (ValueError, TypeError):
        return 0xFFFFFF


# ── Keyboard layout helpers ──────────────────────────────
_LAYOUT_SWITCH_LOCK = threading.Lock()
_LAYOUT_RETRY_SECONDS = 30.0
_layout_retry = (None, 0.0)

class _GuiThreadInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    ]


if sys.platform == "win32":
    _get_gui_thread_info = ctypes.windll.user32.GetGUIThreadInfo
    _get_gui_thread_info.argtypes = (wintypes.DWORD, ctypes.POINTER(_GuiThreadInfo))
    _get_gui_thread_info.restype = wintypes.BOOL
    _get_keyboard_layout = ctypes.windll.user32.GetKeyboardLayout
    _get_keyboard_layout.argtypes = (wintypes.DWORD,)
    _get_keyboard_layout.restype = wintypes.HANDLE
    _get_keyboard_layout_list = ctypes.windll.user32.GetKeyboardLayoutList
    _get_keyboard_layout_list.argtypes = (ctypes.c_int, ctypes.POINTER(wintypes.HANDLE))
    _get_keyboard_layout_list.restype = ctypes.c_int


def _is_english_layout(layout) -> bool:
    return bool(layout and (layout & 0x03FF) == 0x09)


def get_active_keyboard_lcid(hwnd=None) -> int:
    try:
        hwnd = hwnd or win32gui.GetForegroundWindow()
        if not hwnd:
            return 0
        tid, _ = win32process.GetWindowThreadProcessId(hwnd)
        if not tid:
            return 0
        info = _GuiThreadInfo(cbSize=ctypes.sizeof(_GuiThreadInfo))
        if (_get_gui_thread_info(tid, ctypes.byref(info)) and info.hwndFocus
                and info.hwndFocus != hwnd and win32gui.IsChild(hwnd, info.hwndFocus)):
            focused_tid, _ = win32process.GetWindowThreadProcessId(info.hwndFocus)
            tid = focused_tid or tid
        return (_get_keyboard_layout(tid) or 0) & 0xFFFF
    except Exception:
        return 0


def _installed_keyboard_layouts():
    count = _get_keyboard_layout_list(0, None)
    if count <= 0:
        return []
    layouts = (wintypes.HANDLE * count)()
    return layouts[:_get_keyboard_layout_list(count, layouts)]


def switch_to_english_layout() -> dict:
    global _layout_retry
    if sys.platform == "linux":
        return keyboard.layout_status()
    result = {
        "ok": False,
        "already_english": False,
        "english_available": False,
        "error": None,
    }
    try:
        hwnd = win32gui.GetForegroundWindow()
        with _LAYOUT_SWITCH_LOCK:
            if not hwnd or win32gui.GetForegroundWindow() != hwnd:
                result["error"] = "No stable foreground window"
                return result
            active = get_active_keyboard_lcid(hwnd)
            if _is_english_layout(active):
                if _layout_retry[0] == hwnd:
                    _layout_retry = (None, 0.0)
                result.update(ok=True, already_english=True, english_available=True)
                return result
            if not (active & 0x03FF):
                result["error"] = "Could not read the active keyboard language"
                return result
            if _layout_retry[0] == hwnd and time.monotonic() < _layout_retry[1]:
                result.update(english_available=True, error="Waiting before retrying Win+Space")
                return result
            if not any(window["hwnd"] == hwnd for window in roblox_top_windows()):
                result["error"] = "Roblox does not have focus"
                return result
            layouts = _installed_keyboard_layouts()
            if not any(_is_english_layout(layout) for layout in layouts):
                result["error"] = "No English keyboard layout installed on this system"
                return result
            result["english_available"] = True
            _layout_retry = (hwnd, time.monotonic() + _LAYOUT_RETRY_SECONDS)
            for _ in range(min(3, max(1, len(layouts) - 1))):
                if win32gui.GetForegroundWindow() != hwnd:
                    break
                keyboard.press_and_release("left windows+space")
                deadline = time.monotonic() + 0.6
                while win32gui.GetForegroundWindow() == hwnd and time.monotonic() < deadline:
                    active = get_active_keyboard_lcid(hwnd)
                    if _is_english_layout(active):
                        _layout_retry = (None, 0.0)
                        result["ok"] = True
                        return result
                    time.sleep(0.025)
                if not (active & 0x03FF):
                    break
            result["error"] = "Win+Space did not switch Roblox to English"
    except Exception as e:
        result["error"] = str(e)
    return result


def ensure_english_layout_silent() -> bool:
    return bool(switch_to_english_layout()["ok"])


def send_game_text(text, *, paste=False, ready=None, whole=False):
    text = str(text)
    if ready and not ready():
        return False
    if sys.platform == "linux":
        return autoit.send(text, 1)
    active = get_active_keyboard_lcid()
    if paste or not text.isascii() or ((active & 0x03FF) and not _is_english_layout(active)):
        try:
            import win32clipboard
            win32clipboard.OpenClipboard()
            try:
                win32clipboard.EmptyClipboard()
                win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
            finally:
                win32clipboard.CloseClipboard()
            if ready and not ready():
                return False
            if autoit.send("^v") is False:
                return False
            return ready() if ready else None
        except Exception:
            if ready:
                return False
    if whole:
        if (ready and not ready()) or autoit.send(text, 1) is False:
            return False
        return ready() if ready else True
    if ready:
        for char in text:
            if not ready() or autoit.send(char, 1) is False:
                return False
            time.sleep(0.025)
        return ready()
    autoit.send(text)


# ── Safe HTTP request helper ──────────────────────────────
# This machine's network blocks/breaks standard SSL for some hosts.
# Use verify=False + longer timeouts + retry on transient failures so fetch
# works reliably whether GitHub is slow, the SSL handshake hangs, or there's
# a temporary connection drop.
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import urllib3

# Silence the InsecureRequestWarning globally for this macro
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

_DEFAULT_TIMEOUT = 15  # seconds, used when caller doesn't specify
_USER_AGENT = "EndSol-Macro/1.0"


def _build_session() -> "requests.Session":
    """Build a requests.Session with retries enabled for transient failures."""
    session = requests.Session()
    retry_strategy = Retry(
        total=3,
        backoff_factor=0.6,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=frozenset(["GET", "POST", "PUT", "DELETE", "HEAD", "PATCH"]),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry_strategy, pool_connections=10, pool_maxsize=10)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    session.headers.update({"User-Agent": _USER_AGENT})
    return session


_SHARED_SESSION = _build_session()

_WEBHOOK_SESSION = requests.Session()
_WEBHOOK_SESSION.headers.update({"User-Agent": _USER_AGENT})
_webhook_adapter = HTTPAdapter(max_retries=Retry(
    total=0, connect=0, read=0, status=0, redirect=0, other=0,
    respect_retry_after_header=False,
))
_WEBHOOK_SESSION.mount("https://", _webhook_adapter)
_WEBHOOK_SESSION.mount("http://", _webhook_adapter)


def safe_request(
    method: str,
    url: str,
    *,
    timeout: float = _DEFAULT_TIMEOUT,
    verify: bool = True,
    retries: int = 2,
    backoff: float = 0.6,
    **kwargs,
) -> "requests.Response | None":
    """
    Make an HTTP request with built-in resilience.

    - verify=True   : validate TLS certificates by default
    - retries       : additional attempts on connection errors, read timeouts
      and chunked-encoding hiccups
    - backoff       : sleep multiplier between retries
    - timeout       : per-attempt timeout, default 15s (was 0.5-5s in many
      call sites, too aggressive for this network)

    Returns the Response on success, or None if every attempt failed.
    Callers should treat None as "feature unavailable" rather than crashing.
    """
    # A channel-name lookup is optional. Its failures must never mute outgoing alerts.
    if _is_discord_url(url) and not discord_send_allowed():
        return None
    last_err = None
    attempts = max(1, retries + 1)
    for attempt in range(attempts):
        try:
            resp = _SHARED_SESSION.request(
                method,
                url,
                timeout=timeout,
                verify=verify,
                **kwargs,
            )
            # Rate limiting: honor a 429 ONCE per call (bounded wait), the
            # same etiquette the Fandom gate applies. Prevents hammering an
            # API that asked us to slow down.
            if getattr(resp, "status_code", 0) == 429 and attempt < attempts - 1:
                try:
                    wait = float(resp.headers.get("Retry-After") or 1.0)
                except (TypeError, ValueError):
                    wait = 1.0
                time.sleep(min(max(wait, 0.5), 10.0))
                continue
            if _is_discord_url(url):
                _note_discord_ok()
            return resp
        except (
            requests.exceptions.SSLError,
            requests.exceptions.ConnectionError,
            requests.exceptions.Timeout,
            requests.exceptions.ChunkedEncodingError,
            requests.exceptions.ContentDecodingError,
        ) as e:
            last_err = e
            if attempt < attempts - 1:
                sleep_s = backoff * (2 ** attempt)
                time.sleep(sleep_s)
                continue
        except Exception as e:
            last_err = e
            break
    # All attempts failed
    if _is_discord_url(url) and isinstance(
        last_err,
        (
            requests.exceptions.ConnectionError,
            requests.exceptions.Timeout,
            requests.exceptions.SSLError,
        ),
    ):
        _note_discord_down()
    try:
        import sys as _sys
        from .diagnostics import redact_log
        print(redact_log(f"[safe_request] {method} {url} failed after {attempts} attempt(s): {last_err}"), file=_sys.stderr)
    except Exception:
        pass
    return None


def safe_get(url: str, **kwargs) -> "requests.Response | None":
    return safe_request("GET", url, **kwargs)


_WEBHOOK_SLOTS = threading.BoundedSemaphore(8)


def _request_with_deadline(dispatch, timeout, slots, name):
    """Bound the caller's wait even when Windows is stuck resolving a host."""
    budget = max(0.01, float(timeout))
    if not slots.acquire(blocking=False):
        raise requests.exceptions.Timeout(f"All {name} workers are busy")
    deadline = time.monotonic() + budget
    finished = threading.Event()
    lock = threading.Lock()
    reply = []
    abandoned = False

    def remaining():
        seconds = deadline - time.monotonic()
        if seconds <= 0 or abandoned:
            raise requests.exceptions.Timeout(f"{name} expired before dispatch")
        return seconds

    def send():
        try:
            result = dispatch(remaining)
        except Exception as exc:
            result = exc
        finally:
            slots.release()
        with lock:
            if not abandoned:
                reply.append(result)
                finished.set()
                return
        if hasattr(result, "close"):
            result.close()

    try:
        threading.Thread(target=send, name=name, daemon=True).start()
    except Exception:
        slots.release()
        raise
    finished.wait(budget)
    with lock:
        if not reply:
            abandoned = True
            # The server may already have the event. Never replay it on a timeout.
            raise requests.exceptions.Timeout(f"{name} deadline exceeded")
        result = reply[0]
    if isinstance(result, Exception):
        raise result
    return result


def _send_webhook_once(request, timeout):
    def dispatch(remaining):
        settings = _WEBHOOK_SESSION.merge_environment_settings(request.url, {}, None, None, None)
        return _WEBHOOK_SESSION.send(request, timeout=remaining(), allow_redirects=False, **settings)
    return _request_with_deadline(dispatch, timeout, _WEBHOOK_SLOTS, "WebhookPost")


def safe_post(url: str, *, timeout: float = _DEFAULT_TIMEOUT, **kwargs) -> "requests.Response | None":
    """Send a webhook without replaying a POST that may have been accepted."""
    from urllib.parse import urlsplit

    try:
        parts = urlsplit(url)
    except (ValueError, TypeError):
        print("[Webhook] Invalid URL.")
        return None
    discord = _is_discord_url(url)
    destination = hashlib.sha256(parts.path.encode()).digest() if discord else None
    if discord and not discord_send_allowed(destination):
        return None
    if parts.scheme == "https" and parts.netloc.lower() == "discordapp.com":
        url = parts._replace(netloc="discord.com").geturl()

    try:
        request = _WEBHOOK_SESSION.prepare_request(requests.Request("POST", url, **kwargs))
        response = _send_webhook_once(request, timeout)
        if discord and response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            if retry_after is None:
                try:
                    retry_after = response.json()["retry_after"]
                except (ValueError, KeyError, TypeError):
                    pass
            try:
                wait = float(retry_after)
            except (TypeError, ValueError):
                wait = -1
            if 0 <= wait <= 10:
                response.close()
                time.sleep(wait)
                response = _send_webhook_once(request, timeout)
        if discord:
            _note_discord_ok(destination)
        if 300 <= response.status_code < 400:
            print("[Webhook] Redirect refused.")
            response.close()
            return None
        return response
    except requests.exceptions.RequestException as error:
        if discord and isinstance(error, (requests.exceptions.ConnectionError, requests.exceptions.Timeout)):
            _note_discord_down(destination)
        print(f"[Webhook] Delivery not confirmed ({type(error).__name__}).")
        return None


# A slow webhook must not silence another channel or the start/stop notifier.
_DISCORD_PAUSE_LOCK = threading.Lock()
_DISCORD_PAUSE = {}
DISCORD_PAUSE_SECONDS = 45.0


def _is_discord_url(url: str) -> bool:
    from urllib.parse import urlsplit
    try:
        return urlsplit(url).hostname in {"discord.com", "discordapp.com", "canary.discord.com", "ptb.discord.com"}
    except (ValueError, TypeError):
        return False


def discord_send_allowed(destination=None) -> bool:
    with _DISCORD_PAUSE_LOCK:
        return time.monotonic() >= _DISCORD_PAUSE.get(destination, 0.0)


def _note_discord_ok(destination=None) -> None:
    with _DISCORD_PAUSE_LOCK:
        _DISCORD_PAUSE.pop(destination, None)


def _note_discord_down(destination=None) -> None:
    now = time.monotonic()
    with _DISCORD_PAUSE_LOCK:
        for key in [key for key, until in _DISCORD_PAUSE.items() if until <= now]:
            del _DISCORD_PAUSE[key]
        _DISCORD_PAUSE[destination] = now + (DISCORD_PAUSE_SECONDS if destination is None else 10.0)
    if destination is not None:
        print("[Webhook] No reply. Pausing this destination for 10 seconds.")


def reset_discord_breaker() -> None:
    """A healthy connection is back; allow every channel to send again."""
    with _DISCORD_PAUSE_LOCK:
        _DISCORD_PAUSE.clear()


# ━━━ Header network indicator ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# The panel only needs a truthful "is the line usable right now" bit plus a
# rough latency. Two lightweight probes, single attempt, cached for a few
# seconds: this must never become the network load the macro avoids.
NETWORK_STATUS_HOSTS = (
    ("Roblox", "www.roblox.com", "https://www.roblox.com/robots.txt"),
    ("Discord", "discord.com", "https://discord.com/api/v10/gateway"),
)
NETWORK_STATUS_TTL = 8.0
_NET_STATUS_LOCK = threading.Lock()
_NET_STATUS_CACHE = {"ts": 0.0, "payload": None}


def _tcp_rtt_ms(host: str, port: int = 443, timeout: float = 2.0) -> "float | None":
    """TCP handshake RTT in ms (DNS excluded)."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except Exception:
        return None
    if not infos:
        return None
    ip = infos[0][4][0]
    best = None
    for _ in range(2):
        started = time.perf_counter()
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(timeout)
                sock.connect((ip, port))
            rtt = (time.perf_counter() - started) * 1000.0
            best = rtt if best is None else min(best, rtt)
        except Exception:
            continue
    return best


def _http_ttfb_ms(url: str, timeout: float = 3.0) -> "float | None":
    """Time to first byte of a tiny HTTPS response (the macro's real path).

    A full page GET with redirects made a 150 ms line look like 1300 ms; a
    small endpoint with a warm session measures what webhooks and the wiki
    actually pay. Behind a local proxy/VPN this can still be much higher than
    the game's UDP ping — that difference is real and is shown separately.
    """
    try:
        started = time.perf_counter()
        resp = _probe_session().get(url, timeout=timeout, stream=True, allow_redirects=False)
        elapsed = (time.perf_counter() - started) * 1000.0
        try:
            resp.close()
        except Exception:
            pass
        status = int(getattr(resp, "status_code", 0) or 0)
        if 0 < status < 500:
            return elapsed
    except Exception:
        return None
    return None


def quick_network_status(*, force: bool = False, timeout: float = 2.0) -> dict:
    """Connectivity snapshot for the Status page.

    Returns {"online", "latency_ms" (web/API TTFB), "tcp_ms", "host",
    "checked_at", "cached"}. Never raises.
    """
    now = time.time()
    with _NET_STATUS_LOCK:
        cached = _NET_STATUS_CACHE["payload"]
        if not force and cached and now - _NET_STATUS_CACHE["ts"] < NETWORK_STATUS_TTL:
            out = dict(cached)
            out["cached"] = True
            return out

    payload = {
        "online": False,
        "latency_ms": None,
        "tcp_ms": None,
        "host": "",
        "checked_at": int(now),
    }
    for name, host, url in NETWORK_STATUS_HOSTS:
        tcp = _tcp_rtt_ms(host, 443, timeout)
        web = _http_ttfb_ms(url, timeout=max(3.0, timeout))
        if tcp is not None or web is not None:
            payload = {
                "online": True,
                "latency_ms": int(round(web)) if web is not None else None,
                "tcp_ms": int(round(tcp)) if tcp is not None else None,
                "host": name,
                "checked_at": int(time.time()),
            }
            break

    payload["cached"] = False
    with _NET_STATUS_LOCK:
        _NET_STATUS_CACHE["ts"] = time.time()
        _NET_STATUS_CACHE["payload"] = dict(payload)
    return payload



# ━━━ Fandom rate-limit protection ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Fandom (MediaWiki) throttles API hosts aggressively: parallel or rapid
# requests get 429s, which made Sol's Book load inconsistently (some runs
# fetched fresh data, others silently fell back to the offline snapshot).
# Rules used here:
#   * never hit a Fandom host more than once per FANDOM_MIN_INTERVAL seconds
#     process-wide (all threads go through the same gate),
#   * when a 429 arrives, pause EVERY Fandom request for Retry-After seconds
#     (MediaWiki etiquette: wait at least 5s, prefer the header),
#   * the urllib3 Retry on the shared adapter already respects Retry-After
#     for transport-level retries; fandom_get adds the process-wide pacing
#     and cooldown on top.
_FANDOM_HOST_MARKERS = ("fandom.com", "fandom.dev", "wikia.nocookie.net", "wikia.com")
_FANDOM_LOCK = threading.Lock()
_FANDOM_STATE = {"last": 0.0, "cooldown_until": 0.0}
FANDOM_MIN_INTERVAL = 1.0        # s between two Fandom requests process-wide
_FANDOM_COOLDOWN_DEFAULT = 45.0  # s when 429 has no usable Retry-After
_FANDOM_COOLDOWN_MAX = 120.0


def _is_fandom_url(url: str) -> bool:
    try:
        low = str(url).lower()
        return any(m in low for m in _FANDOM_HOST_MARKERS)
    except Exception:
        return False


def _fandom_gate() -> None:
    """Block the calling thread until the next Fandom request is allowed."""
    while True:
        with _FANDOM_LOCK:
            now = time.time()
            wait = _FANDOM_STATE["last"] + FANDOM_MIN_INTERVAL - now
            cd = _FANDOM_STATE["cooldown_until"] - now
            wait = max(wait, cd)
            if wait <= 0:
                _FANDOM_STATE["last"] = now
                return
        time.sleep(min(max(wait, 0.05), 2.0))


def _fandom_report_429(retry_after_raw) -> None:
    """Record a 429 so every Fandom request pauses for Retry-After seconds."""
    with _FANDOM_LOCK:
        try:
            wait = float(retry_after_raw) if retry_after_raw not in (None, "") else _FANDOM_COOLDOWN_DEFAULT
        except (TypeError, ValueError):
            wait = _FANDOM_COOLDOWN_DEFAULT
        wait = min(max(wait, 5.0), _FANDOM_COOLDOWN_MAX)
        until = time.time() + wait
        if until > _FANDOM_STATE["cooldown_until"]:
            _FANDOM_STATE["cooldown_until"] = until


def fandom_get(url: str, *, timeout: float = _DEFAULT_TIMEOUT, retries: int = 2, **kwargs) -> "requests.Response | None":
    """GET for Fandom endpoints: paced process-wide, 429/Retry-After aware.

    Returns the Response on success, or None after repeated 429s / failures —
    callers treat None as "use the next source / offline snapshot".
    Non-Fandom URLs behave exactly like safe_get.
    """
    if not _is_fandom_url(url):
        return safe_get(url, timeout=timeout, retries=retries, **kwargs)
    attempts = max(1, retries + 1)
    last_429 = False
    for attempt in range(attempts):
        _fandom_gate()
        # One inner retry per attempt: transient TLS/SSL handshake kills
        # (SSLEOFError) and connection resets are common on unstable
        # networks and previously killed the whole Fandom load after a
        # single failed attempt.
        resp = safe_request("GET", url, timeout=timeout, retries=1, **kwargs)
        if resp is None:
            return None  # network-level failure already retried/logged upstream
        if resp.status_code == 429:
            last_429 = True
            _fandom_report_429(resp.headers.get("Retry-After"))
            continue
        return resp
    if last_429:
        try:
            print(f"[fandom_get] giving up after {attempts} attempt(s) with 429: {url}", file=sys.stderr)
        except Exception:
            pass
    return None


# Hosts used to decide whether the line is good enough to touch the client.
# Two Roblox endpoints on purpose: the game joins through ecsv2 even when
# www.roblox.com loads, so a single host answer is not proof.
ROBLOX_NETWORK_PROBE_HOSTS = [
    "https://www.roblox.com",
    "https://ecsv2.roblox.com",
]
NETWORK_PROBE_HOSTS = [
    *ROBLOX_NETWORK_PROBE_HOSTS,
    "https://raw.githubusercontent.com",
    "https://sol-rng.fandom.com",
    "https://discord.com",
]


_PROBE_LOCAL = threading.local()
# DNS and Windows proxy discovery aren't subject to requests' timeout.
# Don't block the caller or pile up threads on a sustained outage.
_PROBE_SLOTS = threading.BoundedSemaphore(12)


def _probe_session():
    """Per-thread probe session without retries.

    A probe must report the line right now; the shared session's 3 retries
    turned one dead-line round into ~100 s for five hosts.
    """
    session = getattr(_PROBE_LOCAL, "session", None)
    if session is None:
        session = requests.Session()
        adapter = HTTPAdapter(max_retries=0, pool_connections=5, pool_maxsize=5)
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        session.headers.update({"User-Agent": _USER_AGENT})
        _PROBE_LOCAL.session = session
    return session


def _probe_host(url: str, timeout: float = 6.0) -> bool:
    """True when the host completed an HTTP exchange, whatever the status.

    A 4xx/5xx still proves DNS + TCP + TLS + HTTP work; a TLS reset or a
    timeout does not. stream=True closes before the body is downloaded.
    """
    try:
        r = _probe_session().get(url, timeout=timeout, verify=True, stream=True, allow_redirects=False)
        try:
            r.close()
        except Exception:
            pass
        return True
    except Exception:
        return False


def network_quality(hosts: list = None, timeout: float = 6.0) -> dict:
    """One probe round over every host, with the Roblox part singled out.

    The hosts are probed in parallel, so a dead line costs one timeout per
    round instead of one timeout per host."""
    from queue import Empty, Queue

    hosts = list(dict.fromkeys(hosts or NETWORK_PROBE_HOSTS))
    results = dict.fromkeys(hosts, False)
    replies = Queue()
    timeout = max(0.01, float(timeout))
    deadline = time.monotonic() + timeout

    def probe(host):
        try:
            ok = bool(_probe_host(host, timeout))
        except Exception:
            ok = False
        finally:
            _PROBE_SLOTS.release()
        replies.put((host, ok))

    pending = 0
    for host in hosts:
        if not _PROBE_SLOTS.acquire(blocking=False):
            break
        try:
            threading.Thread(target=probe, args=(host,), name="NetProbe", daemon=True).start()
            pending += 1
        except RuntimeError:
            _PROBE_SLOTS.release()
    for _ in range(pending):
        try:
            host, ok = replies.get(timeout=max(0.0, deadline - time.monotonic()))
        except Empty:
            break
        results[host] = ok
    roblox = [h for h in hosts if "roblox.com" in h]
    return {
        "hosts": results,
        "ok_count": sum(1 for ok in results.values() if ok),
        "total": len(hosts),
        "roblox_ok": any(results.get(h) for h in roblox),
    }


def is_network_available(hosts: list = None, *, rounds: int = 1, delay: float = 2.0,
                         require_roblox: bool = False, min_hosts: int = 1,
                         timeout: float = 6.0, cancel_event=None) -> bool:
    """Connectivity check that can require several good rounds in a row.

    One successful probe is not stability: a flapping line answers and dies
    again. Callers that are about to kill/relaunch Roblox pass rounds=2..3
    and delay between them, so a dropout in the middle fails the check.
    """
    rounds = max(1, int(rounds))
    min_hosts = max(1, int(min_hosts))
    for i in range(rounds):
        if cancel_event is not None and cancel_event.is_set():
            return False
        quality = network_quality(hosts, timeout=timeout)
        if quality["ok_count"] < min_hosts:
            return False
        if require_roblox and not quality["roblox_ok"]:
            return False
        if i + 1 < rounds and delay > 0:
            if cancel_event is None:
                time.sleep(delay)
            elif cancel_event.wait(delay):
                return False
    return True

# ── Biome category classification (based on Sol's RNG wiki data) ──
# The wiki itself splits the regular world into "Weather" (Windy/Snowy/Rainy
# — the Sound Tracks page's Weather tab) and "Biomes" (Sandstorm, Hell,
# Starfall, Heaven, Corruption, Null, …). Rare/event/admin stay separate.
BIOME_CATEGORY_WEATHER  = "weather"
BIOME_CATEGORY_BIOME    = "biome"
BIOME_CATEGORY_RARE     = "rare"
BIOME_CATEGORY_EVENT    = "event"
BIOME_CATEGORY_CONCERT  = "concert"
BIOME_CATEGORY_ADMIN    = "admin"
BIOME_CATEGORY_OTHER    = "other"

BIOME_CATEGORIES: dict[str, str] = {
    # Weather (Windy/Snowy/Rainy per the wiki's Weather tab)
    "NORMAL":       BIOME_CATEGORY_WEATHER,
    "WINDY":        BIOME_CATEGORY_WEATHER,
    "SNOWY":        BIOME_CATEGORY_WEATHER,
    "RAINY":        BIOME_CATEGORY_WEATHER,
    # Regular biomes
    "SAND STORM":   BIOME_CATEGORY_BIOME,
    "HELL":         BIOME_CATEGORY_BIOME,
    "STARFALL":     BIOME_CATEGORY_BIOME,
    "HEAVEN":       BIOME_CATEGORY_BIOME,
    "CORRUPTION":   BIOME_CATEGORY_BIOME,
    "NULL":         BIOME_CATEGORY_BIOME,
    # Radiant Forest update (Eon 1-28): Lost Forest is a regular biome;
    # The Radiant Forest is rare (user-verified — the wiki aura rows link
    # both with the plain [[Biomes#Biomes]] anchor, which is why the first
    # pass read them both as weather biomes).
    "LOST FOREST":       BIOME_CATEGORY_BIOME,
    # Rare (5)
    "GLITCHED":     BIOME_CATEGORY_RARE,
    "DREAMSPACE":   BIOME_CATEGORY_RARE,
    "CYBERSPACE":   BIOME_CATEGORY_RARE,
    "SINGULARITY":  BIOME_CATEGORY_RARE,
    "THE RADIANT FOREST": BIOME_CATEGORY_RARE,
    # Limited / Event
    "PUMPKIN MOON": BIOME_CATEGORY_EVENT,
    "GRAVEYARD":    BIOME_CATEGORY_EVENT,
    "BLOOD RAIN":   BIOME_CATEGORY_EVENT,
    "AURORA":       BIOME_CATEGORY_EVENT,
    "EGGLAND":      BIOME_CATEGORY_EVENT,
    "BLAZING SUN":  BIOME_CATEGORY_EVENT,
    "INCINERATOR":   BIOME_CATEGORY_EVENT,
    **dict.fromkeys(CONCERT_NAMES, BIOME_CATEGORY_CONCERT),
    # Developer Event / Admin
    "THE HYPERSPACE REALM":   BIOME_CATEGORY_ADMIN,
    "赤い満月":                BIOME_CATEGORY_ADMIN,
    "THE NULL'S EXISTENCE":  BIOME_CATEGORY_ADMIN,
    "THE CITADEL OF ORDERS": BIOME_CATEGORY_ADMIN,
}

BIOME_CATEGORY_LABELS: dict[str, str] = {
    BIOME_CATEGORY_WEATHER: "Weather",
    BIOME_CATEGORY_BIOME:   "Biomes",
    BIOME_CATEGORY_RARE:    "Rare",
    BIOME_CATEGORY_EVENT:   "Event (Limited)",
    BIOME_CATEGORY_CONCERT: "Concerts",
    BIOME_CATEGORY_ADMIN:   "Admin (Dev Event)",
    BIOME_CATEGORY_OTHER:   "Other / Unlisted",
}

def get_biome_category(biome_name: str) -> str:
    """Return the category key for a biome, falling back to 'other'."""
    return BIOME_CATEGORIES.get(canonical_biome_name(biome_name), BIOME_CATEGORY_OTHER)

class ConfigVar:
    def __init__(self, config: dict, key: str, default=None):
        self._cfg = config
        self._key = key
        self._default = default

    def get(self):
        return self._cfg.get(self._key, self._default)

    def set(self, value):
        self._cfg[self._key] = value


def fuzzy_match_any(text, candidates, threshold=0.6):
    try:
        import difflib
    except Exception:
        return False

    if not text:
        return False

    t = str(text).lower().strip()
    tokens = [tok for tok in re.split(r"\s+|[^a-z0-9]", t) if tok]

    for cand in candidates:
        c = str(cand).lower().strip()
        if not c:
            continue
        if c in t:
            return True
        try:
            whole_ratio = difflib.SequenceMatcher(None, c, t).ratio()
            if whole_ratio >= threshold:
                return True
        except Exception:
            pass
        for tok in tokens:
            try:
                if difflib.SequenceMatcher(None, c, tok).ratio() >= threshold:
                    return True
            except Exception:
                pass
    return False

def fuzzy_correct_item_name(text, mapping, threshold=0.6):
    try:
        import difflib
    except Exception:
        return text

    if not text:
        return text

    t = str(text).lower().strip()
    for mis, correct in mapping.items():
        if t == mis.lower().strip():
            return correct
    tokens = [tok for tok in re.split(r"\s+|[^a-z0-9]", t) if tok]

    best_score = 0.0
    best_correct = None
    best_key = None

    for mis, correct in mapping.items():
        mis_norm = str(mis).lower().strip()
        try:
            if mis_norm in t:
                return correct
        except Exception:
            pass
        try:
            score_whole = difflib.SequenceMatcher(None, t, mis_norm).ratio()
            if score_whole > best_score:
                best_score = score_whole
                best_correct = correct
                best_key = mis
        except Exception:
            pass
        for tok in tokens:
            try:
                score_tok = difflib.SequenceMatcher(None, tok, mis_norm).ratio()
                if score_tok > best_score:
                    best_score = score_tok
                    best_correct = correct
                    best_key = mis
            except Exception:
                pass

    if best_score >= float(threshold):
        return best_correct

    return text

class SnippingWidget:
    def __init__(self, root, config_key=None, callback=None, mode="region", detection_regions=None, bounds=None, cancel=None):
        self.root = root
        self.config_key = config_key
        self.callback = callback
        self.mode = mode
        self.detection_regions = detection_regions
        self.bounds = bounds
        self.cancel = cancel
        self.snipping_window = None
        self.begin_x = None
        self.begin_y = None
        self.end_x = None
        self.end_y = None

    def start(self):
        self.snipping_window = tk.Toplevel(self.root)
        self.snipping_window.attributes('-fullscreen', True)
        self.snipping_window.attributes('-topmost', True)
        self.snipping_window.attributes('-alpha', 0.3)
        self.snipping_window.configure(bg="lightblue", cursor="cross_reverse")

        self.snipping_window.bind("<Button-1>", self.on_mouse_press)
        self.snipping_window.bind("<B1-Motion>", self.on_mouse_drag)
        self.snipping_window.bind("<ButtonRelease-1>", self.on_mouse_release)
        self.snipping_window.bind("<Escape>", self._cancel)
        self.snipping_window.bind("<Button-3>", self._cancel)
        if self.bounds and os.name == "nt":
            self.snipping_window.attributes("-fullscreen", False)
            self.snipping_window.overrideredirect(True)
            self.snipping_window.update_idletasks()
            handle = win32gui.GetAncestor(self.snipping_window.winfo_id(), 2)
            if handle:
                win32gui.SetWindowPos(handle, win32con.HWND_TOPMOST, *self.bounds, win32con.SWP_NOACTIVATE)

        self.canvas = tk.Canvas(self.snipping_window, bg="lightblue", highlightthickness=0)
        self.canvas.pack(fill=tk.BOTH, expand=True)
        if self.detection_regions:
            self.canvas.bind("<Motion>", self._draw_detection_regions)
        self.snipping_window.lift()
        self.snipping_window.focus_force()

    def _cancel(self, _event=None):
        self.snipping_window.destroy()
        if self.cancel:
            self.cancel()

    def _draw_detection_regions(self, event):
        self.canvas.delete("detection_preview")
        x0, y0 = event.x_root - event.x, event.y_root - event.y
        colors = ("#0050be", "#960660", "#006e59")
        regions = self.detection_regions((event.x_root, event.y_root))
        for index, (label, (x, y, w, h)) in enumerate(regions):
            color = colors[index % len(colors)]
            self.canvas.create_rectangle(x - x0, y - y0, x + w - x0, y + h - y0,
                                         outline=color, width=3, tag="detection_preview")
            self.canvas.create_text(max(6, x - x0), max(14, y - y0 - 8 - index * 16),
                                    text=label, anchor="w", fill=color, font=("Segoe UI", 13, "bold"),
                                    tag="detection_preview")

    def on_mouse_press(self, event):
        self.begin_x = event.x
        self.begin_y = event.y
        self.screen_start = (event.x_root, event.y_root)
        self.canvas.delete("selection_rect")

    def on_mouse_drag(self, event):
        if self.mode == "point":
            return
        self.end_x, self.end_y = event.x, event.y
        self.canvas.delete("selection_rect")
        self.canvas.create_rectangle(self.begin_x, self.begin_y, self.end_x, self.end_y,
                                     outline="white", width=2, tag="selection_rect")

    def on_mouse_release(self, event):
        if self.begin_x is None:
            return
        start_x, start_y = self.screen_start
        if self.mode == "point":
            self.capture_region(start_x, start_y, start_x, start_y)
        else:
            x1, x2 = sorted((start_x, event.x_root))
            y1, y2 = sorted((start_y, event.y_root))
            self.capture_region(x1, y1, x2, y2)

        self.snipping_window.destroy()

    def capture_region(self, x1, y1, x2, y2):
        if self.config_key:
            region = [x1, y1, x2 - x1, y2 - y1]
            if self.bounds:
                from .coordinates import valid_client_point, valid_client_region
                check = valid_client_point if self.mode == "point" else valid_client_region
                if not check(region[:2] if self.mode == "point" else region, self.bounds):
                    if self.cancel:
                        self.cancel()
                    return
            print(f"Region for '{self.config_key}' set to {region}")

            if self.callback:
                self.callback(region)


class CalibrationManager:
    def __init__(self):
        self._queue = queue.Queue()
        self._window = None  # pywebview window ref
        self._tracker = None
        self._save_fn = None
        self._emit_fn = None
        self._overlay_window = None
        threading.Thread(target=self._tk_loop, daemon=True).start()

    def set_refs(self, window, tracker, save_fn, emit_fn):
        self._window = window
        self._tracker = tracker
        self._save_fn = save_fn
        self._emit_fn = emit_fn

    def request_calibration(self, config_key, window_type="point", bounds=None, *,
                            prepare=None, on_result=None, on_cancel=None, config=None):
        print(f"[CalibrationManager] Queued snip for '{config_key}', type: {window_type}")
        self._queue.put({"action": "calibrate", "key": config_key, "type": window_type, "bounds": bounds,
                         "prepare": prepare, "on_result": on_result, "on_cancel": on_cancel, "config": config})

    def request_display(self, config_key, label=None, duration_ms=2500):
        self._queue.put({
            "action": "display",
            "key": config_key,
            "label": label or str(config_key),
            "duration_ms": int(duration_ms) if duration_ms else 2500
        })

    def request_display_many(self, items, duration_ms=2500):
        self._queue.put({
            "action": "display_many",
            "items": items if isinstance(items, list) else [],
            "duration_ms": int(duration_ms) if duration_ms else 2500
        })

    def request_overview(self, items, hint):
        self._queue.put({"action": "overview", "items": items, "hint": hint})

    @staticmethod
    def _overview_hits(items, x, y):
        points, regions = [], []
        for item in items:
            px, py, *size = item["value"]
            if not size:
                if (x - px) ** 2 + (y - py) ** 2 <= 11 ** 2:
                    points.append(item)
            elif px <= x <= px + size[0] and py <= y <= py + size[1]:
                regions.append(item)
        return points or sorted(regions, key=lambda item: item["value"][2] * item["value"][3])

    def _render_calibration_overview(self, root, items, hint):
        self._destroy_overlay()
        overlay = ttk.Toplevel(root)
        self._overlay_window = overlay
        panel_hidden = False

        def restore(event):
            if event.widget is not overlay:
                return
            if self._overlay_window is overlay:
                self._overlay_window = None
            if panel_hidden:
                try:
                    self._window.show()
                except Exception:
                    pass

        overlay.bind("<Destroy>", restore)
        try:
            overlay.overrideredirect(True)
            overlay.attributes("-topmost", True)
            overlay.attributes("-alpha", 0.58)
            overlay.configure(bg="#111722")
            canvas = ttk.Canvas(overlay, bg="#111722", highlightthickness=0)
            canvas.pack(fill=tk.BOTH, expand=True)
            overlay.geometry(f"{root.winfo_screenwidth()}x{root.winfo_screenheight()}+0+0")
            overlay.update_idletasks()
            if os.name == "nt":
                # Place the wrapper in physical virtual-desktop coordinates, including negative origins.
                x, y, w, h = (win32api.GetSystemMetrics(index) for index in (76, 77, 78, 79))
                wrapper = win32gui.GetAncestor(overlay.winfo_id(), 2)
                if wrapper and w > 0 and h > 0:
                    win32gui.SetWindowPos(wrapper, win32con.HWND_TOPMOST, x, y, w, h, win32con.SWP_NOACTIVATE)
                    overlay.update_idletasks()
            ox, oy = canvas.winfo_rootx(), canvas.winfo_rooty()
            for item in sorted(items, key=lambda entry: -len(entry["value"])):
                x, y, *size = item["value"]
                x, y = x - ox, y - oy
                color = item["color"]
                if size:
                    box = (x, y, x + size[0], y + size[1])
                    canvas.create_rectangle(*box, outline="#000000", width=5)
                    canvas.create_rectangle(*box, outline=color, width=2)
                else:
                    canvas.create_oval(x - 5, y - 5, x + 5, y + 5, outline="#000000", width=4)
                    canvas.create_oval(x - 5, y - 5, x + 5, y + 5, outline=color, fill=color)

            # Anchor the hint next to the button that opened the overlay, even on a second monitor.
            pointer_x, pointer_y = canvas.winfo_pointerxy()
            hint_id = canvas.create_text(pointer_x - ox, pointer_y - oy - 16, text=hint,
                                         anchor="s", fill="#ffffff", font=("Segoe UI", 11, "bold"))
            bounds = canvas.bbox(hint_id)
            if bounds:
                ax, ay, bx, by = bounds
                canvas.move(hint_id, max(10 - ax, 0) + min(canvas.winfo_width() - 10 - bx, 0),
                            max(10 - ay, 0) + min(canvas.winfo_height() - 10 - by, 0))
                ax, ay, bx, by = canvas.bbox(hint_id)
                backdrop = canvas.create_rectangle(ax - 6, ay - 4, bx + 6, by + 4, fill="#131b2b", outline="#64748b")
                canvas.tag_lower(backdrop, hint_id)

            def hover(event):
                canvas.delete("coordinate_label")
                hits = self._overview_hits(items, event.x_root, event.y_root)
                if not hits:
                    return
                rows = [(f"{item['label']}: {', '.join(map(str, item['value']))}", item["color"]) for item in hits]
                rows = rows[:max(1, (canvas.winfo_height() - 20) // 19)]
                text_ids = [
                    canvas.create_text(0, i * 19, text=line, anchor="nw", fill=color,
                                       font=("Segoe UI", 11, "bold"), tags="coordinate_label")
                    for i, (line, color) in enumerate(rows)
                ]
                ax, ay, bx, by = canvas.bbox("coordinate_label")
                tx = min(max(8, event.x + 14), max(8, canvas.winfo_width() - (bx - ax) - 8))
                ty = min(max(8, event.y + 16), max(8, canvas.winfo_height() - (by - ay) - 8))
                canvas.move("coordinate_label", tx - ax, ty - ay)
                ax, ay, bx, by = canvas.bbox("coordinate_label")
                background = canvas.create_rectangle(ax - 6, ay - 4, bx + 6, by + 4, fill="#0b1019",
                                                     outline="#9ba8bd", tags="coordinate_label")
                canvas.tag_lower(background, text_ids[0])

            canvas.bind("<Motion>", hover)
            canvas.bind("<Leave>", lambda _event: canvas.delete("coordinate_label"))
            for sequence in ("<ButtonRelease-1>", "<ButtonRelease-2>", "<ButtonRelease-3>", "<Escape>"):
                overlay.bind(sequence, lambda _event: self._destroy_overlay())
            if self._window is not None:
                self._window.hide()
                panel_hidden = True
            overlay.focus_force()
        except Exception:
            self._destroy_overlay()
            raise

    def _destroy_overlay(self):
        try:
            if self._overlay_window is not None:
                try:
                    self._overlay_window.destroy()
                except Exception:
                    pass
                self._overlay_window = None
        except Exception:
            self._overlay_window = None

    def _render_calibration_overlay(self, root, value, label, duration_ms=2500):
        try:
            if not isinstance(value, (list, tuple)) or len(value) < 2:
                return

            self._destroy_overlay()
            overlay = ttk.Toplevel(root)
            overlay.overrideredirect(True)
            overlay.attributes("-topmost", True)
            try:
                overlay.attributes("-alpha", 0.22)
            except Exception:
                pass

            screen_w = overlay.winfo_screenwidth()
            screen_h = overlay.winfo_screenheight()
            overlay.geometry(f"{screen_w}x{screen_h}+0+0")
            overlay.configure(bg="black")

            canvas = ttk.Canvas(overlay, bg="black", highlightthickness=0)
            canvas.pack(fill=tk.BOTH, expand=True)

            is_region = len(value) >= 4
            if is_region:
                x, y, w, h = int(value[0]), int(value[1]), max(1, int(value[2])), max(1, int(value[3]))
                x2, y2 = x + w, y + h
                color = "#00ff87"
                canvas.create_rectangle(x, y, x2, y2, outline=color, width=3)
                text = f"{label}: ({x}, {y}, {w}, {h})"
                tx = max(10, min(screen_w - 10, x + 6))
                ty = max(24, min(screen_h - 10, y - 10))
                text_id = canvas.create_text(
                    tx,
                    ty,
                    text=text,
                    anchor="sw",
                    fill=color,
                    font=("Segoe UI", 13, "bold")
                )
                bbox = canvas.bbox(text_id)
                if bbox:
                    pad = 5
                    bg = canvas.create_rectangle(
                        bbox[0] - pad, bbox[1] - pad, bbox[2] + pad, bbox[3] + pad,
                        fill="#000000", outline=color, width=1
                    )
                    canvas.tag_lower(bg, text_id)
            else:
                x, y = int(value[0]), int(value[1])
                color = "#ffcc00"
                radius = 11
                canvas.create_oval(x - radius, y - radius, x + radius, y + radius, outline=color, width=3)
                canvas.create_line(x - 24, y, x + 24, y, fill=color, width=2)
                canvas.create_line(x, y - 24, x, y + 24, fill=color, width=2)
                text = f"{label}: ({x}, {y})"
                tx = max(10, min(screen_w - 10, x + 20))
                ty = max(24, min(screen_h - 10, y - 18))
                text_id = canvas.create_text(
                    tx,
                    ty,
                    text=text,
                    anchor="sw",
                    fill=color,
                    font=("Segoe UI", 13, "bold")
                )
                bbox = canvas.bbox(text_id)
                if bbox:
                    pad = 5
                    bg = canvas.create_rectangle(
                        bbox[0] - pad, bbox[1] - pad, bbox[2] + pad, bbox[3] + pad,
                        fill="#000000", outline=color, width=1
                    )
                    canvas.tag_lower(bg, text_id)

            def _close_overlay(_evt=None):
                self._overlay_window = None
                try:
                    overlay.destroy()
                except Exception:
                    pass

            overlay.bind("<Escape>", _close_overlay)
            overlay.bind("<Button-1>", _close_overlay)
            overlay.after(max(600, int(duration_ms)), _close_overlay)
            overlay.focus_force()
            self._overlay_window = overlay
        except Exception as e:
            try:
                print(f"[CalibrationManager] Failed to render overlay: {e}")
            except Exception:
                pass

    def _render_calibration_overlay_many(self, root, items, duration_ms=2500):
        try:
            valid_items = []
            if isinstance(items, list):
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    value = item.get("value")
                    if not isinstance(value, (list, tuple)) or len(value) < 2:
                        continue
                    label = str(item.get("label", item.get("key", "Calibration")))
                    valid_items.append({"label": label, "value": value})

            if not valid_items:
                return

            self._destroy_overlay()
            overlay = ttk.Toplevel(root)
            overlay.overrideredirect(True)
            overlay.attributes("-topmost", True)
            try:
                overlay.attributes("-alpha", 0.20)
            except Exception:
                pass

            screen_w = overlay.winfo_screenwidth()
            screen_h = overlay.winfo_screenheight()
            overlay.geometry(f"{screen_w}x{screen_h}+0+0")
            overlay.configure(bg="black")

            canvas = ttk.Canvas(overlay, bg="black", highlightthickness=0)
            canvas.pack(fill=tk.BOTH, expand=True)

            title_id = canvas.create_text(
                20, 20,
                text="Fishing Calibrations (all values)",
                anchor="nw",
                fill="#ffffff",
                font=("Segoe UI", 15, "bold")
            )
            title_bbox = canvas.bbox(title_id)
            if title_bbox:
                canvas.create_rectangle(
                    title_bbox[0] - 6, title_bbox[1] - 4, title_bbox[2] + 6, title_bbox[3] + 4,
                    fill="#111111", outline="#dddddd", width=1
                )
                canvas.tag_raise(title_id)

            colors = ["#ffcc00", "#00ff87", "#66b3ff", "#ff77aa", "#c2ff4d", "#ff9f40", "#b794f4"]
            for idx, item in enumerate(valid_items):
                label = item["label"]
                value = item["value"]
                color = colors[idx % len(colors)]
                is_region = len(value) >= 4

                if is_region:
                    x = int(value[0])
                    y = int(value[1])
                    w = max(1, int(value[2]))
                    h = max(1, int(value[3]))
                    x2, y2 = x + w, y + h
                    canvas.create_rectangle(x, y, x2, y2, outline=color, width=3)
                    text = f"{label}: ({x}, {y}, {w}, {h})"
                    tx = max(10, min(screen_w - 10, x + 6))
                    ty = max(24, min(screen_h - 10, y - 10))
                else:
                    x = int(value[0])
                    y = int(value[1])
                    radius = 10
                    canvas.create_oval(x - radius, y - radius, x + radius, y + radius, outline=color, width=3)
                    canvas.create_line(x - 22, y, x + 22, y, fill=color, width=2)
                    canvas.create_line(x, y - 22, x, y + 22, fill=color, width=2)
                    text = f"{label}: ({x}, {y})"
                    tx = max(10, min(screen_w - 10, x + 18))
                    ty = max(24, min(screen_h - 10, y - 16))

                text_id = canvas.create_text(
                    tx,
                    ty,
                    text=text,
                    anchor="sw",
                    fill=color,
                    font=("Segoe UI", 12, "bold")
                )
                bbox = canvas.bbox(text_id)
                if bbox:
                    bg = canvas.create_rectangle(
                        bbox[0] - 4, bbox[1] - 3, bbox[2] + 4, bbox[3] + 3,
                        fill="#000000", outline=color, width=1
                    )
                    canvas.tag_lower(bg, text_id)

            def _close_overlay(_evt=None):
                self._overlay_window = None
                try:
                    overlay.destroy()
                except Exception:
                    pass

            overlay.bind("<Escape>", _close_overlay)
            overlay.bind("<Button-1>", _close_overlay)
            overlay.after(max(700, int(duration_ms)), _close_overlay)
            overlay.focus_force()
            self._overlay_window = overlay
        except Exception as e:
            try:
                print(f"[CalibrationManager] Failed to render multi overlay: {e}")
            except Exception:
                pass

    def _tk_loop(self):
        try:
            import sys as _sys
            if getattr(_sys, 'frozen', False) or getattr(_sys, '__compiled__', False):
                try:
                    _base = _sys._MEIPASS if hasattr(_sys, '_MEIPASS') else os.path.dirname(_sys.executable)
                    for _sub in os.listdir(_base):
                        _full = os.path.join(_base, _sub)
                        if os.path.isdir(_full):
                            _low = _sub.lower()
                            if _low.startswith("tcl") and "TCL_LIBRARY" not in os.environ:
                                os.environ["TCL_LIBRARY"] = _full
                            elif _low.startswith("tk") and "TK_LIBRARY" not in os.environ:
                                os.environ["TK_LIBRARY"] = _full
                except Exception:
                    pass

            root = tk.Tk()
            root.withdraw()
        except Exception as e:
            print(f"[CalibrationManager] FATAL: Failed to create tkinter root: {e}")
            traceback.print_exc()
            return

        def poll():
            try:
                req = self._queue.get_nowait()
                action = req.get("action", "calibrate")
                config_key = req.get("key")

                if action == "overview":
                    self._render_calibration_overview(root, req["items"], req["hint"])
                    root.after(100, poll)
                    return

                if action == "display_many":
                    duration_ms = req.get("duration_ms", 2500)
                    items = req.get("items", [])
                    self._render_calibration_overlay_many(root, items, duration_ms=duration_ms)
                    root.after(100, poll)
                    return

                if action == "display":
                    if not config_key:
                        root.after(100, poll)
                        return
                    label = req.get("label", str(config_key))
                    duration_ms = req.get("duration_ms", 2500)
                    value = None
                    try:
                        if self._tracker and hasattr(self._tracker, "config"):
                            value = self._tracker.config.get(config_key)
                    except Exception:
                        value = None
                    self._render_calibration_overlay(root, value, label, duration_ms=duration_ms)
                    root.after(100, poll)
                    return

                if not config_key:
                    root.after(100, poll)
                    return
                window_type = req["type"]

                print(f"[CalibrationManager] Opening snipping widget for '{config_key}'")

                if self._window is not None:
                    try: self._window.hide()
                    except: pass

                def restore_panel():
                    if self._window is not None:
                        try:
                            self._window.show()
                        except Exception:
                            pass
                    if req.get("on_cancel"):
                        req["on_cancel"]()

                def on_snip(region):
                    if window_type == "point":
                        value = [region[0], region[1]]
                    else:
                        value = [region[0], region[1], region[2], region[3]]

                    if self._window is not None:
                        try: self._window.show()
                        except: pass

                    if req.get("on_result"):
                        req["on_result"]({"key": config_key, "value": value})
                    elif self._emit_fn:
                        self._emit_fn({"key": config_key, "value": value})
                    elif self._save_fn and self._tracker and not config_key.startswith("egg_click_failsafe_"):
                        self._tracker.config[config_key] = value
                        self._save_fn(self._tracker.config)

                try:
                    if req.get("prepare") and not req["prepare"]():
                        restore_panel()
                        root.after(100, poll)
                        return
                    from .calibration_detection import DETECTION_POINT_KEYS, calibration_detection_regions

                    options = {}
                    if window_type == "point" and config_key in DETECTION_POINT_KEYS:
                        config = req.get("config")
                        if config is None:
                            config = dict(getattr(self._tracker, "config", {}))
                        options["detection_regions"] = lambda point: calibration_detection_regions(config_key, point, config, req.get("bounds"))
                    snipper = SnippingWidget(root, config_key=config_key, callback=on_snip, mode=window_type,
                                             bounds=req.get("bounds"), cancel=restore_panel, **options)
                    snipper.start()
                except Exception as e:
                    print(f"[CalibrationManager] Failed to create snipping window: {e}")
                    traceback.print_exc()
                    restore_panel()

            except queue.Empty:
                pass
            except Exception as e:
                print(f"[CalibrationManager] Unexpected error in poll: {e}")
                traceback.print_exc()

            root.after(100, poll)

        root.after(100, poll)
        root.mainloop()

class ActionScheduler:
    def __init__(self, owner, worker_name="ActionScheduler"):
        self.owner = owner
        self._pq = queue.PriorityQueue()
        self._counter = itertools.count()
        self._running = True
        self._enqueue_lock = threading.Lock()
        self._action_lock = threading.RLock()
        self._action_active = threading.Event()
        self._biome_job = None
        self._fishing_window_thread = None
        self._worker_thread = threading.Thread(target=self._worker, name=worker_name, daemon=True)
        self._worker_thread.start()

    def enqueue_action(self, fn, name=None, priority=5, block=False, timeout=None, coalesce=False):
        idx = next(self._counter)
        qname = name or f"action-{idx}"
        with self._enqueue_lock:
            if not self._running or not self._allows_action(qname):
                self._forget_pending_flag(qname)
                return False
            if coalesce:
                with self._pq.mutex:
                    if any(job[2] == qname for job in self._pq.queue):
                        self._notify_action_discarded(fn, "This command is already queued. Its first reply will show the result.")
                        return True
            self._pq.put((priority, idx, qname, fn))
        if block:
            start = time.time()
            while True:
                with self._action_lock:
                    pass
                if timeout is not None and (time.time() - start) > timeout:
                    break
                time.sleep(0.08)
        return True

    def in_fishing_window(self):
        return self._fishing_window_thread == threading.get_ident()

    def _allowed_while_idle(self, name):
        if not (getattr(self.owner, "config", {}) or {}).get("enable_idle_mode", False):
            return True
        return (name.startswith(("remote:", "custom_path_manual:"))
                or name in {"secondary_antiafk", "memory_match:manual", "daily_event_checkin_manual", "profile_urgent"})

    def _allows_action(self, name):
        jake_allows = getattr(self.owner, "_jake_allows_action", None)
        return self._allowed_while_idle(name) and (name == "profile_urgent" or not callable(jake_allows) or jake_allows(name))

    def set_biome_action(self, fn):
        with self._enqueue_lock:
            self._biome_job = (fn if self._running and getattr(self.owner, "detection_running", True)
                               and self._allowed_while_idle("biome") else None)

    def biome_action_pending(self):
        with self._enqueue_lock:
            if not self._allowed_while_idle("biome"):
                self._biome_job = None
            main_pending = self._biome_job is not None
        from .profile_urgent import coordinator
        urgent = coordinator(self.owner)
        return main_pending or bool(urgent and urgent.pending())

    def action_queued(self, name):
        with self._pq.mutex:
            return any(job[2] == name for job in self._pq.queue)

    def actions_pending(self):
        if self.biome_action_pending():
            return True
        with self._pq.mutex:
            return any(self._allows_action(job[2]) for job in self._pq.queue)

    def set_fishing_busy(self, busy):
        if busy and not getattr(self.owner, "_fishing_busy", False):
            with self._action_lock:
                self.owner._fishing_busy = True
        else:
            self.owner._fishing_busy = busy

    def run_unqueued(self, fn, *args, **kwargs):
        if not self._action_lock.acquire(blocking=False):
            return
        try:
            mm_hold = getattr(self.owner, "_mm_hold_active", None)
            if (not self.biome_action_pending() and not getattr(self.owner, "_fishing_busy", False)
                    and not (callable(mm_hold) and mm_hold())):
                return fn(*args, **kwargs)
        finally:
            self._action_lock.release()

    @staticmethod
    def _notify_action_discarded(fn, reason):
        callback = getattr(fn, "_on_action_discarded", None)
        if callable(callback):
            try:
                callback(reason)
            except Exception:
                pass

    def _run_action(self, job):
        _, _, name, fn = job
        self._action_active.set()
        try:
            if not self._allows_action(name):
                self._forget_pending_flag(name)
                self._notify_action_discarded(fn, "The current macro mode no longer allows this command.")
                return False
            return fn()
        except Exception:
            try:
                self.owner.error_logging(sys.exc_info(), f"Error executing scheduled action {name}")
            except Exception:
                pass
        finally:
            self._action_active.clear()

    def run_fishing_window(self, can_run, *, after_sale=False):
        stays_at_spot = {
            "daily_event_checkin", "daily_event_checkin_manual", "quest_claim",
            "merchant_ocr", "secondary_antiafk", "aura_record", "autoroll_biome",
            "remote:screenshot", "remote:screenshot:all", "remote:toggle",
        }
        with self._action_lock:
            self._fishing_window_thread = threading.get_ident()
            ran = False
            deferred = []
            try:
                for _ in range(self._pq.qsize()):
                    mm_hold = getattr(self.owner, "_mm_hold_active", None)
                    if (not self._running or self.biome_action_pending() or not can_run()
                            or getattr(self.owner, "_fishing_panel_pending", None)
                            or (callable(mm_hold) and mm_hold())):
                        break
                    try:
                        job = self._pq.get_nowait()
                    except queue.Empty:
                        break
                    if self.biome_action_pending():
                        self._pq.put(job)
                        break
                    if job[2].startswith("custom_path_") and not after_sale:
                        deferred.append(job)
                        continue
                    result = self._run_action(job)
                    moved = job[2] not in stays_at_spot and not (
                        result is False and (job[2].startswith("remote:") or job[2] == "jake:craft")
                    )
                    ran = ran or moved
            finally:
                for job in deferred:
                    self._pq.put(job)
                self._fishing_window_thread = None
            return ran

    def _worker(self):
        while self._running:
            try:
                with self._action_lock:
                    if (self._running and getattr(self.owner, "detection_running", True)
                            and not getattr(self.owner, "_fishing_busy", False)
                            and not getattr(self.owner, "reconnecting_state", False)):
                        job = self._next_action()
                        if job is not None:
                            self._run_action(job)
                            continue
            except Exception:
                pass
            time.sleep(0.05)

    def _next_action(self):
        mm_hold_fn = getattr(self.owner, "_mm_hold_active", None)
        mm_hold = bool(callable(mm_hold_fn) and mm_hold_fn())
        if not mm_hold and getattr(self.owner, "_fishing_panel_pending", None) and self.biome_action_pending():
            now = time.monotonic()
            if now < getattr(self, "_next_panel_check", 0):
                return None
            self._next_panel_check = now + 1
            if not self.owner._fishing_panel_clear():
                return None
        busy_reason = getattr(self.owner, "_macro_busy_reason", None)
        if busy_reason:
            busy = (busy_reason(include_scheduler=False, exclude="Memory Match pending")
                    if mm_hold else busy_reason(include_scheduler=False))
            if busy:
                return None
        from .profile_urgent import coordinator, full_mode, main_foreground_ready
        urgent = coordinator(self.owner)
        urgent_pending = bool(urgent and urgent.pending())
        if full_mode(self.owner) and not mm_hold and (urgent_pending or getattr(self._biome_job,"_rare_biome",False)):
            close_workshop=getattr(self.owner,"_close_potion_workshop_for_urgent",None)
            if callable(close_workshop) and not close_workshop():
                return None
        with self._enqueue_lock:
            if mm_hold and (urgent_pending or getattr(self._biome_job, "_rare_biome", False)):
                if self.owner._mm_resume_due():
                    return (0, next(self._counter), "memory_match:resume", self.owner._mm_resume_match)
                return None
            if self._biome_job is not None and not mm_hold:
                rare = getattr(self._biome_job, "_rare_biome", False)
                if rare and full_mode(self.owner) and not main_foreground_ready(self.owner):
                    return None
                if rare or not urgent_pending:
                    job = (-1, 0, "biome", self._biome_job)
                    self._biome_job = None
                    if self._allowed_while_idle("biome"):
                        self._action_active.set()
                        return job
            if urgent_pending:
                job = urgent.next_job()
                if job:
                    self._action_active.set()
                    return (-1, 0, "profile_urgent", job)
                return None
            if (getattr(self.owner, "_fishing_rejoin_requested", False)
                    or getattr(self.owner, "_remote_rejoin_requested", False)
                    or getattr(self.owner, "_scheduled_rejoin_requested", False)):
                return None
            fishing_mode = getattr(self.owner, "is_fishing_mode_enabled", None)
            fishing = callable(fishing_mode) and fishing_mode()
            if fishing or mm_hold:
                # These controls don't send game input. A suspended Memory
                # Match resumes under the same scheduler, but the worker lock
                # is never held while waiting for the original Player.
                controls = {"remote:stop", "remote:close", "remote:restart", "remote:set",
                            "remote:toggle", "remote:rejoin"}
                if not fishing:
                    controls.update({"remote:screenshot", "remote:screenshot:all"})
                with self._pq.mutex:
                    control_queued = any(job[2] in controls for job in self._pq.queue)
                if not control_queued:
                    if (mm_hold and not self.owner.config.get("enable_idle_mode", False)
                            and self.owner._mm_resume_due() and self._allows_action("memory_match:resume")):
                        return (0, next(self._counter), "memory_match:resume", self.owner._mm_resume_match)
                    return None
            deferred = []
            try:
                while True:
                    try:
                        job = self._pq.get_nowait()
                    except queue.Empty:
                        break
                    if (fishing or mm_hold) and job[2] not in controls:
                        deferred.append(job)
                        continue
                    name = job[2]
                    if self._allows_action(name):
                        return job
                    self._forget_pending_flag(name)
                    self._notify_action_discarded(job[3], "The current macro mode no longer allows this command.")
            finally:
                for job in deferred:
                    self._pq.put(job)
        return None

    def _forget_pending_flag(self, name):
        if name == "memory_match:play":
            self.owner._mm_play_pending = False
        elif name == "autoroll_biome":
            self.owner._autoroll_pending = False
        elif name == "eden_ocr":
            self.owner._eden_checking_pending = False
        elif name == "merchant_ocr":
            self.owner._merchant_checking_pending = False

    def clear_pending(self):
        with self._enqueue_lock:
            self._biome_job = None
            while True:
                try:
                    job = self._pq.get_nowait()
                    self._forget_pending_flag(job[2])
                    self._notify_action_discarded(job[3], "The macro cleared the queue before this command ran.")
                except queue.Empty:
                    return

    def stop(self):
        self._running = False
        self.clear_pending()


# ── Roblox username validation ────────────────────────────────────────
# The configured player username gates log reading (the detector must know
# which log lines belong to the player), stats attribution and the
# multi-instance account resolution — so the macro refuses to start without
# a valid one.
ROBLOX_USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,20}$")

# users.roblox.com safety: a session cache + a process-wide minimum gap
# between lookups, so the panel can never spam the Roblox users API (the
# frontend re-validates on every edit; the macro start re-checks too — the
# cache turns those repeats into zero requests).
_USERNAME_CHECK_LOCK = threading.Lock()
_USERNAME_CHECK_CACHE: dict[str, tuple[float, tuple[bool, str, str]]] = {}
_USERNAME_CHECK_TTL = 300.0         # s a confirmed/failed result is reused
_USERNAME_SLOTS = threading.BoundedSemaphore(3)
_ROBLOX_USERS_LOCK = threading.Lock()
_ROBLOX_USERS_STATE = {"last": 0.0}
_ROBLOX_USERS_MIN_INTERVAL = 2.0    # s between two users.roblox.com lookups
# username -> (userid, checked_at); the userid is the stable account
# identity, usernames can be changed by the account owner.
_USERNAME_ID_CACHE: dict[str, tuple[str, float]] = {}
_USERNAME_ID_TTL = 3600.0


def _roblox_users_gate() -> None:
    """Block until the next users.roblox.com lookup is allowed."""
    while True:
        with _ROBLOX_USERS_LOCK:
            now = time.monotonic()
            wait = _ROBLOX_USERS_STATE["last"] + _ROBLOX_USERS_MIN_INTERVAL - now
            if wait <= 0:
                _ROBLOX_USERS_STATE["last"] = now
                return
        time.sleep(min(max(wait, 0.05), 1.0))


def _lookup_roblox_username(raw, timeout):
    def dispatch(remaining):
        _roblox_users_gate()
        return requests.post(
            "https://users.roblox.com/v1/usernames/users",
            json={"usernames": [raw], "excludeBannedUsers": False},
            headers={"User-Agent": _USER_AGENT},
            timeout=remaining(), allow_redirects=False,
        )

    response = _request_with_deadline(dispatch, timeout, _USERNAME_SLOTS, "RobloxUsername")
    if response is None or response.status_code != 200:
        raise requests.exceptions.RequestException("Roblox username lookup unavailable")
    entries = response.json().get("data")
    if not isinstance(entries, list) or len(entries) > 1:
        raise ValueError("Invalid Roblox username lookup")
    if entries:
        item = entries[0]
        if (not isinstance(item, dict) or not isinstance(item.get("name"), str)
                or item["name"].casefold() != raw.casefold()
                or type(item.get("id")) is not int or item["id"] <= 0):
            raise ValueError("Roblox did not return the requested account")
    return entries


def _validate_roblox_username_cached(name, timeout=6):
    """Cached + rate-limited core of validate_roblox_username."""
    raw = str(name or "").strip()
    key = raw.lower()
    now = time.time()
    if key:
        with _USERNAME_CHECK_LOCK:
            hit = _USERNAME_CHECK_CACHE.get(key)
            if hit is not None and now - hit[0] < _USERNAME_CHECK_TTL:
                return hit[1]
    result = _validate_roblox_username_uncached(raw, timeout)
    # Only definitive outcomes are cached (a network warning must stay
    # retriable; those are rare and self-throttled anyway).
    if result[1] in ("ok", "error") and raw:
        with _USERNAME_CHECK_LOCK:
            if len(_USERNAME_CHECK_CACHE) > 200:
                _USERNAME_CHECK_CACHE.clear()
            _USERNAME_CHECK_CACHE[key] = (now, result)
    return result


def _validate_roblox_username_uncached(raw, timeout=6):
    if not raw:
        return False, "error", (
            "Roblox username is not set. Set it on the Webhook page — log "
            "reading, statistics and multi-instance resolution rely on it, "
            "so the macro cannot start without it.")
    if not ROBLOX_USERNAME_RE.match(raw):
        return False, "error", (
            f"'{raw}' is not a valid Roblox username "
            "(3-20 characters: letters, digits, underscore only). "
            "Fix it on the Webhook page.")
    try:
        # Only a successful, empty lookup means the name was not found.
        # Rate limits and proxy errors are not five-minute negative cache entries.
        entries = _lookup_roblox_username(raw, timeout)
        hit = next((e for e in entries if str(e.get("name", "")).lower() == raw.lower()), None)
        if hit is None:
            return False, "error", (
                f"Username '{raw}' was not found on Roblox. "
                "Check the spelling on the Webhook page.")
        uid = str(hit.get("id") or "").strip()
        if uid:
            with _USERNAME_CHECK_LOCK:
                _USERNAME_ID_CACHE[raw.lower()] = (uid, time.time())
        return True, "ok", ""
    except Exception:
        return True, "warn", ("Username format is valid; the online check is "
                              "unavailable right now (network). Starting anyway.")


def roblox_userid_for_username(name, timeout=6):
    """Roblox userid for a username, cached for an hour ('' when unknown).

    Multi-instance ownership is decided by userid: the client log carries it
    even when the account name is never written anywhere."""
    raw = str(name or "").strip().lower()
    if not raw:
        return ""
    now = time.time()
    with _USERNAME_CHECK_LOCK:
        hit = _USERNAME_ID_CACHE.get(raw)
    if hit and now - hit[1] < _USERNAME_ID_TTL:
        return hit[0]
    uid = ""
    try:
        for entry in _lookup_roblox_username(raw, timeout):
            if str(entry.get("name", "")).lower() == raw:
                uid = str(entry.get("id", "") or "").strip()
                break
    except Exception:
        uid = ""
    if uid:
        with _USERNAME_CHECK_LOCK:
            if len(_USERNAME_ID_CACHE) > 200:
                _USERNAME_ID_CACHE.clear()
            _USERNAME_ID_CACHE[raw] = (uid, now)
    return uid


def validate_roblox_username(name, check_online=True, timeout=6):
    """Validate the configured player username.

    Returns (ok, level, message):
      ok=True,  level="ok"    -> usable
      ok=True,  level="warn"  -> format is fine, online check unavailable
      ok=False, level="error" -> the macro must not start

    Format checks are instant and request-free; the online existence check
    goes through a 5-minute session cache and a 2 s process-wide minimum
    gap, so repeated edits / macro restarts never spam the Roblox API."""
    raw = str(name or "").strip()
    if not raw:
        return _validate_roblox_username_uncached(raw)
    if not ROBLOX_USERNAME_RE.match(raw):
        return _validate_roblox_username_uncached(raw)
    if not check_online:
        return True, "ok", ""
    return _validate_roblox_username_cached(raw, timeout)
