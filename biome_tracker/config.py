
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from typing import Any
import os as _os
import tempfile as _tempfile
import threading as _threading

_config_lock = _threading.Lock()

def get_base_path() -> Path:
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).parent
    return Path(__file__).parent.parent

BASE_PATH = get_base_path()
EXE_CONFIG = BASE_PATH / "config.json"
DEV_CONFIG_DIR = BASE_PATH / "config_folder"
DEV_CONFIG = DEV_CONFIG_DIR / "config.json"

APPDATA_BASE = Path(_os.environ.get("LOCALAPPDATA", _os.path.expanduser("~"))) / "EndSolMacro"
APPDATA_CONFIG = APPDATA_BASE / "config.json"
IMAGES_DIR = APPDATA_BASE / "images"

# ── Project GitHub repo (single source of truth for all remote URLs) ─────
# Releases drive the in-app updater: tag = version ("v1.0.9" ...),
# release asset = EndSolMacro.exe. All gameplay data comes from the Sol's
# RNG Fandom wiki (plus the bundled offline snapshot) — nothing else is
# fetched. Optional files under assets/ in this repo:
#   - macro_calibs_preset.json  → community calibration presets shown in
#     the Calibration page ({"presets": [...]}; absent = built-ins only)
#   - noticetabcontents.txt / appreciation_list.txt → legacy UI notice tab
#     and the Donations page supporters list (both optional)
GITHUB_REPO = "MiraxKito/EndSol-Macro"
GITHUB_URL = f"https://github.com/{GITHUB_REPO}"
GITHUB_RAW_BASE = f"https://raw.githubusercontent.com/{GITHUB_REPO}/main"
GITHUB_RELEASES_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
GITHUB_RELEASES_PAGE = f"{GITHUB_URL}/releases/latest"

# These keys belonged to features that no longer exist.
# They are safe to remove; all other unknown keys are preserved deliberately.
RETIRED_CONFIG_KEYS = frozenset({
    "auto_calibration_enabled", "auto_inventory_calibration",
    "automatic_calibration_enabled", "guided_calibration_enabled", "calibration_live_templates",
    "multi_instance_mode", "multi_instance_max",
    "multi_instance_auto_reconnect", "multi_accounts",
    "multi_managed_windows", "multi_instance_custom_paths",
    "sound_notifications",  # start/stop sounds removed
    # Never had any effect (no reader existed) and defaulted to True, which
    # would suppress the new update notice for every existing config. The
    # working replacement key is update_notifications_disabled (default False).
    "dont_ask_for_update",
    # Quest Board always accepts the quests it can complete, so the switch had
    # no meaning left.
    "quest_board_auto_accept",
    "quest_board_left_arrow",
    # Snowman path was removed with its winter event.
    "enable_snowman_path", "snowman_claim_interval",
    # Dry-run mode was removed entirely; old configs may still carry the key.
    "dry_run",
    "_background_calibrated",
})

def _remove_retired_config_keys(data: dict[str, Any]) -> bool:
    if not isinstance(data, dict):
        return False
    changed = False
    for key in RETIRED_CONFIG_KEYS:
        if key in data:
            del data[key]
            changed = True
    return changed

DEFAULT_AUTO_POP_BUFFS = [
    "Fortune Potion I",
    "Fortune Potion II",
    "Fortune Potion III",
    "Godlike Potion",
    "Haste Potion I",
    "Haste Potion II",
    "Haste Potion III",
    "Heavenly Potion",
    "Lucky Potion",
    "Oblivion Potion",
    "Potion of bound",
    "Rune of Everything",
    "Speed Potion",
    "Stella's Candle",
    "Strange Potion I",
    "Strange Potion II",
    "Transcendent Potion",
    "Warp Potion",
    "Xyz Potion",
]

DEFAULT_AUTO_POP_BIOMES = [
    "WINDY",
    "RAINY",
    "SNOWY",
    "SAND STORM",
    "HELL",
    "STARFALL",
    "CORRUPTION",
    "NULL",
    "GLITCHED",
    "DREAMSPACE",
    "CYBERSPACE",
    "AURORA",
    "HEAVEN",
    "EGGLAND",
    "SINGULARITY",
]

RARE_BIOMES = {"GLITCHED", "DREAMSPACE", "CYBERSPACE"}

# "TIME" was never a biome: the game only exposes DAYTIME / NIGHTTIME as
# presence states, and old builds seeded a TIME key into user configs. Keep the
# name out of every user-facing list while still tolerating it inside the log
# parser (NON_BIOME_STATES there).
NON_BIOME_NAMES = {"NORMAL", "TIME", "DAYTIME", "NIGHTTIME", "LIMBO", "THE LIMBO"}


def is_real_biome_name(name) -> bool:
    try:
        return bool(name) and str(name).strip().upper() not in NON_BIOME_NAMES
    except Exception:
        return False


def _normalize_biome_keys(data: dict) -> bool:
    from .base_support import CONCERT_NAMES, canonical_biome_name

    if not isinstance(data, dict):
        return False
    changed = False
    # A stray top-level "TIME" key (old builds / bad merges) is not a setting.
    if "TIME" in data:
        data.pop("TIME", None)
        changed = True
    for key in (
        "auto_pop_biomes",
        "biome_notifier",
        "biome_counts",
        "biome_pings",
        "individual_biome_pop_list",
        "custom_rare_biome_overrides",
        "biome_icon_overrides",
        "custom_biome_overrides",
        "custom_webhook_messages",
    ):
        block = data.get(key)
        if isinstance(block, dict):
            for name in list(block):
                canonical = canonical_biome_name(name)
                if canonical != "NORMAL" and canonical in NON_BIOME_NAMES:
                    block.pop(name)
                    changed = True
                elif canonical in CONCERT_NAMES and canonical != name:
                    value = block.pop(name)
                    if key == "biome_counts" and type(value) is int and type(block.get(canonical)) is int:
                        block[canonical] += value
                    else:
                        block.setdefault(canonical, value)
                    changed = True
    for key in ("disabled_biomes_br_sc", "auto_roll_biome_list"):
        block = data.get(key)
        if isinstance(block, list):
            kept = []
            for name in block:
                canonical = canonical_biome_name(name)
                if canonical in NON_BIOME_NAMES - {"NORMAL"}:
                    continue
                name = canonical if canonical in CONCERT_NAMES else name
                if name not in kept:
                    kept.append(name)
            if kept != block:
                data[key] = kept
                changed = True
    return changed


def _coerce_auto_pop_amount(value: Any) -> int:
    try:
        return max(1, int(value))
    except Exception:
        return 1


def _normalize_auto_pop_buff_map(raw: Any) -> dict[str, list[Any]]:
    normalized: dict[str, list[Any]] = {
        buff_name: [False, 1] for buff_name in DEFAULT_AUTO_POP_BUFFS
    }
    if not isinstance(raw, dict):
        return normalized

    for buff_name, buff_value in raw.items():
        if not isinstance(buff_name, str) or not buff_name.strip():
            continue

        enabled = False
        amount = 1
        if isinstance(buff_value, (list, tuple)):
            if len(buff_value) >= 1:
                enabled = bool(buff_value[0])
            if len(buff_value) >= 2:
                amount = _coerce_auto_pop_amount(buff_value[1])
        elif isinstance(buff_value, dict):
            enabled = bool(buff_value.get("enabled", False))
            amount = _coerce_auto_pop_amount(buff_value.get("amount", 1))
        else:
            enabled = bool(buff_value)

        # Auto-register custom items not in DEFAULT_AUTO_POP_BUFFS
        if buff_name not in normalized:
            normalized[buff_name] = [False, 1]

        normalized[buff_name] = [enabled, amount]

    return normalized


def _normalize_auto_pop_order(raw_order: Any, buffs: dict[str, list[Any]]) -> list[str]:
    """Return a unique, complete item order while preserving manual choices."""
    order = []
    if isinstance(raw_order, list):
        for name in raw_order:
            if isinstance(name, str) and name in buffs and name not in order:
                order.append(name)
    for name in buffs:
        if isinstance(name, str) and name not in order:
            order.append(name)
    return order


def normalize_auto_pop_biomes(
    config_data: dict[str, Any],
    biome_names: list[str] | None = None,
) -> dict[str, dict[str, Any]]:
    names: list[str] = []
    seen: set[str] = set()

    if biome_names:
        for biome_name in biome_names:
            if is_real_biome_name(biome_name) and biome_name not in seen:
                seen.add(biome_name)
                names.append(biome_name)

    biome_counts = config_data.get("biome_counts", {})
    if isinstance(biome_counts, dict):
        for biome_name in biome_counts.keys():
            if is_real_biome_name(biome_name) and biome_name not in seen:
                seen.add(biome_name)
                names.append(biome_name)

    biome_notifier = config_data.get("biome_notifier", {})
    if isinstance(biome_notifier, dict):
        for biome_name in biome_notifier.keys():
            if is_real_biome_name(biome_name) and biome_name not in seen:
                seen.add(biome_name)
                names.append(biome_name)

    for biome_name in DEFAULT_AUTO_POP_BIOMES:
        if biome_name not in seen:
            seen.add(biome_name)
            names.append(biome_name)

    raw_auto_pop_biomes = config_data.get("auto_pop_biomes", {})
    if isinstance(raw_auto_pop_biomes, dict) and raw_auto_pop_biomes:
        normalized: dict[str, dict[str, Any]] = {}
        for biome_name in names:
            entry = raw_auto_pop_biomes.get(biome_name, {})
            if not isinstance(entry, dict):
                entry = {}
            buffs = _normalize_auto_pop_buff_map(entry.get("buffs", {}))
            normalized[biome_name] = {
                "enabled": bool(entry.get("enabled", False)),
                "buffs": buffs,
                "order": _normalize_auto_pop_order(entry.get("order"), buffs),
            }
        for biome_name, entry in raw_auto_pop_biomes.items():
            if (
                isinstance(biome_name, str)
                and biome_name
                and is_real_biome_name(biome_name)
                and biome_name not in normalized
            ):
                if not isinstance(entry, dict):
                    entry = {}
                buffs = _normalize_auto_pop_buff_map(entry.get("buffs", {}))
                normalized[biome_name] = {
                    "enabled": bool(entry.get("enabled", False)),
                    "buffs": buffs,
                    "order": _normalize_auto_pop_order(entry.get("order"), buffs),
                }
        return normalized

    rare_template = _normalize_auto_pop_buff_map(config_data.get("auto_buff_glitched", {}))
    non_rare_template = _normalize_auto_pop_buff_map(config_data.get("auto_buff_individual_biome", {}))
    non_rare_enabled = bool(config_data.get("auto_pop_individual_biomes", False))
    non_rare_list = config_data.get("individual_biome_pop_list", {})
    if not isinstance(non_rare_list, dict):
        non_rare_list = {}

    normalized: dict[str, dict[str, Any]] = {}
    for biome_name in names:
        if biome_name in RARE_BIOMES:
            enabled = bool(config_data.get(f"auto_pop_{biome_name.lower()}", False))
            buffs = copy.deepcopy(rare_template)
            if biome_name == "CYBERSPACE" and bool(config_data.get("cyberspace_only_warp", False)):
                for buff_name in list(buffs.keys()):
                    if buff_name not in {"Warp Potion", "Transcendent Potion"}:
                        buffs[buff_name][0] = False
        else:
            enabled = non_rare_enabled and bool(non_rare_list.get(biome_name, False))
            buffs = copy.deepcopy(non_rare_template)

        normalized[biome_name] = {
            "enabled": enabled,
            "buffs": buffs,
            "order": _normalize_auto_pop_order(None, buffs),
        }

    return normalized

def get_config_file() -> Path:
    return APPDATA_CONFIG


# Backup file priority order (first existing with content wins during recovery)
BACKUP_FILENAMES = (
    "config.json.last_good",
    "config.json.bak2",
    "config.json.bak",
    "config.json.before_restore",
    "config.json.migration_backup",
)


def _try_read_json_lenient(path: Path) -> dict | None:
    """Read JSON file, deduplicating keys (last wins). Returns None on any error."""
    if not path or not path.exists():
        return None
    try:
        raw = path.read_text(encoding="utf-8-sig").strip()
        if not raw:
            return None
        decoder = json.JSONDecoder()
        obj, _ = decoder.raw_decode(raw)
        if isinstance(obj, dict):
            return obj
        return None
    except Exception:
        return None


def _safe_backup(path: Path, suffix: str = ".preserve") -> None:
    """Move a file to a backup name without overwriting anything."""
    if not path or not path.exists():
        return
    target = path.with_name(path.name + suffix)
    if target.exists():
        # Don't overwrite an existing backup
        return
    try:
        path.rename(target)
    except Exception:
        try:
            import shutil
            shutil.copy2(path, target)
            path.unlink()
        except Exception:
            pass


def _write_config(path: Path, cfg: dict, *, keep_last_good: bool = True) -> None:
    """Write JSON atomically, optionally keeping a copy of the previous file."""
    from .coordinates import minimized_window_origin

    payload = json.dumps(cfg, indent=4, ensure_ascii=False) + "\n"
    try:
        if keep_last_good:
            previous = _try_read_json_lenient(path)
            if previous == cfg and path.read_text(encoding="utf-8") == payload:
                return
            if previous and previous != cfg and not any(
                isinstance(value, (list, tuple)) and len(value) in (2, 4)
                and minimized_window_origin(*value[:2])
                for value in previous.values()
            ):
                import shutil as _shutil
                _shutil.copy2(path, path.with_name(path.name + ".last_good"))
    except Exception:
        pass
    fd, tmp = _tempfile.mkstemp(prefix="config_", suffix=".tmp", dir=path.parent)
    try:
        with _os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(payload)
            stream.flush()
            _os.fsync(stream.fileno())
        _os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _restore_config(path: Path) -> dict:
    from .defaults import get_default_config

    for name in BACKUP_FILENAMES:
        backup = _try_read_json_lenient(path.with_name(name))
        if backup:
            _safe_backup(path, ".broken_preserved")
            _write_config(path, backup, keep_last_good=False)
            return backup
    portable = (_try_read_json_lenient(EXE_CONFIG)
                if sys.platform != "linux"
                and not path.exists() and EXE_CONFIG != path else None)
    data = portable or get_default_config()
    if not portable:
        data["_calibration_source"] = "preset"
        data["_calibration_reference_rect"] = [0, 0, 1920, 1080]
    _safe_backup(path, ".broken_preserved")
    _write_config(path, data, keep_last_good=False)
    return data


def ensure_workspace_files() -> None:
    APPDATA_BASE.mkdir(parents=True, exist_ok=True)
    for folder in ("resources", "paths", "logs", "images"):
        (APPDATA_BASE / folder).mkdir(exist_ok=True)
    if sys.platform != 'linux' and not getattr(sys, 'frozen', False):
        DEV_CONFIG_DIR.mkdir(exist_ok=True)

    with _config_lock:
        path = get_config_file()
        if not path.exists():
            _restore_config(path)


def sync_config() -> dict[str, Any]:
    data = load_config()
    save_config(data)
    return data


def load_config() -> dict[str, Any]:
    ensure_workspace_files()
    with _config_lock:
        path = get_config_file()
        current = _try_read_json_lenient(path)
        if not current:
            current = _restore_config(path)
        return _backfill_and_normalize(current, persist=True)


def normalize_webhook_join_restrictions(value) -> list[str]:
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(url.strip() for url in value if isinstance(url, str) and url.strip()))


def is_discord_webhook_url(value) -> bool:
    """Check a Discord destination before sending anything. Keep stored URLs intact."""
    import re
    return isinstance(value, str) and bool(re.fullmatch(
        r"https://(?:discordapp\.com|(?:canary\.|ptb\.)?discord\.com)"
        r"/api/(?:v[0-9]+/)?webhooks/[0-9]+/(?!\.{1,2}(?:/|\?|$))[a-zA-Z0-9_.-]+/?(?:\?[^\s#\\]*)?",
        value.strip(), re.IGNORECASE | re.ASCII,
    ))


def parse_webhook_urls(value) -> list[str]:
    if isinstance(value, str):
        source = value.strip()
        try:
            value = json.loads(source) if source.startswith("[") else [source]
        except ValueError:
            value = [source]
    return normalize_webhook_join_restrictions(value)


def _backfill_and_normalize(data: dict, *, persist: bool = False) -> dict:
    """Add missing defaults while preserving legacy user settings.

    `persist` controls whether the normalized result is written back to the
    user's config file. It is OFF by default ON PURPOSE: this helper is also
    used with throw-away data (defaults, imported profiles, test harnesses),
    and writing that back would overwrite the user's real config. Only
    `load_config` — which reads the actual file — may persist.
    """
    if not isinstance(data, dict):
        return {}
    retired_removed = _remove_retired_config_keys(data)
    retired_removed = _normalize_biome_keys(data) or retired_removed
    urls = parse_webhook_urls(data.get("webhook_urls")) or parse_webhook_urls(data.get("webhook_url"))
    data["webhook_urls"] = urls
    data["webhook_url"] = list(urls)
    data["webhook_rare_join_only_urls"] = normalize_webhook_join_restrictions(data.get("webhook_rare_join_only_urls"))
    data["webhook_disabled_urls"] = normalize_webhook_join_restrictions(data.get("webhook_disabled_urls"))
    if "enable_auto_obby" in data:
        data.setdefault("enable_obby_path", data["enable_auto_obby"])
    calibrations_added = False
    merchant_items_added = False
    try:
        from .defaults import (BS_PRESETS, get_default_config, normalize_panel_effect_quality, normalize_sol_book_cache_mb,
                               normalize_game_load_seconds, normalize_crafting_settings, normalize_panel_sound_volume)
        for key, default in get_default_config().items():
            is_calibration = (isinstance(default, (list, tuple)) and len(default) in (2, 4)
                              and all(type(part) in (int, float) for part in default))
            if is_calibration:
                saved = data.get(key)
                # A zero point/region is an explicit unset marker, not a missing value.
                if saved is None or saved in ("", [], ()):
                    if key == "merchant_leave_button":
                        from .merchant import legacy_merchant_leave_point
                        data[key] = legacy_merchant_leave_point(data)
                    elif key.startswith("bs_"):
                        rect = data.get("_calibration_reference_rect")
                        known = (isinstance(rect, (list, tuple)) and len(rect) == 4 and all(type(n) is int for n in rect)
                                 and str(data.get("calibration_preset_scale", "100%")) == "100%")
                        preset = BS_PRESETS.get(tuple(rect), {}) if known else {}
                        data[key] = list(preset.get(key, [0] * len(default)))
                    elif key == "memory_match_start_close_button":
                        rect = data.get("_calibration_reference_rect")
                        # New point only: use literal coordinates for a known reference area.
                        options = {(0, 0, 1920, 1080): [1233, 455],
                                   (0, 23, 1920, 1017): [1233, 448],
                                   (0, 23, 1920, 1009): [1233, 444]}
                        valid_rect = isinstance(rect, (list, tuple)) and len(rect) == 4 and all(type(n) is int for n in rect)
                        data[key] = options.get(tuple(rect), [0, 0]) if valid_rect and str(data.get("calibration_preset_scale", "100%")) == "100%" else [0, 0]
                    else:
                        data[key] = default
                    calibrations_added = True
            elif key == "Mari_Items" and isinstance(data.get(key), dict):
                for name, selection in default.items():
                    if name not in data[key]:
                        data[key][name] = selection
                        merchant_items_added = True
            else:
                data.setdefault(key, default)
        data["sol_book_media_cache_mb"] = normalize_sol_book_cache_mb(data["sol_book_media_cache_mb"])
        data["panel_effect_quality"] = normalize_panel_effect_quality(data["panel_effect_quality"])
        data["panel_sounds_enabled"] = data["panel_sounds_enabled"] is True
        data["panel_sound_volume"] = normalize_panel_sound_volume(data["panel_sound_volume"])
        data["reconnect_game_wait_seconds"] = normalize_game_load_seconds(data.get("reconnect_game_wait_seconds"))
        normalize_crafting_settings(data)
        from .biome_selector import duration_minutes, target_drive
        data["bs_drive"] = target_drive(data.get("bs_drive"))
        data["bs_duration"] = str(duration_minutes(data.get("bs_duration")))
        data["biome_selector"] = data.get("biome_selector") is True
        data["fishing_use_bs_every_x_fish"] = data.get("fishing_use_bs_every_x_fish") is True
    except Exception:
        pass
    try:
        data["auto_pop_biomes"] = normalize_auto_pop_biomes(data)
    except Exception:
        pass
    try:
        _merge_new_biome_notifier_entries(data, persist=persist)
    except Exception:
        pass
    # Biome spawn icons now ship with this repository (assets/biome_icons/)
    # and are served from the project's own CDN. Configs saved before the
    # switch still point at OysterDetector / Noteab-Macro, so those URLs are
    # rewritten here. A URL the user typed themselves is never touched.
    icons_migrated = False
    try:
        from .biome_icons import migrate_legacy_icon_urls
        overrides = data.get("custom_biome_overrides")
        if not isinstance(overrides, dict):
            # No overrides at all (fresh config or an old one that stored
            # nothing) — start from the shipped defaults.
            overrides = {}
            data["custom_biome_overrides"] = overrides
            icons_migrated = True
        if migrate_legacy_icon_urls(overrides):
            icons_migrated = True
            # Biomes added after the user's config was written (Incinerator,
            # Lost Forest, The Radiant Forest) have no override entry yet —
            # without one they would fall back to the Fandom image host,
            # which Discord cannot fetch. Existing entries are never
            # overwritten, so a hand-tuned icon stays.
            for biome_name, entry in _default_biome_icon_overrides().items():
                if biome_name in overrides:
                    continue
                overrides[biome_name] = dict(entry)
                icons_migrated = True
    except Exception:
        pass
    try:
        if _migrate_music_player_favorites(data):
            icons_migrated = True
    except Exception:
        pass
    if retired_removed or icons_migrated or calibrations_added or merchant_items_added:
        if persist:
            try:
                _write_config(get_config_file(), data)
            except Exception:
                pass
    # Migration bookkeeping: every applied migration bumps the revision, so
    # the log tells which changes a given config already went through.
    try:
        if _apply_config_migration_revision(data):
            if persist:
                try:
                    _write_config(get_config_file(), data)
                except Exception:
                    pass
    except Exception:
        pass
    return data


def _migrate_music_player_favorites(data: dict) -> bool:
    """Older builds stored only the file id of a starred track. The player
    needs the whole track (title + url) to play it, so the id is resolved
    against the bundled wiki snapshot. Unknown ids are dropped.
    """
    player = data.get("music_player")
    if not isinstance(player, dict):
        return False
    favorites = player.get("favorites")
    if not isinstance(favorites, list):
        return False
    changed = False
    # Older builds stored only the file id of a starred track. The player
    # needs the whole track (title + url) to play it, so the id is resolved
    # against the bundled wiki snapshot. Unknown ids are dropped.
    if favorites and not all(isinstance(item, dict) and item.get("url") for item in favorites):
        catalogue = _music_track_catalogue()
        resolved = []
        for item in favorites:
            if isinstance(item, dict) and item.get("url"):
                resolved.append(item)
                continue
            track = catalogue.get(str(item or "").strip())
            if track:
                resolved.append(track)
            changed = True
        player["favorites"] = resolved
        favorites = resolved
    # The playlist may only contain tracks the user actually collected.
    known = {t.get("id") for t in favorites if isinstance(t, dict)}
    playlist = player.get("playlist")
    if isinstance(playlist, list):
        wanted = [str(i) for i in playlist]
        cleaned = [i for i in wanted if i in known]
        if cleaned != wanted:
            player["playlist"] = cleaned
            changed = True
    return changed


def _music_track_catalogue() -> dict:
    """file id -> track, built from the bundled wiki snapshot."""
    import os as _os
    base = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)))
    out: dict = {}
    for fn, source in (("auras_fandom.json", "aura"), ("biomes_fandom.json", "biome")):
        path = _os.path.join(base, fn)
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            continue
        for key, entry in (data or {}).items():
            if not isinstance(entry, dict):
                continue
            url = entry.get("music_url")
            if not url:
                continue
            file_name = str(entry.get("music_file") or entry.get("music_name") or "").strip()
            if not file_name:
                continue
            out.setdefault(file_name, {
                "id": file_name,
                "title": file_name,
                "url": url,
                "source": source,
                "source_name": str(entry.get("name") or key),
            })
    return out


#: Config migrations, oldest first. The number is the revision the config
#: carries afterwards; a config that already has it is left alone.
CONFIG_MIGRATIONS: tuple[tuple[int, str], ...] = (
    (1, "webhook_url -> webhook_urls"),
    (2, "retired keys removed"),
    (3, "biome icon URLs moved to the project CDN"),
    (4, "biome overrides completed with the new biomes"),
    (5, "last_applied_release (update prompt)"),
    (6, "music player favourites carry the whole track"),
    (7, "normalize webhook destinations and keep disabled destinations"),
)

#: Key that holds the revision of the last applied migration.
CONFIG_MIGRATION_KEY = "config_migration_revision"


def _apply_config_migration_revision(data: dict) -> bool:
    """Record the migration revision in the config. Returns True on change."""
    if not isinstance(data, dict):
        return False
    try:
        current = int(data.get(CONFIG_MIGRATION_KEY) or 0)
    except (TypeError, ValueError):
        current = 0
    latest = CONFIG_MIGRATIONS[-1][0] if CONFIG_MIGRATIONS else 0
    if current >= latest:
        return False
    notes = [note for rev, note in CONFIG_MIGRATIONS if rev > current]
    data[CONFIG_MIGRATION_KEY] = latest
    try:
        print(f"[Config] Applied migration revision {current} -> {latest}: " + "; ".join(notes))
    except Exception:
        pass
    return True


def _config_migration_notes() -> list[str]:
    """Human readable list of the migrations a config has gone through."""
    try:
        path = get_config_file()
        if not path.exists():
            return []
        current = int(json.loads(path.read_text(encoding="utf-8")).get(CONFIG_MIGRATION_KEY) or 0)
    except Exception:
        current = 0
    return [note for rev, note in CONFIG_MIGRATIONS if rev <= current]


def _default_biome_icon_overrides() -> dict:
    """Default biome icon overrides (colors + CDN icon URLs).

    Lives here instead of in `mixin_config.py` so `config.py` stays free of
    import cycles (`mixin_config` imports `config`).
    """
    from .biome_icons import default_biome_overrides
    return default_biome_overrides()


# Default biome notifier entries — all biomes the macro knows about.
# New entries added here will be auto-merged into existing user configs.
_DEFAULT_BIOME_NOTIFIER_ENTRIES: dict[str, str] = {
    "CORRUPTION": "Message", "CYBERSPACE": "Message", "DREAMSPACE": "Message",
    "GLITCHED": "Message", "HELL": "Message", "NORMAL": "Message", "NULL": "Message",
    "RAINY": "Message", "SAND STORM": "Message", "SNOWY": "Message",
    "STARFALL": "Message", "WINDY": "Message", "HEAVEN": "Message",
    "AURORA": "Message", "EGGLAND": "Message", "BLAZING SUN": "Message",
    "PUMPKIN MOON": "Message", "GRAVEYARD": "Message", "BLOOD RAIN": "Message",
    "SINGULARITY": "Message",
    "THE HYPERSPACE REALM": "Message", "\u8d64\u3044\u6e80\u6708": "Message",
    "THE NULL'S EXISTENCE": "Message", "THE CITADEL OF ORDERS": "Message",
}


def _merge_new_biome_notifier_entries(data: dict, *, persist: bool = False) -> None:
    """Add any biomes from the default list that are missing in the user's biome_notifier.

    `persist` must stay False for throw-away dicts (defaults, imports, tests):
    this helper used to write the file unconditionally, which let a synthetic
    config overwrite the real one.
    """
    biome_notifier = data.get("biome_notifier")
    if not isinstance(biome_notifier, dict):
        biome_notifier = {}
        data["biome_notifier"] = biome_notifier
    changed = False
    for biome_name, mode in _DEFAULT_BIOME_NOTIFIER_ENTRIES.items():
        if biome_name not in biome_notifier:
            biome_notifier[biome_name] = mode
            changed = True
    if changed and persist:
        try:
            _write_config(get_config_file(), data)
        except Exception:
            pass

def replace_config(settings: dict[str, Any], *, backup=False) -> str:
    """Switch profiles without inheriting keys from the previous one."""
    with _config_lock:
        path = get_config_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        backup_name = ""
        if backup and path.exists():
            previous = _try_read_json_lenient(path)
            if not previous:
                raise ValueError("The current settings could not be backed up.")
            copy = path.with_name("config.backup-latest.json")
            _write_config(copy, previous, keep_last_good=False)
            backup_name = str(copy)
        _write_config(path, settings)
        return backup_name


def save_config(config_data: dict[str, Any]) -> bool:
    with _config_lock:
        try:
            config_file = get_config_file()
            current_config = _try_read_json_lenient(config_file)
            if not current_config:
                config_file.parent.mkdir(parents=True, exist_ok=True)
                current_config = _restore_config(config_file)
            merged = {**current_config, **config_data}
            _remove_retired_config_keys(merged)
            merged["auto_pop_biomes"] = normalize_auto_pop_biomes(merged)
            if merged != current_config:
                _write_config(config_file, merged)
            return True
        except Exception as e:
            print(f"Failed to save config: {e}")
            return False
