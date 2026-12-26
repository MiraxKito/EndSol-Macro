"""
Custom path manager for EndSol Macro.

Allows users to record and save custom walk paths that override default paths
for specific features (Quest Board, Memory Match, Eden, Obby, etc.).

Custom paths are stored in custom_paths/ directory and take priority over
the default paths/ directory.
"""

import json
import math
import tempfile
import os
import sys
import time
from pathlib import Path
from typing import Any

MIN_ROUTE_JUMP_HOLD = 0.10

CUSTOM_PATHS_DIR = Path(os.environ.get("LOCALAPPDATA", os.path.expanduser("~"))) / "EndSolMacro" / "custom_paths"


def _default_paths_dir() -> Path:
    """
    Locate the bundled default paths/ directory.

    The exe/launcher chdirs into the app-data folder and copies the bundled
    default path files there at startup (see initialize_paths_and_files), so
    the runtime CWD/paths is checked first; the source tree (biome_tracker/../
    paths) is the fallback for development runs.
    """
    candidates = [
        Path(os.getcwd()) / "paths",
        Path(__file__).resolve().parent.parent / "paths",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


DEFAULT_PATHS_DIR = _default_paths_dir()
BUNDLED_PATHS_DIR = Path(__file__).resolve().parent.parent / "paths"

# Map of feature keys to their default path filenames
FEATURE_PATH_MAP = {
    "memory_match": "memory_match.json",
    "fishing": "fishing.json",
    "quest_board": "quest_board.json",
    "obby": "obby.json",
    "eden": "eden.json",
    "potion_station": "potion_station.json",
    "jake_workshop": "jake_workshop.json",
}

FEATURE_LABELS = {
    "memory_match": "Memory Match",
    "quest_board": "Quest Board",
    "obby": "Obby",
    "eden": "Eden Path",
    "fishing": "Fishing Spot",
    # Potion Crafting (partial occupancy): walk to the crafting station
    # (Stella). The bundled default is paths/potion_station.json (recorded
    # by the owner). The way back is a character reset, not a walk.
    "potion_station": "Potion Crafting Station",
    "jake_workshop": "Jake's Workshop",
}


def _ensure_dirs():
    CUSTOM_PATHS_DIR.mkdir(parents=True, exist_ok=True)


# One recording per feature. The recorder stamps the walk-speed mode
# (recorded_nonvip) and playback stretches/compresses the timing, so the old
# VIP / Non-VIP split produced two half-used entries for the same thing.
_LEGACY_FEATURE_ALIASES = {"memory_match_nonvip": "memory_match"}


def normalize_feature_name(feature: str) -> str:
    """Map retired feature keys onto the single current key."""
    key = str(feature or "")
    return _LEGACY_FEATURE_ALIASES.get(key, key)


def _client_rect_now() -> tuple[int, int, int, int] | None:
    """The Roblox client area on the screen right now."""
    try:
        from .coordinates import get_client_rect_screen
        return get_client_rect_screen()
    except Exception:
        return None


def refit_path_events(events: list[dict], meta: dict | None, *, current=None) -> list[dict]:
    """Move the mouse coordinates of a recorded path onto the current client
    area, so a path from another resolution does not drag the camera away.
    The walk itself is keyboard only and stays as it is.
    """
    if not isinstance(events, list) or not isinstance(meta, dict):
        return events
    rect = meta.get("client_rect")
    if not (isinstance(rect, (list, tuple)) and len(rect) >= 4):
        return events
    try:
        rx, ry, rw, rh = (int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3]))
    except (TypeError, ValueError):
        return events
    if rw <= 0 or rh <= 0:
        return events
    cur = current or _client_rect_now()
    if not cur:
        return events
    cx, cy, cw, ch = cur
    if (rx, ry, rw, rh) == (cx, cy, cw, ch):
        return events
    out: list[dict] = []
    changed = False
    for ev in events:
        if not isinstance(ev, dict) or not str(ev.get("type", "")).startswith("mouse"):
            out.append(ev)
            continue
        try:
            x = float(ev.get("x", 0))
            y = float(ev.get("y", 0))
        except (TypeError, ValueError):
            out.append(ev)
            continue
        if not math.isfinite(x) or not math.isfinite(y):
            out.append(ev)
            continue
        if (x, y) == (0, 0) and ev.get("type") != "mouse_move":
            out.append(ev)
            continue
        new_ev = dict(ev)
        new_ev["x"] = int(round(cx + ((x - rx) / rw) * cw))
        new_ev["y"] = int(round(cy + ((y - ry) / rh) * ch))
        out.append(new_ev)
        changed = True
    return out if changed else events


def list_custom_paths() -> list[dict[str, Any]]:
    """List all custom paths with metadata."""
    _ensure_dirs()
    result = []
    for f in sorted(CUSTOM_PATHS_DIR.glob("*.json")):
        try:
            with open(f, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            meta = data.get("meta", {})
            result.append({
                "id": f.stem,
                "filename": f.name,
                "feature": normalize_feature_name(meta.get("feature", "")),
                "label": meta.get("label", f.stem),
                "enabled": meta.get("enabled", True),
                "created": meta.get("created", ""),
                "event_count": len(data.get("events", [])),
                "speed_multiplier": meta.get("speed_multiplier", 1.0),
                # None = recorded before VIP/non-VIP stamping existed (legacy).
                "recorded_nonvip": meta.get("recorded_nonvip", None),
                # Free-path auto trigger (paths NOT assigned to a
                # feature): {"enabled": bool, "interval_min": float,
                # "biome": "GLITCHED" | ""}.
                "trigger": dict(meta.get("trigger") or {}),
            })
        except Exception:
            continue
    return result


def _custom_file(path_id: str) -> Path:
    if not path_id or path_id in (".", "..") or any(ch in path_id for ch in "/\\:"):
        raise ValueError("Invalid recording name")
    return CUSTOM_PATHS_DIR / f"{path_id}.json"


def _write_custom_file(filepath: Path, data: dict) -> None:
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=filepath.parent,
                                         suffix=".tmp", delete=False) as file:
            tmp = Path(file.name)
            json.dump(data, file, indent=2)
        os.replace(tmp, filepath)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


def get_custom_path(path_id: str, *, refit: bool = True) -> dict[str, Any] | None:
    _ensure_dirs()
    try:
        data = json.loads(_custom_file(path_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("events"), list):
        return None
    if refit:
        data["events"] = refit_path_events(data["events"], data.get("meta") or {})
    return data


def update_path_meta(path_id: str, **changes) -> dict[str, Any]:
    filepath = _custom_file(path_id)
    data = get_custom_path(path_id, refit=False)
    if not data:
        return {"success": False, "error": "Path not found"}
    meta = data.setdefault("meta", {})
    meta.update(changes)
    _write_custom_file(filepath, data)
    return {"success": True, "trigger": meta.get("trigger", {})}


def save_custom_path(
    path_id: str,
    events: list[dict],
    feature: str = "",
    label: str = "",
    speed_multiplier: float = 1.0,
    recorded_nonvip: bool | None = None,
    created: str = "",
    trigger: dict | None = None,
    client_rect: list | tuple | None = None,
) -> bool:
    """Save a custom path with metadata.

    recorded_nonvip stamps which walk-speed mode (Movements ->
    "Non-VIP movement path") was active while the path was recorded, so
    playback can compensate when the mode differs. None keeps the value
    unset (legacy paths); `created` preserves the original timestamp when
    re-saving an existing path (e.g. on re-assignment). `trigger=None`
    preserves an existing auto-trigger on re-assignment.
    """
    _ensure_dirs()
    filepath = _custom_file(path_id)
    old_meta = (get_custom_path(path_id, refit=False) or {}).get("meta") or {}
    if trigger is None:
        trigger = old_meta.get("trigger") or {}
    meta = {
        **old_meta,
        "feature": normalize_feature_name(feature),
        "label": label or path_id,
        "created": created or datetime_now_iso(),
        "speed_multiplier": speed_multiplier,
    }
    if trigger:
        meta["trigger"] = trigger
    if recorded_nonvip is not None:
        meta["recorded_nonvip"] = bool(recorded_nonvip)
    # the client area the path was recorded on, so a shared path still works
    # on another resolution
    if isinstance(client_rect, (list, tuple)) and len(client_rect) >= 4:
        try:
            meta["client_rect"] = [int(client_rect[0]), int(client_rect[1]),
                                   int(client_rect[2]), int(client_rect[3])]
        except (TypeError, ValueError):
            pass
    data = {
        "meta": meta,
        "events": events,
    }
    try:
        _write_custom_file(filepath, data)
        return True
    except Exception:
        return False


def delete_custom_path(path_id: str) -> bool:
    """Delete a custom path file."""
    _ensure_dirs()
    filepath = _custom_file(path_id)
    if filepath.exists():
        try:
            filepath.unlink()
            return True
        except Exception:
            return False
    return False


def set_path_trigger(path_id: str, enabled: bool = False, interval_min: float = 0.0,
                     biome: str = "", during_fishing: bool = False, order: int = 0) -> dict[str, Any]:
    interval = float(interval_min or 0)
    if not math.isfinite(interval) or interval < 0:
        raise ValueError("Invalid interval")
    return update_path_meta(path_id, trigger={
        "enabled": bool(enabled),
        "interval_min": interval,
        "biome": str(biome or "").strip().upper(),
        "during_fishing": bool(during_fishing),
        "order": int(order),
    })


def list_triggered_paths() -> list[dict[str, Any]]:
    """All custom paths whose AUTO TRIGGER is ON.

    Used by the tracker's custom_paths_loop ticker; interval and biome
    triggers are evaluated there. Paths assigned to a feature are skipped —
    those replay through their own feature instead."""
    out: list[dict[str, Any]] = []
    for cp in list_custom_paths():
        if cp.get("feature") or not cp.get("enabled", True):
            # Assigned paths replay through their own feature; a leftover
            # trigger on them must not double-fire.
            continue
        trig = cp.get("trigger") or {}
        if not trig.get("enabled"):
            continue
        try:
            interval = float(trig.get("interval_min") or 0)
            order = int(trig.get("order") or 0)
        except (TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(interval) or interval < 0:
            continue
        out.append({
            "id": cp["id"],
            "label": cp["label"],
            "feature": cp.get("feature", ""),
            "speed_multiplier": cp.get("speed_multiplier", 1.0),
            "recorded_nonvip": cp.get("recorded_nonvip"),
            "interval_min": interval,
            "biome": str(trig.get("biome") or ""),
            "during_fishing": bool(trig.get("during_fishing")),
            "order": order,
        })
    return sorted(out, key=lambda path: (path["order"], path["id"]))


def load_path_for_feature_meta(feature: str) -> tuple[list[dict], dict | None]:
    """
    Load the path events + meta for a feature, preferring custom paths over
    defaults.

    Priority:
      1. Custom path assigned to this feature (in custom_paths/)
      2. Default path (in paths/)

    There is exactly one recording per feature: the recorder stamps the
    walk-speed mode, and resolve_walk_multiplier() compensates on playback.
    Legacy files still tagged "memory_match_nonvip" are matched through
    normalize_feature_name().
    """
    custom = list_custom_paths()
    wanted = normalize_feature_name(feature)
    ordered = sorted(
        custom,
        key=lambda cp: 0 if cp.get("feature") == wanted else 1,
    )
    for cp in ordered:
        if wanted and cp.get("enabled", True) and normalize_feature_name(cp.get("feature", "")) == wanted:
            data = get_custom_path(cp["id"])
            if data and isinstance(data.get("events"), list) and data["events"]:
                return data["events"], data.get("meta") or {}

    # 2. Fall back to default path
    default_filename = FEATURE_PATH_MAP.get(wanted)
    if not default_filename:
        return [], None

    bundled = BUNDLED_PATHS_DIR / default_filename
    default_file = DEFAULT_PATHS_DIR / default_filename
    if wanted in {"memory_match", "fishing", "potion_station", "eden", "jake_workshop"} or not default_file.is_file():
        if bundled.is_file():
            default_file = bundled
    if not default_file.exists():
        return [], None

    try:
        with open(default_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            events = data.get("events", []) if isinstance(data.get("events"), list) else []
        else:
            events = []
        # The mouse moves of the bundled paths are moved onto the current
        # client area, so they still line up on another resolution.
        meta = (data.get("meta") or {}) if isinstance(data, dict) else {}
        return refit_path_events(events, meta), ({**meta, "bundled": True} if "recorded_nonvip" in meta else None)
    except Exception:
        return [], None


def load_path_for_feature(feature: str) -> list[dict]:
    """Load just the path events for a feature (see load_path_for_feature_meta)."""
    events, _meta = load_path_for_feature_meta(feature)
    return events


# Empirical walk-speed ratio between non-VIP and VIP characters. Bundled
# default paths were recorded on a VIP account, so non-VIP playback
# stretches timing by this factor (see fishing.NON_VIP_WALK_SPEED_MULTIPLIER).
NONVIP_STRETCH = 1.22


def resolve_walk_multiplier(meta: dict | None, non_vip_now: bool) -> float | None:
    """
    Timing multiplier to apply to a custom path right now.

    - Path stamped recorded_nonvip == non_vip_now -> 1.0 (as recorded).
    - Recorded on VIP, playing non-VIP -> stretch (1.22).
    - Recorded on non-VIP, playing VIP -> compress (1/1.22).
    - None (legacy path without the stamp) -> callers fall back to the old
      behavior (stretch when non-VIP is on).
    """
    if not isinstance(meta, dict):
        return None
    rec = meta.get("recorded_nonvip", None)
    if rec is None:
        return None
    rec = bool(rec)
    if rec == bool(non_vip_now):
        return 1.0
    return NONVIP_STRETCH if non_vip_now else 1.0 / NONVIP_STRETCH


def current_non_vip_setting() -> bool:
    """Read non_vip_movement_path from the live tracker config, if available."""
    try:
        from . import core as _core
        for obj in vars(_core).values():
            if hasattr(obj, "config") and isinstance(obj.config, dict):
                return bool(obj.config.get("non_vip_movement_path", False))
    except Exception:
        pass
    return False


def load_path_for_feature_with_vip(feature: str, has_vip: bool = True) -> list[dict]:
    """
    Load path with VIP awareness. For features that have separate VIP/default
    paths, this handles the selection. Custom paths always take priority.
    """
    # Custom paths always win
    custom = list_custom_paths()
    for cp in custom:
        if cp.get("enabled", True) and cp.get("feature") == feature:
            data = get_custom_path(cp["id"])
            if data and isinstance(data.get("events"), list) and data["events"]:
                return data["events"]

    # Fall back to default
    default_filename = FEATURE_PATH_MAP.get(feature)
    if not default_filename:
        return []

    default_file = DEFAULT_PATHS_DIR / default_filename
    if not default_file.exists():
        return []

    try:
        with open(default_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            events = data.get("events", []) if isinstance(data.get("events"), list) else []
        else:
            events = []
        return refit_path_events(events, (data.get("meta") or {}) if isinstance(data, dict) else {})
    except Exception:
        return []


def replay_custom_events(events, rect, can_run, walk_multiplier=1.0, *, input_devices=None) -> bool:
    import sys
    if sys.platform == "linux":
        from ports.linux.inputs import autoit, keyboard
    else:
        import autoit
        import keyboard
    from .coordinates import valid_client_point

    if input_devices is not None:autoit,keyboard=input_devices
    keys = set()
    buttons = set()
    point = None
    jump_pressed_at = None
    playback_at = time.perf_counter()
    try:
        rows = [(float(event["t"]), event) for event in events]
        rows.sort(key=lambda row: row[0])
        if not rows or any(not math.isfinite(stamp) or stamp < 0 for stamp, _ in rows):
            return False
        last = rows[0][0]
        for stamp, event in rows:
            kind = event.get("type")
            raw_key = str(event.get("key", "")).lower()
            key = "space" if raw_key == " " or raw_key.strip() == "spacebar" else raw_key.strip()
            moving = bool(keys.intersection({"w", "a", "s", "d"}))
            playback_at += (stamp - last) * (walk_multiplier if moving else 1)
            last = stamp
            if kind in {"key_down", "key_up"}:
                if not key or "+" in key or key in {"f1", "f2", "f3", "f4", "windows", "left windows", "right windows"}:
                    continue
                if (kind == "key_down") == (key in keys):
                    continue
            left = playback_at - time.perf_counter()
            # Python 3.10's Windows sleep can round up by a full timer tick.
            while left > 0.020:
                if not can_run():
                    return False
                time.sleep(min(left - 0.017, 0.03))
                left = playback_at - time.perf_counter()
            while left > 0:
                time.sleep(0)
                left = playback_at - time.perf_counter()
            if not can_run():
                return False
            if kind == "key_down":
                keyboard.press(key)
                keys.add(key)
                if key == "space":
                    jump_pressed_at = time.perf_counter()
            elif kind == "key_up":
                if key == "space" and jump_pressed_at is not None:
                    wait_started = time.perf_counter()
                    hold_until = jump_pressed_at + MIN_ROUTE_JUMP_HOLD
                    while (left := hold_until - time.perf_counter()) > 0:
                        if not can_run():
                            return False
                        time.sleep(min(left, 0.02))
                    playback_at += time.perf_counter() - wait_started
                    if not can_run():
                        return False
                    jump_pressed_at = None
                keyboard.release(key)
                keys.remove(key)
            elif kind in {"mouse_move", "mouse_down", "mouse_up", "mouse_wheel"}:
                coordinates = (int(event.get("x", 0)), int(event.get("y", 0)))
                if kind == "mouse_move" or coordinates != (0, 0):
                    point = coordinates
                if not valid_client_point(point, rect):
                    return False
                autoit.mouse_move(*point, speed=1)
                if not can_run() or tuple(autoit.mouse_get_pos()) != point:
                    return False
                btn = str(event.get("button") or "").lower()
                if kind == "mouse_down" and btn in {"left", "right", "middle"} and btn not in buttons:
                    autoit.mouse_down(btn)
                    buttons.add(btn)
                elif kind == "mouse_up" and btn in buttons:
                    autoit.mouse_up(btn)
                    buttons.remove(btn)
                elif kind == "mouse_wheel":
                    delta = int(event.get("delta") or 0)
                    if delta:
                        autoit.mouse_wheel("up" if delta > 0 else "down", abs(delta))
        return True
    except (OSError, ValueError, TypeError, KeyError):
        return False
    finally:
        for key in keys:
            try:
                keyboard.release(key)
            except Exception:
                pass
        for button in buttons:
            try:
                autoit.mouse_up(button)
            except Exception:
                pass


def save_recording_as_custom(
    events: list[dict],
    name: str,
    feature: str = "",
    speed_multiplier: float = 1.0,
    recorded_nonvip: bool | None = None,
    client_rect: list | tuple | None = None,
) -> str:
    """
    Save a recording as a custom path. Returns the path_id.
    Used by the recorder to save directly to custom_paths/ instead of recorded_files/.
    recorded_nonvip stamps the walk-speed mode that was active while recording.
    client_rect is the Roblox client area the recording was made on.
    """
    path_id = _sanitize_id(name)
    if not save_custom_path(
        path_id=path_id,
        events=events,
        feature=feature,
        label=name,
        speed_multiplier=speed_multiplier,
        recorded_nonvip=recorded_nonvip,
        client_rect=client_rect,
    ):
        raise OSError("Could not save the recording")
    return path_id


def _sanitize_id(name: str) -> str:
    """Sanitize a name to be a safe filename."""
    import re
    s = re.sub(r"[^a-zA-Z0-9_\-]", "_", name.strip())
    s = re.sub(r"_+", "_", s).strip("_")
    return s.lower() or f"path_{int(time.time())}"


def datetime_now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()
