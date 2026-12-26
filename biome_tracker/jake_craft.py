import re
import time

import sys
if sys.platform == "linux":
    from ports.linux.inputs import autoit, win32gui
else:
    import autoit
    import win32gui

from .field_input import replace_field_text
from .npc_dialogue import skip_npc_dialogue
from .calibration_detection import BUTTON_PROBES, button_probe_region, clip_probe_region
from .coordinates import get_client_rect_screen, valid_client_point
from .custom_path_manager import load_path_for_feature_meta, resolve_walk_multiplier
from .fishing import NON_VIP_WALK_SPEED_MULTIPLIER, _run_respawn_sequence
from .jake_catalog import JAKE_CALIBRATIONS, JAKE_JAPANESE_TITLES, JAKE_RECIPES


JAKE_ACTION = "jake:craft"
JAKE_FULL_PRIORITY = 20
JAKE_WORKSHOP_OPEN_DELAY = 2.0
JAKE_FULL_ACTIONS = {
    JAKE_ACTION, "biome", "merchant_ocr", "secondary_antiafk",
    "remote:use", "remote:rejoin", "remote:screenshot", "remote:screenshot:all",
    # These only manage the macro and run after the current craft finishes.
    "remote:stop", "remote:restart", "remote:close", "remote:set", "remote:toggle",
}


def _jake_open_matches(text):
    for line in text.splitlines():
        # Roblox's bracket decorations sometimes read as I, l or 1.
        decorated = re.fullmatch(r"\s*[\[\(\{\|]\s*(.*?)\s*[\]\)\}\|Il1]\s*", line)
        if re.sub(r"[^a-z0-9]", "", (decorated[1] if decorated else line).casefold()) in {"open", "0pen"}:
            return True
    return False


def _calibration_keys(mode, category):
    return [key for key in JAKE_CALIBRATIONS
            if (not key.endswith("_tab") or key == f"jake_{category}_tab")
            and (mode == "full" or key != "jake_craft_button")]


class JakeCraftMixin:
    def _jake_full_owns_game(self):
        cfg = self.config
        return (bool(cfg.get("enable_jake_craft")) and cfg.get("jake_craft_mode") == "full"
                and not cfg.get("enable_idle_mode") and not self.is_fishing_mode_enabled()
                and not self._potion_owns_game()
                and cfg.get("jake_craft_recipe") in JAKE_RECIPES.get(cfg.get("jake_craft_category", "gear"), ()))

    def _jake_allows_action(self, name):
        return (name in JAKE_FULL_ACTIONS or name.startswith("use_br_sc:")
                or not self._jake_full_owns_game())

    def jake_craft_loop(self):
        run = getattr(self, "_detection_gen", 0)
        last_attempt = None
        last_selection = None
        reconnect = getattr(self, "_reconnect_generation", 0)
        retry_at = 0.0
        missing = ""
        while self.detection_running and getattr(self, "_detection_gen", 0) == run:
            cfg = self.config
            mode = cfg.get("jake_craft_mode", "scheduled")
            category = cfg.get("jake_craft_category", "gear")
            recipe = cfg.get("jake_craft_recipe", "")
            selection = (mode, category, recipe)
            current_reconnect = getattr(self, "_reconnect_generation", 0)
            if reconnect != current_reconnect:
                reconnect = current_reconnect
                retry_at = 0.0
            if selection != last_selection or not cfg.get("enable_jake_craft"):
                last_attempt = None
                retry_at = 0.0
                missing = ""
                last_selection = selection
            if (time.monotonic() < retry_at or not self._jake_can_queue(mode)
                    or self._action_scheduler.action_queued(JAKE_ACTION)):
                time.sleep(1)
                continue
            try:
                minutes = min(1440, max(1, int(cfg.get("jake_craft_interval_min", 60))))
            except (TypeError, ValueError, OverflowError):
                minutes = 60
            if (mode == "scheduled" and last_attempt is not None
                    and time.monotonic() - last_attempt < minutes * 60):
                time.sleep(1)
                continue
            if recipe not in JAKE_RECIPES.get(category, ()):
                problem = "Choose a workshop recipe in Auto Jake Craft."
            elif any(not any(cfg.get(key) or []) for key in _calibration_keys(mode, category)):
                problem = "Complete the Jake Craft calibrations before starting."
            else:
                problem = ""
            if problem:
                if missing != problem:
                    self.append_log(f"[Jake Craft] {problem}")
                missing = problem
                time.sleep(2)
                continue
            missing = ""
            def visit(selected=selection):
                nonlocal last_attempt, retry_at
                if (getattr(self, "_detection_gen", 0) == run and self._jake_can_queue(selected[0], in_action=True)
                        and selected == (self.config.get("jake_craft_mode", "scheduled"),
                                         self.config.get("jake_craft_category"), self.config.get("jake_craft_recipe"))):
                    attempted, moved = self._jake_craft_visit(*selected)
                    if attempted and selected[0] == "scheduled":
                        last_attempt = time.monotonic()
                    else:
                        retry_at = time.monotonic() + (12.0 if attempted else 5.0)
                    return moved
                return False

            self._action_scheduler.enqueue_action(
                visit, name=JAKE_ACTION, priority=JAKE_FULL_PRIORITY if mode == "full" else 4, coalesce=True,
            )
            time.sleep(1)

    def _jake_can_queue(self, mode, *, in_action=False):
        if (not self.detection_running or not self.config.get("enable_jake_craft")
                or self.config.get("enable_idle_mode") or self.reconnecting_state
                or getattr(self, "_jake_crafting", False) or self._potion_owns_game()
                or self._biome_action_pending() or not self._game_ready_for_actions()):
            return False
        if mode not in {"full", "scheduled"}:
            return False
        if mode == "full" and (self.is_fishing_mode_enabled() or self._action_scheduler.actions_pending()):
            return False
        return not in_action or not self._macro_busy_reason(include_scheduler=False)

    def _jake_craft_visit(self, mode, category, recipe):
        returning = getattr(self, "_jake_return_to_station", False) if mode == "full" else False
        if mode == "scheduled" or returning:
            events, meta = load_path_for_feature_meta("jake_workshop")
            if not events:
                self.append_log("[Jake Craft] Route to Jake's Workshop is unavailable.")
                return False, False
        self._jake_crafting = True
        moved = False
        workshop_opened = False
        started = getattr(self, "_detection_gen", 0)
        reconnect = getattr(self, "_reconnect_generation", 0)
        try:
            if not self.ensure_roblox_window_state(reason="Jake Craft"):
                return False, False
            hwnd = win32gui.GetForegroundWindow()
            rect = get_client_rect_screen(hwnd)
            points = {key: self.config.get(key) for key in _calibration_keys(mode, category)}
            for key, point in points.items():
                if not valid_client_point(point, rect):
                    self.append_log(f"[Jake Craft] Check the calibration for {key.replace('jake_', '').replace('_', ' ')}.")
                    return True, False
            def available():
                return (self.detection_running and getattr(self, "_detection_gen", 0) == started
                        and getattr(self, "_reconnect_generation", 0) == reconnect
                        and not self.reconnecting_state and win32gui.GetForegroundWindow() == hwnd
                        and get_client_rect_screen(hwnd) == rect)

            def wait(seconds):
                return self._potion_wait(seconds, lambda: not available())

            def click(key):
                return available() and self.Global_MouseClick(*points[key])

            def open_visible():
                point = points["jake_open_button"]
                for index in range(len(BUTTON_PROBES["jake_open_button"])):
                    if not available():
                        return False
                    region = clip_probe_region(button_probe_region("jake_open_button", point, index), rect)
                    if min(region[2:]) > 0 and _jake_open_matches(self.extract_text_winocr(region, preserve_lines=True)):
                        return True
                return False

            def yield_after_cycle():
                return (not available() or not self.config.get("enable_jake_craft")
                        or self.config.get("jake_craft_mode", "scheduled") != mode
                        or (self.config.get("jake_craft_category"), self.config.get("jake_craft_recipe")) != (category, recipe)
                        or self.config.get("enable_idle_mode")
                        or self.is_fishing_mode_enabled() or self._potion_owns_game()
                        or self._action_scheduler.actions_pending()
                        or getattr(self, "_scheduled_rejoin_requested", False)
                        or getattr(self, "_remote_rejoin_requested", False)
                        or getattr(self, "_fishing_rejoin_requested", False))

            try:
                dialogue_requested = False
                if mode == "scheduled" or returning:
                    self.append_log(f"[Jake Craft] Walking to Jake for {recipe}.")
                    if mode == "scheduled" or returning == "retry":
                        if not self._feature_walk_prelude("Jake Craft"):
                            return True, moved
                    else:
                        self._mm_prepare_camera_and_ui()
                        if not wait(0.3):
                            return True, moved
                    moved = mode == "scheduled"
                    non_vip = bool(self.config.get("non_vip_movement_path", False))
                    multiplier = resolve_walk_multiplier(meta or {}, non_vip)
                    if multiplier is None:
                        multiplier = NON_VIP_WALK_SPEED_MULTIPLIER if non_vip else 1.0
                    try:
                        multiplier *= min(10, max(0.01, float((meta or {}).get("speed_multiplier", 1.0))))
                    except (ValueError, TypeError):
                        pass
                    if returning and available():
                        self._jake_return_to_station = "retry"
                    if not available() or not self._replay_focused_path(events, hwnd, rect, multiplier):
                        self.append_log("[Jake Craft] Route playback stopped before reaching Jake.")
                        return True, moved
                    if not available():
                        return True, moved
                    if returning:
                        self._jake_return_to_station = False
                    dialogue_requested = events[-1].get("type") == "key_up" and events[-1].get("key") == "e"
                    if dialogue_requested and not wait(0.65):
                        return True, moved
                workshop_opened = self._jake_open_workshop(available, wait, click, open_visible, dialogue_requested)
                if not workshop_opened or not wait(JAKE_WORKSHOP_OPEN_DELAY):
                    return True, moved
                if not (click(f"jake_{category}_tab") and wait(0.8)):
                    return True, moved

                if not (click("jake_search_bar") and wait(0.45)):
                    return True, moved
                query = JAKE_JAPANESE_TITLES.get(recipe, "Ragnar" if recipe == "Ragnaröker" else recipe)

                def search_delay():
                    return wait(0.2)

                if not replace_field_text(autoit.send, self._safe_type_text, query, available,
                                          before_clear=search_delay, before_type=search_delay):
                    return True, moved
                if not wait(0.5):
                    return True, moved
                autoit.send("{ENTER}")
                if not wait(1.0):
                    return True, moved

                add_wait = self._potion_action_delay("potion_add_wait", 1.1)
                craft_wait = self._potion_action_delay("potion_craft_wait", 1.0)
                while available() and (mode == "scheduled" or not yield_after_cycle()):
                    if not (click("jake_first_recipe") and wait(0.8)
                            and click("jake_open_recipe_button") and wait(0.8)
                            and click("jake_add_everything_button") and wait(add_wait)
                            and click("jake_add_cancel_button") and wait(add_wait)):
                        break
                    if mode == "scheduled":
                        break
                    if not (click("jake_craft_button") and wait(craft_wait)):
                        break
            finally:
                if workshop_opened and available():
                    click("jake_workshop_close_button")
                    wait(0.5)
                if moved and available():
                    _run_respawn_sequence(sleep_interruptible=wait, should_continue=available, can_run=available)
            return True, moved
        finally:
            self._jake_crafting = False

    def _jake_open_workshop(self, available, wait, click, open_visible, dialogue_requested):
        if not available():
            return False
        # A manually opened dialogue (or one opened by the recorded walk) is
        # reused; never toggle the interaction again if Open is already visible.
        if not dialogue_requested and not open_visible():
            autoit.send("e")
            if not wait(0.65):
                return False
        if not skip_npc_dialogue(
            lambda: available() and click("jake_dialogue_box"), wait, between=0.22, settle=0.9
        ):
            return False
        for attempt in range(3):
            if open_visible():
                return click("jake_open_button")
            if attempt < 2 and not wait(0.35):
                return False
        self.append_log("[Jake Craft] Open was not found. Stand near Jake or open his dialogue.")
        return False
