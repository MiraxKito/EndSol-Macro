"""Screen regions used to verify controls during play and calibration."""

BUTTON_PROBES = {
    "inventory_close_button": (("OCR", -34, -17, 68, 34),),
    "quest_board_close_button": (("OCR", -34, -17, 68, 34),),
    "fishing_shop_close_button": (("OCR", -34, -17, 68, 34),),
    "fishing_click_position": (
        ("Outline", -105, -32, 210, 64),
        ("OCR: Fish", -105, -29, 210, 58),
        ("OCR: Exit", -105, -32, 210, 54),
    ),
    "fishing_close_button_pos": (("Cross", -20, -18, 40, 36), ("OCR", -62, -24, 124, 48)),
    "fishing_shop_open_button": (("OCR", -75, -22, 150, 44),),
    "fishing_shop_sell_tab": (("OCR", -45, -22, 90, 44),),
    "fishing_confirm_sell_all_button": (("OCR", -100, -20, 200, 40),),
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
MERCHANT_OPTION_KEYS = {"merchant_open_button", "jester_exchange_button"}
DETECTION_POINT_KEYS = BUTTON_PROBES.keys() | LINKED_REGIONS.keys() | MERCHANT_OPTION_KEYS | {
    "memory_match_start_button", "merchant_dialogue_box", "merchant_close_button",
}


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


def merchant_option_region(point, name_height):
    return centered_region(point, max(150, name_height * 18 // 5), max(32, name_height * 9 // 10))


def merchant_skip_region(name_region, open_point):
    x, y, _, height = name_region
    return (x - height * 2 // 5, y + (open_point[1] - y) * 5 // 8,
            max(120, height * 11 // 3), max(24, height * 17 // 20))


def merchant_shop_region(close_point, first_slot, name_height):
    close_x, close_y = close_point
    x = first_slot[0] + name_height
    height = max(24, name_height * 9 // 10)
    return x, close_y - height // 2, close_x - name_height - x, height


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
    if key in MERCHANT_OPTION_KEYS or key in ("merchant_dialogue_box", "merchant_close_button"):
        region = config.get("merchant_name_ocr_pos")
        if region and len(region) == 4 and min(region[2:]) > 0:
            if key in MERCHANT_OPTION_KEYS:
                return [("OCR: button", merchant_option_region(point, region[3])),
                        ("OCR: merchant name", region)]
            if key == "merchant_dialogue_box":
                open_point = config.get("merchant_open_button")
                if open_point and len(open_point) == 2 and any(open_point):
                    return [("OCR: Click to skip", merchant_skip_region(region, open_point)),
                            ("OCR: merchant name", region)]
            if key == "merchant_close_button":
                first_slot = config.get("first_item_merchant_slot_pos")
                if first_slot and len(first_slot) == 2 and any(first_slot):
                    shop_region = merchant_shop_region(point, first_slot, region[3])
                    if shop_region[2] > 0:
                        return [("OCR: shop title", shop_region)]
    return []
