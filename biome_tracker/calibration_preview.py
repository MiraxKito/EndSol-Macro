"""Read-only checks for the two calibrated fishing controls."""
import numpy as np
from PIL import Image

from .calibration_detection import fish_probe_frame, fish_probe_region
from .captain_sale import capture_plan, inspect_sale
from .coordinates import valid_client_point, valid_client_region
from .fishing_controls import cast_state


def _pixels(value, size):
    return (isinstance(value, (tuple, list)) and len(value) == size
            and all(type(n) is int for n in value))


def preview_calibration(key, point, rect, capture, config=None) -> dict:
    """Check one frame in screen coordinates. The caller owns the window guard."""
    if (key not in ("fishing_click_position", "fishing_confirm_sell_all_button")
            or not _pixels(point, 2) or tuple(point) == (0, 0)):
        return {"status": "invalid"}
    if rect is None:
        return {"status": "unavailable"}
    if not _pixels(rect, 4) or min(rect[2:]) <= 0:
        return {"status": "invalid"}
    point, rect = tuple(point), tuple(rect)
    if not valid_client_point(point, rect):
        return {"status": "outside"}

    fish = key == "fishing_click_position"
    if fish:
        region = fish_probe_region(point, config or {})
        if region is None:
            return {"status": "invalid"}
    else:
        region, scale = capture_plan(point, rect)
    if not valid_client_region(region, rect):
        return {"status": "outside"}

    result = {"status": "unavailable", "region": list(region)}
    try:
        image = capture(region)
        if not isinstance(image, Image.Image) or image.size != region[2:] or image.mode != "RGB":
            return result
        if fish:
            # The live loop can request OCR for "label". Preview never does.
            recognized = cast_state(np.asarray(fish_probe_frame(image))[:, :, ::-1]) == "ready"
        else:
            recognized, _ = inspect_sale(image, region, scale, point)
    except Exception:
        return result
    result["status"] = "recognized" if recognized else "not_recognized"
    return result
