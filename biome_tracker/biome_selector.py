"""Biome Selector: identify the owned panel and a uniquely readable Drive before input."""
from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata


DRIVES = {
    "Raging Gale Drive": "WINDY",
    "Chilling Frost Drive": "SNOWY",
    "Abyss Curse Drive": "RAINY",
    "Golden Dune Drive": "SAND STORM",
    "Infernal Flame Drive": "HELL",
    "Radiant Star Drive": "STARFALL",
    "Angelic Hymn Drive": "HEAVEN",
    "Corrupt Ruin Drive": "CORRUPTION",
    "Unknown Void Drive": "NULL",
}
REGIONS = ("bs_charge_region", "bs_drive_list_region", "bs_selected_region", "bs_confirm_region",
           "bs_confirm_charge_region")
POINTS = ("bs_close_button", "bs_confirm_close_button", "bs_confirm_button")
READY_LABEL = "BIOME SELECTOR IS READY TO BE USED"
QUESTION = "Are you sure?"


def duration_minutes(value):
    try:
        return max(60, min(1440, int(value)))
    except (TypeError, ValueError, OverflowError):
        return 60


def target_drive(value):
    return value if isinstance(value, str) and value in DRIVES else ""


def at_selected_biome(config, label, fishing):
    enabled = config.get("fishing_use_bs_every_x_fish" if fishing else "biome_selector")
    target = target_drive(config.get("bs_drive"))
    return bool(enabled is True and target and DRIVES[target] == str(label or "").strip().upper())


def biome_allowed(config, label, biome_data, rare_biomes):
    target = target_drive(config.get("bs_drive"))
    label = str(label or "").upper().strip()
    return bool(target and label and (label == "NORMAL" or biome_data.get(label, {}).get("category") in ("weather", "biome"))
                and label != DRIVES[target] and label not in rare_biomes
                and label not in (config.get("disabled_biomes_br_sc") or []))


def _caption(text):
    if not isinstance(text, str):
        return ""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return " ".join(re.findall(r"[a-z0-9]+", plain.casefold()))


_TITLES = {_caption(name): name for name in DRIVES}
# Exact observed readings of the outline font, not a fuzzy match to a similar item.
_TITLES.update({
    "infernal flane drive": "Infernal Flame Drive",
    "infernal flare drive": "Infernal Flame Drive",
    "jkown void drive": "Unknown Void Drive",
    "jokoown void drive": "Unknown Void Drive",
    "ramirtll gale drive": "Raging Gale Drive",
})


def drive_name(text):
    return _TITLES.get(_caption(text))


def charge_state(text):
    """Return (state, percent). An unreadable bar is never treated as ready."""
    if not isinstance(text, str) or not text.strip():
        return "unknown", None
    percentages = {int(p) for p in re.findall(r"(?<![0-9])([0-9]{1,3})\s*%", text)}
    if len(percentages) > 1 or any(p > 100 for p in percentages):
        return "unknown", None
    percent = next(iter(percentages), None)
    if percent is not None and percent < 100:
        return "charging", percent
    if "recharging" in _caption(text):
        return "charging", percent
    if _caption(text) == _caption(READY_LABEL):
        return "ready", percent
    return "unknown", percent


def outline_text(image, threshold=165):
    """Fill thin glyph outlines in a calibrated crop and remove long borders."""
    import cv2
    import numpy as np
    from PIL import Image

    source = np.asarray(image.convert("RGB")).max(axis=2)
    mask = (source >= threshold).astype(np.uint8) * 255
    border = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((1, max(2, image.width // 4)), np.uint8))
    mask = cv2.bitwise_and(mask, cv2.bitwise_not(border))
    contours, hierarchy = cv2.findContours(mask, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    filled = np.zeros_like(mask)
    if hierarchy is None:
        return Image.fromarray(255-filled).convert("RGB")
    hierarchy = hierarchy[0]
    for i, contour in enumerate(contours):
        parent, depth = i, 0
        while hierarchy[parent][3] >= 0:
            parent = hierarchy[parent][3]
            depth += 1
        _, _, width, height = cv2.boundingRect(contours[parent])
        if width > image.width // 3 or height < 2:
            continue
        if depth == 0:
            cv2.drawContours(filled, contours, i, 255, -1)
        elif depth >= 3 and depth % 4 == 3:
            cv2.drawContours(filled, contours, i, 0, -1)
    return Image.fromarray(255-filled).convert("RGB")


def drive_rows(image):
    """Return fully visible row crops inferred from long horizontal borders."""
    import cv2
    import numpy as np

    width, height = image.size
    if width < 50 or height < 20:
        return ()
    source = np.asarray(image.convert("RGB")).max(axis=2)
    mask = (source >= 100).astype(np.uint8) * 255
    borders = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((1, width // 2), np.uint8))
    indices = np.flatnonzero((borders > 0).sum(axis=1) > width * .7)
    groups = np.split(indices, np.flatnonzero(np.diff(indices) > 1) + 1)
    centers = [round(float(np.mean(g))) for g in groups if len(g)]
    if len(centers) < 2:
        return ()
    gaps = sorted(y-x for x,y in zip(centers, centers[1:]) if y-x >= 4)
    if not gaps:
        return ()
    typical = float(np.median(gaps[len(gaps)//2:]))
    padding = max(1, round(typical * .05))
    margin = max(1, round(width * .008))
    rows = [(margin, y+padding, width-margin, end-padding)
            for y,end in zip(centers, centers[1:]) if .80*typical <= end-y <= 1.20*typical]
    if len(rows) > len(DRIVES):
        return ()
    return tuple(rows)


def selection_label(text, expected):
    # WinOCR may merge the two lines or omit the square brackets.
    return bool(target_drive(expected) and _caption(text) == "you have selected " + _caption(expected))


@dataclass(frozen=True)
class SelectorResult:
    status: str
    retry_seconds: int = 60

    @property
    def submitted(self):
        return self.status == "submitted"


def calibrations_valid(config, rect):
    from .coordinates import valid_client_point, valid_client_region
    reference = config.get("_calibration_reference_rect")
    return (isinstance(rect, (tuple, list)) and len(rect) == 4
            and isinstance(reference, (tuple, list)) and tuple(reference) == tuple(rect)
            and all(isinstance(config.get(key), (tuple, list)) and valid_client_region(config[key], rect)
                    for key in REGIONS)
            and all(valid_client_point(config.get(key), rect) for key in POINTS)
            and all(tuple(config["bs_confirm_button"]) != tuple(config[key])
                    for key in ("bs_close_button", "bs_confirm_close_button")))


def run_selector(*, config, rect, open_item, capture, ocr, click, scroll, wait, owned, allowed,
                 remember, forget):
    """One bounded selector visit. Input is bound to the caller's exact game client."""
    drive = target_drive(config.get("bs_drive"))
    if not drive or not calibrations_valid(config, rect):
        return SelectorResult("needs calibration", 300)
    if not allowed() or not owned():
        return SelectorResult("blocked")
    if not open_item():
        return SelectorResult("item unavailable", 300)
    close_point = tuple(config["bs_close_button"])
    remember(close_point)
    submitted = False

    def read(region, threshold=165, image=None, scale=3):
        if not owned():
            return None
        crop = capture(region) if image is None else image
        if crop is None or tuple(crop.size) != tuple(region[2:]) or not owned():
            return None
        options = {"scale": scale} if scale != 3 else {}
        result = ocr(region, screenshot=outline_text(crop, threshold), preserve_lines=True, failure=None, **options)
        return result if owned() else None

    def read_charge(key):
        region = tuple(config[key])
        state, percent = charge_state(read(region, scale=2))
        if state == "unknown" and percent is None and owned():
            state, percent = charge_state(read(region))
        return state, percent

    def at_target():
        region = tuple(config["bs_drive_list_region"])
        seen_frames = set()
        for direction in ("down", "down", "up", "up", None):
            if not allowed() or not owned():
                return None
            image = capture(region)
            if image is None or tuple(image.size) != tuple(region[2:]) or not owned():
                return None
            fingerprint = image.tobytes()
            if fingerprint not in seen_frames:
                seen_frames.add(fingerprint)
                rows = drive_rows(image)
                if not rows:
                    return None
                checks = []
                for box in rows:
                    if not allowed() or not owned():
                        return None
                    crop = image.crop(box)
                    x1,y1,x2,y2 = box
                    bounds = (region[0]+x1, region[1]+y1, x2-x1, y2-y1)
                    label = drive_name(read(bounds, image=crop))
                    if label is None:
                        # Read a difficult outlined row at a lower threshold only when needed.
                        label = drive_name(read(bounds, 130, image=crop)) or drive_name(read(bounds, 100, image=crop))
                    if label == drive:
                        checks.append((region[0]+(x1+x2)//2, region[1]+(y1+y2)//2))
                if len(checks) == 1:
                    return checks[0]
                if checks:
                    return None
            if direction is not None and (not scroll(direction, region) or not wait(.5)):
                return None
        return None

    try:
        if not wait(1.0) or not owned():
            return SelectorResult("interrupted")
        state, percent = read_charge("bs_charge_region")
        if state == "unknown":
            return SelectorResult("charge unreadable")
        if state == "charging":
            # The personal recharge lasts one hour. Recheck near the displayed completion.
            retry = max(60, (100-percent)*36-30) if percent is not None else 60
            return SelectorResult("recharging", retry)
        point = at_target()
        if point is None or not allowed() or not owned():
            return SelectorResult("drive unavailable")
        if not click(point):
            return SelectorResult("interrupted")
        close_point = tuple(config["bs_confirm_close_button"])
        remember(close_point)
        if not wait(.65) or not allowed() or not owned():
            return SelectorResult("interrupted")
        if not selection_label(read(tuple(config["bs_selected_region"])), drive):
            return SelectorResult("selection unreadable")
        if _caption(read(tuple(config["bs_confirm_region"]))) != _caption(QUESTION):
            return SelectorResult("confirmation not available")
        if read_charge("bs_confirm_charge_region")[0] != "ready":
            return SelectorResult("charge not confirmed")
        if not allowed() or not owned() or config.get("bs_drive") != drive:
            return SelectorResult("interrupted")
        if not click(tuple(config["bs_confirm_button"])):
            return SelectorResult("interrupted")
        # Confirm dismisses the selector. Never close another UI over the game.
        submitted = True
        forget(close_point)
        wait(.35)
        return SelectorResult("submitted", duration_minutes(config.get("bs_duration"))*60)
    except Exception:
        if submitted:
            return SelectorResult("submitted", duration_minutes(config.get("bs_duration"))*60)
        return SelectorResult("panel unavailable")
    finally:
        if not submitted and owned() and click(close_point, cleanup=True):
            forget(close_point)
            wait(.35)


def run_on_actor(actor, *, open_item, allowed, fishing):
    """Use the same calibrated input/window ownership as the other inventory actions."""
    from .mixin_actions import ActionsMixin
    from .base_support import autoit, win32gui
    from .coordinates import screenshot_region, valid_client_region

    drive = target_drive(actor.config.get("bs_drive"))
    key = actor._input_session_key()
    if not key:
        return SelectorResult("window unavailable")
    hwnd, _, _, rect = key
    generation = (getattr(actor, "_detection_gen", None), getattr(actor, "_reconnect_generation", None))
    device = vars(actor).get("_bound_profile_device") or autoit

    def owned():
        return (actor.detection_running and not actor.reconnecting_state and actor._game_ready_for_actions()
                and actor._input_session_key() == key
                and generation == (getattr(actor, "_detection_gen", None), getattr(actor, "_reconnect_generation", None)))

    def safe():
        return owned() and actor.config.get("bs_drive") == drive and allowed()

    def capture(region):
        if not owned() or not valid_client_region(region, rect):
            return None
        frame = screenshot_region(region)
        return frame if owned() else None

    def click(point, *, cleanup=False):
        guard = owned if cleanup else safe
        return guard() and actor.Global_MouseClick(*point, expected_hwnd=hwnd, before_click=guard)

    def scroll(direction, region):
        point = (region[0]+region[2]//2, region[1]+region[3]//2)
        if not safe():
            return False
        if device.mouse_move(*point, speed=3) is False or not safe():
            return False
        if win32gui.WindowFromPoint(point) != hwnd or win32gui.GetCursorPos() != point:
            return False
        return device.mouse_wheel(direction, 2) is not False and safe()

    def remember(point):
        ActionsMixin._remember_pending_inventory(actor, point, key)
        if fishing:
            ActionsMixin._remember_fishing_panel(actor, point, key)

    def forget(point):
        ActionsMixin._forget_pending_inventory(actor, point, key)

    return run_selector(config=actor.config, rect=rect, open_item=open_item,
                        capture=capture, ocr=actor.extract_text_winocr, click=click, scroll=scroll,
                        wait=lambda seconds: actor._merchant_wait(seconds, lambda: not owned()),
                        owned=owned, allowed=safe, remember=remember, forget=forget)
