"""Set Roblox's graphics to minimum through its visible Settings menu."""
import re
from statistics import median

# A scan area, not fixed row positions. The settings list scrolls.
REFERENCE_REGIONS = {
    (0, 23, 1920, 1017): (560, 175, 800, 724),
    (0, 0, 1920, 1080): (560, 160, 800, 780),
}

def find_label(words, phrase, *, left=None, right=None, near=None, unique=True):
    """Find a horizontal, unambiguous English UI label from OCR word boxes."""
    tokens = phrase.split()
    matches = []
    for token, x, y, w, h in words:
        cy = round(y + h / 2)
        if token != tokens[0] or (left is not None and x < left) or (right is not None and x > right):
            continue
        if near is not None and abs(cy - near) > 10:
            continue
        end = x + w
        for expected in tokens[1:]:
            next_words = sorted((xx, ww, t) for t, xx, yy, ww, hh in words
                                if end - 2 <= xx <= end + 18 and abs(yy + hh / 2 - cy) <= 7)
            if not next_words or next_words[0][2] != expected:
                break
            xx, ww, _ = next_words[0]
            end = xx + ww
        else:
            matches.append((round(x), cy, round((x + end) / 2)))
    return matches[0] if matches and (not unique or len(matches) == 1) else None

def recognize_words(image, winocr, asyncio):
    async def recognize():
        result = await winocr.recognize_pil(image.resize((image.width * 2, image.height * 2)), "en")
        words = []
        for line in result.lines:
            for word in line.words:
                token = re.sub(r"[^a-z]", "", word.text.lower())
                if token:
                    box = word.bounding_rect
                    words.append((token, box.x / 2, box.y / 2, box.width / 2, box.height / 2))
        return words
    return asyncio.run(recognize())

def graphics_level(image, label):
    # Roblox uses ten solid grey segments, with a bright contiguous prefix.
    # Start near the center of the first segment, not at its rounded end.
    x, y, _ = label
    values = []
    for i in range(10):
        cx = round(x + 369 + 36.5 * i)
        if not (3 <= cx < image.width - 3 and 3 <= y < image.height - 3):
            return None
        patch = image.crop((cx - 3, y - 3, cx + 4, y + 4)).convert("L")
        values.append(median(patch.getpixel((dx, dy)) for dx in range(7) for dy in range(7)))
    lit = sum(v >= 140 for v in values)
    if lit and all(v >= 140 for v in values[:lit]) and all(v <= 100 for v in values[lit:]):
        return lit
    return None

def set_minimum_graphics(*, view, click, scroll, toggle_menu, pause, active):
    """Use only the current frame to find controls. Return an explicit outcome."""
    opened = False
    menu_confirmed = False
    words = []
    # Labels before and after the graphics rows tell us which way to scroll.
    above = ("audio", "voice chat", "game language", "fullscreen", "microprofiler", "performance stats")
    below = ("camera mode", "camera sensitivity", "movement mode", "maximum frame rate", "reduce motion")

    def get(label, **kwargs):
        return find_label(words, label, **kwargs)

    def tabs():
        settings = get("settings", left=180, right=315)
        if settings and get("people", left=35, right=155, near=settings[1]):
            if get("gallery", left=330, right=465, near=settings[1]) or get("report", left=490, right=620, near=settings[1]):
                return settings
        return None

    def row(label):
        return get(label, left=8, right=110)

    try:
        if not active():
            return "interrupted"
        image, words = view()
        if not tabs():
            if not toggle_menu():
                return "interrupted"
            opened = True
        nudges = 0
        mode_attempts = 0
        lower_attempts = 0
        tab_attempts = 0
        tab_wait = 0
        prev_tab = None
        missing_menu_frames = 0
        for frame in range(50):
            if not pause():
                return "interrupted"
            image, words = view()
            tab = tabs()
            mode, quality = row("graphics mode"), row("graphics quality")
            labels = sum(bool(row(label)) for label in (*above, *below))
            # The live Settings transition can obscure the tab text without
            # closing the menu. Use two independent rows as a second check,
            # only after we have confirmed Roblox's own menu.
            settings_verified = bool((mode and quality) or labels >= 2)
            if not tab and not (menu_confirmed and settings_verified):
                missing_menu_frames += 1
                if missing_menu_frames <= 6:
                    continue
                return "menu disappeared" if menu_confirmed else "Roblox menu not recognized"
            missing_menu_frames = 0
            menu_confirmed = True
            is_settings = bool(mode or quality or labels)
            if not is_settings:
                # The menu and tab both animate vertically. Wait until the
                # same tab appears in two consecutive captures, then allow
                # several frames for the Settings rows to arrive.
                stable = prev_tab and abs(prev_tab[1] - tab[1]) <= 4 and abs(prev_tab[2] - tab[2]) <= 4
                prev_tab = tab
                if tab_wait:
                    tab_wait -= 1
                    continue
                if not stable:
                    continue
                if tab_attempts >= 3:
                    return "Settings not recognized"
                if not click(tab[2], tab[1]):
                    return "interrupted"
                tab_attempts += 1
                tab_wait = 4
                continue
            if mode and 36 < mode[1] < image.height - 55:
                mx, my, _ = mode
                automatic = get("automatic", left=mx + 420, right=mx + 600, near=my)
                manual = get("manual", left=mx + 420, right=mx + 600, near=my)
                if automatic and not manual:
                    if mode_attempts >= 2:
                        return "Manual mode not confirmed"
                    mode_attempts += 1
                    if not click(mx + 316, my):
                        return "interrupted"
                    continue
                if manual and not automatic and quality:
                    qx, qy, _ = quality
                    if 35 <= qy - my <= 65 and qy < image.height - 55:
                        level = graphics_level(image, quality)
                        if level == 1:
                            return "minimum confirmed"
                        if level is None:
                            return "quality slider not recognized"
                        if lower_attempts >= 11:
                            return "minimum not confirmed"
                        lower_attempts += 1
                        if not click(qx + 316, qy):
                            return "interrupted"
                        continue
            if nudges >= 16:
                return "graphics rows not found"
            if mode:
                # A partially visible pair: move the rows toward the middle.
                if quality and 110 <= mode[1] <= image.height - 145:
                    return "graphics mode not recognized"
                direction = "up" if mode[1] < 110 else "down"
            elif quality:
                direction = "up"
            elif any(row(label) for label in below):
                direction = "up"
            elif any(row(label) for label in above):
                direction = "down"
            else:
                return "graphics rows not found"
            nudges += 1
            if not scroll(direction, 234, image.height // 2):
                return "interrupted"
        return "settings did not settle"
    finally:
        if opened and menu_confirmed and active():
            # Close only a Roblox menu that we opened and can still identify.
            try:
                _, words = view()
                settings_verified = ((row("graphics mode") and row("graphics quality"))
                                     or sum(bool(row(label)) for label in (*above, *below)) >= 2)
                if tabs() or settings_verified:
                    toggle_menu()
            except Exception:
                pass
