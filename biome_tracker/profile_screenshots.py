"""Periodic screenshots during an owned secondary foreground turn."""
from __future__ import annotations

import math
import time
from pathlib import Path

from . import profile_tasks


_KINDS = ("aura", "inventory")


def _interval(config, kind):
    try:
        minutes = float(config.get(f"periodical_{kind}_interval", 5))
        if not math.isfinite(minutes) or minutes <= 0:
            raise ValueError
        return minutes * 60
    except (TypeError, ValueError, OverflowError):
        return 300


def due(config, progress, now):
    if (not config.get("_full_profile_runtime") or config.get("enable_idle_mode")
            or config.get("fishing_on_spot") or progress.get("memory_hold")
            or progress.get("stella_end")):
        return ()
    result = []
    for kind in _KINDS:
        if not config.get(f"periodical_{kind}_screenshot"):
            continue
        if config.get("enable_potion_crafting") and (
                kind == "inventory" or config.get("potion_occupancy", "full") == "full"):
            continue
        attempt_at = progress.get(f"periodical_{kind}_attempt_at", 0)
        captured_at = progress.get(f"periodical_{kind}_at", 0)
        if attempt_at and now - attempt_at < 60:
            continue
        if not captured_at or now - captured_at >= _interval(config, kind):
            result.append(kind)
    return tuple(result)


def safe_window(lease):
    if not lease.ready():
        return False
    host = lease.t
    account = lease.w["identity"][0]
    hwnd = lease.w["hwnd"]
    if (account in getattr(host, "_profile_pending_panels", {})
            or hwnd in getattr(host, "_unfinished_inventory_panels", {})
            or hwnd in getattr(host, "_unfinished_merchant_panels", {})):
        return False
    registry = getattr(host, "_profile_fishing_runs", None)
    if registry and registry[0] == getattr(host, "_journal_run_id", None):
        from .fishing import fishing_cycle_pending
        if fishing_cycle_pending(registry[1].get(account, {})):
            return False
    return True


class _Delivery:
    def __init__(self, lease):
        self.lease = lease
        self.account = lease.w["identity"][0]

    def get_webhook_list(self):
        from . import multi_instance
        if multi_instance._TRACKER is not self.lease.t:
            return []
        return multi_instance._multi_webhook_urls()

    def append_log(self, text):
        self.lease.t.append_log(f"[Profile {self.account}] {text}")

    def error_logging(self, error, context):
        self.append_log(f"{context}: {type(error).__name__}")

    def send(self, path, kind, destinations):
        from .mixin_webhook import WebhookMixin
        username = self.lease.w["identity"][1] or self.account
        WebhookMixin._send_screenshot_webhook(
            self, path, f"Periodical {kind.title()} Screenshot - {username}",
            f"{kind} screenshot", destinations=destinations, active=self.lease.ready,
        )


def _take(lease, kind):
    from .config import IMAGES_DIR
    from .coordinates import capture_roblox_client, valid_client_point
    from .profile_world import _close_chat

    if kind not in _KINDS or not safe_window(lease):
        return False
    config = lease.cfg
    account = lease.w["identity"][0]
    close = config.get("inventory_close_button")
    if kind == "aura":
        steps = [(config.get("aura_menu"), 0.67), (config.get("aura_search_bar"), 0.67)]
    else:
        steps = [(config.get("inventory_menu"), 0.35), (config.get("items_tab"), 1.0),
                 (config.get("search_bar"), 0.35)]
    points = [point for point, _ in steps] + [close]
    if not all(valid_client_point(point, lease.rect) for point in points):
        return False
    if len(set(map(tuple, points))) != len(points):
        return False

    actor = profile_tasks.Actions(lease)
    delivery = _Delivery(lease)
    path = None
    opened = False
    closed = True
    try:
        # Keep a failed attempt from reopening the same UI at every scheduler tick.
        profile_tasks.checkpoint(account, {f"periodical_{kind}_attempt_at": profile_tasks.now_seconds()})
        destinations = tuple(delivery.get_webhook_list())
        if kind == "aura" and not _close_chat(actor):
            return False
        for index, (point, delay) in enumerate(steps):
            if not lease.ready() or not lease.click(point):
                return False
            if index == 0:
                opened = True
                profile_tasks.remember_panel(lease, close)
            if not lease.wait(delay):
                return False
        image = capture_roblox_client(lease.w["hwnd"])
        if image is None or tuple(image.size) != tuple(lease.rect[2:]) or not lease.ready():
            return False
        directory = Path(IMAGES_DIR)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"profile_{account}_{kind}_screenshot_{time.time_ns()}.png"
        image.save(path)
        # Once the owned frame is saved, never repeat it because of a delivery error.
        profile_tasks.checkpoint(account, {f"periodical_{kind}_at": profile_tasks.now_seconds()})
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        delivery.error_logging(error, "Periodic screenshot")
        return False
    finally:
        if opened:
            closed = profile_tasks.finish_panel(lease, settle=.67 if kind == "aura" else .22)
        actor._bound_profile_device.cleanup()
    if not path or not closed:
        return False
    if destinations and lease.ready():
        delivery.send(path, kind, destinations)
    return True


def run_due(lease):
    """Only call at a safe boundary of the currently focused account."""
    config = lease.cfg
    if not config.get("_full_profile_runtime") or not any(config.get(f"periodical_{kind}_screenshot") for kind in _KINDS):
        return False
    account = lease.w["identity"][0]
    taken = False
    try:
        if not safe_window(lease):
            return taken
        for kind in due(config, profile_tasks.checkpoint(account), time.time()):
            if not safe_window(lease):
                break
            taken = _take(lease, kind) or taken
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        _Delivery(lease).error_logging(error, "Periodic screenshot")
    return taken
