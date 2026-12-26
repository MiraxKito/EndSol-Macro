"""Rotate tasks between already open, verified game windows. No account login or launching."""
from __future__ import annotations

from collections import Counter
import os
import re
import threading
import time
from types import SimpleNamespace
from . import profile_tasks
from .npc_dialogue import skip_npc_dialogue

MAX_SLOTS = 3
TASKS = ("fishing", "craft")
ALERT_KEYS=("multi_instance_alert_rare_biomes_only","multi_instance_aura_min_rarity","enable_aura_detection")
ALERT_DEFAULTS={"multi_instance_alert_rare_biomes_only":True,"multi_instance_aura_min_rarity":99_000_001,"enable_aura_detection":True}

def alert_settings(base, profile):
    base = base or {}
    profile = profile or {}
    result = dict(base)
    # Recipient IDs and delivery URLs are shared; each account owns its filters.
    for key in ("biome_notifier", "force_ping_auras", "no_ping_auras", "no_report_auras",
                "aura_webhook_minimum_rarity", "ping_minimum", "aura_detection_screenshot"):
        if key in profile:
            result[key] = profile[key]
    overrides = profile.get("profile_alert_overrides") if "profile_alert_overrides" in profile else profile
    overrides = overrides if isinstance(overrides, dict) else {}
    keys = ("open_profiles_rare_biomes_only", "open_profiles_aura_min_rarity", "open_profiles_aura_alerts")
    for key, source in zip(ALERT_KEYS, keys):
        result[key] = overrides.get(key, base.get(source, ALERT_DEFAULTS[key]))
    return result

_LOCK = threading.RLock()
_SESSION = {}
_STATUS = {}
_SCANS = {}


def enabled(cfg):
    return isinstance(cfg, dict) and cfg.get("multi_instance_mode") == "open_profiles"


def uid(v):
    return v if isinstance(v, str) and re.fullmatch(r"[1-9][0-9]{0,19}", v) else ""


def slots(main, preferred, launched, previous=()):
    """Fill unused slots only. A temporarily missing owner never loses their place."""
    if not uid(main):
        return ()
    live = tuple(dict.fromkeys(i for i in launched if uid(i)))
    priority = previous if previous else (i for i in (preferred or ()) if i in live)
    values = (main, *priority, *live)
    return tuple(dict.fromkeys(i for i in values if uid(i)))[:MAX_SLOTS]


def unique_windows(windows):
    valid = [dict(w,source=os.path.normcase(w["source"])) for w in windows
             if w.get("identity") and uid(w["identity"][0]) and w.get("source")
             and w.get("pid") and w.get("hwnd") and w.get("birth")]
    counts = [Counter(w[k] if k != "identity" else w[k][0] for w in valid)
              for k in ("identity", "hwnd", "pid", "source")]
    return sorted((w for w in valid if all(c[v] == 1 for c, v in zip(counts, (
        w["identity"][0], w["hwnd"], w["pid"], os.path.normcase(w["source"]))))),
        key=lambda w: (w["birth"], w["pid"]))


def open_windows():
    from . import multi_instance as mi
    windows = mi._windows()
    sources = mi._main_sources([w["pid"] for w in windows])
    records = []
    for w in windows:
        path = sources.get(w["pid"])
        if path:
            path = os.path.normcase(os.path.abspath(path))
            records.append({**w, "source": path, "identity": mi._log_identity(path),
                            "birth": mi._live_window_birth(w["pid"], w["hwnd"])})
    return unique_windows(records)


def _track_returns(chosen,windows):
    # A missing window stays reserved; never adopt a new account after a disconnect.
    current={w["identity"][0]:tuple(w[k] for k in ("hwnd","pid","birth","source")) for w in windows}
    for owner in chosen[1:]:
        data=_STATUS.setdefault(owner,{})
        signature=current.get(owner)
        if signature is None:
            if "last_client" in data:data["missing_client"]=True
        else:
            if "last_client" in data and (data.get("missing_client") or data["last_client"]!=signature):
                data["camera_after_return"]=True
            data.update(last_client=signature,missing_client=False)


def roster(tracker, windows):
    marker = getattr(tracker, "_journal_run_id", None)
    if not marker or not tracker.detection_running:
        return ()
    name = str(tracker.config.get("roblox_username") or "").casefold()
    with _LOCK:
        if _SESSION.get("run") != marker:
            _SESSION.clear()
            _STATUS.clear()
            _SCANS.clear()
            _SESSION["run"] = marker
        if _SESSION.get("name", name) != name or not name:
            return ()
        if not _SESSION.get("main"):
            matches = [w for w in windows if str(w["identity"][1]).casefold() == name]
            if not matches and getattr(tracker, "config", {}).get("multiple_instances_enabled"):
                from . import multi_instance as mi
                expected, _ = mi.get_configured_identity(tracker)
                if uid(expected):
                    matches=[w for w in windows if w["identity"][0]==expected and w["pid"]==mi.get_main_pid()]
            if len(matches) != 1:
                return ()
            _SESSION.update(name=name, main=matches[0]["identity"][0])
        main = _SESSION["main"]
        pref = tracker.config.get("open_profile_priority")
        chosen = slots(main, pref if isinstance(pref, list) else [], (w["identity"][0] for w in windows),
                       _SESSION.get("slots", ()))
        _SESSION["slots"] = chosen
        names=_SESSION.setdefault("names",{})
        names.update({w["identity"][0]:w["identity"][1] for w in windows if w["identity"][0] in chosen})
        _track_returns(chosen,windows)
        return chosen


def monitor_slots(tracker):
    """Snapshot the scheduler's roster; the log monitor never selects accounts."""
    if not tracker or not getattr(tracker, "detection_running", False):
        return ()
    marker = getattr(tracker, "_journal_run_id", None)
    name = str(tracker.config.get("roblox_username") or "").casefold()
    with _LOCK:
        if not marker or _SESSION.get("run") != marker or not name or _SESSION.get("name") != name:
            return ()
        return tuple(_SESSION.get("slots", ())[:MAX_SLOTS])


def update_status(account, **fields):
    with _LOCK:
        _STATUS.setdefault(account, {}).update(fields)


def profile_store():
    from .config import APPDATA_BASE
    from .account_profiles import AccountProfiles
    return AccountProfiles(APPDATA_BASE)


def totals(account, task=None, base=None):
    """Only confirmed catches/completed craft sequences. No shared main counters."""
    import json
    from pathlib import Path
    from .config import APPDATA_BASE
    if not uid(account) or task not in (None,*TASKS):
        raise ValueError("Invalid account or task.")
    folder=Path(base or APPDATA_BASE)/"account_profiles"
    path=folder/("counts-"+account+".json")
    with _LOCK:
        data={t:0 for t in TASKS}
        if folder.is_symlink() or path.is_symlink():
            raise ValueError("Invalid profile folder.")
        if path.exists():
            if path.stat().st_size>256: raise ValueError("Invalid profile counters.")
            raw=json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw,dict) or any(type(raw.get(t)) is not int or raw[t]<0 for t in TASKS):
                raise ValueError("Invalid profile counters.")
            data={t:raw[t] for t in TASKS}
        if task:
            import tempfile
            folder.mkdir(parents=True,exist_ok=True)
            data[task]+=1
            tmp=None
            try:
                with tempfile.NamedTemporaryFile(mode="w",dir=folder,prefix=".counts-",delete=False,encoding="utf-8") as f:
                    tmp=Path(f.name)
                    json.dump(data,f)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp,path)
            finally:
                if tmp: tmp.unlink(missing_ok=True)
        return data


def _running(tracker):
    return bool(tracker and (getattr(tracker, "detection_running", False)
                or getattr(tracker, "_spot_fishing_active", False)
                or getattr(tracker, "_panel_start_ticket", None)))


def _valid_name(name):
    return isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_]{1,20}", name) is not None


def _name(account, live_name="", record=None):
    if _valid_name(live_name):
        return live_name
    saved = (record or {}).get("username")
    return saved if _valid_name(saved) else "user" + account[-16:]


def _is_main(tracker, account, name, window=None):
    if not tracker:
        return False
    configured = str(tracker.config.get("roblox_username") or "").casefold()
    if configured and str(name).casefold() == configured:
        return True
    with _LOCK:
        if _SESSION.get("run") == getattr(tracker, "_journal_run_id", None) and _SESSION.get("main") == account:
            return True
    if window:
        from . import multi_instance as mi
        return bool(window.get("pid") and window["pid"] == mi.get_main_pid())
    return False


def settings(window, base=None):
    from .account_profiles import SCHEMA, runtime_profile_settings
    account, live_name = window["identity"]
    store = profile_store()
    record = store.record(account)
    name = _name(account, live_name, record)
    if base is not None:
        return runtime_profile_settings(store.ensure(name, account, base))
    if not record:
        return {}
    return runtime_profile_settings(record["settings"]) if record["schema"] == SCHEMA else record["settings"]


def _profile_target(tracker, account, *, for_edit=False):
    if not tracker or not uid(account):
        raise ValueError("Choose a verified or saved Roblox account.")
    if for_edit and _running(tracker):
        raise ValueError("Stop the macro before editing saved profiles.")
    store = profile_store()
    record = store.record(account)
    matches = [w for w in open_windows() if w["identity"][0] == account]
    if len(matches) > 1:
        raise ValueError("The account window is ambiguous.")
    live = matches[0] if matches else None
    if live is None and record is None:
        raise ValueError("Choose a verified or saved Roblox account.")
    name = _name(account, live["identity"][1] if live else "", record)
    if _is_main(tracker, account, name, live):
        raise ValueError("Edit the main account in the normal settings.")
    return store, live, name, record


def _profile_response(account, name, window, config):
    from .account_profiles import editable_keys
    return {"success": True, "config": config, "editable_keys": editable_keys(),
            "username": name, "user_id": account, "missing": window is None, "saved": True}


def profile_config(tracker, account):
    store, window, name, _ = _profile_target(tracker, account)
    config = store.ensure(name, account, tracker.config)
    return _profile_response(account, name, window, config)


def _validate_profile_points(changes, reference):
    from .account_profiles import _POINT, _RECT
    from .coordinates import valid_client_point, valid_client_region
    for key, point in changes.items():
        if key not in _POINT | _RECT or key == "_calibration_reference_rect":
            continue
        if not reference:
            raise ValueError("Apply a calibration preset or reference area first.")
        check = valid_client_point if key in _POINT else valid_client_region
        if any(point) and not check(point, reference):
            raise ValueError("A calibration point is outside the saved reference area.")


def save_profile_config(tracker, account, changes):
    from .account_profiles import ordinary_keys, editable_keys, profile_settings
    store, window, name, _ = _profile_target(tracker, account, for_edit=True)
    if not isinstance(changes, dict) or not changes or not set(changes) <= set(editable_keys()):
        raise ValueError("Unsupported profile setting.")
    clean = profile_settings(changes)
    if set(clean) != set(changes):
        raise ValueError("Invalid profile setting.")
    current = store.ensure(name, account, tracker.config)
    _validate_profile_points(clean, current.get("_calibration_reference_rect"))
    config = store.patch(name, account, tracker.config, clean)
    return _profile_response(account, name, window, config)


def delete_profile(tracker, account):
    store, window, _, record = _profile_target(tracker, account, for_edit=True)
    if window is not None:
        raise ValueError("Close this account's Roblox window before deleting its saved profile.")
    if not record:
        raise ValueError("No saved profile for this account.")
    store.delete(account)


def view(tracker):
    from .account_profiles import complete_profile_record, runtime_profile_settings
    result = []
    active = _running(tracker)
    store = profile_store()
    saved = {record["user_id"]: record for record in store.catalog()}
    windows = list(open_windows())
    chosen = monitor_slots(tracker) if active else ()
    with _LOCK:
        names = dict(_SESSION.get("names", {})) if active else {}
    live = {w["identity"][0] for w in windows}
    # Saved accounts are listed even when not selected and not currently launched.
    for account in dict.fromkeys((*chosen, *saved)):
        if account not in live:
            windows.append({"identity": (account, (saved.get(account) or {}).get("username") or names.get(account, "")),
                            "missing": True})

    base = getattr(tracker, "config", {}) if tracker else {}
    for window in windows:
        account, live_name = window["identity"]
        if not uid(account):
            continue
        record = saved.get(account)
        name = _name(account, live_name, record)
        missing = bool(window.get("missing"))
        main = _is_main(tracker, account, name, None if missing else window)
        error = (record or {}).get("error")
        data = {}
        try:
            if main:
                from .account_profiles import profile_settings
                data = profile_settings(base)
            elif complete_profile_record(record) and name == record["username"]:
                data = runtime_profile_settings(record["settings"])
            elif not error and tracker and (not missing or record):
                data = runtime_profile_settings(store.ensure(name, account, base))
                saved[account] = {"username": name, "user_id": account}
            elif record and not error:
                data = runtime_profile_settings(record["settings"])
        except (ValueError, OSError):
            error = "The saved profile could not be read."
        with _LOCK:
            status = {k: v for k, v in _STATUS.get(account, {}).items()
                      if k in ("state", "fishing_count", "craft_count")} if account in chosen else {}
            recovery = _STATUS.get(account, {}).get("recovery_state") if account in chosen else None
        if recovery:
            status["state"] = recovery
        elif missing:
            status["state"] = "Waiting for Roblox" if account in chosen else "Offline"
        if error:
            status["state"] = error
        try:
            counters = totals(account)
        except (ValueError, OSError):
            counters = {t: 0 for t in TASKS}
        result.append(dict(user_id=account, username=name, totals=counters, selected=account in chosen,
                           missing=missing, saved=account in saved, is_main=main,
                           recovering=bool(recovery or (missing and account in chosen)), error=error or "",
                           fishing=data.get("fishing_mode") is True, craft=data.get("enable_jake_craft") is True,
                           extra={k: data.get(v) is True for k, v in profile_tasks.TOGGLES.items()},
                           cadence=profile_tasks.controls(data), options=profile_tasks.options(data),
                           alert_overrides=dict(data.get("profile_alert_overrides") or {}),
                           alert_effective={k: alert_settings(base, data)[k] for k in ALERT_KEYS},
                           route=data.get("profile_walk_to_task") is True,
                           calibrated=bool(data.get("_calibration_reference_rect")), status=status))
    return result


def apply_preset(tracker, account, payload):
    """Store literal screen points and their recording area, never refit them."""
    from .account_profiles import profile_settings, _POINT, _RECT
    from .coordinates import get_client_rect_screen
    store, window, name, _ = _profile_target(tracker, account, for_edit=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("calibrations"), dict):
        raise ValueError("Invalid calibration preset.")
    rect = payload.get("client_rect")
    if (not isinstance(rect, (list, tuple)) or len(rect) != 4 or
            not all(type(n) is int and abs(n) <= 100_000 for n in rect) or min(rect[2:]) <= 0):
        raise ValueError("Invalid calibration reference area.")
    rect = list(rect)
    if window and list(get_client_rect_screen(window["hwnd"]) or ()) != rect:
        raise ValueError("The saved calibration and this client must have the same size and screen position.")
    coords = profile_settings(payload["calibrations"])
    allowed = (_POINT | _RECT) - {"_calibration_reference_rect"}
    if set(coords) != set(payload["calibrations"]) or not set(coords) <= allowed:
        raise ValueError("Invalid calibration preset.")
    _validate_profile_points(coords, rect)
    old = store.ensure(name, account, tracker.config)
    if old.get("_calibration_reference_rect") != rect:
        # A partial preset in a different area cannot keep coordinates for the old area.
        coords = {**{k: [0] * (4 if k in _RECT else 2) for k in allowed if k in old}, **coords}
    metadata = {k: payload[source] for k, source in (
        ("calibration_preset_resolution", "resolution"), ("calibration_preset_scale", "scale"),
        ("calibration_preset_mode", "mode")) if source in payload}
    if set(profile_settings(metadata)) != set(metadata):
        raise ValueError("Invalid calibration preset details.")
    store.patch(name, account, tracker.config, {**coords, **metadata, "_calibration_reference_rect": rect})


def edit(tracker, account, task, value):
    """Compatibility for the old compact profile controls."""
    from .account_profiles import (_FLAG_MAP, _ITEM_FLAGS, _BIOME_FLAGS, WATCH_KEYS, _POINT, _RECT,
                                   full_profile_settings, profile_settings)
    store, window, name, _ = _profile_target(tracker, account, for_edit=True)
    old = store.ensure(name, account, tracker.config)
    if task in ALERT_KEYS:
        alerts = dict(old.get("profile_alert_overrides", {}))
        if value is None:
            alerts.pop(task, None)
        elif task == "multi_instance_aura_min_rarity":
            if type(value) is not int or not 0 <= value <= 9_007_199_254_740_991:
                raise ValueError("Invalid minimum aura rarity.")
            alerts[task] = value
        elif type(value) is bool:
            alerts[task] = value
        else:
            raise ValueError("Invalid alert option.")
        changes = {"profile_alert_overrides": alerts}
    elif task in profile_tasks.LIMITS:
        low, high, _ = profile_tasks.LIMITS[task]
        if type(value) is not int or not low <= value <= high:
            raise ValueError("Invalid profile interval or count.")
        if task == "profile_merchant_minutes":
            changes = {"mt_duration": value}
        elif task == "profile_item_minutes":
            changes = {k: value for k in ("br_duration", "sc_duration", "portable_crack_interval")}
        else:
            changes = {task: value}
    elif task in profile_tasks.OPTIONS:
        if not profile_tasks.option_valid(task, value):
            raise ValueError("Invalid profile setting.")
        changes = {task: value}
    elif task in ("copy", "copy_settings") and type(value) is bool:
        config = full_profile_settings(tracker.config)
        for k in (*WATCH_KEYS, "profile_alert_overrides"):
            config.pop(k, None)
        if task == "copy_settings":
            config = {k: v for k, v in config.items() if k not in _POINT | _RECT}
        else:
            from .coordinates import get_client_rect_screen
            ref = config.get("_calibration_reference_rect")
            if not ref or window and list(get_client_rect_screen(window["hwnd"]) or ()) != list(ref):
                raise ValueError("The saved calibration and this client must have the same size and screen position.")
        changes = config
    elif task in (*TASKS, *profile_tasks.TOGGLES, "route") and type(value) is bool:
        if task == "items":
            changes = {} if value and any(old.get(k) for k in _ITEM_FLAGS) else (
                {"biome_randomizer": True, "strange_controller": True} if value else {k: False for k in _ITEM_FLAGS})
        elif task == "biomes":
            changes = {"reset_on_rare": value} if value else {
                **{k: False for k in _BIOME_FLAGS},
                "auto_pop_biomes": {k: {**v, "enabled": False} for k, v in old.get("auto_pop_biomes", {}).items()}}
        else:
            aliases = {k: _FLAG_MAP.get(v, v) for k, v in profile_tasks.TOGGLES.items()}
            aliases.update(fishing="fishing_mode", craft="enable_jake_craft", route="profile_walk_to_task",
                           merchant="merchant_teleporter", merchant_chat="merchant_ocr")
            changes = {aliases[task]: value}
            if task == "merchant" and not value:
                changes["fishing_use_merchant_every_x_fish"] = False
            if task == "merchant_chat" and not value:
                changes["fishing_use_merchant_ocr_every_x_fish"] = False
    else:
        raise ValueError("Invalid profile setting.")
    if changes:
        store.patch(name, account, tracker.config, changes)


def queue_round(tracker, windows, chosen, *, pinned_missing=False):
    """Use the main action queue, so the main worker yields only at its existing checkpoints."""
    from . import multi_instance as mi
    scheduler = getattr(tracker, "_action_scheduler", None)
    if not chosen or not scheduler or (mi.get_main_pid() is None and not pinned_missing):
        return
    run = tracker._journal_run_id
    def cancelled():
        return (mi._STOP.is_set() or not tracker.detection_running or run != tracker._journal_run_id
                or not enabled(tracker.config) or not mi.is_enabled()
                or (bool(getattr(tracker,"_waiting_for_pinned_main",False)) != pinned_missing)
                or (pinned_missing and mi.get_main_pid() is not None)
                or (getattr(tracker,"reconnecting_state",False) and not pinned_missing)
                 or any(getattr(tracker,k,False) for k in ("_reconnect_in_progress","_join_pending",
                 "_offline_watch_active","_remote_rejoin_requested","_scheduled_rejoin_requested","_fishing_rejoin_requested","_app_restart_requested")))
    def yield_pending():
        fn = getattr(tracker, "_biome_action_pending", None)
        return bool(callable(fn) and fn())
    if pinned_missing:
        from .profile_urgent import coordinator
        urgent = coordinator(tracker)
        if urgent and urgent.pending():
            lock = getattr(scheduler, "_action_lock", None)
            if lock and lock.acquire(blocking=False):
                try:
                    job = urgent.next_job()
                    if job and not cancelled():
                        job()
                finally:
                    lock.release()
            return
    for w in windows:
        if yield_pending():
            return
        account = w["identity"][0]
        if account == chosen[0]:
            continue
        def visit(w=w, account=account):
            if cancelled() or yield_pending() or mi.get_main_pid() == w["pid"]:
                return
            current = open_windows()
            if not any(all(v[k] == w[k] for k in ("identity","hwnd","pid","birth","source")) for v in current):
                return
            if callable(getattr(tracker,"_idle_anti_afk_waits_for_user",None)) and tracker._idle_anti_afk_waits_for_user(w["hwnd"]):
                return
            with mi.jump_lock():
                if account in chosen:
                    controller=getattr(tracker,"_secondary_recovery",None)
                    if controller and controller.run==run and controller.blocks(account):
                        return
                    try:
                        started_at=time.monotonic()
                        if run_turn(tracker,w,cancelled):
                            update_status(account, activity_at=time.monotonic())
                            return
                        with _LOCK:
                            status=_STATUS.get(account,{})
                            if status.get("protected_ui") or status.get("attempted_at",0)>=started_at:return
                    except (ValueError,OSError,RuntimeError,TypeError,KeyError):
                        update_status(account,state="Check profile settings")
                        return
                with _LOCK:
                    last = _STATUS.get(account,{}).get("activity_at",float("-inf"))
                interval=mi._cooldown_seconds()
                own=None
                if account in chosen:
                    try:
                        own=settings(w,tracker.config)
                        if own.get("_full_profile_runtime"):
                            interval=max(60.,min(1200.,float(own.get("anti_afk_interval",5))*60))
                    except (OSError,ValueError,TypeError):
                        own=None
                if not yield_pending() and time.monotonic()-last >= interval and keep_awake(tracker,w,cancelled,profile_config=own):
                    update_status(account,activity_at=time.monotonic())
        # Wait for this particular work item to exit before queueing another.
        finished, abandoned, started = threading.Event(), threading.Event(), threading.Event()
        def execute(fn=visit, done=finished, abort=abandoned, begun=started):
            begun.set()
            try:
                if not abort.is_set():
                    fn()
            finally:
                done.set()
        if pinned_missing:
            # No main worker may issue input in this state. Use its same lock;
            # as soon as the pinned account returns cancel before the next gesture.
            lock=getattr(scheduler,"_action_lock",None)
            if not lock or not lock.acquire(blocking=False): return
            try:
                execute()
            finally:
                lock.release()
            continue
        if not scheduler.enqueue_action(execute,name="secondary_antiafk",priority=7):
            return
        limit = time.monotonic()+240
        while not finished.wait(.25):
            if cancelled() or time.monotonic() >= limit or (yield_pending() and not started.is_set()):
                abandoned.set()
                return


def _foreground_return_binding(original, main, target):
    if original==target or (main and original==main):return True,None
    if main:return False,None
    # When the pinned main is missing, another already-verified Player may be
    # the current foreground. Never steal the person's browser or desktop.
    current=next((w for w in open_windows() if w["hwnd"]==original),None)
    return bool(current),current

def _restore_original_player(original,main,target,binding):
    import win32gui
    from . import multi_instance as mi
    if original==target or win32gui.GetForegroundWindow()!=target:return
    if binding:
        if mi.get_main_hwnd() or not any(all(w[k]==binding[k] for k in ("hwnd","pid","birth","identity","source"))
                                         for w in open_windows()):return
    elif original!=main or mi.get_main_hwnd()!=main:return
    try:win32gui.SetForegroundWindow(original)
    except Exception:pass

def keep_awake(tracker, window, cancelled, *, profile_config=None):
    import win32gui
    from . import multi_instance as mi
    from .coordinates import get_client_rect_screen
    from .fishing import autoit, fishing_cycle_pending
    if profile_config and profile_config.get("_full_profile_runtime"):
        registry = getattr(tracker, "_profile_fishing_runs", None)
        if registry and registry[0] == getattr(tracker, "_journal_run_id", None):
            state = registry[1].get(window["identity"][0], {})
            if fishing_cycle_pending(state):
                return False
    main, target = mi.get_main_hwnd(), window["hwnd"]
    previous = win32gui.GetForegroundWindow()
    allowed,binding=_foreground_return_binding(previous,main,target)
    if not allowed or cancelled():
        return False
    try:
        if previous != target:
            win32gui.SetForegroundWindow(target)
        rect = get_client_rect_screen(target)
        if not rect:
            return False
        guard = Lease(tracker,window,{"_calibration_reference_rect":list(rect)},cancelled,seconds=3)
        if not guard.ready():
            return False
        autoit.send("{SPACE}")
        jumped=guard.ready()
        if jumped and profile_config and profile_config.get("_full_profile_runtime"):
            from .profile_screenshots import due, run_due
            progress=profile_tasks.checkpoint(window["identity"][0])
            if due(profile_config,progress,time.time()) and list(rect)==profile_config.get("_calibration_reference_rect"):
                # The Anti-AFK turn already focused this selected account.
                # Screenshots must never cause a separate focus change.
                capture_lease=Lease(tracker,window,profile_config,cancelled,seconds=75)
                if capture_lease.ready():
                    run_due(capture_lease)
        return jumped
    finally:
        _restore_original_player(previous,main,target,binding)


class Lease:
    """Visible-foreground input only; a focus loss revokes the whole turn."""
    def __init__(self, tracker, window, cfg, cancel, seconds=100):
        from .coordinates import get_client_rect_screen
        self.t, self.w, self.cfg, self.cancel = tracker, window, dict(cfg), cancel
        self.rect = get_client_rect_screen(window["hwnd"])
        self.expires = time.monotonic() + seconds
        # Session parsing can read a large initial log; keep its offset only for this exact client.
        key=tuple(window.get(k) for k in ("identity","pid","hwnd","birth","source"))
        with _LOCK:
            if key not in _SCANS and len(_SCANS)>=12:_SCANS.pop(next(iter(_SCANS)))
            self.scan=_SCANS.setdefault(key,SimpleNamespace())
        self.revoked, self.done = False, False


    def owns_window(self):
        if self.revoked or self.done:
            return False
        try:
            from . import multi_instance as mi
            from .mixin_detection import DetectionMixin
            import win32gui
            w = self.w
            good = (not self.cancel() and time.monotonic() < self.expires
                    and win32gui.GetForegroundWindow() == w["hwnd"]
                    and mi._live_window_birth(w["pid"], w["hwnd"]) == w["birth"]
                    and os.path.isfile(w["source"]) and mi._log_identity(w["source"]) == w["identity"]
                    and DetectionMixin._scan_client_session_state(self.scan, w["source"]) == "in_game")
            if good:
                return True
        except (OSError, ValueError, RuntimeError, TypeError):
            pass
        self.revoked = True
        return False

    def ready(self):
        from .coordinates import get_client_rect_screen
        if not self.owns_window():
            return False
        try:
            if (self.rect and get_client_rect_screen(self.w["hwnd"]) == self.rect
                    and list(self.rect) == self.cfg.get("_calibration_reference_rect")):
                return True
        except (OSError, ValueError, RuntimeError, TypeError):
            pass
        self.revoked = True
        return False

    def wait(self, seconds, *_):
        end = time.monotonic() + seconds
        while self.ready():
            left = end - time.monotonic()
            if left <= 0:
                return True
            time.sleep(min(0.06, left))
        return False

    def click(self, point, *, before_click=None):
        from .coordinates import valid_client_point
        from .fishing import autoit, win32gui
        if not self.ready() or not valid_client_point(point, self.rect):
            return False
        p = tuple(point)
        if win32gui.WindowFromPoint(p) != self.w["hwnd"]:
            return False
        if win32gui.GetCursorPos() != p:
            autoit.mouse_move(*p, speed=3)
        if (not self.ready() or (before_click and not before_click()) or not self.ready() or win32gui.GetCursorPos() != p
                or win32gui.WindowFromPoint(p) != self.w["hwnd"]):
            return False
        autoit.mouse_click("left", speed=3)
        return True

    def status(self, value):
        update_status(self.w["identity"][0], state=value)

    def validate(self, cfg):
        from .spot_fishing import CALIBRATIONS
        from .coordinates import valid_client_point, valid_client_region
        for key in CALIBRATIONS:
            validate = valid_client_region if key == "fishing_bar_region" else valid_client_point
            if not validate(self.cfg.get(key), self.rect) or tuple(self.cfg[key]) != tuple(cfg[key]):
                self.revoked = True
                return key
        if cfg["fishing_click_position"] == cfg["fishing_close_button_pos"]:
            self.revoked = True
            return "separate Fish and close points"
        return ""


def route(lease, feature):
    """Reuse the normal respawn and route timing. Refuse unbounded or mouse-driven recordings."""
    from .custom_path_manager import load_path_for_feature_meta, resolve_walk_multiplier
    from .fishing import _run_respawn_sequence, _run_recorded_events
    from .coordinates import valid_client_point
    if feature not in ("fishing","jake_workshop") or not lease.ready():
        return False
    events, meta = load_path_for_feature_meta(feature)
    if not events or len(events)>3000:
        return False
    last=0.
    held=set()
    for ev in events:
        try:
            kind, key, moment=ev["type"],ev["key"],float(ev["t"])
        except (KeyError,ValueError,TypeError):
            return False
        if key not in {"w","a","s","d","space","e"} or kind not in {"key_up","key_down"} or not last<=moment<=90:
            return False
        (held.add if kind=="key_down" else held.discard)(key)
        last=moment
    if held:
        return False
    points=[lease.cfg.get(k) for k in ("collections_button","exit_collections_button")]
    if not all(valid_client_point(p,lease.rect) for p in points):
        return False
    delay = resolve_walk_multiplier(meta or {},bool(lease.cfg.get("non_vip_movement_path")))
    if delay is None: delay=1.22 if lease.cfg.get("non_vip_movement_path") else 1.
    if not _run_respawn_sequence(sleep_interruptible=lease.wait,should_continue=lease.ready,can_run=lease.ready):
        return False
    for p, seconds in zip(points,(1.,.7)):
        if not lease.click(p) or not lease.wait(seconds):
            return False
    if feature=="fishing" and lease.cfg.get("fishing_equip_aura_before_movement"):
        from .profile_games import movement_aura
        if not movement_aura(profile_tasks.Actions(lease)):return False
    return _run_recorded_events(events=events,sleep_interruptible=lease.wait,should_continue=lease.ready,
                                can_run=lease.ready,speed_multiplier=delay) and lease.ready()


def _fish(lease):
    if lease.cfg.get("_full_profile_runtime") and not lease.cfg.get("fishing_on_spot"):
        from .profile_runtime import FullFishingTurn
        return FullFishingTurn(lease).run()
    from .calibration_detection import fish_probe_region
    from .coordinates import screenshot_region, valid_client_region
    from .fish_label import read_fish
    from .fishing import run_fishing_loop, load_fishing_config
    def caption(point):
        region = fish_probe_region(point, lease.cfg)
        if not lease.ready():return "interrupted"
        if not valid_client_region(region,lease.rect):return "blocked"
        try:
            crop=screenshot_region(region)
            if crop.size!=tuple(region[2:]):return "blocked"
            seen=read_fish(crop,region,lease.t.extract_text_winocr)
        except (ValueError,OSError):
            return "blocked"
        return seen if lease.ready() else "interrupted"
    def caught():
        lease.done = True
    cfg = {**lease.cfg, "fishing_mode": True, "multiple_instances_enabled": False}
    if lease.validate(load_fishing_config(cfg)):
        return False
    if cfg.get("profile_walk_to_task") and not cfg.get("fishing_on_spot"):
        from .fishing import _wait_for_cast_state
        point = tuple(cfg["fishing_click_position"])
        if _wait_for_cast_state(point,caption,lease.ready,lease.wait) == "missing":
            if not (lease.click(cfg["fishing_close_button_pos"]) and lease.wait(1)):
                return False
            if _wait_for_cast_state(point,caption,lease.ready,lease.wait) == "missing" and not route(lease,"fishing"):
                return False
    run_fishing_loop(spot=lease, config_provider=lambda: cfg, session_running_cb=lease.ready,
                     cast_button_visible_cb=caption, on_spot_catch_cb=caught, print_start_stop=False)
    return lease.done


def _craft(lease):
    from .profile_games import _prelude,_walk
    from .custom_path_manager import load_path_for_feature_meta,resolve_walk_multiplier
    from .fishing import _run_respawn_sequence
    from .coordinates import valid_client_point
    from .jake_craft import _calibration_keys,JAKE_RECIPES
    cfg=lease.cfg;mode=cfg.get("jake_craft_mode","scheduled")
    category,recipe=cfg.get("jake_craft_category"),cfg.get("jake_craft_recipe")
    if mode not in ("scheduled","full") or recipe not in JAKE_RECIPES.get(category,()):return False
    if mode=="full":return not cfg.get("fishing_mode") and _craft_here(lease,mode)
    if not all(valid_client_point(cfg.get(k),lease.rect) for k in _calibration_keys(mode,category)):return False
    ev,meta=load_path_for_feature_meta("jake_workshop")
    if not ev or not lease.ready() or not _prelude(profile_tasks.Actions(lease)):return False
    nv=cfg.get("non_vip_movement_path") is True
    mult=resolve_walk_multiplier(meta or {},nv) or (1.22 if nv else 1.)
    try:
        if not _walk(lease,ev,mult*min(10,max(.01,float((meta or {}).get("speed_multiplier",1))))):return False
        return _craft_here(lease,mode)
    finally:
        if lease.ready():_run_respawn_sequence(sleep_interruptible=lease.wait,should_continue=lease.ready,can_run=lease.ready)


def _craft_here(lease,mode):
    from .calibration_detection import BUTTON_PROBES, button_probe_region, clip_probe_region
    from .coordinates import valid_client_point
    from .field_input import replace_field_text
    from .fishing import autoit
    from .jake_craft import _jake_open_matches, _calibration_keys, JAKE_RECIPES, JAKE_JAPANESE_TITLES, JAKE_WORKSHOP_OPEN_DELAY
    category, recipe = lease.cfg.get("jake_craft_category"), lease.cfg.get("jake_craft_recipe")
    if recipe not in JAKE_RECIPES.get(category, ()):
        return False
    if not all(valid_client_point(lease.cfg.get(k), lease.rect) for k in _calibration_keys(mode, category)):
        return False
    def click(k):
        return lease.click(lease.cfg[k])
    actor=profile_tasks.Actions(lease)
    def probe():
        for i in range(len(BUTTON_PROBES["jake_open_button"])):
            region = clip_probe_region(button_probe_region("jake_open_button",lease.cfg["jake_open_button"],i),lease.rect)
            if lease.ready() and min(region[2:]) > 0 and _jake_open_matches(actor.extract_text_winocr(region,preserve_lines=True)):
                return lease.ready()
        return False
    def send(key):
        if key == "{SHIFTUP}" or lease.ready():
            autoit.send(key)
    def open_dialogue():
        already_open = probe()
        if not already_open:
            if not lease.ready():
                return False
            send("e")
            if not lease.wait(.65):
                return False
        if not skip_npc_dialogue(
            lambda: click("jake_dialogue_box"), lease.wait, between=0.22, settle=0.9
        ):
            return False
        if already_open:
            return True
        for _ in range(3):
            if probe():return True
            if not lease.wait(.35):return False
        return False
    if not open_dialogue():
        if not (mode=="full" and lease.cfg.get("profile_walk_to_task") and route(lease,"jake_workshop")
                and lease.wait(.65) and open_dialogue()):return False
    if not click("jake_open_button"):return False
    profile_tasks.remember_panel(lease,lease.cfg["jake_workshop_close_button"])
    try:
        if not lease.wait(JAKE_WORKSHOP_OPEN_DELAY):return False
        if not (click(f"jake_{category}_tab") and lease.wait(.8) and click("jake_search_bar") and lease.wait(.45)):
            return False
        name = JAKE_JAPANESE_TITLES.get(recipe, "Ragnar" if recipe in ("Ragnaroker","Ragnaröker") else recipe)
        def type_field(value):
            if not lease.ready():
                return False
            from .base_support import send_game_text
            return send_game_text(value, ready=lease.ready, whole=True) is not False and lease.ready()
        if not replace_field_text(send,type_field,name,lease.ready) or not lease.wait(.5):
            return False
        send("{ENTER}")
        if not lease.wait(1):
            return False
        from .profile_games import _delay
        add=_delay(lease,"potion_add_wait",1.1,1.1,3600)
        sequence=[("jake_first_recipe",.8),("jake_open_recipe_button",.8),("jake_add_everything_button",add),("jake_add_cancel_button",add)]
        if mode=="full":sequence.append(("jake_craft_button",_delay(lease,"potion_craft_wait",1,1,3600)))
        for key,delay in sequence:
            if not click(key) or not lease.wait(delay):
                return False
        return True  # complete click sequence; not proof that ingredients were in stock
    finally:
        profile_tasks.finish_panel(lease)


def run_turn(tracker, window, cancel, *, urgent=None):
    from . import multi_instance as mi
    import win32gui
    account, name = window["identity"]
    if not urgent and (tracker.config.get("fishing_on_spot") or (not enabled(tracker.config) and tracker.config.get("enable_idle_mode"))):
        return False
    cfg = settings(window, tracker.config)
    if cfg.get("enable_idle_mode"):
        return False
    if not cfg.get("_calibration_reference_rect"):
        update_status(account, state="Needs profile calibration")
        return False
    with _LOCK:
        last = dict(_STATUS.get(account, {}))
    now = time.monotonic()
    try:
        craft_delay = max(60, min(86400, float(cfg.get("jake_craft_interval_min", 5))*60))
    except (ValueError,TypeError):
        craft_delay = 300
    if cfg.get("jake_craft_mode")=="full":craft_delay=4 if last.get("craft_success") else 45
    tasks = [s for s, toggle, delay in (("fishing","fishing_mode",0),("craft","enable_jake_craft",craft_delay))
             if cfg.get(toggle) is True and now >= last.get(s+"_at", -86400)+delay]
    if cfg.get("_full_profile_runtime") and cfg.get("fishing_on_spot"):
        tasks=["fishing"]
    elif cfg.get("jake_craft_mode")=="full" and cfg.get("fishing_mode"):tasks=[v for v in tasks if v!="craft"]
    fish=totals(account)["fishing"]
    progress=profile_tasks.checkpoint(account)
    if progress.get("memory_hold"):
        from .profile_games import memory_window_token
        if progress.get("memory_window") not in (0,None,memory_window_token(SimpleNamespace(w=window))):
            progress=profile_tasks.checkpoint(account,{"memory_hold":0,"memory_window":0,"memory_finished":0,"memory_turns":0})
            prior=vars(tracker).get("_profile_memory_resumes",{}).pop(account,None)
            if prior:prior["scratch"].cleanup()
    extra=[task for task in profile_tasks.due(cfg,progress,fish,time.time())
           if now-last.get(task+"_at",-86400)>=(4 if task=="stella" and last.get("stella_ok") else 45)]
    if "biome_selector" in extra:
        if "strange_controller" in extra:
            extra=[task for task in extra if task not in ("biome_randomizer","biome_selector")]
        elif "biome_randomizer" in extra:
            extra.remove("biome_selector")
    if cfg.get("profile_do_paths") and not cfg.get("profile_do_stella") and not (
            cfg.get("_full_profile_runtime") and cfg.get("fishing_mode")):
        from .profile_events import next_path
        if now-last.get("paths_at",-86400)>=3 and next_path(tracker,window,cfg):extra.append("paths")
    pending_biome=False
    if cfg.get("profile_do_biomes"):
        from .profile_events import pending
        pending_biome=pending(tracker,window,cfg,progress)
    update_status(account,protected_ui=bool(progress.get("memory_hold") or progress.get("stella_end")))
    if progress.get("memory_hold"):
        extra=["memory"] if now-last.get("memory_at",-86400)>=3 else [];tasks=[]
    elif cfg.get("profile_do_stella") and not cfg.get("fishing_mode") and (cfg.get("potion_occupancy","full")=="full" or progress.get("stella_end")):
        extra=[k for k in extra if k in ("stella","autoroll","checkin")];tasks=[]
    if pending_biome and not progress.get("memory_hold") and now-last.get("biomes_at",-86400)>=3:extra=["biomes"]
    from .profile_runtime import invalidate_position
    registry=vars(tracker).get("_profile_fishing_runs")
    fishing_progress=(registry[1].get(account,{}) if registry and registry[0]==getattr(tracker,"_journal_run_id",None) else {})
    from .fishing import fishing_cycle_pending
    same_window = fishing_progress.get("binding") == tuple(window.get(k) for k in ("identity", "hwnd", "pid", "birth", "source"))
    pending_fishing = bool(cfg.get("_full_profile_runtime") and cfg.get("fishing_mode")
                           and same_window and fishing_cycle_pending(fishing_progress))
    if pending_fishing:
        tasks=["fishing"];extra=[]
    if cfg.get("_full_profile_runtime") and cfg.get("fishing_on_spot"):
        extra=[]
    if urgent:
        from .profile_events import _plan, rare_biome
        from .profile_games import read_biome
        label, serial = urgent
        if (not cfg.get("_full_profile_runtime") or not cfg.get("profile_do_biomes")
                or not rare_biome(tracker,label) or not any(_plan(tracker,cfg,label))
                or read_biome(tracker,window["source"]) != label
                or progress.get("biome_serial",0) != serial or progress.get("biome_done")):
            return False
        tasks = ["fishing"] if pending_fishing else []
        extra = ["memory"] if progress.get("memory_hold") else [] if pending_fishing else ["biomes"]
    camera=not urgent and last.get("camera_after_return") is True and not pending_fishing
    from .profile_screenshots import due as screenshot_due, run_due as run_screenshots
    target = window["hwnd"]
    if not tasks and not extra and not camera:
        if win32gui.GetForegroundWindow()!=target or not screenshot_due(cfg,progress,time.time()):
            return False
        task="periodical"
    else:
        task=("return_camera" if camera else min(extra,key=lambda s:last.get(s+"_at",-86400)) if extra
              else min(tasks,key=lambda s:last.get(s+"_at",-86400)))
    original = win32gui.GetForegroundWindow()
    if task=="periodical" and original!=target:
        return False
    main = mi.get_main_hwnd()
    # Do not pull focus away from the person's browser or another application.
    allowed,binding=_foreground_return_binding(original,main,target)
    if not allowed or cancel():
        return False
    if original != target:
        try:
            win32gui.SetForegroundWindow(target)
        except Exception:
            return False
    lease_seconds=(270 if task=="memory" else 225 if task=="fishing" and cfg.get("_full_profile_runtime") and not cfg.get("fishing_on_spot")
                   else 210 if task in ("merchant","sales","board","eden_walk","obby","stella","paths","biomes") else 100)
    lease = Lease(tracker,window,cfg,cancel,seconds=lease_seconds)
    turn_status = None
    lease.yield_requested = lambda: bool(urgent or (callable(getattr(tracker,"_biome_action_pending",None)) and tracker._biome_action_pending()))
    lease.preemptible = not urgent and task not in ("fishing","sales","memory","craft","stella","biomes")
    try:
        if cfg.get("_full_profile_runtime") and list(lease.rect or ()) != cfg.get("_calibration_reference_rect"):
            if task=="periodical":
                turn_status="Needs profile calibration"
                return False
            from .profile_runtime import align_profile_window
            if not align_profile_window(lease):
                turn_status = "Needs profile calibration"
                return False
        if not lease.ready():
            return False
        if not profile_tasks.finish_panel(lease):return False
        if (lease.w["hwnd"] in getattr(tracker,"_unfinished_merchant_panels",{})
                or lease.w["hwnd"] in getattr(tracker,"_unfinished_inventory_panels",{})):
            from .mixin_actions import ActionsMixin
            actor=profile_tasks.Actions(lease)
            if not ActionsMixin._finish_pending_merchant(actor):return False
            if not ActionsMixin._finish_pending_inventory(actor):return False
        update_status(account,state=task,attempted_at=time.monotonic(),**{task+"_at":now})
        if task=="periodical":
            return run_screenshots(lease)
        if task=="return_camera":
            from .profile_world import after_return, after_return_graphics
            outcome=after_return(lease) if cfg.get("zoom_out_on_reconnect",tracker.config.get("zoom_out_on_reconnect",True)) is True else "disabled"
            tracker.append_log("[Profile "+account+"] On return: camera "+outcome+".")
            if outcome=="interrupted":
                return False
            update_status(account,camera_after_return=False)
            if cfg.get("min_graphics_on_reconnect") is True and lease.ready():
                graphics=after_return_graphics(lease)
                tracker.append_log("[Profile "+account+"] On return: graphics "+graphics+".")
            return True
        if task in ("merchant","sales","board","eden_walk","eden_contract","obby","memory","stella","paths","biomes","craft","portable_crack"):
            invalidate_position(tracker,account)
        ok = ((_fish if task == "fishing" else _craft)(lease) if task in TASKS
              else profile_tasks.run(lease,task,fish,progress))
        if task=="stella":update_status(account,stella_ok=bool(ok))
        if task=="craft":update_status(account,craft_success=bool(ok))
        if ok:
            # Full fishing records the confirmed catch before handing the
            # foreground back; Spot retains its original one-catch callback.
            if task=="craft" or (task=="fishing" and (not cfg.get("_full_profile_runtime") or cfg.get("fishing_on_spot"))):
                totals(account,task)
            update_status(account, **{task+"_count":last.get(task+"_count",0)+1})
            # A normal completed turn (including a confirmed full fishing
            # catch) is the screenshot window. Keep the same binding and do
            # not recast, respawn or move to another account for it.
            if lease.ready() and not lease.yield_requested():
                run_screenshots(lease)
        if urgent and task in ("fishing","memory"):
            from .profile_events import biome_action
            if (not lease.ready() or fishing_cycle_pending(fishing_progress)
                    or profile_tasks.checkpoint(account).get("memory_hold")):
                return False
            invalidate_position(tracker,account)
            return biome_action(lease)
        return ok
    finally:
        try:
            active_registry=vars(tracker).get("_profile_fishing_runs")
            active_fishing=(active_registry[1].get(account,{}) if active_registry
                            and active_registry[0]==getattr(tracker,"_journal_run_id",None) else {})
            if lease.yield_requested() and lease.ready() and not fishing_cycle_pending(active_fishing):
                profile_tasks.finish_panel(lease)
                if task=="stella":
                    from .profile_games import close_stella
                    close_stella(profile_tasks.Actions(lease))
                if (lease.w["hwnd"] in getattr(tracker,"_unfinished_merchant_panels",{})
                        or lease.w["hwnd"] in getattr(tracker,"_unfinished_inventory_panels",{})):
                    from .mixin_actions import ActionsMixin
                    actor=profile_tasks.Actions(lease)
                    ActionsMixin._finish_pending_merchant(actor)
                    ActionsMixin._finish_pending_inventory(actor)
        finally:
            _restore_original_player(original,main,target,binding)
            update_status(account,state=turn_status or ("Ready" if not lease.revoked else "Waiting"))
