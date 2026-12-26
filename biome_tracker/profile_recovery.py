"""Addressed recovery of selected secondary Players through the panel launcher."""
from __future__ import annotations

import threading
import time
from types import SimpleNamespace
from . import open_profiles as op, multi_instance as mi

GRACE_SECONDS = 180.0
RETRY_SECONDS = 30.0
ENTRY_SECONDS = 360.0
MAX_RETRY_SECONDS = 900.0


def binding(window):
    return tuple(window.get(key) for key in ("identity", "pid", "hwnd", "birth", "source"))


def process_binding(window):
    return window.get("pid"), window.get("birth"), window.get("source")


def client_state(window, scan):
    from .mixin_detection import DetectionMixin
    state = DetectionMixin._scan_client_session_state(scan, window["source"])
    return state, bool((getattr(scan, "_client_state_scan", None) or {}).get("disconnected"))


class Recovery:
    """One log-driven state per selected UID, one slow recovery worker per run."""
    def __init__(self, tracker):
        self.tracker = tracker
        self.run = getattr(tracker, "_journal_run_id", None)
        self.lock = threading.RLock()
        self.records = {}
        self.worker = None
        self.suppressed = {}

    def selected(self, owner):
        tracker = self.tracker
        return (not mi._STOP.is_set() and getattr(tracker, "detection_running", False)
                and self.run and self.run == getattr(tracker, "_journal_run_id", None)
                and op.enabled(tracker.config) and tracker.config.get("multiple_instances_enabled", False)
                and owner not in self.suppressed and owner in op.monitor_slots(tracker)[1:])

    def active(self, owner):
        record = self.records.get(owner, {})
        config = record.get("config", self.tracker.config)
        reason = record.get("reason", "disconnect")
        if not self.selected(owner):
            return False
        if reason == "scheduled":
            from .rejoin_schedule import schedule_key
            return schedule_key(config) is not None and not config.get("enable_idle_mode")
        if reason == "fishing":
            return bool(config.get("auto_reconnect", False) and config.get("fishing_failsafe_rejoin")
                        and config.get("fishing_mode") and not config.get("enable_idle_mode"))
        return bool(config.get("auto_reconnect", self.tracker.config.get("auto_reconnect", True)))

    def ordinary(self, window):
        from .profile_games import read_biome
        from .base_support import rare_biomes
        label = read_biome(self.tracker, window["source"])
        return bool(label and label not in rare_biomes and label not in ("GLITCHED","DREAMSPACE","CYBERSPACE")
                    and getattr(self.tracker, "biome_data", {}).get(label, {}).get("category") != "rare")

    def request(self, window, reason):
        owner = window["identity"][0]
        if reason not in ("scheduled", "fishing") or not self.selected(owner) or not mi._secondary_is_current(window):
            return False
        with self.lock:
            record = self.records.get(owner)
            if record is None:
                record = self.records[owner] = self.record(window)
            if binding(record["window"]) != binding(window):
                return False
            if record["phase"] != "watch":
                return record.get("reason") == reason
            record["reason"] = reason
            if not self.active(owner):
                record["reason"] = "disconnect"
                return False
            record.update(phase="grace", due=time.monotonic())
            self.report(owner, "Waiting for reconnect", "requested " + reason + " rejoin.")
            return True

    def may_launch(self, owner):
        tracker = self.tracker
        return (self.active(owner)
                and not (getattr(tracker, "reconnecting_state", False) and not getattr(tracker, "_waiting_for_pinned_main", False))
                and not any(getattr(tracker, key, False) for key in ("_join_pending","_reconnect_in_progress",
                            "_app_restart_requested","_remote_rejoin_requested","_scheduled_rejoin_requested",
                            "_fishing_rejoin_requested","_offline_watch_active")))

    def report(self, owner, state, message=None):
        op.update_status(owner, recovery_state=None if state=="Returned" else state, state=state)
        if message:
            log = getattr(self.tracker,"append_log",None)
            if callable(log):
                log(f"[MultiInstance Recovery] User {owner}: {message}")

    def suppress(self, pid):
        """The explicit panel Close is never a request to relaunch the client."""
        with self.lock:
            for account_id, record in self.records.items():
                current = record.get("replacement") or record["window"]
                if current["pid"] == pid:
                    self.suppressed[account_id] = process_binding(current)
                    record["phase"] = "paused"
                    self.report(account_id,"Waiting for Roblox")

    def blocks(self, owner):
        with self.lock:
            record = self.records.get(owner)
            return bool(record and record["phase"]!="watch")

    def record(self, window):
        from .rejoin_schedule import RejoinSchedule
        try:
            config = op.settings(window, self.tracker.config)
        except (OSError, RuntimeError, TypeError, ValueError):
            config = {}
        # The profile snapshot is authoritative; fallback covers older compact profiles.
        config = {**self.tracker.config, **config}
        schedule = RejoinSchedule(elapsed=time.monotonic)
        schedule.reset(config)
        return dict(window=dict(window), scan=SimpleNamespace(config={}), guard_scan=SimpleNamespace(config={}),
                    config=config, schedule=schedule, reason="disconnect", phase="watch",
                    due=0.0, attempts=0, closed=False, cutoff=None, retired=set(),
                    replacement=None, self_recovery=False)

    def retry_delay(self, record):
        return min(MAX_RETRY_SECONDS, RETRY_SECONDS * 2 ** min(max(0, record["attempts"] - 1), 5))

    def fresh_replacement(self, record, window):
        # A re-created HWND or an old log ending in Equipped is not a new Player.
        cutoff = record.get("cutoff")
        signature = process_binding(window)
        prior = process_binding(record["window"])
        if signature[:2] == prior[:2] or signature[2] == prior[2]:
            return False
        if cutoff is None:
            return record["phase"]=="watch" or (record["phase"]!="working" and record["reason"]=="disconnect")
        return (isinstance(window.get("birth"), (int, float)) and window["birth"] >= cutoff
                and all(signature[:2] != old[:2] and signature[2] != old[2] for old in record["retired"]))

    def inventory(self):
        from . import instance_launcher as il
        rows = op.open_windows()
        pids = {window["pid"] for window in mi._windows()} | set(il._roblox_pids())
        if pids != {window["pid"] for window in rows}:
            return None
        return rows

    def step(self, selected, rows):
        now = time.monotonic()
        current = {window["identity"][0]:window for window in rows}
        with self.lock:
            for owner in set(self.records) - set(selected):
                self.records.pop(owner,None)
            for owner in selected:
                window = current.get(owner)
                record = self.records.get(owner)
                if record is None and window and self.selected(owner) and mi._secondary_is_current(window):
                    record = self.records[owner] = self.record(window)
                # Account scheduling is independent of the Auto Reconnect switch.
                if (record and record["phase"] == "watch" and window and self.selected(owner)
                        and binding(window) == binding(record["window"])
                        and record["schedule"].due(record["config"])):
                    state, _ = client_state(window, record["scan"])
                    if state == "in_game" and self.ordinary(window):
                        self.request(window, "scheduled")
                if not self.active(owner):
                    # Auto-reconnect off or explicit panel Close does not disable
                    # the remaining features after a genuine manual game entry.
                    if record and window and mi._secondary_is_current(window):
                        same = binding(window)==binding(record["window"])
                        state, _ = client_state(window,record["scan"] if same else SimpleNamespace(config={}))
                        if (state=="in_game" and (owner not in self.suppressed or
                                process_binding(window) != self.suppressed[owner])
                                and (not record["closed"] or self.fresh_replacement(record, window))):
                            self.suppressed.pop(owner, None)
                            if record["phase"]!="watch" or not same:
                                self.records[owner]=self.record(window)
                                op.update_status(owner,camera_after_return=True)
                                self.report(owner,"Returned")
                            continue
                    if record and record["phase"] != "watch" and owner not in self.suppressed:
                        record["phase"] = "paused"
                    continue
                if record is None:
                    if not window: continue
                    record = self.records[owner] = self.record(window)
                elif record["phase"]=="paused":
                    record.update(phase="grace",due=now+RETRY_SECONDS)
                if window and mi._secondary_is_current(window):
                    identical = binding(window)==binding(record["window"])
                    replacement = not identical and self.fresh_replacement(record, window)
                    if not identical and not replacement:
                        # The former binding (or its reused log/HWND) cannot prove a return.
                        continue
                    if record["closed"] and not replacement:
                        continue
                    if identical:
                        state, dropped = client_state(window, record["scan"])
                    else:
                        state, dropped = client_state(window, SimpleNamespace(config={}))
                    if state=="in_game":
                        if (identical and record["phase"]!="watch" and record.get("reason") in ("fishing","scheduled")
                                and not record["closed"] and not record["self_recovery"]):
                            # Only the originally scheduled/failsafe action requires a close even while healthy.
                            continue
                        if not identical or record["phase"]!="watch":
                            self.records[owner]=self.record(window)
                            op.update_status(owner, camera_after_return=True)
                            self.report(owner,"Returned","verified game entry; recovery cancelled.")
                        continue
                    if not identical:
                        if record["phase"]=="watch":
                            self.records[owner]=self.record(window)
                        elif record["phase"]!="working":
                            prior = record.get("replacement")
                            if prior is None or binding(prior)!=binding(window):
                                record.update(replacement=dict(window), phase="entry", due=now+ENTRY_SECONDS)
                                self.report(owner,"Waiting for Roblox")
                            if dropped:
                                # A fresh, addressed replacement really disconnected. Give
                                # it its own rejoin grace before closing that exact Player.
                                record.update(window=dict(window), scan=SimpleNamespace(config={}),
                                              guard_scan=SimpleNamespace(config={}), replacement=None,
                                              self_recovery=True, closed=False, phase="grace",
                                              due=now+max(GRACE_SECONDS,self.retry_delay(record)))
                                self.report(owner,"Waiting for reconnect","replacement disconnected; allowing its own rejoin.")
                    elif dropped and record["phase"]=="watch":
                        record.update(phase="grace",due=now+GRACE_SECONDS)
                        self.report(owner,"Waiting for reconnect","client disconnected; allowing its own rejoin.")
                elif record["phase"]=="watch":
                    # No window alone is not proof of process exit (a booting Player
                    # may be hidden). An absent PID in a complete inventory is.
                    _,dropped=client_state(record["window"],record["scan"])
                    try:
                        inventory = self.inventory()
                        gone = inventory is not None and not any(w["pid"]==record["window"]["pid"] for w in inventory)
                    except Exception:
                        gone = False
                    if dropped or gone:
                        record.update(phase="grace",due=now if gone else now+GRACE_SECONDS)
                        self.report(owner,"Waiting for reconnect","previous client disconnected or exited.")
                elif not window and record["phase"]=="grace" and not record["closed"] and not record["attempts"]:
                    # No native autorejoin can occur after the old Player has exited.
                    # Confirm absence; a hidden/unidentified PID still blocks recovery.
                    try:
                        observed=self.inventory()
                        if observed is not None and not any(w["pid"]==record["window"]["pid"] for w in observed):
                            record["due"]=now
                    except Exception:
                        pass
                if record["phase"]=="entry" and now>=record["due"]:
                    try:
                        observed=self.inventory()
                    except Exception:
                        observed=None
                    # Unknown or booting processes never authorize a duplicate launch.
                    # Re-evaluate the inventory later instead of permanently pausing.
                    if (observed is None or any(w["identity"][0]==owner for w in observed)
                            or any(w["pid"]==record["window"]["pid"] for w in observed)):
                        record["due"] = now+RETRY_SECONDS
                        self.report(owner,"Waiting for Roblox")
                    else:
                        record.update(phase="grace",due=now+self.retry_delay(record),replacement=None)
                        self.report(owner,"Waiting for reconnect","replacement is absent; waiting before retry.")
            if self.worker and self.worker.is_alive():
                return
            for owner in selected:
                record = self.records.get(owner)
                if record and record["phase"]=="grace" and now>=record["due"] and self.may_launch(owner):
                    window = current.get(owner)
                    if (record.get("reason") in ("fishing","scheduled") and window and not record["closed"]
                            and not record["self_recovery"] and not self.ordinary(window)):
                        continue
                    record["phase"] = "working"
                    self.worker = threading.Thread(target=self.recover,args=(owner, record),
                                      name="Selected Roblox recovery",daemon=True)
                    self.worker.start()
                    break

    def snapshot(self, owner, record):
        """Take only proven Player bindings; ambiguous arrivals block launching."""
        from . import instance_launcher as il
        if not self.may_launch(owner):
            return None
        with self.lock:
            if self.records.get(owner) is not record or record["phase"]!="working":
                return None
        rows = self.inventory()
        if rows is None:
            return None
        all_pids = {window["pid"] for window in rows}
        matches = [window for window in rows if window["identity"][0]==owner]
        old = record["window"]
        if matches:
            if len(matches)!=1 or binding(matches[0])!=binding(old) or record["closed"]:
                return None
            if not mi._secondary_is_current(old):
                return None
            state, dropped = client_state(old,record["guard_scan"])
            if record.get("reason") in ("fishing","scheduled") and not record["self_recovery"]:
                if not dropped and (state != "in_game" or not self.ordinary(old)):
                    return None
            elif state=="in_game" or not dropped:
                return None
        elif old["pid"] in all_pids:
            # PID still exists but its owner cannot be proved.
            return None
        return rows,matches

    def recover(self, owner, record):
        from . import instance_launcher as il
        tracker = self.tracker
        def finish(phase,state,message=None,delay=0.0):
            with self.lock:
                if self.records.get(owner) is record and record["phase"]=="working":
                    record.update(phase=phase,due=time.monotonic()+delay)
                    if self.run==getattr(tracker,"_journal_run_id",None) and getattr(tracker,"detection_running",False):
                        self.report(owner,state,message)
        def ready():
            return self.snapshot(owner, record) is not None
        def prepare():
            if not mi._JUMP_LOCK.acquire(blocking=False):
                return False
            try:
                view = self.snapshot(owner, record)
                if view is None:
                    return False
                _, matches = view
                self.report(owner,"Reconnecting","replacing only the verified disconnected Player.")
                if matches and not mi.close_verified_secondary(record["window"],ready):
                    return False
                # Close must have completed before accepting any new PID/log or
                # dispatching the saved-account launcher. Keep the retired binding.
                record["retired"].add(process_binding(record["window"]))
                record["cutoff"] = time.time()
                record["closed"] = True
                record["replacement"] = None
                return ready()
            finally:
                mi._JUMP_LOCK.release()
        try:
            if not ready():
                finish("grace","Waiting for reconnect",delay=RETRY_SECONDS);return
            accounts = [a for a in il._public_accounts() if str(a.get("userid") or "")==owner]
            if len(accounts)!=1 or not accounts[0].get("username"):
                finish("grace","Needs linked account","no unique saved launcher account; original client left alone.",MAX_RETRY_SECONDS);return
            account = accounts[0]
            if not account.get("own_server") and not il._parse_private_server_link(tracker.config.get("private_server_link","")):
                finish("grace","Needs server link","configure a private server link or Own Server first.",MAX_RETRY_SECONDS);return
            if not tracker._network_ready_for_reconnect():
                finish("grace","Waiting for network",delay=RETRY_SECONDS);return
            view = self.snapshot(owner, record)
            if view is None:
                finish("grace","Waiting for reconnect",delay=RETRY_SECONDS);return
            result = il.launch_configured_account(tracker, account["username"],expected_user_id=owner,ready=ready,prepare=prepare)
            if result.get("success"):
                record["attempts"] += 1
                finish("entry","Waiting for Roblox","launcher accepted the account; waiting for Equipped.",ENTRY_SECONDS)
            elif result.get("locked") or result.get("cancelled"):
                finish("grace","Waiting for reconnect",delay=RETRY_SECONDS)
            else:
                record["attempts"] += 1
                finish("grace","Waiting for reconnect","saved-account launch could not be completed; retrying safely.",self.retry_delay(record))
        except Exception:
            record["attempts"] += 1
            finish("grace","Waiting for reconnect","could not confirm the launch safely; retry deferred.",self.retry_delay(record))


def monitor(tracker, selected, rows):
    controller = getattr(tracker,"_secondary_recovery",None)
    if controller is None or controller.run!=getattr(tracker,"_journal_run_id",None):
        controller = tracker._secondary_recovery = Recovery(tracker)
    controller.step(selected,rows)


def request_profile_rejoin(tracker, window, *, reason):
    controller = getattr(tracker, "_secondary_recovery", None)
    if controller is None or controller.run != getattr(tracker, "_journal_run_id", None):
        return False
    return controller.request(window, reason)
