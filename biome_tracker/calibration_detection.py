"""Screen regions used to verify controls during play and calibration."""

BUTTON_PROBES = {
    "inventory_close_button": (("OCR", -34, -17, 68, 34),),
    "quest_board_close_button": (("OCR", -34, -17, 68, 34),),
    "fishing_shop_close_button": (("Close icon", -34, -17, 68, 34),),
    "fishing_click_position": (
        ("Outline", -105, -32, 210, 64),
        ("OCR: Fish", -105, -29, 210, 58),
    ),
    "fishing_shop_open_button": (("Open button", -75, -22, 150, 44),),
    "fishing_shop_sell_tab": (("Sell tab", -45, -22, 90, 44),),
    "fishing_confirm_sell_all_button": (("Sell confirmation target", -84, -38, 168, 76),),
    "memory_match_close_button": (("OCR", -75, -25, 150, 50),),
    "jake_open_button": (("OCR: Open", -105, -19, 210, 38), ("OCR: Open (wide)", -118, -27, 236, 54)),
}

LINKED_REGIONS = {
    "daily_event_check_button": ("daily_event_popup_region", "OCR: Rewards title"),
    "daily_event_close_button": ("daily_event_popup_region", "OCR: Rewards title"),
    "autoroll_toggle_button": ("autoroll_status_region", "OCR: Auto-Roll status"),
    "potion_auto_add_button": ("potion_auto_state_region", "Color: Auto state"),
    "chat_here_tab_pos": ("chat_tab_ocr_pos", "OCR: chat tabs"),
}
DETECTION_POINT_KEYS = BUTTON_PROBES.keys() | LINKED_REGIONS.keys() | {"memory_match_start_button"}


def button_probe_region(key, point, index=0):
    _, dx, dy, width, height = BUTTON_PROBES[key][index]
    return int(point[0]) + dx, int(point[1]) + dy, width, height


def clip_probe_region(region, bounds):
    x, y, w, h = region
    left, top, width, height = bounds
    x0, y0 = max(x, left), max(y, top)
    return x0, y0, min(x + w, left + width) - x0, min(y + h, top + height) - y0


def centered_region(point, width, height):
    return int(point[0]) - width // 2, int(point[1]) - height // 2, width, height


def memory_match_start_region(point, grid):
    width, height = grid[2:]
    return centered_region(point, 2 * max(70, round(width * 0.18)), 2 * max(20, round(height * 0.075)))


def calibration_detection_regions(key, point, config):
    regions = [(probe[0], button_probe_region(key, point, index))
               for index, probe in enumerate(BUTTON_PROBES.get(key, ()))]
    if key in LINKED_REGIONS:
        field, label = LINKED_REGIONS[key]
        region = config.get(field)
        if region and len(region) == 4 and min(region[2:]) > 0:
            regions.append((label, region))
    if regions:
        return regions
    if key == "memory_match_start_button":
        grid = config.get("memory_match_grid_region")
        if grid and len(grid) == 4 and min(grid[2:]) > 0:
            return [("OCR: Start Memory Match", memory_match_start_region(point, grid))]
    return []
