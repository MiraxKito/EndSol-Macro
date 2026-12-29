"""Full fishing turns for a verified secondary account."""
from __future__ import annotations
import time

from . import profile_tasks


def _window_binding(lease):
    return tuple(lease.w.get(key) for key in ("identity", "hwnd", "pid", "birth", "source"))


def fishing_state(lease):
    """Counters belong to a macro run and UID; screen state belongs to one Player."""
    tracker = lease.t
    run = getattr(tracker, "_journal_run_id", None)
    registry = vars(tracker).get("_profile_fishing_runs")
    if registry is None or registry[0] != run:
        registry = (run, {})
        tracker._profile_fishing_runs = registry
    account = lease.w["identity"][0]
    state = registry[1].setdefault(account, {})
    binding = _window_binding(lease)
    if state.get("binding") != binding:
        state["binding"] = binding
        for key in ("profile_pending_result", "fishing_pending_cast", "fishing_sale_pending", "fishing_recover_route"):
            state.pop(key, None)
        state["profile_at_spot"] = False
        state["profile_route_misses"] = 0
    return state


def invalidate_position(tracker, account):
    registry = vars(tracker).get("_profile_fishing_runs")
    if registry and registry[0] == getattr(tracker, "_journal_run_id", None):
        state = registry[1].get(account)
        if state is not None:
            state["profile_at_spot"] = False


def align_profile_window(lease):
    # F11/Maximize may change the window area; no calibrated click can run
    # until it exactly matches the stored reference area.
    import time
    from types import SimpleNamespace
    import win32con
    from .fishing import keyboard, win32gui
    from .coordinates import get_client_rect_screen
    from .mixin_actions import ActionsMixin

    expected = lease.cfg.get("_calibration_reference_rect")
    if not expected or not lease.rect or not lease.owns_window():
        return False
    hwnd = lease.w["hwnd"]
    mode = "fullscreen" if lease.cfg.get("auto_roblox_fullscreen", True) else "windowed"
    probe = SimpleNamespace(_roblox_has_caption=lambda h: ActionsMixin._roblox_has_caption(None, h))
    probe._roblox_monitor_filled = lambda h: ActionsMixin._roblox_monitor_filled(probe, h)

    def matches():
        rect = get_client_rect_screen(hwnd)
        if rect and list(rect) == list(expected) and lease.owns_window():
            lease.rect = rect
            return lease.ready()
        return False

    if matches():
        return True
    key = (_window_binding(lease), tuple(expected), mode)
    owner = lease.w["identity"][0]
    run = getattr(lease.t, "_journal_run_id", None)
    records = vars(lease.t).get("_profile_window_modes")
    if records is None or records[0] != run:
        records = (run, {})
        lease.t._profile_window_modes = records
    previous = records[1].get(owner)
    attempts = previous[1] if previous and previous[0] == key else 0
    if attempts >= 2 or previous and previous[0] == key and time.monotonic() < previous[2]:
        return False
    records[1][owner] = (key, attempts + 1, time.monotonic() + 2.0)

    try:
        if not lease.owns_window() or win32gui.IsIconic(hwnd):
            return False
        caption = probe._roblox_has_caption(hwnd)
        filled = probe._roblox_monitor_filled(hwnd)
        if (mode == "fullscreen" and caption) or (mode == "windowed" and filled):
            if not lease.owns_window():
                return False
            keyboard.press_and_release("f11")
            for _ in range(10):
                if not lease.owns_window():
                    return False
                if matches():
                    return True
                if mode == "windowed" and probe._roblox_has_caption(hwnd):
                    break
                time.sleep(.15)
        if (mode == "windowed" and lease.owns_window() and probe._roblox_has_caption(hwnd)
                and win32gui.GetWindowPlacement(hwnd)[1] != win32con.SW_SHOWMAXIMIZED):
            if not lease.owns_window():
                return False
            win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
            for _ in range(10):
                if not lease.owns_window():
                    return False
                if matches():
                    return True
                time.sleep(.15)
        return matches()
    except (OSError, ValueError, RuntimeError, TypeError):
        return False


def _keyboard_path(feature, fallback=()):
    from .custom_path_manager import load_path_for_feature_meta
    try:
        events, metadata = load_path_for_feature_meta(feature)
    except (ValueError, OSError):
        events, metadata = (), None
    if not events:
        events, metadata = fallback, None
    if not isinstance(events, (tuple, list)) or not 1 <= len(events) <= 3000:
        return None
    held = set()
    last = 0.0
    try:
        for event in events:
            key, kind, moment = event["key"], event["type"], float(event["t"])
            if key not in {"w", "a", "s", "d", "space", "e"} or kind not in {"key_up", "key_down"} or not last <= moment <= 90:
                return None
            (held.add if kind == "key_down" else held.discard)(key)
            last = moment
    except (TypeError, ValueError, KeyError, OverflowError):
        return None
    return None if held else (events, metadata)


class FullFishingTurn:
    def __init__(self, lease):
        self.lease = lease
        self.account = lease.w["identity"][0]
        self.state = fishing_state(lease)
        self.actor = profile_tasks.Actions(lease)
        self.caught = False
        self.rejoin_requested = False

    def ready(self):
        from .fishing import fishing_cycle_pending
        lease = self.lease
        if (hasattr(lease, "expires") and not lease.revoked and not lease.done
                and getattr(lease, "yield_requested", lambda:False)()
                and fishing_cycle_pending(self.state) and not getattr(lease,"cleanup_extended",False)
                and 0 < lease.expires-time.monotonic() < 60):
            lease.cleanup_extended = True
            lease.expires += 120
        return lease.ready()

    def click(self, point):
        return self.lease.click(point)

    def status(self, value):
        self.lease.status(value)

    def config(self):
        return {**self.lease.cfg, "multiple_instances_enabled": False}

    def validate(self, cfg):
        from .coordinates import valid_client_point, valid_client_region
        from .calibration_detection import fish_probe_region
        problem = self.lease.validate(cfg)
        if problem:
            return problem
        keys = ["collections_button", "exit_collections_button"]
        if cfg.get("fishing_enable_selling"):
            keys += ["fishing_flarg_dialogue_box", "fishing_shop_open_button", "fishing_shop_close_button",
                     "fishing_shop_sell_tab", "fishing_shop_first_fish", "fishing_shop_sell_all_button",
                     "fishing_confirm_sell_all_button"]
        if cfg.get("fishing_equip_aura_before_movement") and cfg.get("fishing_movement_aura_name"):
            keys += ["aura_menu", "aura_search_bar", "first_aura_slot_pos", "equip_aura_button", "inventory_close_button"]
        for key in keys:
            if not valid_client_point(self.lease.cfg.get(key), self.lease.rect):
                return key
        region = fish_probe_region(cfg["fishing_click_position"], self.lease.cfg)
        return "" if valid_client_region(region, self.lease.rect) else "fishing_start_button_region"

    def cast_state(self, point, close=None):
        from .calibration_detection import fish_probe_region
        from .coordinates import screenshot_region, valid_client_region
        from .fish_label import read_fish
        from .fishing import win32gui
        lease = self.lease
        if not lease.ready():
            return "interrupted"
        region = fish_probe_region(point, lease.cfg)
        if not valid_client_region(region, lease.rect):
            return "blocked"
        try:
            if win32gui.WindowFromPoint(tuple(point)) != lease.w["hwnd"]:
                return "blocked"
            image = screenshot_region(region)
            if image is None or image.size != tuple(region[2:]):
                return "blocked"
            visible = read_fish(image, region, self.actor.extract_text_winocr)
            if not lease.ready() or win32gui.WindowFromPoint(tuple(point)) != lease.w["hwnd"]:
                return "interrupted"
            return "ready" if visible else "missing"
        except (ValueError, OSError):
            return "blocked"

    def clear(self):
        from .mixin_actions import ActionsMixin
        if not self.ready() or not profile_tasks.finish_panel(self.lease):
            return False
        host = self.lease.t
        hwnd = self.lease.w["hwnd"]
        if hwnd in getattr(host, "_unfinished_merchant_panels", {}):
            if not ActionsMixin._finish_pending_merchant(self.actor):
                return False
        if hwnd in getattr(host, "_unfinished_inventory_panels", {}):
            if not ActionsMixin._finish_pending_inventory(self.actor):
                return False
        return self.ready()

    def prepare_route(self, cfg):
        from .fishing import _run_pre_fishing_sequence, _run_recorded_events, WALK_TO_FISH_EVENTS
        from .custom_path_manager import resolve_walk_multiplier
        from .profile_games import movement_aura
        from .profile_world import _close_chat
        path = _keyboard_path("fishing", WALK_TO_FISH_EVENTS)
        if not path or not self.ready() or not self.clear():
            return False
        events, metadata = path
        lease = self.lease
        self.status("Walking to fishing")
        if not _run_pre_fishing_sequence(cfg=cfg, sleep_interruptible=lease.wait,
                should_continue=lease.ready, can_run=lease.ready,
                activate_roblox_cb=lease.ready, close_chat_fn=lambda: _close_chat(self.actor),
                click_point=lease.click):
            return False
        if not movement_aura(self.actor):
            return False
        non_vip = bool(cfg.get("non_vip_movement_path"))
        multiplier = resolve_walk_multiplier(metadata or {}, non_vip)
        if multiplier is None:
            from .fishing import NON_VIP_WALK_SPEED_MULTIPLIER
            multiplier = NON_VIP_WALK_SPEED_MULTIPLIER if non_vip else 1.0
        return _run_recorded_events(events=events, sleep_interruptible=lease.wait,
            should_continue=lease.ready, can_run=lease.ready,
            speed_multiplier=multiplier * cfg["fishing_playback_multiplier"], release_owned_only=True)

    def fish_total(self):
        from .open_profiles import totals
        return totals(self.account)["fishing"]

    def catch(self):
        from .open_profiles import totals
        totals(self.account, "fishing")
        self.caught = True

    def sell(self, count):
        self.status("Selling fish")
        return profile_tasks.sale(self.lease, self.fish_total(), count=count, raw=True,
                                  progress=self.state.setdefault("sale_progress", {}))

    def merchant(self):
        consumed, completed = profile_tasks.merchant_visit(self.actor, self.fish_total())
        self.state["merchant_requires_reset"] = consumed
        self.state["merchant_visit_confirmed"] = completed
        return consumed

    def merchant_chat(self):
        from .profile_events import merchant_chat
        return merchant_chat(self.lease, self.fish_total())

    def post_sale(self):
        from .profile_events import next_path, user_path
        if self.lease.cfg.get("profile_do_paths") and self.ready() and next_path(
                self.lease.t, self.lease.w, self.lease.cfg):
            return user_path(self.lease)
        return False

    def br_sc(self):
        # The normal fishing option submits SC then BR, regardless of the
        # separate non-fishing timer switches.
        submitted = self.state.setdefault("br_sc_submitted", set())
        use_bs = self.lease.cfg.get("fishing_use_bs_every_x_fish") is True
        use_br_sc = not use_bs or self.lease.cfg.get("fishing_use_br_sc_every_x_fish") is True
        items = (("strange controller", "sc_at"), ("biome randomizer", "br_at")) if use_br_sc else ()
        finished = True
        for item, timer in items:
            if use_bs and submitted and self.lease.cfg.get("bs_drive"):
                from .biome_selector import at_selected_biome
                from .profile_games import current_biome
                if at_selected_biome(self.lease.cfg, current_biome(self.lease), True):
                    submitted.clear()
                    return True
            if item in submitted:
                continue
            if not self.clear() or not profile_tasks.br_sc_allowed(self.lease):
                finished = False
                break
            if not self.actor.item(item, allowed=lambda: profile_tasks.br_sc_allowed(self.lease)):
                if getattr(self.actor, "_unconfirmed_inventory_item", None) == item and self.clear():
                    continue
                finished = False
                break
            submitted.add(item)
            profile_tasks.checkpoint(self.account, {timer: profile_tasks.now_seconds()})
        if use_bs and finished and self.clear():
            if profile_tasks.selector_visit(self.actor).submitted:
                submitted.clear()
                return True
        if items and all(item in submitted for item, _ in items):
            submitted.clear()
            return True
        return False

    def failsafe(self):
        from .profile_recovery import request_profile_rejoin
        self.rejoin_requested = request_profile_rejoin(self.lease.t, self.lease.w, reason="fishing")

    def recovery_pending(self):
        return self.rejoin_requested

    def run(self):
        from .fishing import run_fishing_loop, load_fishing_config, fishing_cycle_pending
        cfg = self.config()
        if self.validate(load_fishing_config(cfg)):
            return False
        try:
            finished = run_fishing_loop(profile_session=self, config_provider=self.config, runtime_state=self.state,
                on_catch_cb=self.catch, visual_confirmation=True, route_state_cb=self.cast_state,
                invalid_calibration_cb=self.validate, activate_roblox_cb=self.ready, ui_clear_cb=self.clear,
                run_merchant_sequence_cb=self.merchant, merchant_ocr_check_cb=self.merchant_chat,
                run_br_sc_sequence_cb=self.br_sc, on_failsafe_timeout=self.failsafe,
                run_post_sale_cb=self.post_sale,
                recovery_pending_cb=self.recovery_pending,
                biome_pending_cb=getattr(self.lease, "yield_requested", None),
                log_prefix="[Fishing Profile " + self.account + "]", print_start_stop=False)
            return self.caught or (finished and not self.rejoin_requested
                                   and not fishing_cycle_pending(self.state) and self.state.get("profile_at_spot", False))
        finally:
            self.actor._bound_profile_device.cleanup()
