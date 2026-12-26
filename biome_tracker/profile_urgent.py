"""Rare events take priority across the selected profile roster."""
from __future__ import annotations

from dataclasses import dataclass
import threading
import time

from . import profile_events, profile_tasks
from .profile_games import read_biome


def full_mode(tracker):
    cfg = getattr(tracker, "config", {}) or {}
    return (getattr(tracker, "detection_running", False) is True
            and cfg.get("multiple_instances_enabled") is True
            and cfg.get("multi_instance_mode") == "open_profiles")


def window_key(window):
    return tuple(window.get(k) for k in ("identity", "hwnd", "pid", "birth", "source"))


@dataclass(frozen=True)
class Arrival:
    account: str
    binding: tuple
    biome: str
    serial: int


class UrgentProfiles:
    def __init__(self, tracker):
        self.tracker = tracker
        self.run = getattr(tracker, "_journal_run_id", None)
        self.lock = threading.RLock()
        self.arrivals = {}
        self.retry = {}
        self.slots = ()
        self.main_wait = None
        self.main_wait_until = 0.0

    def live(self):
        from . import multi_instance as mi
        return (full_mode(self.tracker) and not mi._STOP.is_set()
                and self.run == getattr(self.tracker, "_journal_run_id", None))

    def pending(self):
        with self.lock:
            return self.live() and bool(self.arrivals)

    def refresh(self, slots, windows):
        from . import open_profiles as op, multi_instance as mi
        if not self.live() or not slots:
            with self.lock:
                self.arrivals.clear()
            return
        arrivals = {}
        now = time.monotonic()
        by_uid = {w["identity"][0]: w for w in windows}
        for account in slots[1:]:
            window = by_uid.get(account)
            if not window:
                continue
            try:
                cfg = op.settings(window, self.tracker.config)
                if not cfg.get("_full_profile_runtime") or cfg.get("enable_idle_mode") or not cfg.get("profile_do_biomes"):
                    continue
                label = read_biome(self.tracker, window["source"])
                if not label:
                    continue
                pending = profile_events.observe(self.tracker, window, cfg, label)
                if not profile_events.rare_biome(self.tracker, label) or not any(profile_events._plan(self.tracker, cfg, label)):
                    continue
                if not pending or not self.live():
                    continue
                progress = profile_tasks.checkpoint(account)
                arrival = Arrival(account, window_key(window), label, progress.get("biome_serial", 0))
                with self.lock:
                    if self.retry.get(account, (None, 0))[0] == arrival and self.retry[account][1] > now:
                        continue
                arrivals[account] = arrival
            except (OSError, ValueError, TypeError, RuntimeError, KeyError):
                continue
        # When both logs have the same new rare biome, allow the primary detector
        # one poll to enqueue its own job first. Never infer the main biome from a secondary.
        main_wait = None
        if arrivals:
            try:
                source = mi.get_main_log_path()
                label = read_biome(self.tracker, source) if source else ""
                if label and profile_events.rare_biome(self.tracker, label) and label != getattr(self.tracker, "current_biome", None):
                    main_wait = (source, label)
            except (OSError, ValueError, TypeError, RuntimeError):
                pass
        with self.lock:
            if not self.live():
                self.arrivals.clear()
                return
            self.slots = tuple(slots)
            self.arrivals = arrivals
            if main_wait != self.main_wait:
                self.main_wait = main_wait
                self.main_wait_until = now + 3.0 if main_wait else 0.0
            # The normal scheduler may have completed an arrival during this poll.
            for account, arrival in tuple(self.arrivals.items()):
                previous, until = self.retry.get(account, (None, 0))
                if previous == arrival and until > now:
                    self.arrivals.pop(account, None)
            self.retry = {k:v for k,v in self.retry.items() if k in slots[1:]}

    def next_job(self):
        with self.lock:
            if not self.live() or not self.arrivals:
                return None
            if (self.main_wait and time.monotonic() < self.main_wait_until
                    and self.main_wait[1] != getattr(self.tracker, "current_biome", None)):
                return None
            arrival = next((self.arrivals[uid] for uid in self.slots[1:] if uid in self.arrivals), None)
            if arrival:
                return lambda: self.run_one(arrival)
        return None

    def run_one(self, arrival):
        from . import open_profiles as op, multi_instance as mi
        success = False
        def cancelled():
            return (not self.live() or arrival.account not in op.monitor_slots(self.tracker)[1:]
                    or getattr(self.tracker, "_reconnect_in_progress", False)
                    or getattr(self.tracker, "_join_pending", False)
                    or getattr(self.tracker, "_offline_watch_active", False)
                    or (getattr(self.tracker, "reconnecting_state", False)
                        and not getattr(self.tracker, "_waiting_for_pinned_main", False)))
        try:
            if cancelled():
                return False
            window = next((w for w in op.open_windows() if window_key(w) == arrival.binding), None)
            if window is None or cancelled():
                return False
            controller = getattr(self.tracker, "_secondary_recovery", None)
            if controller and controller.run == self.run and controller.blocks(arrival.account):
                return False
            if read_biome(self.tracker, window["source"]) != arrival.biome:
                return False
            with mi.jump_lock():
                if not cancelled():
                    success = op.run_turn(self.tracker, window, cancelled,
                                          urgent=(arrival.biome, arrival.serial))
            return success
        except (OSError, ValueError, TypeError, RuntimeError, KeyError) as error:
            self.tracker.append_log(f"[Profile {arrival.account}] Urgent biome action postponed ({type(error).__name__}).")
            return False
        finally:
            with self.lock:
                if self.arrivals.get(arrival.account) == arrival:
                    self.arrivals.pop(arrival.account, None)
                # Avoid retrying one unavailable window ahead of the others on every tick.
                self.retry[arrival.account] = (arrival, time.monotonic() + (15.0 if success else 5.0))


def coordinator(tracker, *, create=False):
    if not full_mode(tracker):
        return None
    run = getattr(tracker, "_journal_run_id", None)
    if not run:
        return None
    obj = vars(tracker).get("_profile_urgent")
    if obj is None or obj.run != run:
        if not create:
            return None
        # Two producer threads may discover the same event; keep one coordinator per run.
        with _CREATE_LOCK:
            obj = vars(tracker).get("_profile_urgent")
            if obj is None or obj.run != run:
                obj = tracker._profile_urgent = UrgentProfiles(tracker)
    return obj


_CREATE_LOCK = threading.Lock()


def refresh(tracker, slots, windows):
    obj = coordinator(tracker, create=True)
    if obj is not None:
        obj.refresh(slots, windows)


def refresh_current(tracker):
    from . import open_profiles as op
    if full_mode(tracker):
        refresh(tracker, op.monitor_slots(tracker), op.open_windows())


def main_foreground_ready(tracker):
    from . import multi_instance as mi
    import win32gui
    hwnd = mi.get_main_hwnd()
    return bool(hwnd and win32gui.GetForegroundWindow() == hwnd)
