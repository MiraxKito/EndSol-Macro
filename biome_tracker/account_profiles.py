"""Separate local task settings from launcher sessions and the main config."""

from __future__ import annotations

import json
import math
import os
import re
import tempfile
from pathlib import Path
from threading import RLock
from copy import deepcopy
from .defaults import DEFAULT_CONFIG


_LOCK = RLock()
_USERNAME = re.compile(r"[A-Za-z0-9_]{1,20}", re.ASCII)
_USER_ID = re.compile(r"[1-9][0-9]{0,19}", re.ASCII)

# Intentional allowlist: never copy config wholesale. This includes preferences
# and calibration only, not runtime counters, private links, or credentials.
WATCH_KEYS = ("profile_watch_biome", "profile_watch_aura", "profile_watch_disconnect")
_BOOL = set(WATCH_KEYS) | set("""
multi_instance_alert_rare_biomes_only enable_aura_detection profile_do_chat_close profile_do_paths auto_merchant_in_limbo teleport_back_to_limbo profile_do_biomes profile_do_merchant_chat enable_buff_glitched reset_on_rare profile_do_checkin profile_do_autoroll profile_do_memory profile_do_obby profile_do_stella use_float_aura memory_match_play_on_fishing enable_potion_switching fishing_mode fishing_ui_nav_close fishing_enable_selling fishing_reverse
fishing_use_merchant_every_x_fish fishing_use_br_sc_every_x_fish fishing_use_bs_every_x_fish
fishing_equip_aura_before_movement fishing_use_merchant_ocr_every_x_fish
enable_jester_exchange zoom_out_on_reconnect profile_do_board profile_do_eden_scan profile_do_eden_contract profile_do_eden_walk quest_board_play_with_fishing profile_do_sales profile_do_merchant profile_do_items profile_do_quests biome_randomizer strange_controller biome_selector teleport_portable_crack enable_ocr_failsafe enable_jake_craft profile_walk_to_task non_vip_movement_path auto_roblox_fullscreen min_graphics_on_reconnect
""".split())
_TEXT = set("""
float_aura_name potion_craft_mode potion_simple_name selected_potion_file potion_file_1 potion_file_2 potion_file_3 potion_occupancy potion_auto_target_state fishing_movement_aura_name jake_craft_mode jake_craft_category jake_craft_recipe
calibration_preset_resolution calibration_preset_scale calibration_preset_mode bs_drive
""".split())
_NUMERIC = set("""
fishing_sell_after_x_fish fishing_sell_how_many_fish fishing_merchant_every_x_fish
fishing_br_sc_every_x_fish bs_duration fishing_actions_delay_ms fishing_playback_multiplier multi_instance_aura_min_rarity
fishing_merchant_ocr_every_x_fish_amt fishing_movement_aura_delay_seconds
fishing_click_burst fishing_reel_loop_sleep fishing_idle_poll_sleep
fishing_pre_reel_wait fishing_bar_color_tolerance fishing_bar_scan_height
obby_claim_interval memory_match_playback_multiplier potion_partial_interval_min potion_partial_duration_min potion_switch_interval potion_add_wait potion_craft_wait jake_craft_interval_min auto_claim_interval inventory_click_delay merchant_extra_slot jester_exchange_threshold jester_exchange_scroll_amount profile_item_minutes profile_merchant_minutes eden_check_interval eden_path_interval eden_contract_interval quest_board_check_interval_minutes
""".split())
_RECT = {"autoroll_status_region","daily_event_popup_region","potion_auto_state_region","memory_match_grid_region","chat_box_ocr_pos","chat_tab_ocr_pos","quest_board_ocr_region","_calibration_reference_rect", "first_item_slot_ocr_pos", "merchant_name_ocr_pos", "item_name_ocr_pos", "roblox_graphics_ocr_region", "fishing_bar_region", "fishing_start_button_region"}
_POINT = set("""
glitched_buff_enable_button glitched_settings_button daily_event_close_button daily_event_check_button autoroll_toggle_button memory_match_start_button memory_match_start_close_button memory_match_close_button glitched_menu_button
aura_menu aura_search_bar first_aura_slot_pos equip_aura_button potion_items_tab potion_search_bar
potion_first_potion_slot_pos potion_recipe_button potion_auto_button potion_auto_add_button potion_add_cancel_button
potion_add_everything_button potion_craft_button chat_hover_pos chat_here_tab_pos chat_close_button eden_contract_button eden_contract_extra1_button eden_contract_extra2_button
quest_board_accept_button quest_board_dismiss_button quest_board_claim_button quest_board_right_arrow quest_board_close_button
inventory_menu items_tab search_bar first_item_inventory_slot_pos amount_box use_button inventory_close_button
merchant_dialogue_box merchant_open_button merchant_leave_button merchant_close_button first_item_merchant_slot_pos second_item_merchant_slot_pos
purchase_amount_button purchase_button autobuy_set_to_max_button jester_exchange_set_to_max_button jester_exchange_button
reconnect_start_button quest_board_open_button quest_menu quest1_button quest2_button quest3_button claim_quest_button quest_reroll_button
collections_button exit_collections_button fishing_detect_pixel fishing_click_position fishing_midbar_sample_pos
fishing_close_button_pos fishing_flarg_dialogue_box fishing_shop_open_button
fishing_shop_sell_tab fishing_shop_close_button fishing_shop_first_fish
fishing_shop_sell_all_button fishing_confirm_sell_all_button
jake_dialogue_box jake_open_button jake_gear_tab jake_aura_tab jake_item_tab
jake_search_bar jake_first_recipe jake_open_recipe_button jake_add_everything_button
jake_add_cancel_button jake_craft_button jake_workshop_close_button
""".split())



SCHEMA = 2
_PROFILE_FILE = re.compile(r"[A-Za-z0-9_]{1,20}--([1-9][0-9]{0,19})\.json", re.ASCII)
_MAX_FILE = 1024 * 1024
ALERT_KEYS = ("multi_instance_alert_rare_biomes_only", "multi_instance_aura_min_rarity", "enable_aura_detection")

# Only known ordinary settings are accepted. Device-wide choices and destinations
# stay in the main configuration; task progress and identities stay elsewhere.
_GLOBAL = set("""
webhook_urls webhook_rare_join_only_urls webhook_disabled_urls webhook_url private_server_link
roblox_username user_id biome_pings custom_webhook_messages multi_instance_webhook_url
eden_user_id jester_user_id mari_user_id rin_user_id aura_user_id
multiple_instances_enabled multi_instance_mode open_profile_priority
open_profiles_alerts open_profiles_aura_min_rarity open_profiles_rare_biomes_only open_profiles_aura_alerts
panel_language sol_book_media_cache_mb selected_theme event_theme_enabled custom_background_image
custom_biome_overrides custom_rare_biome_overrides music_player webview_gpu_acceleration panel_effect_quality panel_sounds_enabled panel_sound_volume
auto_update_enabled auto_update_biome_data auto_update_biome_aura_data update_notifications_disabled
scheduled_app_restart_enabled scheduled_app_restart_hours auto_start_on_idle auto_start_idle_minutes
enable_aura_record aura_record_keybind aura_record_minimum force_record_auras
rare_biome_screenshot_path daily_stats_webhook activity_quota_webhook
""".split())
_RUNTIME = set("""
macro_idle_mode potion_last_file memory_match_last_played quest_board_last_roll_rarity
quest_board_last_breakthrough_biome quest_board_session_minutes merchant_counts jester_exchange_count
biome_counts aura_counts merchants_found daily_event_claimed_date
""".split())
_LEGACY_FIELDS = {key for key in _BOOL if key.startswith("profile_do_")} | {"profile_item_minutes", "profile_merchant_minutes"}
_EXTRA_DEFAULTS = {**{k: False for k in WATCH_KEYS}, "profile_do_paths": True,
                   "profile_walk_to_task": True, "profile_alert_overrides": {}}

# Match the ordinary panel's calibration registry, including new positions.
for key, value in DEFAULT_CONFIG.items():
    if isinstance(value, (tuple, list)) and all(type(n) is int for n in value):
        if len(value) == 2:
            _POINT.add(key)
        elif len(value) == 4:
            _RECT.add(key)
_POINT.add("merchant_leave_button")

_FLAG_MAP = {
    "profile_do_sales": "fishing_enable_selling",
    "profile_do_quests": "auto_claim_daily_quests",
    "profile_do_board": "quest_board_enabled",
    "profile_do_eden_scan": "eden_detection",
    "profile_do_eden_walk": "go_to_eden_spawn",
    "profile_do_eden_contract": "auto_eden_contract",
    "profile_do_memory": "memory_match_enabled",
    "profile_do_obby": "enable_obby_path",
    "profile_do_stella": "enable_potion_crafting",
    "profile_do_checkin": "collect_daily_event_checkin",
    "profile_do_autoroll": "auto_roll_biome_enabled",
    "profile_do_chat_close": "auto_chat_close",
}
_ITEM_FLAGS = ("biome_randomizer", "strange_controller", "biome_selector", "teleport_portable_crack",
               "fishing_use_br_sc_every_x_fish", "fishing_use_bs_every_x_fish")
_BIOME_FLAGS = ("reset_on_rare", "teleport_back_to_limbo", "enable_buff_glitched",
                "auto_pop_glitched", "auto_pop_dreamspace", "auto_pop_cyberspace")

def ordinary_keys():
    return {k for k in DEFAULT_CONFIG
            if k not in _GLOBAL | _RUNTIME and not k.endswith("_user_id")
            and not k.startswith(("remote_", "multi_instance_", "open_profiles_", "last_", "total_", "session_", "macro_last_"))} | set(_EXTRA_DEFAULTS) | _POINT | _RECT


def editable_keys():
    return sorted(ordinary_keys() - {"_calibration_reference_rect"})


def complete_profile_record(record):
    return bool(record and record.get("schema") == SCHEMA
                and set(editable_keys()) <= record["settings"].keys())


def _number(value):
    if type(value) not in (str, int, float):
        return False
    if isinstance(value, str) and (len(value) > 40 or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value.strip())):
        return False
    try:
        return math.isfinite(float(value)) and 0 <= float(value) <= 9_007_199_254_740_991
    except (ValueError, OverflowError):
        return False


def _safe_text(value, limit=120):
    return isinstance(value, str) and len(value) <= limit and all(c.isprintable() or c in "\n\r\t" for c in value)


def _item_table(raw, *, merchant=False):
    selected = {}
    if not isinstance(raw, dict):
        return selected
    for name, row in list(raw.items())[:256]:
        if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9 _\-':.]{1,80}", name)
                or not isinstance(row, (list, tuple)) or not row or type(row[0]) not in (bool, int) or row[0] not in (True, False)):
            continue
        amount = str(row[1] if len(row) > 1 else 1)
        if not amount.isascii() or not amount.isdigit() or len(amount) > 9 or not 1 <= int(amount) <= 999999999:
            continue
        # The third merchant column is an internal transient flag.
        selected[name] = ([bool(row[0]), int(amount), False, len(row) > 3 and row[3] in (True, 1)]
                          if merchant else [bool(row[0]), int(amount)])
    return selected


def _alert_overrides(value):
    if not isinstance(value, dict):
        return {}
    result = {}
    for key in (ALERT_KEYS[0], ALERT_KEYS[2]):
        if type(value.get(key)) is bool:
            result[key] = value[key]
    from .aura_alerts import rarity_number
    minimum = rarity_number(value.get(ALERT_KEYS[1]))
    if ALERT_KEYS[1] in value and minimum is not None and 0 <= minimum <= 9_007_199_254_740_991:
        result[ALERT_KEYS[1]] = minimum
    return result


def profile_settings(config: dict) -> dict:
    """Sanitize a partial config without inheriting secrets or expanding defaults."""
    if not isinstance(config, dict):
        raise ValueError("Invalid profile settings")
    known = ordinary_keys() | _LEGACY_FIELDS | set(ALERT_KEYS)
    result = {}
    for key, value in config.items():
        if key not in known:
            continue
        default = DEFAULT_CONFIG.get(key, _EXTRA_DEFAULTS.get(key))
        if key == "profile_alert_overrides":
            if isinstance(value, dict):
                result[key] = _alert_overrides(value)
        elif key in ("multi_instance_alert_rare_biomes_only", "multi_instance_aura_min_rarity"):
            result.update(_alert_overrides({key: value}))
        elif key in _BOOL or type(default) is bool:
            if type(value) is bool:
                result[key] = value
        elif key in _POINT | _RECT:
            if (isinstance(value, (tuple, list)) and len(value) == (4 if key in _RECT else 2)
                    and all(type(n) is int and abs(n) <= 100_000 for n in value)):
                if key != "_calibration_reference_rect" or value[2] > 0 and value[3] > 0:
                    result[key] = list(value)
        elif key == "memory_match_cells":
            if isinstance(value, list) and len(value) == 20 and all(
                    isinstance(p, (tuple, list)) and len(p) == 2 and all(type(n) is int and abs(n) <= 100_000 for n in p)
                    for p in value):
                result[key] = [list(p) for p in value]
        elif key in ("Mari_Items", "Rin_Items", "Jester_Items", "Jester_Exchange_Items", "auto_buff_glitched"):
            if isinstance(value, dict):
                result[key] = _item_table(value, merchant=key != "auto_buff_glitched")
        elif key == "auto_pop_biomes":
            if isinstance(value, dict):
                selected = {}
                for name, entry in list(value.items())[:128]:
                    if not isinstance(name, str) or not re.fullmatch(r"[A-Z0-9 _\-']{1,60}", name) or not isinstance(entry, dict):
                        continue
                    buffs = _item_table(entry.get("buffs"))
                    order = entry.get("order")
                    selected[name] = {"enabled": entry.get("enabled") is True, "buffs": buffs,
                                      "order": [v for v in order[:256] if isinstance(v, str) and v in buffs]
                                      if isinstance(order, list) else []}
                result[key] = selected
        elif key in ("quest_board_quest_preferences", "quest_board_variant_prefs"):
            if isinstance(value, dict):
                from .mixin_quest_board import DEFAULT_QUEST_ACTIONS, _quest_variant_options
                if key == "quest_board_quest_preferences":
                    result[key] = {k: v for k, v in value.items() if k in DEFAULT_QUEST_ACTIONS and v in ("accept", "dismiss")}
                else:
                    result[key] = {k: [v for v in group if v in _quest_variant_options(k)] for k, group in value.items()
                                   if k in DEFAULT_QUEST_ACTIONS and isinstance(group, list) and len(group) <= 32}
        elif key == "biome_notifier":
            if isinstance(value, dict):
                result[key] = {k: v for k, v in list(value.items())[:128]
                               if _safe_text(k, 60) and v in ("Message", "None", "Ping")}
        elif key in ("disabled_biomes_br_sc", "auto_roll_biome_list"):
            if isinstance(value, list):
                result[key] = [v for v in value[:256] if isinstance(v, str)
                               and re.fullmatch(r"[A-Z0-9 _'-]{1,60}", v)]
        elif isinstance(default, list):
            if isinstance(value, list):
                result[key] = [v for v in value[:256] if _safe_text(v, 120)]
        elif key == "bs_drive":
            from .biome_selector import target_drive
            if value == "" or target_drive(value):
                result[key] = value
        elif key == "bs_duration":
            from .biome_selector import duration_minutes
            if _number(value):
                result[key] = str(duration_minutes(value))
        elif key in _NUMERIC or type(default) in (int, float) or isinstance(default, str) and _number(default):
            if _number(value):
                result[key] = value.strip() if isinstance(value, str) else value
        elif key in _TEXT or isinstance(default, str):
            if _safe_text(value, 4096 if key in ("force_ping_auras", "no_ping_auras", "no_report_auras", "force_record_auras") else 120):
                if (key == "selected_potion_file" or key.startswith("potion_file_") or key in ("potion_file2", "potion_file3")) and (
                        any(c in value for c in ("/", "\\", ":")) or value in (".", "..") or (value and not value.isprintable())):
                    continue
                result[key] = value
        elif default is None and key in ("memory_match_close_x", "memory_match_close_y"):
            if value is None or type(value) is int and abs(value) <= 100_000:
                result[key] = value
    return result


def _legacy_migration(old):
    updates = {}
    for legacy, normal in _FLAG_MAP.items():
        if legacy in old:
            updates[normal] = old[legacy]
    for legacy, normal, fishing in (
        ("profile_do_merchant", "merchant_teleporter", "fishing_use_merchant_every_x_fish"),
        ("profile_do_merchant_chat", "merchant_ocr", "fishing_use_merchant_ocr_every_x_fish"),
    ):
        if legacy in old:
            updates[normal] = old[legacy]
            if not old[legacy]:
                updates[fishing] = False
    if old.get("profile_do_items") is False:
        updates.update({k: False for k in _ITEM_FLAGS})
    if old.get("profile_do_biomes") is False:
        updates.update({k: False for k in _BIOME_FLAGS})
        updates["auto_pop_biomes"] = {name: {**entry, "enabled": False}
                                      for name, entry in old.get("auto_pop_biomes", {}).items()}
    alerts = _alert_overrides(old)
    if alerts:
        updates["profile_alert_overrides"] = alerts
    return updates


def full_profile_settings(base=None, overrides=None, *, legacy=False):
    """Snapshot ordinary settings once. Later loads use defaults, not the main account."""
    defaults = profile_settings({**DEFAULT_CONFIG, **_EXTRA_DEFAULTS})
    base = profile_settings(base or {})
    old = profile_settings(overrides or {})
    ordinary = ordinary_keys()
    # Do not let a non-matching main/default preset fill gaps in a saved custom calibration.
    source = old.get("_calibration_reference_rect")
    base_rect = base.get("_calibration_reference_rect")
    defaults_rect = [0, 0, 1920, 1080]
    merged = {**defaults, **{k: v for k, v in base.items() if k in ordinary},
              **{k: v for k, v in old.items() if k in ordinary}}
    merged["profile_alert_overrides"] = deepcopy(old.get("profile_alert_overrides", {}))
    if legacy:
        merged.update(_legacy_migration(old))
        # For sparse older files the route switch was false when not selected.
        if old:
            merged["profile_walk_to_task"] = old.get("profile_walk_to_task", False)
            merged["profile_do_paths"] = old.get("profile_do_paths", False)
    reference = source or base_rect
    if reference and reference != defaults_rect:
        for k in (_POINT | _RECT) - {"_calibration_reference_rect"}:
            if k not in old and (reference != base_rect or k not in base):
                merged[k] = [0] * (4 if k in _RECT else 2)
    if source and source != (base_rect or defaults_rect):
        for k in (_POINT | _RECT) - {"_calibration_reference_rect"}:
            if k not in old:
                merged[k] = [0] * (4 if k in _RECT else 2)
    if reference and "merchant_leave_button" not in old and (
            source and source != base_rect or "merchant_leave_button" not in base):
        from .merchant import legacy_merchant_leave_point
        merged["merchant_leave_button"] = legacy_merchant_leave_point(merged)
    return {k: deepcopy(v) for k, v in merged.items() if k in ordinary}


def runtime_profile_settings(config):
    """The older task adapters read aliases; the normal panel switches own them."""
    cfg = dict(config)
    cfg["_full_profile_runtime"] = True
    cfg.update({legacy: cfg.get(normal) is True for legacy, normal in _FLAG_MAP.items()})
    cfg["profile_do_merchant"] = bool(cfg.get("merchant_teleporter") or cfg.get("fishing_use_merchant_every_x_fish"))
    cfg["profile_do_merchant_chat"] = bool(cfg.get("merchant_ocr") or cfg.get("fishing_use_merchant_ocr_every_x_fish"))
    cfg["profile_do_items"] = any(cfg.get(k) is True for k in _ITEM_FLAGS)
    cfg["profile_do_biomes"] = any(cfg.get(k) is True for k in _BIOME_FLAGS) or any(
        entry.get("enabled") for entry in cfg.get("auto_pop_biomes", {}).values())
    return cfg


class AccountProfiles:
    """One local file per verified Roblox user ID. The saved username is a label."""

    def __init__(self, appdata: Path):
        self.base = Path(appdata)
        self.root = self.base / "account_profiles"

    def _checked_root(self):
        if self.root.is_symlink() or self.root.resolve() != self.base.resolve() / "account_profiles":
            raise ValueError("A profile must be an ordinary local file")
        if self.root.exists() and not self.root.is_dir():
            raise ValueError("Invalid profile folder")
        return self.root

    def _uid(self, user_id):
        uid = str(user_id)
        if not _USER_ID.fullmatch(uid):
            raise ValueError("Invalid Roblox account identity")
        return uid

    def _find(self, username, user_id):
        uid = self._uid(user_id)
        if username is not None and (not isinstance(username, str) or not _USERNAME.fullmatch(username)):
            raise ValueError("Invalid Roblox account identity")
        matches = list(self._checked_root().glob(f"*--{uid}.json"))
        if len(matches) > 1:
            raise ValueError("Multiple profile files for this account")
        path = matches[0] if matches else (self.root / f"{username.casefold()}--{uid}.json" if username else None)
        if path is not None and (not _PROFILE_FILE.fullmatch(path.name) or path.is_symlink()
                                 or path.resolve().parent != self.root.resolve()):
            raise ValueError("A profile must be an ordinary local file")
        return path, uid

    @staticmethod
    def _read(path, uid):
        if not path.is_file() or path.stat().st_size > _MAX_FILE:
            raise ValueError("Invalid profile file or size")
        data = json.loads(path.read_text(encoding="utf-8"))
        if (not isinstance(data, dict) or data.get("schema") not in (1, SCHEMA)
                or data.get("user_id") != uid or not isinstance(data.get("username"), str)
                or not _USERNAME.fullmatch(data["username"]) or not isinstance(data.get("settings"), dict)):
            raise ValueError("Invalid profile file or account mismatch")
        settings = profile_settings(data["settings"])
        if data["schema"] == SCHEMA:
            settings = {k: v for k, v in settings.items() if k in ordinary_keys()}
        return {"schema": data["schema"], "username": data["username"], "user_id": uid, "settings": settings}

    def _write(self, path, uid, username, settings, schema):
        self._checked_root().mkdir(parents=True, exist_ok=True)
        blob = {"schema": schema, "username": username, "user_id": uid, "settings": settings}
        encoded = json.dumps(blob, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        if len(encoded.encode("utf-8")) > _MAX_FILE:
            raise ValueError("Profile is too large")
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.root,
                                             prefix=".profile-", suffix=".tmp", delete=False) as f:
                tmp = Path(f.name)
                f.write(encoded)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)

    def record(self, user_id):
        with _LOCK:
            path, uid = self._find(None, user_id)
            return self._read(path, uid) if path is not None and path.exists() else None

    def catalog(self):
        with _LOCK:
            root = self._checked_root()
            entries = {}
            for path in root.glob("*.json"):
                match = _PROFILE_FILE.fullmatch(path.name)
                if match:
                    entries.setdefault(match[1], []).append(path)
            resolved = root.resolve()
            result = []
            for uid, paths in sorted(entries.items()):
                path = paths[0]
                try:
                    if len(paths) != 1 or path.is_symlink() or path.resolve().parent != resolved:
                        raise ValueError("Invalid account profile")
                    result.append(self._read(path, uid))
                except (ValueError, OSError):
                    result.append({"username": path.name.split("--", 1)[0], "user_id": uid, "settings": {},
                                   "error": "The saved profile could not be read."})
            return result

    def load(self, username, user_id):
        with _LOCK:
            path, uid = self._find(username, user_id)
            return self._read(path, uid)["settings"] if path is not None and path.exists() else None

    def ensure(self, username, user_id, base):
        with _LOCK:
            path, uid = self._find(username, user_id)
            if path.exists():
                old = self._read(path, uid)
                clean = (old["settings"] if complete_profile_record(old)
                         else full_profile_settings(base if old["schema"] == 1 else None,
                                                    old["settings"], legacy=old["schema"] == 1))
                if old["schema"] != SCHEMA or old["settings"] != clean or old["username"] != username:
                    self._write(path, uid, username, clean, SCHEMA)
            else:
                clean = full_profile_settings(base)
                self._write(path, uid, username, clean, SCHEMA)
            return deepcopy(clean)

    def patch_watch(self, username, user_id, changes):
        if (not isinstance(changes, dict) or not changes
                or any(k not in WATCH_KEYS or type(v) is not bool for k, v in changes.items())):
            raise ValueError("Invalid account monitoring settings")
        with _LOCK:
            current = self.load(username, user_id) or {}
            updated = {**current, **changes}
            if updated != current:
                self.save(username, user_id, updated)
            return {k: updated.get(k, False) for k in WATCH_KEYS}

    def save(self, username, user_id, settings):
        """Legacy monitoring callers may still save a sparse profile."""
        clean = profile_settings(settings)
        if not clean:
            raise ValueError("No supported settings to save")
        with _LOCK:
            path, uid = self._find(username, user_id)
            old = self._read(path, uid) if path.exists() else None
            schema = old["schema"] if old else 1
            if schema == SCHEMA:
                clean = full_profile_settings(None, {**old["settings"], **clean})
            self._write(path, uid, username, clean, schema)

    def patch(self, username, user_id, base, changes):
        if not isinstance(changes, dict) or not changes:
            raise ValueError("Invalid profile settings")
        clean = profile_settings(changes)
        if set(clean) != set(changes) or not set(clean) <= ordinary_keys():
            raise ValueError("Unsupported or invalid profile settings")
        with _LOCK:
            current = self.ensure(username, user_id, base)
            updated = {**current, **clean}
            path, uid = self._find(username, user_id)
            if updated != current:
                self._write(path, uid, username, updated, SCHEMA)
            return deepcopy(updated)

    def delete(self, user_id):
        with _LOCK:
            path, uid = self._find(None, user_id)
            if path is None or not path.exists():
                raise ValueError("No saved profile for this account")
            self._read(path, uid)
            path.unlink()
