"""Separate local task settings from launcher sessions and the main config."""

from __future__ import annotations

import json
import math
import os
import re
import tempfile
from pathlib import Path
from threading import RLock


_LOCK = RLock()
_USERNAME = re.compile(r"[A-Za-z0-9_]{1,20}", re.ASCII)
_USER_ID = re.compile(r"[1-9][0-9]{0,19}", re.ASCII)

# Intentional allowlist: never copy config wholesale. This includes preferences
# and calibration only, not runtime counters, private links, or credentials.
WATCH_KEYS = ("profile_watch_biome", "profile_watch_aura", "profile_watch_disconnect")
_BOOL = set(WATCH_KEYS) | set("""
fishing_mode fishing_ui_nav_close fishing_enable_selling fishing_reverse
fishing_use_merchant_every_x_fish fishing_use_br_sc_every_x_fish
fishing_equip_aura_before_movement fishing_use_merchant_ocr_every_x_fish
enable_jake_craft auto_roblox_fullscreen min_graphics_on_reconnect
""".split())
_TEXT = set("""
fishing_movement_aura_name jake_craft_mode jake_craft_category jake_craft_recipe
calibration_preset_resolution calibration_preset_scale calibration_preset_mode
""".split())
_NUMERIC = set("""
fishing_sell_after_x_fish fishing_sell_how_many_fish fishing_merchant_every_x_fish
fishing_br_sc_every_x_fish fishing_actions_delay_ms fishing_playback_multiplier
fishing_merchant_ocr_every_x_fish_amt fishing_movement_aura_delay_seconds
fishing_click_burst fishing_reel_loop_sleep fishing_idle_poll_sleep
fishing_pre_reel_wait fishing_bar_color_tolerance fishing_bar_scan_height
jake_craft_interval_min
""".split())
_RECT = {"_calibration_reference_rect", "roblox_graphics_ocr_region", "fishing_bar_region"}
_POINT = set("""
fishing_detect_pixel fishing_click_position fishing_midbar_sample_pos
fishing_close_button_pos fishing_flarg_dialogue_box fishing_shop_open_button
fishing_shop_sell_tab fishing_shop_close_button fishing_shop_first_fish
fishing_shop_sell_all_button fishing_confirm_sell_all_button
jake_dialogue_box jake_open_button jake_gear_tab jake_aura_tab jake_item_tab
jake_search_bar jake_first_recipe jake_open_recipe_button jake_add_everything_button
jake_add_cancel_button jake_craft_button jake_workshop_close_button
""".split())


def profile_settings(config: dict) -> dict:
    if not isinstance(config, dict):
        raise ValueError("Invalid profile settings")
    result = {}
    for key, value in config.items():
        if key in _BOOL and type(value) is bool:
            result[key] = value
        elif key in _TEXT and isinstance(value, str) and len(value) <= 120:
            result[key] = value
        elif key in _NUMERIC and type(value) in (str, int, float):
            try:
                if math.isfinite(float(value)) and abs(float(value)) <= 1_000_000:
                    result[key] = value
            except (ValueError, OverflowError):
                pass
        elif key in _POINT | _RECT and isinstance(value, (tuple, list)):
            if (len(value) == (4 if key in _RECT else 2)
                    and all(type(n) is int and abs(n) <= 100_000 for n in value)):
                result[key] = list(value)
    return result


class AccountProfiles:
    """One file per stable, verified Roblox user ID. Name is for humans.

    The caller must pass the username and ID from an already verified account,
    never a display name or a window title. No account session is needed here.
    """

    def __init__(self, appdata: Path):
        self.root = Path(appdata) / "account_profiles"

    def _find(self, username: str, user_id: str | int) -> tuple[Path, str]:
        uid = str(user_id)
        if not isinstance(username, str) or not _USERNAME.fullmatch(username) or not _USER_ID.fullmatch(uid):
            raise ValueError("Invalid Roblox account identity")
        matches = list(self.root.glob(f"*--{uid}.json"))
        if len(matches) > 1:
            raise ValueError("Multiple profile files for this account")
        path = matches[0] if matches else self.root / f"{username.casefold()}--{uid}.json"
        if path.is_symlink() or self.root.is_symlink():
            raise ValueError("A profile must be an ordinary local file")
        return path, uid

    @staticmethod
    def _read(path: Path, uid: str) -> dict:
        if path.stat().st_size > 64 * 1024:
            raise ValueError("Profile file is too large")
        data = json.loads(path.read_text(encoding="utf-8"))
        if (not isinstance(data, dict) or data.get("schema") != 1
                or data.get("user_id") != uid or not isinstance(data.get("settings"), dict)):
            raise ValueError("Invalid profile file or account mismatch")
        return profile_settings(data["settings"])

    def load(self, username: str, user_id: str | int) -> dict | None:
        with _LOCK:
            path, uid = self._find(username, user_id)
            return self._read(path, uid) if path.exists() else None

    def patch_watch(self, username: str, user_id: str | int, changes: dict) -> dict:
        if (not isinstance(changes, dict) or not changes
                or any(k not in WATCH_KEYS or type(v) is not bool for k, v in changes.items())):
            raise ValueError("Invalid account monitoring settings")
        with _LOCK:
            current = self.load(username, user_id) or {}
            updated = {**current, **changes}
            if updated != current:
                self.save(username, user_id, updated)
            return {k: updated.get(k, False) for k in WATCH_KEYS}

    def save(self, username: str, user_id: str | int, settings: dict) -> None:
        clean = profile_settings(settings)
        if not clean:
            raise ValueError("No supported settings to save")
        with _LOCK:
            path, uid = self._find(username, user_id)
            if path.exists():
                self._read(path, uid)  # Do not silently overwrite a corrupt or mismatched profile.
            self.root.mkdir(parents=True, exist_ok=True)
            blob = {"schema": 1, "username": username, "user_id": uid, "settings": clean}
            tmp = None
            try:
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.root,
                                                 prefix=".profile-", suffix=".tmp", delete=False) as f:
                    tmp = Path(f.name)
                    json.dump(blob, f, ensure_ascii=False, indent=2, allow_nan=False)
                    f.write("\n")
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, path)
            finally:
                if tmp is not None:
                    tmp.unlink(missing_ok=True)
