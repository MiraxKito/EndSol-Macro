import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np
import sys
if sys.platform == "linux":
    from ports.linux.inputs import keyboard, win32gui, autoit, pyautogui
else:
    import keyboard, win32gui, autoit, pyautogui
from PIL import Image

from .coordinates import screenshot_region
from .npc_dialogue import skip_npc_dialogue
from .defaults import detailed_log_enabled
from .base_support import ensure_english_layout_silent, send_game_text


@dataclass
class SaleProbe:
    matched: bool
    reason: str
    crop: Image.Image | None = None

    def __bool__(self):
        return self.matched


_sale_crop_lock = threading.Lock()


def _save_sale_crop(directory, probe):
    if directory is None or not isinstance(probe, SaleProbe) or probe.crop is None:
        return None
    try:
        # Fixed slots also bound retention across launches.
        with _sale_crop_lock:
            directory = Path(directory)
            directory.mkdir(parents=True, exist_ok=True)
            slots = [directory / f"sale-{n}.png" for n in range(1, 5)]
            slot = next((p for p in slots if not p.exists()), None)
            if slot is None:
                slot = min(slots, key=lambda p: p.stat().st_mtime_ns)
            pending = directory / "sale-pending.tmp"
            try:
                probe.crop.save(pending, format="PNG")
                pending.replace(slot)
            finally:
                pending.unlink(missing_ok=True)
            return slot.name
    except OSError:
        return None


try:
    import mss
except Exception:
    mss = None

pyautogui.FAILSAFE = False

CATCH_RESULT_CLOSE_DELAY = 2.2
FISH_PROBE_ATTEMPTS = 3
FISH_PROBE_INTERVAL = 1.0
CATCH_RESULT_MAX_CLOSES = 3

DEFAULT_FISHING_CONFIG = {
    "fishing_bar_region": [757, 762, 405, 21],          # this is the big ahh fishing bar
    "fishing_detect_pixel": [1176, 836],                # this is the thingy at the corner when a fish gets detected (fishing diamond)
    "fishing_click_position": [862, 843],               # fishing click boom
    "fishing_midbar_sample_pos": [955, 767],            # this is the midbar colour
    "fishing_close_button_pos": [1113, 342],            # fishing close button
    "fishing_flarg_dialogue_box": [1046, 782],          # Captain Flarg dialogue box
    "fishing_shop_open_button": [616, 938],             # open fishing shop
    "fishing_shop_sell_tab": [1285, 312],               # fishing shop sell tab
    "fishing_shop_close_button": [1458, 269],           # close fishing shop
    "fishing_shop_first_fish": [827, 404],              # first fish slot in shop
    "fishing_shop_sell_all_button": [662, 799],         # sell all button in shop
    "fishing_confirm_sell_all_button": [800, 619],      # confirm sell-all button
    "collections_button": [33, 443],                    # collections menu button
    "exit_collections_button": [385, 164],              # close collections menu button
    "aura_menu": [1200, 500],                           # aura menu button
    "aura_search_bar": [834, 364],                      # aura search bar
    "first_aura_slot_pos": [0, 0],                      # first aura slot
    "equip_aura_button": [0, 0],                        # equip aura button
    "inventory_close_button": [1418, 298],              # close inventory button
}

AUTOIT_KEY_MAP = {
    "space": "SPACE",
    "enter": "ENTER",
    "tab": "TAB",
    "esc": "ESC",
    "escape": "ESC",
    "shift": "SHIFT",
    "ctrl": "CTRL",
    "control": "CTRL",
    "alt": "ALT",
    "left": "LEFT",
    "right": "RIGHT",
    "up": "UP",
    "down": "DOWN",
}

def _multi_main_focus_ok(cfg: dict[str, Any] | None) -> bool:
    """Multi-instance guard: True unless a secondary-window action may hold
    the focus right now.

    In multi-instance mode secondary windows receive Anti-AFK jumps, but only
    in FREE windows of the main cycle (the multi-instance loop checks the
    busy flags). This is the mirror-side guard: while the focus is anywhere
    but the MAIN Roblox window, the fishing loop must not act on the bite
    indicator — the pixel read can see the overlapping secondary window and
    clicks would land on the wrong window. The loop just keeps polling; as
    soon as the jump restores focus (about 1.5 s), the indicator is still
    there and the bite is handled normally.
    """
    try:
        if not (cfg or {}).get("multiple_instances_enabled", False):
            return True
        from . import multi_instance
        hwnd = multi_instance.get_main_hwnd()
        return bool(hwnd) and win32gui.GetForegroundWindow() == hwnd
    except Exception:
        return False


WALK_TO_FISH_EVENTS: list[dict[str, Any]] = [{"type":"key_down","x":0,"y":0,"button":"","key":"w","delta":0,"t":0.7391250133514404},{"type":"key_down","x":0,"y":0,"button":"","key":"a","delta":0,"t":0.741126298904419},{"type":"key_down","x":0,"y":0,"button":"","key":"a","delta":0,"t":0.9960780143737793},{"type":"key_down","x":0,"y":0,"button":"","key":"a","delta":0,"t":1.026473045349121},{"type":"key_down","x":0,"y":0,"button":"","key":"a","delta":0,"t":1.0575404167175293},{"type":"key_down","x":0,"y":0,"button":"","key":"a","delta":0,"t":1.1038482189178467},{"type":"key_down","x":0,"y":0,"button":"","key":"a","delta":0,"t":1.1342198848724365},{"type":"key_down","x":0,"y":0,"button":"","key":"a","delta":0,"t":1.165168046951294},{"type":"key_down","x":0,"y":0,"button":"","key":"a","delta":0,"t":1.1959125995635986},{"type":"key_down","x":0,"y":0,"button":"","key":"a","delta":0,"t":1.226245641708374},{"type":"key_down","x":0,"y":0,"button":"","key":"a","delta":0,"t":1.2579402923583984},{"type":"key_down","x":0,"y":0,"button":"","key":"a","delta":0,"t":1.2890980243682861},{"type":"key_down","x":0,"y":0,"button":"","key":"a","delta":0,"t":1.3357858657836914},{"type":"key_down","x":0,"y":0,"button":"","key":"a","delta":0,"t":1.3669459819793701},{"type":"key_down","x":0,"y":0,"button":"","key":"a","delta":0,"t":1.3978071212768555},{"type":"key_down","x":0,"y":0,"button":"","key":"a","delta":0,"t":1.4294638633728027},{"type":"key_up","x":0,"y":0,"button":"","key":"a","delta":0,"t":1.4381849765777588},{"type":"key_up","x":0,"y":0,"button":"","key":"w","delta":0,"t":8.1}]
WALK_TO_SELL_FISH_EVENTS: list[dict[str, Any]] = [{"t": 0.6193469999998342, "type": "key_down", "key": "a"}, {"t": 0.6597596999999951, "type": "key_down", "key": "w"}, {"t": 0.6727883999992628, "type": "key_up", "key": "w"}, {"t": 0.7120463999999629, "type": "key_down", "key": "w"}, {"t": 0.9642282000004343, "type": "key_down", "key": "w"}, {"t": 0.9950336999991123, "type": "key_down", "key": "w"}, {"t": 1.0267604999989999, "type": "key_down", "key": "w"}, {"t": 1.0575645999997505, "type": "key_down", "key": "w"}, {"t": 1.0888541999993322, "type": "key_down", "key": "w"}, {"t": 1.1230503999995562, "type": "key_down", "key": "w"}, {"t": 1.1543273999996018, "type": "key_down", "key": "w"}, {"t": 1.1854724000004353, "type": "key_down", "key": "w"}, {"t": 1.2166502999989461, "type": "key_down", "key": "w"}, {"t": 1.2478993000004266, "type": "key_down", "key": "w"}, {"t": 1.2791823000006843, "type": "key_down", "key": "w"}, {"t": 1.3102110999989236, "type": "key_down", "key": "w"}, {"t": 1.3416887000003044, "type": "key_down", "key": "w"}, {"t": 1.372850899999321, "type": "key_down", "key": "w"}, {"t": 1.4039627999991353, "type": "key_down", "key": "w"}, {"t": 1.4352505999995628, "type": "key_down", "key": "w"}, {"t": 1.4664444999998523, "type": "key_down", "key": "w"}, {"t": 1.4976069000003918, "type": "key_down", "key": "w"}, {"t": 1.5290093000003253, "type": "key_down", "key": "w"}, {"t": 1.559990800000378, "type": "key_down", "key": "w"}, {"t": 1.5913504999989527, "type": "key_down", "key": "w"}, {"t": 1.6258340000003955, "type": "key_down", "key": "w"}, {"t": 1.6567837999991752, "type": "key_down", "key": "w"}, {"t": 1.6878660000002128, "type": "key_down", "key": "w"}, {"t": 1.7193091999997705, "type": "key_down", "key": "w"}, {"t": 1.7503789999991568, "type": "key_down", "key": "w"}, {"t": 1.7817417999995087, "type": "key_down", "key": "w"}, {"t": 1.812794400000712, "type": "key_down", "key": "w"}, {"t": 1.844162999999753, "type": "key_down", "key": "w"}, {"t": 1.875336499999321, "type": "key_down", "key": "w"}, {"t": 1.9066161999999167, "type": "key_down", "key": "w"}, {"t": 1.937760900000285, "type": "key_down", "key": "w"}, {"t": 1.96885839999959, "type": "key_down", "key": "w"}, {"t": 2.0002492999992683, "type": "key_down", "key": "w"}, {"t": 2.031333999999333, "type": "key_down", "key": "w"}, {"t": 2.062613899999633, "type": "key_down", "key": "w"}, {"t": 2.0937567000000854, "type": "key_down", "key": "w"}, {"t": 2.12815159999991, "type": "key_down", "key": "w"}, {"t": 2.159322699999393, "type": "key_down", "key": "w"}, {"t": 2.1907281000003422, "type": "key_down", "key": "w"}, {"t": 2.2218591999990167, "type": "key_down", "key": "w"}, {"t": 2.2530986000001576, "type": "key_down", "key": "w"}, {"t": 2.284298700000363, "type": "key_down", "key": "w"}, {"t": 2.3153827999994974, "type": "key_down", "key": "w"}, {"t": 2.3466623000003892, "type": "key_down", "key": "w"}, {"t": 2.3778927999992447, "type": "key_down", "key": "w"}, {"t": 2.4088914999992994, "type": "key_down", "key": "w"}, {"t": 2.4401868999993894, "type": "key_down", "key": "w"}, {"t": 2.471325999998953, "type": "key_down", "key": "w"}, {"t": 2.5026333999994677, "type": "key_down", "key": "w"}, {"t": 2.533809900000051, "type": "key_down", "key": "w"}, {"t": 2.5650354999997944, "type": "key_down", "key": "w"}, {"t": 2.5965634000003774, "type": "key_down", "key": "w"}, {"t": 2.6305186999998114, "type": "key_down", "key": "w"}, {"t": 2.6620552000003954, "type": "key_down", "key": "w"}, {"t": 2.692920100000265, "type": "key_down", "key": "w"}, {"t": 2.72429000000011, "type": "key_down", "key": "w"}, {"t": 2.755670500000633, "type": "key_down", "key": "w"}, {"t": 2.78684819999944, "type": "key_down", "key": "w"}, {"t": 2.818274900000688, "type": "key_down", "key": "w"}, {"t": 2.849293299999772, "type": "key_down", "key": "w"}, {"t": 2.8805269000004046, "type": "key_down", "key": "w"}, {"t": 2.911636599999838, "type": "key_down", "key": "w"}, {"t": 2.942870099999709, "type": "key_down", "key": "w"}, {"t": 2.9745170999995025, "type": "key_down", "key": "w"}, {"t": 3.0053002999993623, "type": "key_down", "key": "w"}, {"t": 3.0363990000005288, "type": "key_down", "key": "w"}, {"t": 3.0679503999999724, "type": "key_down", "key": "w"}, {"t": 3.099046499999531, "type": "key_down", "key": "w"}, {"t": 3.133262499999546, "type": "key_down", "key": "w"}, {"t": 3.1645451999993384, "type": "key_down", "key": "w"}, {"t": 3.195627400000376, "type": "key_down", "key": "w"}, {"t": 3.2268208999994386, "type": "key_down", "key": "w"}, {"t": 3.2581417999990663, "type": "key_down", "key": "w"}, {"t": 3.296984099999463, "type": "key_down", "key": "w"}, {"t": 3.320476700000654, "type": "key_down", "key": "w"}, {"t": 3.3516098000000056, "type": "key_down", "key": "w"}, {"t": 3.3829000999994605, "type": "key_down", "key": "w"}, {"t": 3.414121300000261, "type": "key_down", "key": "w"}, {"t": 3.445333699999537, "type": "key_down", "key": "w"}, {"t": 3.4765504999995755, "type": "key_down", "key": "w"}, {"t": 3.5078064999997878, "type": "key_down", "key": "w"}, {"t": 3.5390580000002956, "type": "key_down", "key": "w"}, {"t": 3.5703704000006837, "type": "key_down", "key": "w"}, {"t": 3.6014764999999898, "type": "key_down", "key": "w"}, {"t": 3.635601100000713, "type": "key_down", "key": "w"}, {"t": 3.666815399999905, "type": "key_down", "key": "w"}, {"t": 3.698049799999353, "type": "key_down", "key": "w"}, {"t": 3.7293470000004163, "type": "key_down", "key": "w"}, {"t": 3.760607300000629, "type": "key_down", "key": "w"}, {"t": 3.791690199999721, "type": "key_down", "key": "w"}, {"t": 3.823153999999704, "type": "key_down", "key": "w"}, {"t": 3.854187599999932, "type": "key_down", "key": "w"}, {"t": 3.8855776000000333, "type": "key_down", "key": "w"}, {"t": 3.916821999999229, "type": "key_down", "key": "w"}, {"t": 3.947911799999929, "type": "key_down", "key": "w"}, {"t": 3.979176599999846, "type": "key_down", "key": "w"}, {"t": 4.010453999999299, "type": "key_down", "key": "w"}, {"t": 4.041500799999994, "type": "key_down", "key": "w"}, {"t": 4.072852100000091, "type": "key_down", "key": "w"}, {"t": 4.104022399998939, "type": "key_down", "key": "w"}, {"t": 4.138394399999015, "type": "key_down", "key": "w"}, {"t": 4.169658599999821, "type": "key_down", "key": "w"}, {"t": 4.202726999999868, "type": "key_down", "key": "w"}, {"t": 4.2340526999996655, "type": "key_down", "key": "w"}, {"t": 4.265096699999049, "type": "key_down", "key": "w"}, {"t": 4.296333700000105, "type": "key_down", "key": "w"}, {"t": 4.327540599999338, "type": "key_down", "key": "w"}, {"t": 4.358830900000612, "type": "key_down", "key": "w"}, {"t": 4.390067700000145, "type": "key_down", "key": "w"}, {"t": 4.42125329999908, "type": "key_down", "key": "w"}, {"t": 4.45258769999964, "type": "key_down", "key": "w"}, {"t": 4.48373729999912, "type": "key_down", "key": "w"}, {"t": 4.515447600000698, "type": "key_down", "key": "w"}, {"t": 4.546121400000629, "type": "key_down", "key": "w"}, {"t": 4.577334999999948, "type": "key_down", "key": "w"}, {"t": 4.608623699999953, "type": "key_down", "key": "w"}, {"t": 4.642644999999902, "type": "key_down", "key": "w"}, {"t": 4.6740092, "type": "key_down", "key": "w"}, {"t": 4.705390299999635, "type": "key_down", "key": "w"}, {"t": 4.736487199999829, "type": "key_down", "key": "w"}, {"t": 4.768060200000036, "type": "key_down", "key": "w"}, {"t": 4.79895949999991, "type": "key_down", "key": "w"}, {"t": 4.830198800000289, "type": "key_down", "key": "w"}, {"t": 4.861402599999565, "type": "key_down", "key": "w"}, {"t": 4.892606899999009, "type": "key_down", "key": "w"}, {"t": 4.923649700000169, "type": "key_down", "key": "w"}, {"t": 4.955197400000543, "type": "key_down", "key": "w"}, {"t": 4.98626669999976, "type": "key_down", "key": "w"}, {"t": 5.017413199999282, "type": "key_down", "key": "w"}, {"t": 5.048671700000341, "type": "key_down", "key": "w"}, {"t": 5.07975549999901, "type": "key_down", "key": "w"}, {"t": 5.111202000000048, "type": "key_down", "key": "w"}, {"t": 5.145361299999422, "type": "key_down", "key": "w"}, {"t": 5.176747699999396, "type": "key_down", "key": "w"}, {"t": 5.207782899999074, "type": "key_down", "key": "w"}, {"t": 5.239155900000696, "type": "key_down", "key": "w"}, {"t": 5.270378900000651, "type": "key_down", "key": "w"}, {"t": 5.301812199999404, "type": "key_down", "key": "w"}, {"t": 5.332697300000291, "type": "key_down", "key": "w"}, {"t": 5.36438950000047, "type": "key_down", "key": "w"}, {"t": 5.395104400000491, "type": "key_down", "key": "w"}, {"t": 5.42637300000024, "type": "key_down", "key": "w"}, {"t": 5.457555499999216, "type": "key_down", "key": "w"}, {"t": 5.488868599999478, "type": "key_down", "key": "w"}, {"t": 5.520106500000111, "type": "key_down", "key": "w"}, {"t": 5.551268799999889, "type": "key_down", "key": "w"}, {"t": 5.582484500000646, "type": "key_down", "key": "w"}, {"t": 5.613801600000443, "type": "key_down", "key": "w"}, {"t": 5.647874399999637, "type": "key_down", "key": "w"}, {"t": 5.679281799999444, "type": "key_down", "key": "w"}, {"t": 5.7104615999996895, "type": "key_down", "key": "w"}, {"t": 5.74157170000035, "type": "key_down", "key": "w"}, {"t": 5.7729507999993075, "type": "key_down", "key": "w"}, {"t": 5.804234499999438, "type": "key_down", "key": "w"}, {"t": 5.8352063999991515, "type": "key_down", "key": "w"}, {"t": 5.866506599999411, "type": "key_down", "key": "w"}, {"t": 5.897771899999498, "type": "key_down", "key": "w"}, {"t": 5.928989000000001, "type": "key_down", "key": "w"}, {"t": 5.960458800000197, "type": "key_down", "key": "w"}, {"t": 5.991408699999738, "type": "key_down", "key": "w"}, {"t": 6.022537700000612, "type": "key_down", "key": "w"}, {"t": 6.053936199999953, "type": "key_down", "key": "w"}, {"t": 6.085071499999685, "type": "key_down", "key": "w"}, {"t": 6.116341099999772, "type": "key_down", "key": "w"}, {"t": 6.15089049999915, "type": "key_down", "key": "w"}, {"t": 6.181583100000353, "type": "key_down", "key": "w"}, {"t": 6.212923299999602, "type": "key_down", "key": "w"}, {"t": 6.244282899999234, "type": "key_down", "key": "w"}, {"t": 6.275380499999301, "type": "key_down", "key": "w"}, {"t": 6.306665500000236, "type": "key_down", "key": "w"}, {"t": 6.3378520000005665, "type": "key_down", "key": "w"}, {"t": 6.369061499999589, "type": "key_down", "key": "w"}, {"t": 6.400289999999586, "type": "key_down", "key": "w"}, {"t": 6.431366400000115, "type": "key_down", "key": "w"}, {"t": 6.462889500000529, "type": "key_down", "key": "w"}, {"t": 6.49381270000049, "type": "key_down", "key": "w"}, {"t": 6.525106600000072, "type": "key_down", "key": "w"}, {"t": 6.556317900000067, "type": "key_down", "key": "w"}, {"t": 6.587588500000493, "type": "key_down", "key": "w"}, {"t": 6.618935299999066, "type": "key_down", "key": "w"}, {"t": 6.653086899999835, "type": "key_down", "key": "w"}, {"t": 6.684172299999773, "type": "key_down", "key": "w"}, {"t": 6.6913057999991, "type": "key_up", "key": "w"}, {"t": 6.707602599999518, "type": "key_up", "key": "a"}, {"t": 7.5361897999991925, "type": "key_down", "key": "d"}, {"t": 7.623953799999072, "type": "key_up", "key": "d"}, {"t": 7.80212500000016, "type": "key_down", "key": "d"}, {"t": 7.872129999999743, "type": "key_up", "key": "d"}, {"t": 8.742754900000364, "type": "key_down", "key": "w"}, {"t": 9.000408199999583, "type": "key_down", "key": "w"}, {"t": 9.025709100000313, "type": "key_down", "key": "w"}, {"t": 9.05721369999992, "type": "key_down", "key": "w"}, {"t": 9.088090499999453, "type": "key_down", "key": "w"}, {"t": 9.119410600000265, "type": "key_down", "key": "w"}, {"t": 9.150680900000225, "type": "key_down", "key": "w"}, {"t": 9.185271599999396, "type": "key_down", "key": "w"}, {"t": 9.215967899999669, "type": "key_down", "key": "w"}, {"t": 9.24732849999964, "type": "key_down", "key": "w"}, {"t": 9.278765600000042, "type": "key_down", "key": "w"}, {"t": 9.309823300000062, "type": "key_down", "key": "w"}, {"t": 9.341039200000523, "type": "key_down", "key": "w"}, {"t": 9.372143399999914, "type": "key_down", "key": "w"}, {"t": 9.40364849999969, "type": "key_down", "key": "w"}, {"t": 9.434679199999664, "type": "key_down", "key": "w"}, {"t": 9.465984700000263, "type": "key_down", "key": "w"}, {"t": 9.49708880000071, "type": "key_down", "key": "w"}, {"t": 9.528302999999141, "type": "key_down", "key": "w"}, {"t": 9.559484299999895, "type": "key_down", "key": "w"}, {"t": 9.590852799999993, "type": "key_down", "key": "w"}, {"t": 9.622187700000723, "type": "key_down", "key": "w"}, {"t": 9.653162799999336, "type": "key_down", "key": "w"}, {"t": 9.687520199999199, "type": "key_down", "key": "w"}, {"t": 9.718865099999675, "type": "key_down", "key": "w"}, {"t": 9.749952399999529, "type": "key_down", "key": "w"}, {"t": 9.781281300000046, "type": "key_down", "key": "w"}, {"t": 9.812294199999087, "type": "key_down", "key": "w"}, {"t": 9.84373659999983, "type": "key_down", "key": "w"}, {"t": 9.87474839999959, "type": "key_down", "key": "w"}, {"t": 9.906169699999737, "type": "key_down", "key": "w"}, {"t": 9.937127400000463, "type": "key_down", "key": "w"}, {"t": 9.968458100000134, "type": "key_down", "key": "w"}, {"t": 9.999548499999946, "type": "key_down", "key": "w"}, {"t": 10.030921399998988, "type": "key_down", "key": "w"}, {"t": 10.06202470000062, "type": "key_down", "key": "w"}, {"t": 10.093436900000597, "type": "key_down", "key": "w"}, {"t": 10.124556999999186, "type": "key_down", "key": "w"}, {"t": 10.155609400000685, "type": "key_down", "key": "w"}, {"t": 10.190108900000268, "type": "key_down", "key": "w"}, {"t": 10.221244200000001, "type": "key_down", "key": "w"}, {"t": 10.252412100000583, "type": "key_down", "key": "w"}, {"t": 10.283616599999732, "type": "key_down", "key": "w"}, {"t": 10.314863499999774, "type": "key_down", "key": "w"}, {"t": 10.346077300000616, "type": "key_down", "key": "w"}, {"t": 10.377274000000398, "type": "key_down", "key": "w"}, {"t": 10.408574400000361, "type": "key_down", "key": "w"}, {"t": 10.439787799999976, "type": "key_down", "key": "w"}, {"t": 10.471979399999327, "type": "key_down", "key": "w"}, {"t": 10.503160500000376, "type": "key_down", "key": "w"}, {"t": 10.506223000000318, "type": "key_down", "key": "a"}, {"t": 10.760075599999254, "type": "key_down", "key": "a"}, {"t": 10.79137350000019, "type": "key_down", "key": "a"}, {"t": 10.82228699999905, "type": "key_down", "key": "a"}, {"t": 10.853508899999724, "type": "key_down", "key": "a"}, {"t": 10.884953499999028, "type": "key_down", "key": "a"}, {"t": 10.916021099999853, "type": "key_down", "key": "a"}, {"t": 10.94753370000035, "type": "key_down", "key": "a"}, {"t": 10.978636100000585, "type": "key_down", "key": "a"}, {"t": 11.009694299998955, "type": "key_down", "key": "a"}, {"t": 11.040936800000054, "type": "key_down", "key": "a"}, {"t": 11.072365899999568, "type": "key_down", "key": "a"}, {"t": 11.103381400000217, "type": "key_down", "key": "a"}, {"t": 11.134686699999293, "type": "key_down", "key": "a"}, {"t": 11.165795700000672, "type": "key_down", "key": "a"}, {"t": 11.200234199999613, "type": "key_down", "key": "a"}, {"t": 11.231370600000446, "type": "key_down", "key": "a"}, {"t": 11.2625551000001, "type": "key_down", "key": "a"}, {"t": 11.293824399999721, "type": "key_down", "key": "a"}, {"t": 11.325045800000225, "type": "key_down", "key": "a"}, {"t": 11.356440499999735, "type": "key_down", "key": "a"}, {"t": 11.387499799999205, "type": "key_down", "key": "a"}, {"t": 11.418791699999929, "type": "key_down", "key": "a"}, {"t": 11.450135600000067, "type": "key_down", "key": "a"}, {"t": 11.48105410000062, "type": "key_down", "key": "a"}, {"t": 11.512485799999922, "type": "key_down", "key": "a"}, {"t": 11.543878700000278, "type": "key_down", "key": "a"}, {"t": 11.574648100000559, "type": "key_down", "key": "a"}, {"t": 11.58372369999961, "type": "key_up", "key": "a"}, {"t": 11.59377189999941, "type": "key_up", "key": "w"}, {"t": 12.047159499999907, "type": "key_down", "key": "s"}, {"t": 12.154938100000436, "type": "key_up", "key": "s"}, {"t": 12.629220200000418, "type": "key_down", "key": "space"}, {"t": 12.655512100000124, "type": "key_down", "key": "w"}, {"t": 12.814489700000195, "type": "key_up", "key": "space"}, {"t": 12.910129899999447, "type": "key_down", "key": "w"}, {"t": 12.941546399999424, "type": "key_down", "key": "w"}, {"t": 12.955445999999938, "type": "key_up", "key": "w"}, {"t": 13.489220299999943, "type": "key_down", "key": "w"}, {"t": 13.561029799999233, "type": "key_up", "key": "w"}, {"t": 14.412931999999273, "type": "key_down", "key": "s"}, {"t": 14.54973980000068, "type": "key_up", "key": "s"}, {"t": 14.839802999998938, "type": "key_down", "key": "w"}, {"t": 14.910316199999215, "type": "key_down", "key": "space"}, {"t": 15.074401100000614, "type": "key_up", "key": "space"}, {"t": 15.173085799999171, "type": "key_up", "key": "w"}, {"t": 16.141198299999814, "type": "key_down", "key": "w"}, {"t": 16.39598979999937, "type": "key_down", "key": "w"}, {"t": 16.427140699999654, "type": "key_down", "key": "w"}, {"t": 16.458206899998913, "type": "key_down", "key": "w"}, {"t": 16.489464399999633, "type": "key_down", "key": "w"}, {"t": 16.52102709999963, "type": "key_down", "key": "w"}, {"t": 16.552005199999257, "type": "key_down", "key": "w"}, {"t": 16.583117899999706, "type": "key_down", "key": "w"}, {"t": 16.61437239999941, "type": "key_down", "key": "w"}, {"t": 16.645790999999008, "type": "key_down", "key": "w"}, {"t": 16.676585400000477, "type": "key_down", "key": "w"}, {"t": 16.70833870000024, "type": "key_down", "key": "w"}, {"t": 16.74216460000025, "type": "key_down", "key": "w"}, {"t": 16.773395199999868, "type": "key_down", "key": "w"}, {"t": 16.80488089999926, "type": "key_down", "key": "w"}, {"t": 16.835984800000006, "type": "key_down", "key": "w"}, {"t": 16.865132999999332, "type": "key_up", "key": "w"}, {"t": 17.111777399999482, "type": "key_down", "key": "s"}, {"t": 17.258736100000533, "type": "key_up", "key": "s"}, {"t": 17.57201990000067, "type": "key_down", "key": "w"}, {"t": 17.600325699999303, "type": "key_down", "key": "space"}, {"t": 17.763527900000554, "type": "key_up", "key": "space"}, {"t": 19.05178150000029, "type": "key_down", "key": "e"}, {"t": 19.179535499999474, "type": "key_up", "key": "e"}, {"t": 19.239933900000324, "type": "key_down", "key": "e"}, {"t": 19.329591399999117, "type": "key_up", "key": "e"}, {"t": 19.339571599999545, "type": "key_up", "key": "w"}, {"t": 19.498178499999995, "type": "mouse_down", "button": "right", "x": 960, "y": 540}, {"t": 19.657035899999755, "type": "mouse_move", "x": 960, "y": 543}, {"t": 19.66508149999936, "type": "mouse_move", "x": 960, "y": 549}, {"t": 19.672360599999593, "type": "mouse_move", "x": 958, "y": 554}, {"t": 19.680141799999546, "type": "mouse_move", "x": 956, "y": 564}, {"t": 19.688101199999437, "type": "mouse_move", "x": 952, "y": 585}, {"t": 19.696390400000382, "type": "mouse_move", "x": 948, "y": 605}, {"t": 19.70351540000047, "type": "mouse_move", "x": 954, "y": 600}, {"t": 19.711599399999614, "type": "mouse_move", "x": 954, "y": 612}, {"t": 19.719616500000484, "type": "mouse_move", "x": 960, "y": 613}, {"t": 19.727283300000636, "type": "mouse_move", "x": 963, "y": 614}, {"t": 19.735356999999567, "type": "mouse_move", "x": 969, "y": 630}, {"t": 19.74369850000039, "type": "mouse_move", "x": 971, "y": 639}, {"t": 19.751249900000403, "type": "mouse_move", "x": 973, "y": 644}, {"t": 19.75937370000065, "type": "mouse_move", "x": 976, "y": 636}, {"t": 19.76750279999942, "type": "mouse_move", "x": 978, "y": 629}, {"t": 19.775386999999682, "type": "mouse_move", "x": 977, "y": 621}, {"t": 19.785911299999498, "type": "mouse_move", "x": 978, "y": 605}, {"t": 19.79182849999961, "type": "mouse_move", "x": 973, "y": 584}, {"t": 19.79901179999979, "type": "mouse_move", "x": 961, "y": 545}, {"t": 19.805711699998938, "type": "mouse_move", "x": 965, "y": 562}, {"t": 19.813381899999513, "type": "mouse_move", "x": 962, "y": 555}, {"t": 19.820118499999808, "type": "mouse_move", "x": 961, "y": 547}, {"t": 19.83409070000016, "type": "mouse_move", "x": 960, "y": 545}, {"t": 19.971601199998986, "type": "mouse_move", "x": 960, "y": 543}, {"t": 19.99255970000013, "type": "mouse_move", "x": 960, "y": 544}, {"t": 20.006362199999785, "type": "mouse_move", "x": 960, "y": 544}, {"t": 20.03479250000055, "type": "mouse_move", "x": 960, "y": 543}, {"t": 20.048661099999663, "type": "mouse_move", "x": 961, "y": 543}, {"t": 20.06219670000064, "type": "mouse_up", "button": "right", "x": 960, "y": 543}]

def _load_config_file() -> dict[str, Any]:
    try:
        from .config import get_config_file
        config_path = get_config_file()
    except Exception:
        config_path = Path(__file__).resolve().with_name("config.json")

    if not config_path.exists():
        return {}
    try:
        content = json.loads(config_path.read_text(encoding="utf-8"))
        return content if isinstance(content, dict) else {}
    except Exception:
        return {}


def _coerce_point(raw: Any, fallback: list[int]) -> tuple[int, int]:
    if not isinstance(raw, (list, tuple)) or len(raw) < 2:
        return fallback[0], fallback[1]
    try:
        return int(raw[0]), int(raw[1])
    except Exception:
        return fallback[0], fallback[1]


def _coerce_region(raw: Any, fallback: list[int]) -> tuple[int, int, int, int]:
    if not isinstance(raw, (list, tuple)) or len(raw) < 4:
        return fallback[0], fallback[1], fallback[2], fallback[3]
    try:
        x = int(raw[0])
        y = int(raw[1])
        w = max(1, int(raw[2]))
        h = max(1, int(raw[3]))
        return x, y, w, h
    except Exception:
        return fallback[0], fallback[1], fallback[2], fallback[3]


def _coerce_int(raw: Any, fallback: int, min_value: int, max_value: int) -> int:
    try:
        value = int(raw)
        if value < min_value:
            return min_value
        if value > max_value:
            return max_value
        return value
    except Exception:
        return fallback


def _coerce_float(raw: Any, fallback: float, min_value: float, max_value: float) -> float:
    try:
        value = float(raw)
        if value < min_value:
            return min_value
        if value > max_value:
            return max_value
        return value
    except Exception:
        return fallback


def load_fishing_config(raw_config: dict[str, Any] | None = None) -> dict[str, Any]:
    raw = raw_config if isinstance(raw_config, dict) else _load_config_file()
    start_fishing_button = raw.get("fishing_click_position", raw.get("start_fishing_button"))
    auto_reconnect_enabled = bool(raw.get("auto_reconnect", False))
    fishing_failsafe_enabled = bool(raw.get("fishing_failsafe_rejoin", False)) and auto_reconnect_enabled
    movement_aura_name = str(raw.get("fishing_movement_aura_name", "")).strip()
    return {
        "fishing_bar_region": _coerce_region(raw.get("fishing_bar_region"), DEFAULT_FISHING_CONFIG["fishing_bar_region"]),
        "fishing_detect_pixel": _coerce_point(raw.get("fishing_detect_pixel"), DEFAULT_FISHING_CONFIG["fishing_detect_pixel"]),
        "fishing_click_position": _coerce_point(start_fishing_button, DEFAULT_FISHING_CONFIG["fishing_click_position"]),
        "fishing_midbar_sample_pos": _coerce_point(raw.get("fishing_midbar_sample_pos"), DEFAULT_FISHING_CONFIG["fishing_midbar_sample_pos"]),
        "fishing_close_button_pos": _coerce_point(raw.get("fishing_close_button_pos"), DEFAULT_FISHING_CONFIG["fishing_close_button_pos"]),
        "fishing_flarg_dialogue_box": _coerce_point(raw.get("fishing_flarg_dialogue_box"), DEFAULT_FISHING_CONFIG["fishing_flarg_dialogue_box"]),
        "fishing_shop_open_button": _coerce_point(raw.get("fishing_shop_open_button"), DEFAULT_FISHING_CONFIG["fishing_shop_open_button"]),
        "fishing_shop_sell_tab": _coerce_point(raw.get("fishing_shop_sell_tab"), DEFAULT_FISHING_CONFIG["fishing_shop_sell_tab"]),
        "fishing_shop_close_button": _coerce_point(raw.get("fishing_shop_close_button"), DEFAULT_FISHING_CONFIG["fishing_shop_close_button"]),
        "fishing_shop_first_fish": _coerce_point(raw.get("fishing_shop_first_fish"), DEFAULT_FISHING_CONFIG["fishing_shop_first_fish"]),
        "fishing_shop_sell_all_button": _coerce_point(raw.get("fishing_shop_sell_all_button"), DEFAULT_FISHING_CONFIG["fishing_shop_sell_all_button"]),
        "fishing_confirm_sell_all_button": _coerce_point(raw.get("fishing_confirm_sell_all_button"), DEFAULT_FISHING_CONFIG["fishing_confirm_sell_all_button"]),
        "collections_button": _coerce_point(raw.get("collections_button"), DEFAULT_FISHING_CONFIG["collections_button"]),
        "exit_collections_button": _coerce_point(raw.get("exit_collections_button"), DEFAULT_FISHING_CONFIG["exit_collections_button"]),
        "aura_menu": _coerce_point(raw.get("aura_menu"), DEFAULT_FISHING_CONFIG["aura_menu"]),
        "aura_search_bar": _coerce_point(raw.get("aura_search_bar"), DEFAULT_FISHING_CONFIG["aura_search_bar"]),
        "first_aura_slot_pos": _coerce_point(raw.get("first_aura_slot_pos"), DEFAULT_FISHING_CONFIG["first_aura_slot_pos"]),
        "equip_aura_button": _coerce_point(raw.get("equip_aura_button"), DEFAULT_FISHING_CONFIG["equip_aura_button"]),
        "inventory_close_button": _coerce_point(raw.get("inventory_close_button"), DEFAULT_FISHING_CONFIG["inventory_close_button"]),
        "fishing_failsafe_rejoin": fishing_failsafe_enabled,
        "detailed_logs": bool(raw.get("detailed_logs", False)),
        "detailed_logs_excluded": raw.get("detailed_logs_excluded"),
        "fishing_enable_selling": bool(raw.get("fishing_enable_selling", False)),
        "fishing_reverse": bool(raw.get("fishing_reverse", False)),
        "fishing_sell_after_x_fish": _coerce_int(raw.get("fishing_sell_after_x_fish"), 30, 1, 100000),
        "fishing_sell_how_many_fish": _coerce_int(raw.get("fishing_sell_how_many_fish"), 1, 1, 100000),
        "fishing_equip_aura_before_movement": bool(raw.get("fishing_equip_aura_before_movement", False)),
        "fishing_movement_aura_name": movement_aura_name,
        "fishing_movement_aura_delay_seconds": _coerce_float(raw.get("fishing_movement_aura_delay_seconds"), 0.67, 0.1, 2.0),
        "merchant_teleporter": bool(raw.get("merchant_teleporter", False)),
        "fishing_use_merchant_every_x_fish": bool(raw.get("fishing_use_merchant_every_x_fish", False)),
        "fishing_merchant_every_x_fish": _coerce_int(raw.get("fishing_merchant_every_x_fish"), 30, 1, 100000),
        "fishing_use_merchant_ocr_every_x_fish": bool(raw.get("fishing_use_merchant_ocr_every_x_fish", False)),
        "fishing_merchant_ocr_every_x_fish_amt": _coerce_int(raw.get("fishing_merchant_ocr_every_x_fish_amt"), 30, 1, 100000),
        "fishing_use_br_sc_every_x_fish": bool(raw.get("fishing_use_br_sc_every_x_fish", False)),
        "fishing_use_bs_every_x_fish": raw.get("fishing_use_bs_every_x_fish") is True,
        "fishing_br_sc_every_x_fish": _coerce_int(raw.get("fishing_br_sc_every_x_fish"), 30, 1, 100000),
        "fishing_actions_delay_ms": _coerce_int(raw.get("fishing_actions_delay_ms"), 200, 0, 5000),
        "fishing_playback_multiplier": _coerce_float(raw.get("fishing_playback_multiplier"), 1.0, 1.0, 2.0),
        "non_vip_movement_path": bool(raw.get("non_vip_movement_path", False)),

        # Performance tuning knobs (optional in config.json)
        "fishing_click_burst": _coerce_int(raw.get("fishing_click_burst"), 2, 1, 8),
        "fishing_reel_loop_sleep": _coerce_float(raw.get("fishing_reel_loop_sleep"), 0.004, 0.001, 0.03),
        "fishing_idle_poll_sleep": _coerce_float(raw.get("fishing_idle_poll_sleep"), 0.004, 0.001, 0.05),
        "fishing_pre_reel_wait": _coerce_float(raw.get("fishing_pre_reel_wait"), 0.18, 0.05, 0.5),
        "fishing_bar_color_tolerance": _coerce_int(raw.get("fishing_bar_color_tolerance"), 12, 3, 40),
        "fishing_bar_scan_height": _coerce_int(raw.get("fishing_bar_scan_height"), 3, 1, 30),

        # Multi-instance: the fishing loop must know whether secondary-window
        # Anti-AFK jumps can hold the focus (see _multi_main_focus_ok).
        "multiple_instances_enabled": bool(raw.get("multiple_instances_enabled", False)),
    }


def _get_fishing_actions_delay_seconds(cfg: dict[str, Any]) -> float:
    return _coerce_int(cfg.get("fishing_actions_delay_ms"), 200, 0, 5000) / 1000.0


def _get_pixel_rgb(x: int, y: int, sct: Any | None = None) -> tuple[int, int, int]:
    if sct is not None:
        try:
            shot = sct.grab({"left": int(x), "top": int(y), "width": 1, "height": 1})
            arr = np.frombuffer(shot.bgra, dtype=np.uint8).reshape((1, 1, 4))
            b, g, r = arr[0, 0, 0], arr[0, 0, 1], arr[0, 0, 2]
            return int(r), int(g), int(b)
        except Exception:
            pass
    pixel = screenshot_region((x, y, 1, 1)).getpixel((0, 0))
    return int(pixel[0]), int(pixel[1]), int(pixel[2])


def _pick_scan_region(bar_region: tuple[int, int, int, int], scan_height: int) -> tuple[int, int, int, int]:
    x, y, w, h = bar_region
    sh = max(1, min(int(scan_height), max(1, int(h))))
    scan_y = y + max(0, (h - sh) // 2)
    return int(x), int(scan_y), int(w), int(sh)


def _grab_region_bgr(region: tuple[int, int, int, int], sct: Any | None = None) -> np.ndarray:
    x, y, w, h = region
    if sct is not None:
        try:
            shot = sct.grab({"left": int(x), "top": int(y), "width": int(w), "height": int(h)})
            arr = np.frombuffer(shot.bgra, dtype=np.uint8).reshape((int(h), int(w), 4))
            return arr[:, :, :3]
        except Exception:
            pass

    pil_img = screenshot_region((x, y, w, h))
    arr = np.array(pil_img)
    return arr[:, :, ::-1]


def fishing_cast_outline(frame: np.ndarray) -> bool:
    from .fishing_controls import cast_state

    return cast_state(frame) == "ready"


def detect_colour(
    bar_color: tuple[int, int, int],
    bar_region: tuple[int, int, int, int],
    *,
    tolerance: int = 12,
    scan_height: int = 3,
    sct: Any | None = None,
) -> bool:
    scan_region = _pick_scan_region(bar_region, scan_height=scan_height)
    bgr = _grab_region_bgr(scan_region, sct=sct)
    lower_bound = np.array([
        max(0, bar_color[2] - tolerance),
        max(0, bar_color[1] - tolerance),
        max(0, bar_color[0] - tolerance)
    ])
    upper_bound = np.array([
        min(255, bar_color[2] + tolerance),
        min(255, bar_color[1] + tolerance),
        min(255, bar_color[0] + tolerance)
    ])
    mask = np.all((bgr >= lower_bound) & (bgr <= upper_bound), axis=2)
    return bool(np.any(mask))


def is_indicator_active(pixel: tuple[int, ...], white_threshold: int = 250) -> bool:
    return len(pixel) >= 3 and pixel[0] >= white_threshold and pixel[1] >= white_threshold and pixel[2] >= white_threshold


def _to_autoit_key(key: str) -> str:
    norm = str(key or "").strip().lower()
    if not norm:
        return ""
    mapped = AUTOIT_KEY_MAP.get(norm)
    if mapped:
        return mapped
    if len(norm) == 1:
        if norm.isalpha():
            return norm.upper()
        return norm
    return norm.upper()


def _autoit_key_down(key: str) -> None:
    token = _to_autoit_key(key)
    if token:
        autoit.send(f"{{{token} down}}")


def _autoit_key_up(key: str) -> None:
    token = _to_autoit_key(key)
    if token:
        autoit.send(f"{{{token} up}}")


def _autoit_key_tap(key: str) -> None:
    token = _to_autoit_key(key)
    if not token:
        return
    if len(token) == 1 and token.isalnum():
        autoit.send(token.lower())
    else:
        autoit.send(f"{{{token}}}")


# NON-VIP MULTIPLIER
NON_VIP_WALK_SPEED_MULTIPLIER = 1.22
_MOVEMENT_KEYS = frozenset({"w", "a", "s", "d"})

def _run_recorded_events(
    *,
    events: list[dict[str, Any]],
    sleep_interruptible: Callable[[float, float], bool],
    should_continue: Callable[[], bool],
    can_run: Callable[[], bool],
    speed_multiplier: float = 1.0,
    release_owned_only: bool = False,
) -> bool:
    from .custom_path_manager import MIN_ROUTE_JUMP_HOLD

    pressed_keys: set[str] = set()
    pressed_buttons: set[str] = set()
    jump_pressed_at = None

    def wait_ready(seconds):
        deadline = time.perf_counter() + seconds
        while (left := deadline - time.perf_counter()) > 0:
            if not should_continue() or not can_run() or not sleep_interruptible(min(left, 0.04), 0.01):
                return False
        return should_continue() and can_run()

    # Absolute scheduling: every event fires at start + recorded t (scaled for
    # the non-VIP walk stretch). The old version slept the RELATIVE gap before
    # each event and never subtracted the autoit call overhead, so the more
    # mouse events a recording had (camera drags), the slower it played back
    # compared to the recording itself. The recorder's own replay already used
    # absolute scheduling and did not have this problem.
    start = time.perf_counter()
    virtual_t = 0.0
    last_t = 0.0
    try:
        for ev in events:
            if not should_continue() or not can_run():
                return False

            t = float(ev.get("t", last_t))
            dt = t - last_t
            last_t = t

            # normalize time between movement key events for non-VIP walk speed (i made it x1.22)
            if speed_multiplier and speed_multiplier != 1.0 and dt > 0:
                ev_key = str(ev.get("key", "")).lower().strip()
                ev_type = str(ev.get("type", ""))
                if ev_type in ("key_down", "key_up") and ev_key in _MOVEMENT_KEYS:
                    dt *= speed_multiplier
            if dt > 0:
                virtual_t += dt

            # Sleep only while AHEAD of the recorded schedule; once execution
            # overhead puts us behind, catch up instead of drifting further.
            ahead = (start + virtual_t) - time.perf_counter()
            if ahead > 0.004 and not wait_ready(ahead):
                return False
            if not should_continue() or not can_run():
                return False

            typ = str(ev.get("type", ""))
            try:
                if typ == "mouse_move":
                    autoit.mouse_move(int(ev.get("x", 0)), int(ev.get("y", 0)), speed=1)
                elif typ == "mouse_down":
                    button = str(ev.get("button", "left"))
                    # Camera drags may start without a preceding mouse_move.
                    # Put the cursor at the recorded (or refitted) anchor first.
                    if ev.get("x") is not None and ev.get("y") is not None:
                        autoit.mouse_move(int(ev["x"]), int(ev["y"]), speed=1)
                        if not sleep_interruptible(0.06, 0.01):
                            return False
                    if not should_continue() or not can_run():
                        return False
                    autoit.mouse_down(button)
                    pressed_buttons.add(button)
                elif typ == "mouse_up":
                    button = str(ev.get("button", "left"))
                    autoit.mouse_up(button)
                    pressed_buttons.discard(button)
                elif typ == "mouse_wheel":
                    delta = int(ev.get("delta", 0))
                    if delta != 0:
                        autoit.mouse_wheel("up" if delta > 0 else "down", abs(delta))
                elif typ == "key_down":
                    raw_key = str(ev.get("key", "")).lower()
                    k = "space" if raw_key == " " or raw_key.strip() == "spacebar" else raw_key.strip()
                    if k and (k != "space" or k not in pressed_keys):
                        _autoit_key_down(k)
                        pressed_keys.add(k)
                        if k == "space":
                            jump_pressed_at = time.perf_counter()
                elif typ == "key_up":
                    raw_key = str(ev.get("key", "")).lower()
                    k = "space" if raw_key == " " or raw_key.strip() == "spacebar" else raw_key.strip()
                    if k:
                        if k == "space" and jump_pressed_at is not None:
                            before_hold = time.perf_counter()
                            remaining = jump_pressed_at + MIN_ROUTE_JUMP_HOLD - before_hold
                            if remaining > 0:
                                if not wait_ready(remaining):
                                    return False
                                # Don't recover the extra hold by squeezing later events.
                                start += time.perf_counter() - before_hold
                            jump_pressed_at = None
                        _autoit_key_up(k)
                        pressed_keys.discard(k)
            except Exception:
                print("[Fishing] Route input failed; restarting from the spawn point.")
                return False

            last_t = t
        return should_continue() and can_run()
    finally:
        for button in pressed_buttons:
            try:
                autoit.mouse_up(button)
            except Exception:
                pass
        for key_name in list(pressed_keys):
            try:
                _autoit_key_up(key_name)
            except Exception:
                pass

        if not release_owned_only:
            for k in ("w", "a", "s", "d", "space"):
                try:
                    _autoit_key_up(k)
                except Exception:
                    pass
                time.sleep(0.02)


def _run_pre_fishing_sequence(
    *,
    cfg: dict[str, Any],
    sleep_interruptible: Callable[[float, float], bool],
    should_continue: Callable[[], bool],
    can_run: Callable[[], bool],
    activate_roblox_cb: Callable[[], bool] | None = None,
    close_chat_fn: Callable[[], None] | None = None,
    click_point=None,
) -> bool:
    if not should_continue() or not can_run():
        return False

    fishing_actions_delay = _get_fishing_actions_delay_seconds(cfg)
    if not _run_respawn_sequence(
        sleep_interruptible=sleep_interruptible,
        should_continue=should_continue,
        can_run=can_run,
        action_delay_seconds=fishing_actions_delay,
        activate_roblox_cb=activate_roblox_cb,
    ):
        return False

    # Close chat if open before clicking collection button
    if close_chat_fn is not None:
        try:
            print("[Fishing] Checking and closing chat if open...")
            close_chat_fn()
        except Exception as e:
            print(f"[Fishing] close_chat_fn error: {e}")
    if not sleep_interruptible(0.2 + fishing_actions_delay):
        return False

    collections_x, collections_y = cfg["collections_button"]
    if (collections_x, collections_y) != (0, 0):
        if not should_continue() or not can_run():
            return False
        if click_point is not None:
            if not click_point((collections_x, collections_y)):
                return False
        else:
            autoit.mouse_click("left", collections_x, collections_y, speed=3)
    if not sleep_interruptible(1.0 + fishing_actions_delay):
        return False

    exit_x, exit_y = cfg["exit_collections_button"]
    if (exit_x, exit_y) != (0, 0):
        if not should_continue() or not can_run():
            return False
        if click_point is not None:
            if not click_point((exit_x, exit_y)):
                return False
        else:
            autoit.mouse_click("left", exit_x, exit_y, speed=3)
    if not sleep_interruptible(0.2 + fishing_actions_delay):
        return False

    return sleep_interruptible(0.5 + fishing_actions_delay)


def _run_respawn_sequence(
    *,
    sleep_interruptible: Callable[[float, float], bool],
    should_continue: Callable[[], bool],
    can_run: Callable[[], bool],
    action_delay_seconds: float = 0.0,
    activate_roblox_cb: Callable[[], bool] | None = None,
) -> bool:
    if not should_continue() or not can_run():
        return False

    if activate_roblox_cb is not None:
        if not activate_roblox_cb() or not sleep_interruptible(0.5 + action_delay_seconds):
            return False

    hwnd = win32gui.GetForegroundWindow()
    def still_focused():
        return bool(hwnd and win32gui.GetForegroundWindow() == hwnd and should_continue() and can_run())

    ensure_english_layout_silent()
    if not still_focused():
        return False

    _autoit_key_tap("esc")
    if not sleep_interruptible(1.25 + action_delay_seconds) or not still_focused():
        return False

    _autoit_key_tap("r")
    if not sleep_interruptible(0.75 + action_delay_seconds) or not still_focused():
        return False

    _autoit_key_tap("enter")
    if not sleep_interruptible(5.5 + action_delay_seconds):
        return False

    return True


def _run_walk_to_fish_path(
    *,
    sleep_interruptible: Callable[[float, float], bool],
    should_continue: Callable[[], bool],
    can_run: Callable[[], bool],
    playback_multiplier: float = 1.0,
    non_vip: bool = False,
) -> bool:
    # Custom fishing spot path takes priority: people fishing on the same
    # server can record their own spot from the spawn point and won't get
    # in each other's way. Falls back to the built-in default walk.
    events: list[dict[str, Any]] = []
    path_meta: dict[str, Any] | None = None
    try:
        from .custom_path_manager import load_path_for_feature_meta
        custom_events, path_meta = load_path_for_feature_meta("fishing")
        if custom_events:
            source = "bundled" if (path_meta or {}).get("bundled") else "custom"
            print(f"[Fishing] Using {source} route to the fishing spot.")
            events = custom_events
    except Exception:
        events = []
    if not events:
        path_meta = None
        events = WALK_TO_FISH_EVENTS
    if not events:
        return False

    # Walk-speed stamp: a custom path recorded in the current Non-VIP/VIP
    # mode plays exactly as recorded; a stamped path recorded in the other
    # mode is stretched/compressed to compensate. Legacy custom paths and
    # the bundled default walk (recorded on VIP) keep the old behavior:
    # stretch when Non-VIP mode is on.
    walk_mult = NON_VIP_WALK_SPEED_MULTIPLIER if non_vip else 1.0
    if path_meta is not None:
        try:
            from .custom_path_manager import resolve_walk_multiplier
            eff = resolve_walk_multiplier(path_meta, non_vip)
            if eff is not None:
                walk_mult = eff
        except Exception:
            pass
    return _run_recorded_events(
        events=events,
        sleep_interruptible=sleep_interruptible,
        should_continue=should_continue,
        can_run=can_run,
        speed_multiplier=walk_mult * playback_multiplier,
    )


def _run_walk_to_sell_fish_path(
    *,
    sleep_interruptible: Callable[[float, float], bool],
    should_continue: Callable[[], bool],
    can_run: Callable[[], bool],
    speed_multiplier: float = 1.0,
) -> bool:
    if not WALK_TO_SELL_FISH_EVENTS:
        return True
    from .custom_path_manager import refit_path_events

    return _run_recorded_events(
        events=refit_path_events(WALK_TO_SELL_FISH_EVENTS, {"client_rect": [0, 0, 1920, 1080]}),
        sleep_interruptible=sleep_interruptible,
        should_continue=should_continue,
        can_run=can_run,
        speed_multiplier=speed_multiplier,
    )


def _run_equip_aura_before_movement(
    *,
    cfg: dict[str, Any],
    sleep_interruptible: Callable[[float, float], bool],
    should_continue: Callable[[], bool],
    can_run: Callable[[], bool],
    open_aura_storage_cb: Callable[..., bool] | None = None,
) -> bool:
    if not bool(cfg.get("fishing_equip_aura_before_movement", False)):
        return True

    aura_name = str(cfg.get("fishing_movement_aura_name", "")).strip()
    if not aura_name:
        return True

    if not should_continue() or not can_run():
        return False

    step_delay = float(cfg.get("fishing_movement_aura_delay_seconds", 0.67)) + _get_fishing_actions_delay_seconds(cfg)
    aura_menu_x, aura_menu_y = cfg["aura_menu"]
    aura_search_x, aura_search_y = cfg["aura_search_bar"]
    first_slot_x, first_slot_y = cfg["first_aura_slot_pos"]
    equip_x, equip_y = cfg["equip_aura_button"]
    close_x, close_y = cfg["inventory_close_button"]

    # This aura is optional. Don't block the fishing route if chat can't be checked.
    if (aura_menu_x, aura_menu_y) == (0, 0) or open_aura_storage_cb is None:
        return True
    if not open_aura_storage_cb((aura_menu_x, aura_menu_y), can_input=lambda: should_continue() and can_run()):
        return should_continue() and can_run()
    if not sleep_interruptible(step_delay):
        return False

    if (aura_search_x, aura_search_y) != (0, 0):
        autoit.mouse_click("left", aura_search_x, aura_search_y, 1, speed=3)
    if not sleep_interruptible(step_delay):
        return False

    try:
        send_game_text(aura_name, paste=bool(cfg.get("azerty_mode")))
    except Exception:
        pass
    if not sleep_interruptible(step_delay):
        return False

    _autoit_key_tap("enter")
    if not sleep_interruptible(step_delay):
        return False

    if (first_slot_x, first_slot_y) != (0, 0):
        autoit.mouse_move(first_slot_x, first_slot_y, speed=3)
        if not sleep_interruptible(step_delay): return False
        try:
            autoit.mouse_wheel("up", max(1, int(round(5000 / 120.0))))
        except Exception:
            pass
        if not sleep_interruptible(step_delay): return False
        autoit.mouse_click("left", first_slot_x, first_slot_y, 1, speed=3)


    if not sleep_interruptible(step_delay): return False

    if (equip_x, equip_y) != (0, 0):
        autoit.mouse_click("left", equip_x, equip_y, 1, speed=3)
    if not sleep_interruptible(step_delay):
        return False

    if (close_x, close_y) != (0, 0):
        autoit.mouse_click("left", close_x, close_y, 1, speed=3)
        if not sleep_interruptible(step_delay):
            return False

    return True


def _run_sell_fish_sequence(
    *,
    cfg: dict[str, Any],
    fish_sell_count: int,
    sleep_interruptible: Callable[[float, float], bool],
    should_continue: Callable[[], bool],
    can_run: Callable[[], bool],
    walk_can_run_cb: Callable[[], bool] | None = None,
    activate_roblox_cb: Callable[[], bool] | None = None,
    close_chat_fn: Callable[[], None] | None = None,
    open_aura_storage_cb: Callable[..., bool] | None = None,
    set_busy_cb: Callable[[bool], None] | None = None,
    sell_confirmation_visible_cb: Callable[[tuple[int, int]], bool] | None = None,
    sale_diagnostic_dir: Path | None = None,
    click_point=None, sale_route=None, movement_aura=None, progress=None,
) -> bool | None:
    def sale_click(*args, **kwargs):
        if click_point is not None:
            return click_point((args[1],args[2]))
        autoit.mouse_click(*args,**kwargs)
        return True

    def detail(stage, note, probe=None, *, failed=False):
        if not detailed_log_enabled(cfg, "fish_sales"):
            return
        if isinstance(probe, SaleProbe):
            note += f"; probe={probe.reason}"
        if failed:
            filename = _save_sale_crop(sale_diagnostic_dir, probe)
            if filename:
                note += f"; local preview: fishing-sales/{filename}"
        print(f"[Fishing] [Details] Captain sale: {stage}: {note}")

    def input_ready():
        return should_continue() and can_run() and (not walk_can_run_cb or walk_can_run_cb())

    if fish_sell_count <= 0:
        return True
    # Across a foreground interruption the same sale may be entered again.
    # Record actual submissions, never infer stock or a successful server trade.
    if progress is None:
        progress = {}
    fish_sell_count = min(fish_sell_count, progress.setdefault("limit", fish_sell_count))
    submitted_sales = progress.get("submitted", 0)
    if set_busy_cb is not None:
        try:
            set_busy_cb(True)
        except Exception:
            pass

    fishing_actions_delay = _get_fishing_actions_delay_seconds(cfg)
    if not _run_respawn_sequence(
        sleep_interruptible=sleep_interruptible,
        should_continue=should_continue,
        can_run=can_run,
        action_delay_seconds=fishing_actions_delay,
        activate_roblox_cb=activate_roblox_cb,
    ):
        return False

    if submitted_sales >= fish_sell_count or progress.get("finished"):
        return True if submitted_sales else None

    if close_chat_fn is not None:
        try:
            close_chat_fn()
        except Exception as e:
            print(f"[Fishing] close_chat_fn error before selling: {e}")
    if not sleep_interruptible(0.2 + fishing_actions_delay):
        return False

    collections_x, collections_y = cfg["collections_button"]
    if (collections_x, collections_y) != (0, 0):
        if not input_ready():
            return False
        if not sale_click("left", collections_x, collections_y, speed=3):
            return False
    if not sleep_interruptible(1.0 + fishing_actions_delay):
        return False

    exit_x, exit_y = cfg["exit_collections_button"]
    if (exit_x, exit_y) != (0, 0):
        if not input_ready():
            return False
        if not sale_click("left", exit_x, exit_y, speed=3):
            return False
    if not sleep_interruptible(0.2 + fishing_actions_delay):
        return False

    if not (movement_aura or _run_equip_aura_before_movement)(
        cfg=cfg,
        sleep_interruptible=sleep_interruptible,
        should_continue=should_continue,
        can_run=can_run,
        open_aura_storage_cb=open_aura_storage_cb,
    ):
        return False

    non_vip = bool(cfg.get("non_vip_movement_path", False))
    _walk_mult = NON_VIP_WALK_SPEED_MULTIPLIER if non_vip else 1.0
    _playback_mult = float(cfg.get("fishing_playback_multiplier", 1.0))
    _combined_multiplier = _walk_mult * _playback_mult
    if not (sale_route or _run_walk_to_sell_fish_path)(
        sleep_interruptible=sleep_interruptible,
        should_continue=should_continue,
        can_run=walk_can_run_cb or can_run,
        speed_multiplier=_combined_multiplier,
    ):
        return False

    dialogue_x, dialogue_y = cfg["fishing_flarg_dialogue_box"]
    if (dialogue_x, dialogue_y) != (0, 0):
        if not skip_npc_dialogue(
            lambda: input_ready() and sale_click("left", dialogue_x, dialogue_y, 1, speed=3),
            sleep_interruptible, between=0.5 + 2 * fishing_actions_delay,
            settle=0.6 + fishing_actions_delay,
        ):
            return False
    elif not sleep_interruptible(0.6 + fishing_actions_delay):
        return False

    steps = ("fishing_shop_sell_tab", "fishing_shop_first_fish", "fishing_shop_sell_all_button")
    open_point = cfg["fishing_shop_open_button"]
    close_point = cfg["fishing_shop_close_button"]
    confirm_point = cfg["fishing_confirm_sell_all_button"]
    points = [open_point, *(cfg[key] for key in steps), confirm_point, close_point]
    if ((0, 0) in points or len(set(points)) != len(points) or not sell_confirmation_visible_cb):
        print("[Fishing] Missing or overlapping sale controls. Sale skipped.")
        return None
    if not input_ready():
        return False
    if not sale_click("left", *open_point, 1, speed=3):
        return False
    if not sleep_interruptible(1.5 + fishing_actions_delay):
        return False

    for selection in range(submitted_sales, int(fish_sell_count)):
        detail("selection", f"{selection + 1}/{fish_sell_count}")
        for key in steps:
            if not input_ready():
                return False
            if not sale_click("left", *cfg[key], 1, speed=3):
                return False
            detail("Sell tab" if key == "fishing_shop_sell_tab" else key.removeprefix("fishing_shop_"),
                   "calibrated click sent")
            if not sleep_interruptible(0.5 + fishing_actions_delay):
                return False

        probe = None
        for attempt in range(6):
            if not input_ready():
                return False
            probe = sell_confirmation_visible_cb(confirm_point)
            if probe:
                break
            if attempt < 5 and not sleep_interruptible(.35):
                return False
        if not probe:
            progress["finished"] = True
            reason = probe.reason if isinstance(probe, SaleProbe) else "not detected"
            detail("dialog", "not verified after 6 checks", probe,
                   failed=not submitted_sales or "absent" not in reason)
            print(f"[Fishing] Sell confirmation not found after {submitted_sales} submitted selections "
                  f"({submitted_sales}/{fish_sell_count}, {reason}). No further selection attempted.")
            break
        detail("dialog", f"confirmed on check {attempt + 1}/6", probe)
        if not input_ready():
            return False
        if not sale_click("left", *confirm_point, 1, speed=3):
            return False
        submitted_sales += 1
        progress["submitted"] = submitted_sales
        detail("result", "Sell confirmation click sent")
        if not sleep_interruptible(1.5 + fishing_actions_delay):
            return False

    if not input_ready():
        return False
    if not sale_click("left", *close_point, 1, speed=3):
        return False
    if not sleep_interruptible(0.85 + fishing_actions_delay):
        return False

    return True if submitted_sales else None


def _wait_for_cast_state(point, cast_visible, focused, pause, *, attempts=FISH_PROBE_ATTEMPTS):
    """Allow the calibrated Fish control to finish its opening animation."""
    for attempt in range(attempts):
        if not focused():
            return "interrupted"
        visible = cast_visible(point)
        if not focused():
            return "interrupted"
        if visible in ("blocked", "interrupted"):
            return visible
        if visible is True or visible == "ready":
            return "ready"
        if attempt + 1 < attempts and not pause(FISH_PROBE_INTERVAL):
            return "interrupted"
    return "missing"


def _recover_after_route(point, close, *, probe, pause, active, clear, click, log):
    """Three Fish samples, one calibrated X if absent, then three more samples."""
    closed = False
    misses = 0
    waiting = False
    while active():
        # A pending action or unavailable capture is not a missing Fish button.
        # Wait in place if input ownership or the Fish reading is unavailable.
        if not clear():
            misses = 0
            if not active() or not pause(FISH_PROBE_INTERVAL):
                return "interrupted"
            continue
        if not active():
            return "interrupted"
        state = probe(point, close)
        if not active() or state == "interrupted":
            return "interrupted"
        if state == "blocked":
            misses = 0
            if not waiting:
                log("Fish reading unavailable. Waiting in place; check the game window and OCR engine.")
                waiting = True
            if not pause(FISH_PROBE_INTERVAL):
                return "interrupted"
            continue
        if state == "ready":
            if closed or waiting:
                log("Fish verified on a fresh frame after waiting for the UI.")
            return "ready"
        waiting = False
        misses += 1
        if misses < FISH_PROBE_ATTEMPTS:
            if not pause(FISH_PROBE_INTERVAL):
                return "interrupted"
            continue
        if closed or tuple(close) in ((0, 0), tuple(point)):
            return "missing"
        if not active() or not click(close):
            return "interrupted"
        closed = True
        misses = 0
        log("Fish not visible after three checks. Sent calibrated catch X once.")
        if not pause(FISH_PROBE_INTERVAL):
            return "interrupted"
    return "interrupted"


def fishing_cycle_pending(state):
    return bool(state and any(state.get(key) for key in (
        "fishing_pending_cast", "fishing_pending_result", "profile_pending_result",
        "fishing_sale_pending", "fishing_recover_route",
    )))


def run_fishing_loop(
    *,
    stop_event: threading.Event | None = None,
    session_running_cb: Callable[[], bool] | None = None,
    can_run_cb: Callable[[], bool] | None = None,
    config_provider: Callable[[], dict[str, Any]] | None = None,
    config_refresh_seconds: float = 2.0,
    log_prefix: str = "[Fishing]",
    print_start_stop: bool = True,
    on_failsafe_timeout: Callable[[], None] | None = None,
    run_br_sc_sequence_cb: Callable[[], bool] | None = None,
    run_merchant_sequence_cb: Callable[[], bool] | None = None,
    merchant_ocr_check_cb: Callable[[], bool] | None = None,
    activate_roblox_cb: Callable[[], bool] | None = None,
    close_chat_fn: Callable[[], None] | None = None,
    open_aura_storage_cb: Callable[..., bool] | None = None,
    runtime_state: dict[str, Any] | None = None,
    on_catch_cb: Callable[[], None] | None = None,
    set_fishing_busy_cb: Callable[[bool], None] | None = None,
    on_f2_pressed_cb: Callable[[], None] | None = None,
    run_safe_window_cb: Callable[[], bool | None] | None = None,
    input_session_cb: Callable[[], Any] | None = None,
    run_pre_cast_cb: Callable[[], bool] | None = None,
    run_post_sale_cb: Callable[[], bool] | None = None,
    invalid_calibration_cb: Callable[[dict[str, Any]], str] | None = None,
    cast_button_visible_cb: Callable[[tuple[int, int]], bool] | None = None,
    route_state_cb: Callable[[tuple[int, int], tuple[int, int]], str] | None = None,
    sell_confirmation_visible_cb: Callable[[tuple[int, int]], bool] | None = None,
    sale_diagnostic_dir: Path | None = None,
    visual_confirmation: bool = False,
    is_game_focused_cb: Callable[[], bool] | None = None,
    cleanup_focused_cb: Callable[[], bool] | None = None,
    biome_pending_cb: Callable[[], bool] | None = None,
    recovery_pending_cb: Callable[[], bool] | None = None,
    reconnect_epoch_cb: Callable[[], int] | None = None,
    ui_clear_cb: Callable[[], bool] | None = None,
    spot=None,
    on_spot_catch_cb=None,
    profile_session=None,
) -> bool:
    stop_event = stop_event or threading.Event()
    if spot is not None and profile_session is not None:
        raise ValueError("Choose either Spot or full profile fishing.")
    if profile_session is not None:
        visual_confirmation = True
        session_running_cb = can_run_cb = is_game_focused_cb = cleanup_focused_cb = profile_session.ready
    if spot is not None:
        # Keep the cast/reel timings shared, but never borrow the route's
        # scheduler, sale counters, recovery hooks or focus changes.
        visual_confirmation = True
        runtime_state = set_fishing_busy_cb = run_pre_cast_cb = None
        recovery_pending_cb = biome_pending_cb = ui_clear_cb = None
        activate_roblox_cb = on_failsafe_timeout = None
        can_run_cb = is_game_focused_cb = spot.ready
        invalid_calibration_cb = spot.validate
    config_provider = config_provider or _load_config_file
    merchant_retry_at = 0.0
    sale_retry_at = 0.0
    merchant_ocr_retry_at = 0.0
    br_sc_retry_at = 0.0
    busy_owned = False

    def _set_busy(busy: bool) -> None:
        nonlocal busy_owned
        busy_owned = busy
        if set_fishing_busy_cb is not None:
            try:
                set_fishing_busy_cb(busy)
            except Exception:
                pass

    def _run_br_sc_sequence() -> bool:
        nonlocal br_sc_retry_at
        if run_br_sc_sequence_cb is None:
            br_sc_retry_at = time.monotonic() + 60.0
            return False
        try:
            result = bool(run_br_sc_sequence_cb())
        except Exception:
            result = False
        br_sc_retry_at = 0.0 if result else time.monotonic() + 60.0
        return result

    def _run_merchant_sequence() -> bool:
        nonlocal merchant_retry_at
        if run_merchant_sequence_cb is None:
            merchant_retry_at = time.monotonic() + 60.0
            return False
        try:
            result = bool(run_merchant_sequence_cb())
        except Exception:
            result = False
        merchant_retry_at = 0.0 if result else time.monotonic() + 60.0
        return result

    def _should_continue() -> bool:
        return not stop_event.is_set() and (session_running_cb is None or session_running_cb())

    def _handoff_pending() -> bool:
        return bool((biome_pending_cb and biome_pending_cb())
                    or (recovery_pending_cb and recovery_pending_cb()))

    def _can_run() -> bool:
        if can_run_cb is None:
            return True
        try:
            return bool(can_run_cb())
        except Exception:
            return False

    def _sleep_interruptible(seconds: float, poll: float = 0.02) -> bool:
        end = time.monotonic() + max(0.0, float(seconds))
        while time.monotonic() < end:
            if not _should_continue() or not _can_run():
                return False
            remaining = end - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(poll, remaining))
        return _should_continue() and _can_run()

    def _get_due_actions() -> tuple[bool, int, bool, bool, bool]:
        sell_after = max(1, int(cfg.get("fishing_sell_after_x_fish", 30)))
        should_sell = (bool(cfg.get("fishing_enable_selling", False)) and fish_caught_count >= sell_after
                       and time.monotonic() >= sale_retry_at)
        sell_count = max(1, int(cfg.get("fishing_sell_how_many_fish", 1)))

        use_merchant_every_x = bool(cfg.get("fishing_use_merchant_every_x_fish", False))
        merchant_after = max(1, int(cfg.get("fishing_merchant_every_x_fish", 30)))
        should_use_merchant = use_merchant_every_x and (fish_caught_since_merchant >= merchant_after) and time.monotonic() >= merchant_retry_at

        use_merchant_ocr_every_x = bool(cfg.get("fishing_use_merchant_ocr_every_x_fish", False))
        merchant_ocr_after = max(1, int(cfg.get("fishing_merchant_ocr_every_x_fish_amt", 30)))
        should_use_merchant_ocr = (use_merchant_ocr_every_x and not use_merchant_every_x
                                   and fish_caught_since_merchant_ocr >= merchant_ocr_after
                                   and time.monotonic() >= merchant_ocr_retry_at)

        use_br_sc_every_x = bool(cfg.get("fishing_use_br_sc_every_x_fish", False) or cfg.get("fishing_use_bs_every_x_fish", False))
        br_sc_after = max(1, int(cfg.get("fishing_br_sc_every_x_fish", 30)))
        should_use_br_sc = use_br_sc_every_x and (fish_caught_since_br_sc >= br_sc_after) and time.monotonic() >= br_sc_retry_at

        return should_sell, sell_count, should_use_merchant, should_use_br_sc, should_use_merchant_ocr

    cfg = load_fishing_config(config_provider())
    next_cfg_refresh_at = time.monotonic()
    was_runnable = False

    runtime_state_dict = runtime_state if isinstance(runtime_state, dict) else None
    # The pending screen state belongs to this Player, not the action queue.
    result_key = "profile_pending_result" if profile_session is not None else "fishing_pending_result"
    epoch = reconnect_epoch_cb() if reconnect_epoch_cb else None
    if runtime_state_dict is not None and reconnect_epoch_cb:
        if runtime_state_dict.get("fishing_epoch", epoch) != epoch:
            for key in ("fishing_pending_cast", result_key, "fishing_sale_pending", "fishing_recover_route"):
                runtime_state_dict.pop(key, None)
        runtime_state_dict["fishing_epoch"] = epoch

    def _state_counter(name: str) -> int:
        if runtime_state_dict is None:
            return 0
        try:
            value = int(runtime_state_dict.get(name, 0))
            return value if value >= 0 else 0
        except Exception:
            return 0

    def _state_flag(name: str) -> bool:
        if runtime_state_dict is None:
            return False
        try:
            return bool(runtime_state_dict.get(name, False))
        except Exception:
            return False

    def _set_state_flag(name: str, value: bool) -> None:
        if runtime_state_dict is None:
            return
        runtime_state_dict[name] = bool(value)

    def _consume_state_flag(name: str) -> bool:
        value = _state_flag(name)
        _set_state_flag(name, False)
        return value

    def _run_merchant_sequence_with_state() -> tuple[bool, bool]:
        nonlocal merchant_retry_at
        used = _run_merchant_sequence()
        moved = _consume_state_flag("merchant_requires_reset")
        visited = runtime_state_dict is None or runtime_state_dict.pop("merchant_visit_confirmed", True)
        if used and not visited:
            # Teleport may already have consumed an item. Keep the visit due without spamming Use.
            merchant_retry_at = time.monotonic() + 300.0
        return used and visited, moved

    if runtime_state_dict is not None:
        merchant_retry_at = runtime_state_dict.get("merchant_retry_at", 0.0)
        br_sc_retry_at = runtime_state_dict.get("br_sc_retry_at", 0.0)
        sale_retry_at = runtime_state_dict.get("sale_retry_at", 0.0)
        merchant_ocr_retry_at = runtime_state_dict.get("merchant_ocr_retry_at", 0.0)
    fish_caught_count = _state_counter("fish_caught_count")
    fish_caught_since_merchant = _state_counter("fish_caught_since_merchant")
    fish_caught_since_merchant_ocr = _state_counter("fish_caught_since_merchant_ocr")
    fish_caught_since_br_sc = _state_counter("fish_caught_since_br_sc")
    _set_state_flag("merchant_requires_reset", False)

    def _persist_runtime_counters() -> None:
        if runtime_state_dict is None:
            return
        runtime_state_dict["merchant_retry_at"] = merchant_retry_at
        runtime_state_dict["br_sc_retry_at"] = br_sc_retry_at
        runtime_state_dict["sale_retry_at"] = sale_retry_at
        runtime_state_dict["merchant_ocr_retry_at"] = merchant_ocr_retry_at
        runtime_state_dict["fish_caught_count"] = max(0, int(fish_caught_count))
        runtime_state_dict["fish_caught_since_merchant"] = max(0, int(fish_caught_since_merchant))
        runtime_state_dict["fish_caught_since_merchant_ocr"] = max(0, int(fish_caught_since_merchant_ocr))
        runtime_state_dict["fish_caught_since_br_sc"] = max(0, int(fish_caught_since_br_sc))

    def _record_catch():
        nonlocal fish_caught_count, fish_caught_since_merchant
        nonlocal fish_caught_since_merchant_ocr, fish_caught_since_br_sc
        fish_caught_count += 1
        fish_caught_since_merchant += 1
        fish_caught_since_merchant_ocr += 1
        fish_caught_since_br_sc += 1
        _persist_runtime_counters()
        if spot is None and on_catch_cb:
            on_catch_cb()

    def _ui_clear():
        try:
            return not ui_clear_cb or bool(ui_clear_cb())
        except Exception:
            return False

    def _run_window_actions(after_sale=False) -> bool | None:
        """True requires a route, False a fresh Fish check, None means idle."""
        nonlocal fish_caught_since_merchant, fish_caught_since_merchant_ocr, fish_caught_since_br_sc
        nonlocal merchant_ocr_retry_at
        callback = (run_post_sale_cb or run_safe_window_cb) if after_sale else run_safe_window_cb
        if not _should_continue() or not _can_run() or _handoff_pending():
            return False
        if after_sale and not _ui_clear():
            return False
        outcome = callback() if callback else None
        needs_route = bool(outcome)
        if needs_route and not after_sale:
            return True
        if not _should_continue() or not _can_run() or _handoff_pending() or not _ui_clear():
            return needs_route
        _, _, merchant_due, br_sc_due, ocr_due = _get_due_actions()
        if merchant_due and _should_continue() and _can_run() and not _handoff_pending():
            if detailed_log_enabled(cfg, "merchants"):
                print(f"{log_prefix} Merchant due after {fish_caught_since_merchant} catches.")
            ran, moved = _run_merchant_sequence_with_state()
            if ran:
                fish_caught_since_merchant = 0
            if moved:
                _persist_runtime_counters()
                return True
        if (ocr_due and merchant_ocr_check_cb is not None and _should_continue()
                and _can_run() and not _handoff_pending()):
            try:
                if merchant_ocr_check_cb():
                    fish_caught_since_merchant_ocr = 0
                else:
                    merchant_ocr_retry_at = time.monotonic() + 60.0
            except Exception as e:
                merchant_ocr_retry_at = time.monotonic() + 60.0
                print(f"{log_prefix} Merchant OCR failed ({type(e).__name__}).")
        if (br_sc_due and _should_continue() and _can_run() and not _handoff_pending()
                and (not (merchant_due or ocr_due) or _ui_clear())):
            print(f"{log_prefix} BR/SC due after {fish_caught_since_br_sc} catches.")
            if _run_br_sc_sequence():
                fish_caught_since_br_sc = 0
        _persist_runtime_counters()
        if outcome is None and not (merchant_due or br_sc_due or ocr_due):
            return None
        return needs_route

    def _cast_state(point):
        if route_state_cb and spot is None:
            return route_state_cb(point, cfg["fishing_close_button_pos"])
        state = cast_button_visible_cb(point) if cast_button_visible_cb else False
        if state in ("interrupted","blocked","missing","ready"):return state
        return "ready" if state else "missing"

    def _cast_visible(point):
        return _cast_state(point) == "ready"

    def _ready_to_recast(point, idle, observed_at, session):
        if not _owns_fishing_input() or not _ui_clear():
            return False
        # Reuse the post-X read only on an idle boundary in the same client.
        fresh = (idle and time.monotonic() - observed_at < FISH_PROBE_INTERVAL
                 and (not input_session_cb or (session and input_session_cb() == session)))
        return (fresh or _cast_visible(point)) and _owns_fishing_input() and not _handoff_pending()

    def _trace(message):
        if detailed_log_enabled(cfg, "fishing"):
            print(f"{log_prefix} [Details] {message}")

    def _owns_fishing_input():
        return (_should_continue() and _can_run() and _multi_main_focus_ok(cfg)
                and (not is_game_focused_cb or is_game_focused_cb()))

    def _click_fishing(point):
        if spot is not None:
            return spot.click(point)
        if profile_session is not None:
            return profile_session.click(point)
        autoit.mouse_click("left", *point, speed=3)
        return True

    def _pre_cast_window(point):
        if run_pre_cast_cb is None:
            return "ready"
        moved = run_pre_cast_cb()
        if _handoff_pending():
            return "handoff"
        if moved:
            return "route"
        if moved is None:
            return "ready"
        if not _owns_fishing_input() or not _ui_clear():
            return "wait"
        return "ready" if not has_confirmation or _cast_visible(point) else "wait"

    def _record_route_miss(reason):
        nonlocal consecutive_route_misses
        consecutive_route_misses += 1
        if profile_session is not None and runtime_state_dict is not None:
            runtime_state_dict["profile_route_misses"] = consecutive_route_misses
        print(f"{log_prefix} {reason} ({min(consecutive_route_misses, 2)}/2).")
        if consecutive_route_misses >= 2 and cfg.get("fishing_failsafe_rejoin") and on_failsafe_timeout:
            try:
                on_failsafe_timeout()
            except Exception as e:
                print(f"{log_prefix} Rejoin check failed: {e}")
            if recovery_pending_cb and recovery_pending_cb():
                return True
            consecutive_route_misses = 0
        return False

    _persist_runtime_counters()
    last_start_fishing_click_at: float | None = None
    extended_bite_wait = False
    unconfirmed_route = False
    consecutive_route_misses = _state_counter("profile_route_misses") if profile_session is not None else 0
    result_since = None
    result_close_attempts = 0
    fish_was_missing = False
    logged_bar_miss = False
    saw_minigame = False
    next_result_click_at = 0.0
    result_probe_misses = 0
    fish_read_unavailable = False
    has_confirmation = visual_confirmation or cast_button_visible_cb is not None

    sale_pending = _state_flag("fishing_sale_pending")
    sale_progress = runtime_state_dict.get("sale_progress", {}) if runtime_state_dict is not None else {}
    recovering_result = _state_flag("fishing_recover_route")

    def _protected_cycle():
        return (last_start_fishing_click_at is not None or result_since is not None
                or sale_pending or recovering_result)

    def _save_cast():
        if runtime_state_dict is not None:
            if last_start_fishing_click_at is None or result_since is not None:
                runtime_state_dict.pop("fishing_pending_cast", None)
            else:
                runtime_state_dict["fishing_pending_cast"] = {
                    "started_at": last_start_fishing_click_at, "extended": extended_bite_wait,
                }

    def _send_cast(point):
        nonlocal last_start_fishing_click_at, extended_bite_wait
        if not _owns_fishing_input():
            return False
        last_start_fishing_click_at = time.monotonic()
        extended_bite_wait = False
        _save_cast()
        if not _click_fishing(point):
            # Even a revoked click may have reached Roblox. Recover the same cycle.
            return False
        last_start_fishing_click_at = time.monotonic()
        _save_cast()
        return True

    def _save_result():
        if runtime_state_dict is not None:
            if result_since is None:
                runtime_state_dict.pop(result_key, None)
            else:
                runtime_state_dict[result_key] = {
                    "saw_minigame": saw_minigame, "fish_was_missing": fish_was_missing,
                    "attempts": result_close_attempts, "probe_misses": result_probe_misses,
                    "next_click_at": next_result_click_at,
                }

    def _begin_result_check(delay=CATCH_RESULT_CLOSE_DELAY, *, sleep=True):
        nonlocal result_since, result_close_attempts, next_result_click_at, result_probe_misses, fish_was_missing, fish_read_unavailable
        fish_read_unavailable = False
        result_since = time.monotonic()
        if spot is not None:
            spot.status("Closing the catch result")
        elif profile_session is not None:
            profile_session.status("Closing the catch result")
        result_close_attempts = 0
        next_result_click_at = result_since + delay
        result_probe_misses = 0
        fish_was_missing = False
        _save_result()
        _save_cast()
        if sleep:
            _sleep_interruptible(delay)

    sct = None
    if mss is not None:
        try:
            sct = mss.mss()
        except Exception:
            sct = None

    if print_start_stop:
        print(f"{log_prefix} started")
    if print_start_stop and spot is None:
        print(
            f"{log_prefix} session fish counters: total={fish_caught_count}, "
            f"merchant={fish_caught_since_merchant}, br_sc={fish_caught_since_br_sc}"
        )

    invalid_calibration = ""
    route_focused = cleanup_focused_cb or is_game_focused_cb

    def _walk_guard():
        # Resolve the game window once per playback. During the route keep
        # checking that HWND, without enumerating all windows for every key.
        hwnd = None

        def can_walk():
            nonlocal hwnd
            if not _should_continue() or not _can_run():
                return False
            if not route_focused:
                return _multi_main_focus_ok(cfg)
            try:
                current = win32gui.GetForegroundWindow()
                if hwnd is None:
                    if (not current or not _multi_main_focus_ok(cfg) or not route_focused()
                            or win32gui.GetForegroundWindow() != current):
                        return False
                    hwnd = current
                if current != hwnd:
                    _trace("Route interrupted: Roblox lost focus; ignoring pending inputs.")
                    return False
                return True
            except Exception:
                return False

        return can_walk

    first_route = not _state_flag("fishing_first_route_started")
    waiting_to_recast = False
    waiting_for_panel = False
    if runtime_state_dict is not None:
        pending = runtime_state_dict.get(result_key)
        pending_cast = runtime_state_dict.get("fishing_pending_cast")
        if isinstance(pending, dict):
            result_since = time.monotonic()
            result_close_attempts = int(pending["attempts"])
            result_probe_misses = int(pending["probe_misses"])
            fish_was_missing = bool(pending["fish_was_missing"])
            saw_minigame = bool(pending["saw_minigame"])
            next_result_click_at = float(pending["next_click_at"])
            was_runnable = True
        elif isinstance(pending_cast, dict):
            last_start_fishing_click_at = float(pending_cast["started_at"])
            extended_bite_wait = bool(pending_cast["extended"])
            unconfirmed_route = was_runnable = True
        elif (profile_session is not None and not sale_pending and not recovering_result
              and not first_route and _state_flag("profile_at_spot") and not _get_due_actions()[0]):
            was_runnable = waiting_to_recast = True
        if profile_session is not None:
            _set_state_flag("profile_at_spot", False)
    try:
        while _should_continue():
            now = time.monotonic()
            if now >= next_cfg_refresh_at:
                try:
                    cfg = load_fishing_config(config_provider())
                except Exception:
                    if spot is not None or profile_session is not None:
                        raise
                    cfg = load_fishing_config()
                next_cfg_refresh_at = now + max(0.2, float(config_refresh_seconds))
                missing = invalid_calibration_cb(cfg) if invalid_calibration_cb else ""
                x, y, width, height = cfg["fishing_bar_region"]
                px, py = cfg["fishing_midbar_sample_pos"]
                if not missing and not (x <= px < x + width and y <= py < y + height):
                    missing = "Mid Bar Color Sample must be inside the upper Fishing Bar Region"
                if missing and missing != invalid_calibration:
                    print(f"{log_prefix} Waiting for valid calibration: {missing}.")
                invalid_calibration = missing

            if reconnect_epoch_cb and reconnect_epoch_cb() != epoch:
                # Confirmed reconnect invalidates the old Player's screen state.
                epoch = reconnect_epoch_cb()
                if runtime_state_dict is not None:
                    runtime_state_dict["fishing_epoch"] = epoch
                result_since = last_start_fishing_click_at = None
                sale_pending = recovering_result = False
                _save_result()
                _save_cast()
                _set_state_flag("fishing_sale_pending", False)
                _set_state_flag("fishing_recover_route", False)
                waiting_to_recast = was_runnable = False
            if invalid_calibration or not _can_run():
                # A temporary input pause is not the end of a catch or sale.
                if not _protected_cycle():
                    waiting_to_recast = was_runnable = False
                    _set_busy(False)
                    unconfirmed_route = False
                    consecutive_route_misses = 0
                else:
                    _set_busy(True)
                time.sleep(0.2 if spot is not None else 0.05)
                continue

            _set_busy(True)
            if not _should_continue() or not _can_run():
                continue

            if spot is None and waiting_to_recast:
                if _handoff_pending():
                    return True
                point = cfg["fishing_click_position"]
                if not _owns_fishing_input() or not _ui_clear():
                    _sleep_interruptible(FISH_PROBE_INTERVAL)
                    continue
                active = lambda: _owns_fishing_input() and not _handoff_pending()
                cast_state = _wait_for_cast_state(point, _cast_state, active, _sleep_interruptible)
                if cast_state == "blocked":
                    if not fish_read_unavailable:
                        print(f"{log_prefix} Fish reading unavailable after the action. Check the game window and OCR; waiting in place.")
                        fish_read_unavailable = True
                    _sleep_interruptible(FISH_PROBE_INTERVAL)
                    continue
                fish_read_unavailable = False
                if cast_state == "missing":
                    waiting_to_recast = was_runnable = False
                    last_start_fishing_click_at = None
                    print(f"{log_prefix} Fish still missing after the action; restarting the route.")
                    continue
                if cast_state != "ready" or not _ui_clear() or not active():
                    continue
                boundary = _pre_cast_window(point)
                if boundary == "handoff":
                    return True
                if boundary == "route":
                    waiting_to_recast = was_runnable = False
                    continue
                if boundary != "ready":
                    continue
                if _send_cast(point):
                    waiting_to_recast = False
                    _trace(f"Recast input sent at {point} after waiting for the game UI.")
                    _sleep_interruptible(0.3)
                elif last_start_fishing_click_at is not None:
                    waiting_to_recast = False
                continue

            if spot is not None and not was_runnable:
                # A missing Fish button is not a request to walk, respawn or
                # close an unknown window. Wait for the player to be ready.
                cast_point = cfg["fishing_click_position"]
                spot.status("Waiting for Fish")
                state = _wait_for_cast_state(cast_point, _cast_state,
                                             _owns_fishing_input, _sleep_interruptible)
                if state == "blocked" and not fish_read_unavailable:
                    print(f"{log_prefix} Fish reading unavailable. Check the game window and OCR.")
                    fish_read_unavailable = True
                elif state != "blocked":
                    fish_read_unavailable = False
                if state != "ready" or not _owns_fishing_input():
                    _sleep_interruptible(FISH_PROBE_INTERVAL)
                    continue
                if not _send_cast(cast_point):
                    was_runnable = last_start_fishing_click_at is not None
                    _sleep_interruptible(FISH_PROBE_INTERVAL)
                    continue
                was_runnable = True
                spot.status("Waiting for a bite")
                _sleep_interruptible(0.25)
                continue

            if not was_runnable:
                route_handoff = lambda: _handoff_pending() and not (recovering_result or sale_pending)
                if route_handoff():
                    return True
                if route_focused and activate_roblox_cb:
                    if not route_focused():
                        try:
                            activate_roblox_cb()
                        except Exception:
                            pass
                    if not route_focused():
                        _sleep_interruptible(0.5)
                        continue
                if not _ui_clear():
                    if not waiting_for_panel:
                        print(f"{log_prefix} Waiting for the game UI to clear before the route.")
                        waiting_for_panel = True
                    time.sleep(0.75)
                    continue
                waiting_for_panel = False
                result_since = None
                should_sell, sell_count, _, _, _ = _get_due_actions()
                selling_enabled = cfg["fishing_enable_selling"]
                starting_with_sale = first_route and selling_enabled and cfg["fishing_reverse"]
                sale_due = should_sell or starting_with_sale or sale_pending
                if sale_due:
                    sale_pending = True
                    _set_state_flag("fishing_sale_pending", True)
                    if runtime_state_dict is not None:
                        runtime_state_dict["sale_progress"] = sale_progress
                    print(f"{log_prefix} Starting sale after {fish_caught_count} catches ({sell_count} selections).")
                    sale_result = profile_session.sell(sell_count) if profile_session is not None else _run_sell_fish_sequence(
                        cfg=cfg,
                        fish_sell_count=sell_count, progress=sale_progress,
                        sleep_interruptible=_sleep_interruptible,
                        should_continue=_should_continue,
                        can_run=_can_run,
                        walk_can_run_cb=_walk_guard(),
                        activate_roblox_cb=activate_roblox_cb,
                        close_chat_fn=close_chat_fn,
                        open_aura_storage_cb=open_aura_storage_cb,
                        set_busy_cb=_set_busy,
                        sell_confirmation_visible_cb=sell_confirmation_visible_cb,
                        sale_diagnostic_dir=sale_diagnostic_dir,
                    )
                    if sale_result is False:
                        if _should_continue() and _can_run():
                            _sleep_interruptible(2.0)
                        continue
                    sale_pending = False
                    sale_progress = {}
                    if runtime_state_dict is not None:
                        runtime_state_dict.pop("sale_progress", None)
                    _set_state_flag("fishing_sale_pending", False)
                if first_route:
                    first_route = False
                    _set_state_flag("fishing_first_route_started", True)
                if sale_due:
                    if sale_result:
                        had_catch = fish_caught_count > 0 and not starting_with_sale
                        fish_caught_count = 0
                        _persist_runtime_counters()
                        print(f"{log_prefix} Sale route ended. Checking queued actions before fishing.")
                        if had_catch and not recovering_result and not route_handoff() and _ui_clear():
                            # Queued paths start at spawn. The regular return to
                            # fishing already has its own reset and UI guard.
                            if not _run_respawn_sequence(
                                sleep_interruptible=_sleep_interruptible,
                                should_continue=_should_continue, can_run=_owns_fishing_input,
                                action_delay_seconds=_get_fishing_actions_delay_seconds(cfg),
                                activate_roblox_cb=activate_roblox_cb,
                            ):
                                continue
                            _run_window_actions(after_sale=True)
                        elif not had_catch and not recovering_result and _ui_clear():
                            _run_window_actions()
                    else:
                        sale_retry_at = time.monotonic() + 120.0
                        _persist_runtime_counters()
                        print(f"{log_prefix} No sale confirmed; keeping the catch count and returning to fishing.")
                    if route_handoff():
                        return True
                    if not _should_continue() or not _can_run() or not _ui_clear():
                        continue

                if profile_session is not None:
                    if not profile_session.prepare_route(cfg):
                        continue
                else:
                    if not _run_pre_fishing_sequence(
                        cfg=cfg,
                        sleep_interruptible=_sleep_interruptible,
                        should_continue=_should_continue,
                        can_run=_owns_fishing_input,
                        activate_roblox_cb=activate_roblox_cb,
                        close_chat_fn=close_chat_fn,
                    ):
                        continue
                    if route_handoff():
                        return True
                    if not _run_equip_aura_before_movement(
                        cfg=cfg,
                        sleep_interruptible=_sleep_interruptible,
                        should_continue=_should_continue,
                        can_run=_owns_fishing_input,
                        open_aura_storage_cb=open_aura_storage_cb,
                    ):
                        continue
                    if cfg.get("fishing_equip_aura_before_movement") and not _ui_clear():
                        continue
                    if route_handoff():
                        return True
                    if not _run_walk_to_fish_path(
                        sleep_interruptible=_sleep_interruptible,
                        should_continue=_should_continue,
                        can_run=_walk_guard(),
                        playback_multiplier=float(cfg.get("fishing_playback_multiplier", 1.0)),
                        non_vip=bool(cfg.get("non_vip_movement_path", False)),
                    ):
                        continue
                
                if not _sleep_interruptible(0.5):
                    continue
                close_point = cfg["fishing_close_button_pos"]
                if route_handoff():
                    return True
                if not _ui_clear():
                    continue
                cast_point = cfg["fishing_click_position"]
                if visual_confirmation and route_state_cb:
                    cast_state = _recover_after_route(
                        cast_point, close_point, probe=route_state_cb, pause=_sleep_interruptible,
                        active=lambda: _owns_fishing_input() and not route_handoff(),
                        clear=_ui_clear, click=_click_fishing, log=lambda msg: print(f"{log_prefix} {msg}"),
                    )
                elif visual_confirmation:
                    cast_state = _recover_after_route(
                        cast_point, close_point,
                        probe=lambda point, _: _cast_state(point),
                        pause=_sleep_interruptible,
                        active=lambda: _owns_fishing_input() and not route_handoff(),
                        clear=_ui_clear, click=_click_fishing, log=_trace,
                    )
                else:
                    cast_state = "ready"
                if route_handoff():
                    return True
                _trace(f"After route: Fish {cast_state} at {cast_point}.")
                if cast_state == "interrupted":
                    continue
                if cast_state == "missing":
                    if _record_route_miss("Fish not detected after the route; check path and Fish point"):
                        # The route reset has finished. Only the fishing failsafe may leave here.
                        recovering_result = False
                        _set_state_flag("fishing_recover_route", False)
                        return True
                    _sleep_interruptible(2.0)
                    continue
                if cast_state != "ready" or (visual_confirmation and not _owns_fishing_input()):
                    continue
                recovering_result = False
                _set_state_flag("fishing_recover_route", False)
                if _handoff_pending():
                    return True
                boundary = _pre_cast_window(cast_point)
                if boundary == "handoff":
                    return True
                if boundary == "route":
                    continue
                if boundary != "ready":
                    was_runnable = waiting_to_recast = True
                    continue
                if not _send_cast(cast_point):
                    was_runnable = last_start_fishing_click_at is not None
                    continue
                _trace(f"Cast input sent at {cast_point}; waiting for the bite indicator.")
                unconfirmed_route = was_runnable = True
                if not _sleep_interruptible(0.25): continue

            if (result_since is None and last_start_fishing_click_at is not None
                    and now - last_start_fishing_click_at >= 60.0):
                if visual_confirmation:
                    if not _owns_fishing_input():
                        time.sleep(0.10)
                        continue
                    observed = _cast_state(cfg["fishing_click_position"])
                    if observed in ("blocked", "interrupted"):
                        if observed == "blocked" and not fish_read_unavailable:
                            print(f"{log_prefix} Fish reading unavailable. Check the game window and OCR; waiting in place.")
                            fish_read_unavailable = True
                        _sleep_interruptible(FISH_PROBE_INTERVAL)
                        continue
                    fish_read_unavailable = False
                    fish_visible = observed == "ready"
                    if not _owns_fishing_input():
                        continue
                    _trace(f"No bite before timeout: Fish visible={fish_visible}, extra wait={extended_bite_wait}.")
                    # Fish disappearing is consistent with a cast, but is not
                    # proof of one. Don't count an ambiguous timeout as a route miss.
                    if not fish_visible and not extended_bite_wait:
                        extended_bite_wait = True
                        last_start_fishing_click_at = time.monotonic()
                        _save_cast()
                        consecutive_route_misses = 0
                        continue
                    if not fish_visible:
                        # A missed bite can leave the result up without ever
                        # entering the reel loop. Don't count it as a catch.
                        if is_indicator_active(_get_pixel_rgb(*cfg["fishing_detect_pixel"], sct=sct)):
                            last_start_fishing_click_at = time.monotonic()
                            _save_cast()
                            continue
                        _trace("No bite after the extra wait; trying catch X before repeating the route.")
                        saw_minigame = False
                        _begin_result_check()
                        continue
                    # A returned Fish button without a bite is a failed cast, not an open result.
                    last_start_fishing_click_at = None
                    _save_cast()
                    if _handoff_pending():
                        return True
                    if fish_visible and unconfirmed_route and not extended_bite_wait:
                        if _record_route_miss("Fish is still visible; no bite detected after the cast"):
                            return True
                    else:
                        consecutive_route_misses = 0
                else:
                    last_start_fishing_click_at = None
                    _save_cast()
                    if _handoff_pending() or (unconfirmed_route and _record_route_miss("No bite detected after the cast")):
                        return True
                if spot is None:
                    print(f"{log_prefix} No fishing progress; restarting the route.")
                was_runnable = False
                last_start_fishing_click_at = None
                _save_cast()
                continue

            if result_since is not None:
                close_point = cfg["fishing_close_button_pos"]
                cast_point = cfg["fishing_click_position"]
                if not _owns_fishing_input():
                    time.sleep(0.10)
                    continue
                first_close = result_close_attempts == 0
                # The first click is mandatory even if Fish seems visible.
                # Thereafter give the animation one second before each of three
                # fresh samples, before deciding whether another X is needed.
                if time.monotonic() < next_result_click_at:
                    _sleep_interruptible(min(0.15, next_result_click_at-time.monotonic()))
                    continue
                sample_session = input_session_cb() if input_session_cb and not first_close else None
                observed = _cast_state(cast_point) if has_confirmation else ("missing" if first_close else "ready")
                observed_at = time.monotonic()
                if observed == "interrupted" or (not first_close and observed == "blocked"):
                    if observed == "blocked" and not fish_read_unavailable:
                        print(f"{log_prefix} Fish reading unavailable after catch X. Check the game window and OCR; waiting in place.")
                        fish_read_unavailable = True
                    result_probe_misses = 0
                    next_result_click_at = time.monotonic() + FISH_PROBE_INTERVAL
                    continue
                fish_read_unavailable = False
                fish_ready = observed == "ready"
                if not _owns_fishing_input():
                    continue
                if observed == "missing":
                    fish_was_missing = True
                    _save_result()
                if not first_close and not fish_ready:
                    result_probe_misses += 1
                    _trace(f"Fish missing after catch X: check {result_probe_misses}/{FISH_PROBE_ATTEMPTS}.")
                    if result_probe_misses < FISH_PROBE_ATTEMPTS:
                        next_result_click_at = time.monotonic() + FISH_PROBE_INTERVAL
                        _save_result()
                        continue
                if first_close or not fish_ready:
                    safe_point = close_point != cast_point and tuple(close_point) != (0, 0)
                    if result_close_attempts >= CATCH_RESULT_MAX_CLOSES or not safe_point:
                        _trace(f"Fish still missing after {result_close_attempts} close attempt(s).")
                        if spot is None and profile_session is None and _handoff_pending():
                            # Finish the recovery reset before handing off to a biome or rejoin.
                            if _run_respawn_sequence(
                                sleep_interruptible=_sleep_interruptible,
                                should_continue=_should_continue, can_run=_owns_fishing_input,
                                activate_roblox_cb=activate_roblox_cb,
                            ):
                                result_since = last_start_fishing_click_at = None
                                _save_result()
                                _save_cast()
                                return True
                            _sleep_interruptible(0.5)
                            continue
                        if spot is None:
                            print(f"{log_prefix} Fish did not return after closing the catch result; restarting the route.")
                        recovering_result = spot is None
                        _set_state_flag("fishing_recover_route", recovering_result)
                        was_runnable = False
                        result_since = last_start_fishing_click_at = None
                        _save_result()
                        _save_cast()
                        continue
                    if not _owns_fishing_input():
                        continue
                    if not _click_fishing(close_point):
                        _sleep_interruptible(0.2)
                        continue
                    result_close_attempts += 1
                    result_probe_misses = 0
                    next_result_click_at = time.monotonic() + FISH_PROBE_INTERVAL
                    _save_result()
                    _trace(f"Clicked catch X at {close_point}, attempt {result_close_attempts}/{CATCH_RESULT_MAX_CLOSES}; Fish visible={fish_ready}.")
                    continue

                result_since = last_start_fishing_click_at = None
                _save_result()
                _save_cast()
                if spot is not None:
                    if saw_minigame and fish_was_missing and result_close_attempts and on_spot_catch_cb:
                        on_spot_catch_cb()
                    was_runnable = False
                    last_start_fishing_click_at = None
                    continue
                # The close click alone is not proof of a catch.
                catch_confirmed = saw_minigame and fish_was_missing and result_close_attempts > 0
                _trace(f"Fish ready after result; close attempts={result_close_attempts}, catch counted={catch_confirmed}.")
                if catch_confirmed:
                    consecutive_route_misses = 0
                    if profile_session is not None and runtime_state_dict is not None:
                        runtime_state_dict["profile_route_misses"] = 0
                    _record_catch()
                if _handoff_pending():
                    return True
                should_sell, _, _, _, _ = _get_due_actions()
                needs_route = not should_sell and _run_window_actions()
                if profile_session is not None:
                    # Even a failed catch is a safe handoff once X and Fish return.
                    _set_state_flag("profile_at_spot", not should_sell and not needs_route and _ui_clear())
                    return True
                if _handoff_pending():
                    return True
                if not _should_continue() or not _can_run():
                    was_runnable = False
                    continue
                if should_sell or needs_route:
                    was_runnable = False
                    continue
                if not _handoff_pending() and _should_continue() and _can_run():
                    if has_confirmation and not _ready_to_recast(
                            cast_point, needs_route is None, observed_at, sample_session):
                        waiting_to_recast = True
                        last_start_fishing_click_at = None
                        print(f"{log_prefix} Waiting for Fish and a clear game window after the action.")
                        continue
                    if not _send_cast(cast_point):
                        was_runnable = last_start_fishing_click_at is not None
                        continue
                    _trace(f"Recast input sent at {cast_point}; waiting for the bite indicator.")
                    _sleep_interruptible(0.3)
                continue

            detect_x, detect_y = cfg["fishing_detect_pixel"]
            pixel = _get_pixel_rgb(detect_x, detect_y, sct=sct)
            if not is_indicator_active(pixel):
                delay = float(cfg.get("fishing_idle_poll_sleep", 0.004))
                time.sleep(max(delay, 0.02) if spot is not None else delay)
                continue

            # Multi-instance: never start a bite while the focus is on a
            # secondary window (Anti-AFK jump in progress). Wait for the
            # jump to restore focus - the bite indicator stays visible.
            if not _owns_fishing_input():
                time.sleep(0.05)
                continue

            _set_busy(True)
            click_x, click_y = cfg["fishing_click_position"]
            _trace(f"Bite indicator detected at {(detect_x, detect_y)}: RGB {pixel}.")
            saw_minigame = False
            pre_reel_wait = float(cfg.get("fishing_pre_reel_wait", 0.18))
            _begin_result_check(pre_reel_wait + 9.0 + CATCH_RESULT_CLOSE_DELAY, sleep=False)
            if not _click_fishing((click_x, click_y)):
                time.sleep(0.1)
                continue
            last_start_fishing_click_at = time.monotonic()
            next_result_click_at = last_start_fishing_click_at + pre_reel_wait + 9.0 + CATCH_RESULT_CLOSE_DELAY
            _save_result()
            if spot is not None:
                spot.status("Reeling in")
            elif profile_session is not None:
                profile_session.status("Reeling in")
            if not _sleep_interruptible(pre_reel_wait):
                continue

            if not _should_continue() or not _can_run():
                continue

            if not _owns_fishing_input():
                continue
            midbar_x, midbar_y = cfg["fishing_midbar_sample_pos"]
            bar_color = _get_pixel_rgb(midbar_x, midbar_y, sct=sct)
            deadline = time.monotonic() + 9.0
            # The bite pixel is an entry signal, not the reel bar. Once the
            # reel starts, match the sampled bar colour and correct immediately
            # whenever that colour is outside the configured scan region.
            # Remember whether the bar actually appeared for catch statistics.
            saw_minigame = False
            reel_interrupted = False

            while time.monotonic() < deadline:
                if not _owns_fishing_input():
                    reel_interrupted = True
                    break
                found = detect_colour(
                    bar_color,
                    cfg["fishing_bar_region"],
                    tolerance=int(cfg.get("fishing_bar_color_tolerance", 12)),
                    scan_height=int(cfg.get("fishing_bar_scan_height", 3)),
                    sct=sct,
                )
                if found:
                    if not saw_minigame:
                        _trace(f"Reel bar detected in {cfg['fishing_bar_region']} with sample RGB {bar_color}.")
                        last_start_fishing_click_at = time.monotonic()
                    saw_minigame = True
                    logged_bar_miss = False
                    if unconfirmed_route:
                        unconfirmed_route = False
                        consecutive_route_misses = 0
                        if profile_session is not None and runtime_state_dict is not None:
                            runtime_state_dict["profile_route_misses"] = 0
                else:
                    click_burst = int(cfg.get("fishing_click_burst", 2))
                    for i in range(max(1, click_burst)):
                        if time.monotonic() >= deadline:
                            break
                        if not _owns_fishing_input() or not _click_fishing((click_x, click_y)):
                            reel_interrupted = True
                            break
                        if i + 1 < click_burst and not _sleep_interruptible(0.001):
                            reel_interrupted = True
                            break
                    if reel_interrupted:
                        break
                time.sleep(float(cfg.get("fishing_reel_loop_sleep", 0.004)))

            if not _should_continue() or not _can_run():
                saw_minigame = False
                _save_result()
                continue
            if reel_interrupted:
                # A partially played reel cannot be counted. Existing result
                # cleanup can resume after the original window regains focus.
                saw_minigame = False
                _trace("Reel interrupted by loss of input ownership.")
            _trace(f"Reel ended: bar detected={saw_minigame}; waiting to click catch X.")
            if not reel_interrupted and not saw_minigame and not logged_bar_miss:
                print(f"{log_prefix} No reel bar found after the bite. Check the upper Fishing Bar Region and its color sample.")
                logged_bar_miss = True
            if reel_interrupted:
                _begin_result_check(max(0.0, deadline - time.monotonic()) + CATCH_RESULT_CLOSE_DELAY)
            else:
                _begin_result_check()
    finally:
        if busy_owned and spot is None and profile_session is None:
            for k in ("w", "a", "s", "d", "space"):
                try:
                    _autoit_key_up(k)
                except Exception:
                    pass
        if sct is not None:
            try:
                sct.close()
            except Exception:
                pass
        if print_start_stop:
            print(f"{log_prefix} stopped")
        _set_busy(bool(_protected_cycle() and not stop_event.is_set() and _should_continue()))
    return False

def main():
    try:
        run_fishing_loop()
    except KeyboardInterrupt:
        print("[Fishing] stopped by keynboard interrupt")


if __name__ == "__main__":
    main()
